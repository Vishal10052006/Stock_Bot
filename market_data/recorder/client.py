"""Thin ``websockets`` V3 market-data client for lossless raw frame capture.

Guarantees:
- Uses ``websockets.asyncio.client`` directly (never the SDK streamer class) so
  raw protobuf bytes are preserved intact.
- The hot receive callback only stamps ``recv_ts_wall_ns`` and
  ``recv_ts_mono_ns`` and pushes into ``RawFrameWriter``'s bounded queue.
- Sends subscription payloads strictly as binary WebSocket frames.
- Reconnects with exponential backoff + jitter, logs every close code and
  resubscribe into ``session_events``, marks snapshot-phase transitions, and
  detects OS sleep/suspend clock jumps.

Does not guarantee:
- Decoding or cleaning of market payloads (performed offline by ``decode/``).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import random
import time
from typing import Any, Awaitable, Callable, Sequence
import uuid

import websockets
from websockets.exceptions import ConnectionClosed

from market_data.recorder.auth import get_authorized_websocket_uri, redact_secret
from market_data.recorder.universe_loader import ConnectionPlan
from market_data.recorder.writer import RawFrameWriter

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ReconnectPolicy:
    """Exponential backoff + jitter configuration for WebSocket reconnects."""

    initial_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    backoff_multiplier: float = 2.0
    jitter_seconds: float = 0.5
    max_attempts: int = 0  # 0 means unlimited retries until stop_event is set

    def delay_for_attempt(self, attempt: int, *, rng: random.Random | None = None) -> float:
        exp = self.initial_delay_seconds * (self.backoff_multiplier ** max(0, attempt - 1))
        capped = min(self.max_delay_seconds, exp)
        r = rng or random
        return capped + r.uniform(0.0, self.jitter_seconds)


class UpstoxRawRecorderClient:
    """Async multi-connection WebSocket recorder writing raw frames to ``RawFrameWriter``."""

    def __init__(
        self,
        *,
        connections: Sequence[ConnectionPlan],
        writer: RawFrameWriter,
        authorize_fn: Callable[[], str] | None = None,
        reconnect_policy: ReconnectPolicy | None = None,
        open_timeout_seconds: float = 10.0,
        ping_interval_seconds: float = 20.0,
        ping_timeout_seconds: float = 20.0,
        suspend_jump_threshold_seconds: float = 5.0,
        wall_clock_ns: Callable[[], int] = time.time_ns,
        mono_clock_ns: Callable[[], int] = time.monotonic_ns,
        rng: random.Random | None = None,
    ) -> None:
        if not connections:
            raise ValueError("at least one ConnectionPlan is required")
        self.connections = tuple(connections)
        self.writer = writer
        self.authorize_fn = authorize_fn or get_authorized_websocket_uri
        self.reconnect_policy = reconnect_policy or ReconnectPolicy()
        self.open_timeout_seconds = float(open_timeout_seconds)
        self.ping_interval_seconds = float(ping_interval_seconds)
        self.ping_timeout_seconds = float(ping_timeout_seconds)
        self.suspend_threshold_ns = int(float(suspend_jump_threshold_seconds) * 1_000_000_000)
        self._wall_clock_ns = wall_clock_ns
        self._mono_clock_ns = mono_clock_ns
        self._rng = rng or random.Random()

    def _on_raw_frame(self, conn_id: int, raw_bytes: bytes) -> bool:
        """Minimal hot receive callback: timestamp and enqueue only."""
        wall_ns = self._wall_clock_ns()
        mono_ns = self._mono_clock_ns()
        return self.writer.enqueue_frame(
            conn_id=conn_id,
            recv_ts_wall_ns=wall_ns,
            recv_ts_mono_ns=mono_ns,
            frame_bytes=raw_bytes,
        )

    @staticmethod
    def build_subscribe_payload(mode: str, instrument_keys: Sequence[str]) -> bytes:
        request = {
            "guid": str(uuid.uuid4()),
            "method": "sub",
            "data": {
                "mode": mode,
                "instrumentKeys": list(instrument_keys),
            },
        }
        return json.dumps(request).encode("utf-8")

    async def _send_subscriptions(self, ws: Any, plan: ConnectionPlan) -> None:
        for mode, keys in sorted(plan.mode_to_keys.items()):
            if not keys:
                continue
            payload = self.build_subscribe_payload(mode, keys)
            # Upstox V3 requires binary WebSocket frames for subscribe requests.
            await ws.send(payload, text=False)

    async def _connect_with_redirects(self, initial_uri: str) -> Any:
        uri = initial_uri
        for _ in range(3):
            try:
                return await websockets.connect(
                    uri,
                    open_timeout=self.open_timeout_seconds,
                    ping_interval=self.ping_interval_seconds,
                    ping_timeout=self.ping_timeout_seconds,
                    max_size=16 * 1024 * 1024,
                )
            except websockets.exceptions.InvalidStatus as exc:
                resp = getattr(exc, "response", None)
                status_code = getattr(resp, "status_code", None)
                headers = getattr(resp, "headers", None) or {}
                location = headers.get("Location") or headers.get("location")
                if status_code in {301, 302, 307, 308} and location:
                    uri = str(location)
                    continue
                raise
        raise RuntimeError("Exceeded maximum WebSocket HTTP redirects")

    async def _run_connection(
        self,
        plan: ConnectionPlan,
        stop_event: asyncio.Event,
    ) -> None:
        attempt = 0
        had_prior_connect = False

        while not stop_event.is_set():
            try:
                ws_uri = await asyncio.to_thread(self.authorize_fn)
                ws = await self._connect_with_redirects(ws_uri)
            except Exception as exc:
                attempt += 1
                safe_msg = redact_secret(str(exc))
                logger.warning(
                    "Connection %d connect failed (attempt=%d): %s",
                    plan.conn_id,
                    attempt,
                    safe_msg,
                )
                self.writer.record_event(
                    conn_id=plan.conn_id,
                    event_type="connect_error",
                    detail=safe_msg,
                )
                if (
                    self.reconnect_policy.max_attempts > 0
                    and attempt >= self.reconnect_policy.max_attempts
                ):
                    break
                delay = self.reconnect_policy.delay_for_attempt(attempt, rng=self._rng)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
                continue

            attempt = 0
            seq_now = self.writer.current_seq(plan.conn_id)
            self.writer.record_event(
                conn_id=plan.conn_id,
                event_type="connect",
                seq_at_event=seq_now,
                detail=f"keys={plan.total_keys}",
            )
            self.writer.record_event(
                conn_id=plan.conn_id,
                event_type="snapshot_phase_start",
                seq_at_event=seq_now,
                detail="initial_or_reconnect_snapshot",
            )
            await self._send_subscriptions(ws, plan)
            if had_prior_connect:
                self.writer.record_event(
                    conn_id=plan.conn_id,
                    event_type="resubscribe",
                    seq_at_event=seq_now,
                    detail=f"keys={plan.total_keys}",
                )
                logger.info("Resubscribed conn=%d after reconnect (seq=%d)", plan.conn_id, seq_now)
            had_prior_connect = True

            close_code: int | None = None
            close_reason = ""
            try:
                while not stop_event.is_set():
                    recv_task = asyncio.create_task(ws.recv())
                    stop_task = asyncio.create_task(stop_event.wait())
                    done, pending = await asyncio.wait(
                        {recv_task, stop_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)

                    if stop_task in done and stop_event.is_set():
                        break

                    message = recv_task.result()
                    if isinstance(message, (bytes, bytearray, memoryview)):
                        self._on_raw_frame(plan.conn_id, bytes(message))
            except ConnectionClosed as exc:
                close_code = exc.rcvd.code if exc.rcvd is not None else getattr(ws, "close_code", None)
                close_reason = str(
                    exc.rcvd.reason if exc.rcvd is not None else (getattr(ws, "close_reason", "") or "")
                )
            except Exception as exc:
                close_reason = redact_secret(str(exc))
            finally:
                try:
                    await ws.close()
                except Exception:
                    pass

            if stop_event.is_set():
                break

            logger.warning(
                "WebSocket disconnected conn=%d code=%s reason=%s",
                plan.conn_id,
                close_code,
                close_reason,
            )
            self.writer.record_event(
                conn_id=plan.conn_id,
                event_type="disconnect",
                close_code=close_code,
                detail=close_reason or "connection_closed",
            )
            attempt += 1
            if (
                self.reconnect_policy.max_attempts > 0
                and attempt >= self.reconnect_policy.max_attempts
            ):
                break
            delay = self.reconnect_policy.delay_for_attempt(attempt, rng=self._rng)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def _watch_suspend(
        self,
        stop_event: asyncio.Event,
        *,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        prev_wall = self._wall_clock_ns()
        prev_mono = self._mono_clock_ns()
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
                break
            except asyncio.TimeoutError:
                pass
            now_wall = self._wall_clock_ns()
            now_mono = self._mono_clock_ns()
            delta_wall = now_wall - prev_wall
            delta_mono = now_mono - prev_mono
            jump_ns = delta_wall - delta_mono
            if abs(jump_ns) > self.suspend_threshold_ns:
                msg = (
                    f"System suspend or clock jump detected: "
                    f"wall_delta_s={delta_wall / 1e9:.2f} mono_delta_s={delta_mono / 1e9:.2f} "
                    f"diff_s={jump_ns / 1e9:.2f}"
                )
                logger.warning(msg)
                self.writer.record_event(
                    conn_id=-1,
                    event_type="suspend_detected",
                    detail=msg,
                    wall_ns=now_wall,
                    mono_ns=now_mono,
                )
            prev_wall = now_wall
            prev_mono = now_mono

    async def run(
        self,
        stop_event: asyncio.Event,
        *,
        suspend_poll_seconds: float = 1.0,
    ) -> None:
        """Run all sharded WebSocket connections and suspend monitor until ``stop_event``."""
        tasks = [
            asyncio.create_task(self._run_connection(plan, stop_event))
            for plan in self.connections
        ]
        tasks.append(
            asyncio.create_task(
                self._watch_suspend(stop_event, poll_interval_seconds=suspend_poll_seconds)
            )
        )
        await asyncio.gather(*tasks)
