"""Deterministic HTTP fetch client with bounded retries, pacing, and conditional caching."""
from __future__ import annotations

from dataclasses import dataclass, field
import random
import time
from typing import Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_USER_AGENT = "STOCK_BOT-Research/1.0 (+https://github.com/Vishal10052006/Stock_Bot; research-adapter)"
TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """Immutable normalized HTTP response."""
    status_code: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


class HttpFetchClient:
    """HTTP client enforcing connection timeouts, exponential backoff, rate pacing, and conditional headers."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
        min_interval_seconds: float = 1.0,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: Callable[[Request], HttpResponse] | None = None,
        sleeper: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.min_interval_seconds = min_interval_seconds
        self.user_agent = user_agent
        self._transport = transport or self._default_transport
        self._sleep = sleeper or time.sleep
        self._clock = clock or time.monotonic
        self._last_request_time: float = 0.0

    def fetch(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """Execute request with per-source pacing, conditional headers, and bounded retry backoff."""
        self._pace_request()

        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        }
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        if extra_headers:
            headers.update(extra_headers)

        request = Request(url, headers=headers)
        attempt = 0
        last_exception: Exception | None = None

        while attempt <= self.max_retries:
            attempt += 1
            try:
                self._last_request_time = self._clock()
                response = self._transport(request)
                if response.status_code in TRANSIENT_STATUS_CODES and attempt <= self.max_retries:
                    delay = (self.backoff_factor ** (attempt - 1)) + random.uniform(0.01, 0.05)
                    self._sleep(delay)
                    continue
                return response
            except HTTPError as exc:
                if exc.code == 304:
                    # Not Modified
                    headers_dict = {k: v for k, v in exc.headers.items()} if exc.headers else {}
                    return HttpResponse(status_code=304, body=b"", headers=headers_dict)
                if exc.code in TRANSIENT_STATUS_CODES and attempt <= self.max_retries:
                    last_exception = exc
                    delay = (self.backoff_factor ** (attempt - 1)) + random.uniform(0.01, 0.05)
                    self._sleep(delay)
                    continue
                raise
            except (URLError, TimeoutError, OSError) as exc:
                last_exception = exc
                if attempt <= self.max_retries:
                    delay = (self.backoff_factor ** (attempt - 1)) + random.uniform(0.01, 0.05)
                    self._sleep(delay)
                    continue
                raise

        if last_exception:
            raise last_exception
        raise RuntimeError(f"Request failed after {self.max_retries} attempts: {url}")

    def _pace_request(self) -> None:
        """Enforce minimum spacing between outbound requests to respect provider terms."""
        if self.min_interval_seconds <= 0:
            return
        now = self._clock()
        elapsed = now - self._last_request_time
        if elapsed < self.min_interval_seconds:
            wait_time = self.min_interval_seconds - elapsed
            self._sleep(wait_time)

    def _default_transport(self, request: Request) -> HttpResponse:
        with urlopen(request, timeout=self.timeout_seconds) as resp:
            body = resp.read()
            headers = {k: v for k, v in resp.headers.items()} if hasattr(resp, "headers") else {}
            status = getattr(resp, "status", 200)
            return HttpResponse(status_code=status, body=body, headers=headers)
