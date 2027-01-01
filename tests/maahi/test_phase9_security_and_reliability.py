"""Comprehensive test suite for MAAHI Phase 9: Security and Reliability Hardening.

Validates all Master Requirements:
1. Broker execution lock safeguard strictly intact (broker_orders=0, live_broker_lock=True).
2. Fail-closed on feed failures, provider outages, ambiguous screen data, or voice requests.
3. Secret redaction across strings, nested dictionaries, logs, exception traces, and snapshots.
4. Explicit permissions model for microphone, screen capture, filesystem, and network with graceful degradation.
5. Circuit breaker behavior (CLOSED -> OPEN -> HALF_OPEN -> CLOSED), recovery timeouts, fast-failure.
6. Bounded retries with exponential backoff.
7. Idempotency and safe restart deduplication without repeating decisions or journal records.
8. Path traversal guards and atomic filesystem operations.
9. Subprocess execution hardening (no shell=True, bounded timeouts, output redaction).
10. Structured logging and correlation ID tracking with automatic sanitization.
11. Comprehensive failure-injection tests (network loss, corrupted payloads, future timestamps, health monitor).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from maahi.hardening import (
    BrokerExecutionLockedError,
    BrokerLockGuard,
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    CorrelationContext,
    HealthMonitor,
    IdempotencyStore,
    PathTraversalError,
    PayloadValidationError,
    PermissionDeniedError,
    PermissionManager,
    PermissionType,
    RedactingLogFilter,
    SecretRedactor,
    StructuredLogger,
    SubsystemHealth,
    SystemHealthState,
    atomic_write_file,
    get_correlation_id,
    retry_with_backoff,
    safe_subprocess_run,
    set_correlation_id,
    validate_market_payload,
    validate_safe_path,
)
from maahi.lifecycle import LifecycleStage, MaahiLifecycleOrchestrator
from maahi.market_feed import MaahiMarketFeed
from maahi.voice import MaahiVoice, VoiceState
from screen_observer.observer import ScreenObserver


class TestPhase9SecurityAndReliability(unittest.TestCase):
    """Test suite for Phase 9 Security and Reliability Hardening."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # 1. Broker Execution Lock Safeguard
    # =========================================================================

    def test_broker_lock_guard_inviolability(self) -> None:
        """Verify that BrokerLockGuard strictly enforces zero broker orders and locked state."""
        # Baseline must pass
        BrokerLockGuard.assert_live_broker_locked()
        status = BrokerLockGuard.get_status()
        self.assertEqual(status["broker_orders_allowed"], 0)
        self.assertTrue(status["live_broker_lock"])
        self.assertEqual(status["authority"], "MANUAL_REAL_MONEY_REVIEW")
        self.assertEqual(status["status"], "SECURE_LOCKED")

    def test_broker_lock_breach_detection(self) -> None:
        """Verify that any simulated alteration of broker safeguards raises BrokerExecutionLockedError."""
        original_lock = BrokerLockGuard.LIVE_BROKER_LOCK
        try:
            BrokerLockGuard.LIVE_BROKER_LOCK = False
            with self.assertRaises(BrokerExecutionLockedError):
                BrokerLockGuard.assert_live_broker_locked()
        finally:
            BrokerLockGuard.LIVE_BROKER_LOCK = original_lock

        original_orders = BrokerLockGuard.BROKER_ORDERS_ALLOWED
        try:
            BrokerLockGuard.BROKER_ORDERS_ALLOWED = 1
            with self.assertRaises(BrokerExecutionLockedError):
                BrokerLockGuard.assert_live_broker_locked()
        finally:
            BrokerLockGuard.BROKER_ORDERS_ALLOWED = original_orders

    # =========================================================================
    # 2. Secret Redaction & Sanitization
    # =========================================================================

    def test_secret_redactor_text(self) -> None:
        """Verify that raw text with tokens and API keys is properly redacted."""
        secret_token = "upstox_sec_token_999888777"
        redactor = SecretRedactor(exact_secrets=[secret_token])

        raw_text = f"Connection failed with Bearer {secret_token} on server"
        sanitized = redactor.redact_text(raw_text)

        self.assertNotIn(secret_token, sanitized)
        self.assertIn("***REDACTED***", sanitized)

    def test_secret_redactor_jwt_and_bearer(self) -> None:
        """Verify that JWT and Bearer patterns are automatically sanitized."""
        redactor = SecretRedactor()
        sample_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        raw_msg = f"Header: Bearer abcdef1234567890 token={sample_jwt}"

        sanitized = redactor.redact_text(raw_msg)
        self.assertNotIn(sample_jwt, sanitized)
        self.assertIn("***REDACTED_JWT***", sanitized)
        self.assertIn("Bearer ***REDACTED***", sanitized)

    def test_secret_redactor_nested_dictionary(self) -> None:
        """Verify recursive sanitization of nested dicts containing sensitive keys."""
        redactor = SecretRedactor()
        nested_data = {
            "symbol": "ITC",
            "access_token": "super_secret_token_12345",
            "api_key": "key_abcdef123456",
            "config": {
                "user_password": "mypassword123",
                "normal_field": "visible_value",
            },
            "headers": ["Authorization: Bearer secret_pass_999"],
        }

        sanitized = redactor.sanitize(nested_data)
        self.assertEqual(sanitized["access_token"], "***REDACTED***")
        self.assertEqual(sanitized["api_key"], "***REDACTED***")
        self.assertEqual(sanitized["config"]["user_password"], "***REDACTED***")
        self.assertEqual(sanitized["config"]["normal_field"], "visible_value")
        self.assertNotIn("secret_pass_999", sanitized["headers"][0])

    def test_redacting_log_filter(self) -> None:
        """Verify that standard logging filters redact sensitive tokens from logs."""
        secret = "secret_creds_test_xyz"
        redactor = SecretRedactor(exact_secrets=[secret])
        log_filter = RedactingLogFilter(redactor)

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg=f"Connecting with token {secret}",
            args=(),
            exc_info=None,
        )
        log_filter.filter(record)
        self.assertNotIn(secret, record.msg)
        self.assertIn("***REDACTED***", record.msg)

    # =========================================================================
    # 3. Explicit Permissions Model
    # =========================================================================

    def test_permission_manager_grants_and_revocations(self) -> None:
        """Verify that permissions start denied, can be granted, and can be revoked."""
        pm = PermissionManager()
        self.assertFalse(pm.is_permitted(PermissionType.MICROPHONE))
        self.assertFalse(pm.is_permitted(PermissionType.SCREEN_CAPTURE))

        # Require should raise
        with self.assertRaises(PermissionDeniedError):
            pm.require(PermissionType.MICROPHONE)

        # Grant permission
        pm.grant(PermissionType.MICROPHONE, reason="Operator permitted mic in UI")
        self.assertTrue(pm.is_permitted(PermissionType.MICROPHONE))
        # require should not raise now
        pm.require(PermissionType.MICROPHONE)

        # Revoke permission
        pm.revoke(PermissionType.MICROPHONE, reason="Muted by operator")
        self.assertFalse(pm.is_permitted(PermissionType.MICROPHONE))
        with self.assertRaises(PermissionDeniedError):
            pm.require(PermissionType.MICROPHONE)

        # Audit trail must record history
        trail = pm.audit_trail()
        self.assertEqual(len(trail), 2)
        self.assertEqual(trail[0]["action"], "GRANT")
        self.assertEqual(trail[1]["action"], "REVOKE")

    def test_screen_observer_permission_denial(self) -> None:
        """Verify ScreenObserver raises PermissionDeniedError when permission is withheld."""
        pm = PermissionManager()  # Screen capture not permitted
        observer = ScreenObserver(permission_manager=pm)

        now = pd.Timestamp.now(tz="Asia/Kolkata")
        with self.assertRaises(PermissionDeniedError):
            observer.observe(observed_at=now)

        # After granting, permission check succeeds
        pm.grant(PermissionType.SCREEN_CAPTURE, reason="Window observation granted")
        # Now mock capture to check successful run
        observer.capture_backend = MagicMock()
        observer.capture_backend.capture.return_value = MagicMock()
        with patch("screen_observer.observer.ocr_image") as mock_ocr:
            mock_ocr.return_value = MagicMock(lines=(), tokens=())
            obs = observer.observe(observed_at=now)
            self.assertIsNotNone(obs)

    def test_voice_permission_integration(self) -> None:
        """Verify MaahiVoice state syncs with PermissionManager."""
        pm = PermissionManager()
        voice = MaahiVoice(enabled=True, permission_manager=pm)

        # Starts with mic denied -> PROCESSING (text only)
        self.assertEqual(voice.state, VoiceState.PROCESSING)
        self.assertFalse(voice.mic_permitted)

        # Grant via voice
        voice.set_permission(True)
        self.assertEqual(voice.state, VoiceState.LISTENING)
        self.assertTrue(pm.is_permitted(PermissionType.MICROPHONE))

        # Revoke via voice
        voice.set_permission(False)
        self.assertEqual(voice.state, VoiceState.PROCESSING)
        self.assertFalse(pm.is_permitted(PermissionType.MICROPHONE))

    # =========================================================================
    # 4. Circuit Breakers, Retries, and Backoff
    # =========================================================================

    def test_circuit_breaker_transitions(self) -> None:
        """Verify circuit breaker trips to OPEN after threshold and recovers in HALF_OPEN."""
        cb = CircuitBreaker("test_service", failure_threshold=2, recovery_timeout_seconds=0.1)
        self.assertEqual(cb.state, CircuitState.CLOSED)

        def failing_call():
            raise ConnectionError("Network unreachable")

        # First failure
        with self.assertRaises(ConnectionError):
            cb.call(failing_call)
        self.assertEqual(cb.state, CircuitState.CLOSED)

        # Second failure -> trips to OPEN
        with self.assertRaises(ConnectionError):
            cb.call(failing_call)
        self.assertEqual(cb.state, CircuitState.OPEN)

        # Subsequent call fast-fails with CircuitOpenError without executing function
        mock_fn = MagicMock()
        with self.assertRaises(CircuitOpenError):
            cb.call(mock_fn)
        mock_fn.assert_not_called()

        # Wait for recovery timeout
        time.sleep(0.15)
        # Should now enter HALF_OPEN
        self.assertEqual(cb.state, CircuitState.HALF_OPEN)

        # Successful call closes circuit
        def working_call():
            return "SUCCESS"

        res = cb.call(working_call)
        self.assertEqual(res, "SUCCESS")
        self.assertEqual(cb.state, CircuitState.CLOSED)

    def test_retry_with_backoff(self) -> None:
        """Verify bounded retry with exponential backoff succeeds when transient."""
        attempts = 0

        def flaky_fn():
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise TimeoutError("Transient timeout")
            return "RECOVERED"

        retries_logged = []
        result = retry_with_backoff(
            flaky_fn,
            max_retries=3,
            base_delay=0.01,
            max_delay=0.05,
            on_retry=lambda att, exc, delay: retries_logged.append((att, str(exc))),
        )
        self.assertEqual(result, "RECOVERED")
        self.assertEqual(attempts, 3)
        self.assertEqual(len(retries_logged), 2)

    def test_retry_with_backoff_exhaustion(self) -> None:
        """Verify that when retries are exhausted, original exception is raised."""
        def permanently_broken():
            raise ValueError("Unrecoverable error")

        with self.assertRaises(ValueError):
            retry_with_backoff(permanently_broken, max_retries=2, base_delay=0.01)

    # =========================================================================
    # 5. Idempotency & Safe Restart Deduplication
    # =========================================================================

    def test_idempotency_store_persistence_and_recovery(self) -> None:
        """Verify that processed items are deduplicated and survive store restart."""
        store_path = self.temp_path / "idempotency.jsonl"
        store1 = IdempotencyStore(store_path)

        key1 = "DECISION_V1_ITC_20261010_1"
        key2 = "DECISION_V1_RELIANCE_20261010_1"

        self.assertTrue(store1.record_if_not_processed(key1, {"symbol": "ITC"}))
        self.assertFalse(store1.record_if_not_processed(key1, {"symbol": "ITC"}))  # Duplicate rejected
        self.assertTrue(store1.is_processed(key1))
        self.assertFalse(store1.is_processed(key2))

        # Restart store (simulating system restart)
        store2 = IdempotencyStore(store_path)
        self.assertTrue(store2.is_processed(key1))
        self.assertFalse(store2.record_if_not_processed(key1))  # Still rejected after restart
        self.assertTrue(store2.record_if_not_processed(key2, {"symbol": "RELIANCE"}))

    # =========================================================================
    # 6. Filesystem Safety & Atomic File Operations
    # =========================================================================

    def test_path_traversal_prevention(self) -> None:
        """Verify validate_safe_path prevents escaping allowed directory roots."""
        allowed_dir = self.temp_path / "safe_dir"
        allowed_dir.mkdir()

        safe_file = allowed_dir / "data.json"
        self.assertEqual(validate_safe_path(safe_file, [allowed_dir]), safe_file.resolve())

        # Attempt directory traversal attack
        escape_path = allowed_dir / ".." / ".." / "etc" / "passwd"
        with self.assertRaises(PathTraversalError):
            validate_safe_path(escape_path, [allowed_dir])

    def test_atomic_write_file(self) -> None:
        """Verify atomic file writes ensure clean replace and valid content."""
        target_file = self.temp_path / "atomic_test.json"
        content = json.dumps({"status": "SUCCESS", "timestamp": "2026-10-10T16:00:00Z"})

        atomic_write_file(target_file, content, allowed_roots=[self.temp_path])
        self.assertTrue(target_file.exists())
        self.assertEqual(target_file.read_text(encoding="utf-8"), content)

        # Update atomically
        new_content = json.dumps({"status": "UPDATED"})
        atomic_write_file(target_file, new_content, allowed_roots=[self.temp_path])
        self.assertEqual(target_file.read_text(encoding="utf-8"), new_content)

    # =========================================================================
    # 7. Subprocess Hardening
    # =========================================================================

    def test_safe_subprocess_run_validation(self) -> None:
        """Verify safe_subprocess_run rejects shell=True and raw strings."""
        with self.assertRaises(TypeError):
            safe_subprocess_run("echo hello")  # Must be a list/tuple

        with self.assertRaises(ValueError):
            safe_subprocess_run(["echo", "hello"], shell=True)  # shell=True forbidden

        # Safe execution succeeds
        proc = safe_subprocess_run(["python3", "-c", "print('Antigravity Hardened')"], timeout=5.0)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Antigravity Hardened", proc.stdout)

    def test_safe_subprocess_timeout(self) -> None:
        """Verify subprocess execution enforces bounded timeout."""
        with self.assertRaises(RuntimeError) as ctx:
            safe_subprocess_run(["python3", "-c", "import time; time.sleep(10)"], timeout=0.2)
        self.assertIn("exceeded safe timeout", str(ctx.exception))

    # =========================================================================
    # 8. Structured Logging & Correlation IDs
    # =========================================================================

    def test_correlation_context_propagation(self) -> None:
        """Verify correlation context isolates and restores correlation IDs."""
        self.assertEqual(get_correlation_id(), "SYSTEM")

        with CorrelationContext("TRACE-XYZ-12345") as cid:
            self.assertEqual(cid, "TRACE-XYZ-12345")
            self.assertEqual(get_correlation_id(), "TRACE-XYZ-12345")

        # Restores to default after context exit
        self.assertEqual(get_correlation_id(), "SYSTEM")

    def test_structured_logger_sanitization(self) -> None:
        """Verify StructuredLogger outputs JSON and redacts registered secrets."""
        redactor = SecretRedactor(exact_secrets=["top_secret_auth_token"])
        logger = StructuredLogger("market_feed", redactor=redactor)

        with CorrelationContext("CORR-998877"):
            log_entry = logger.info(
                "Fetched quotes with token top_secret_auth_token",
                auth_token="top_secret_auth_token",
                symbol="ITC",
            )

        self.assertEqual(log_entry["correlation_id"], "CORR-998877")
        self.assertEqual(log_entry["subsystem"], "market_feed")
        self.assertNotIn("top_secret_auth_token", log_entry["message"])
        self.assertIn("***REDACTED***", log_entry["message"])
        self.assertEqual(log_entry["details"]["auth_token"], "***REDACTED***")
        self.assertEqual(log_entry["details"]["symbol"], "ITC")

    # =========================================================================
    # 9. External Payload Validation (Fail-Closed)
    # =========================================================================

    def test_payload_validation_valid(self) -> None:
        """Verify valid quote/candle payloads pass validation."""
        valid_payload = {
            "symbol": "ITC",
            "last_price": 450.50,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.assertTrue(validate_market_payload(valid_payload))

    def test_payload_validation_nan_and_inf_rejected(self) -> None:
        """Verify non-finite numbers (NaN, Inf) fail-closed."""
        nan_payload = {"last_price": float("nan")}
        with self.assertRaises(PayloadValidationError):
            validate_market_payload(nan_payload)

        inf_payload = {"last_price": float("inf")}
        with self.assertRaises(PayloadValidationError):
            validate_market_payload(inf_payload)

    def test_payload_validation_negative_price_rejected(self) -> None:
        """Verify negative prices are rejected fail-closed."""
        neg_payload = {"last_price": -10.50}
        with self.assertRaises(PayloadValidationError):
            validate_market_payload(neg_payload)

    def test_payload_validation_future_skew_rejected(self) -> None:
        """Verify payloads with timestamps in the far future fail-closed."""
        far_future = datetime.now(timezone.utc) + timedelta(minutes=10)
        future_payload = {
            "last_price": 100.0,
            "timestamp": far_future.isoformat(),
        }
        with self.assertRaises(PayloadValidationError):
            validate_market_payload(future_payload, max_future_skew_seconds=5.0)

    # =========================================================================
    # 10. Failure-Injection & Integration Hardening Tests
    # =========================================================================

    def test_market_feed_circuit_breaker_trip_on_provider_outage(self) -> None:
        """Verify MaahiMarketFeed trips circuit breaker and fast-fails upon provider outages."""
        cb = CircuitBreaker("mock_feed_breaker", failure_threshold=2, recovery_timeout_seconds=1.0)
        mock_session = MagicMock()
        mock_session.get.side_effect = ConnectionError("Upstox upstream down")

        feed = MaahiMarketFeed(
            access_token="test_token_12345",
            session=mock_session,
            circuit_breaker=cb,
        )

        # 1st attempt fails
        quotes1 = feed.fetch_quotes(["ITC"])
        self.assertEqual(quotes1, {})
        self.assertEqual(cb.state, CircuitState.CLOSED)

        # 2nd attempt trips circuit breaker
        quotes2 = feed.fetch_quotes(["ITC"])
        self.assertEqual(quotes2, {})
        self.assertEqual(cb.state, CircuitState.OPEN)

        # 3rd attempt fast-fails without hitting session.get
        call_count_before = mock_session.get.call_count
        quotes3 = feed.fetch_quotes(["ITC"])
        self.assertEqual(quotes3, {})
        self.assertEqual(mock_session.get.call_count, call_count_before)  # No network call
        self.assertIn("Circuit breaker OPEN", feed.last_error)

        # Health report reports circuit state
        rep = feed.health_report()
        self.assertEqual(rep["circuit_state"], "OPEN")
        self.assertFalse(rep["healthy"])

    def test_market_feed_secret_redaction_in_errors(self) -> None:
        """Verify that provider error messages containing the token are redacted."""
        secret_tok = "upstox_private_access_token_8899"
        mock_session = MagicMock()
        mock_session.get.side_effect = RuntimeError(f"Request failed with Bearer {secret_tok}")

        feed = MaahiMarketFeed(
            access_token=secret_tok,
            session=mock_session,
        )

        feed.fetch_quotes(["ITC"])
        self.assertIsNotNone(feed.last_error)
        self.assertNotIn(secret_tok, feed.last_error)
        self.assertIn("***REDACTED***", feed.last_error)

    def test_lifecycle_pre_open_broker_lock_integrity(self) -> None:
        """Verify lifecycle PRE_OPEN strictly audits broker lock and rejects un-locked settings."""
        orchestrator = MaahiLifecycleOrchestrator(
            repo_root=self.temp_path,
            state_dir=self.temp_path / "lifecycle",
            dry_run=True,
        )

        fixed_time = datetime(2026, 10, 12, 3, 30, tzinfo=timezone.utc)  # 09:00 IST (pre-open)
        orchestrator.clock_fn = lambda: fixed_time

        # Normal run: broker lock check succeeds
        orchestrator.run_once()
        self.assertEqual(orchestrator.stage, LifecycleStage.PRE_OPEN)
        history = orchestrator.job_history
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].outcome, "SUCCESS")

        # Now simulate broker lock breach
        original_orders = BrokerLockGuard.BROKER_ORDERS_ALLOWED
        try:
            BrokerLockGuard.BROKER_ORDERS_ALLOWED = 5
            orchestrator2 = MaahiLifecycleOrchestrator(
                repo_root=self.temp_path,
                state_dir=self.temp_path / "lifecycle2",
                dry_run=True,
                clock_fn=lambda: fixed_time,
            )
            orchestrator2.run_once()
            # Must fail and transition to DEGRADED
            self.assertEqual(orchestrator2.stage, LifecycleStage.DEGRADED)
            self.assertTrue(any("Broker lock" in r for r in orchestrator2.degraded_reasons))
        finally:
            BrokerLockGuard.BROKER_ORDERS_ALLOWED = original_orders

    def test_health_monitor_system_aggregation(self) -> None:
        """Verify HealthMonitor aggregates subsystem checks into overall state."""
        hm = HealthMonitor()

        # Baseline: broker lock healthy -> HEALTHY overall
        rep1 = hm.check_all()
        self.assertEqual(rep1["overall_status"], "HEALTHY")
        self.assertTrue(rep1["subsystems"]["broker_lock"]["healthy"])

        # Register a degraded subsystem
        hm.register_check(
            "market_feed",
            lambda: SubsystemHealth(
                name="market_feed",
                status=SystemHealthState.DEGRADED,
                healthy=False,
                diagnostic="Provider latency elevated",
                updated_at=datetime.now(timezone.utc).isoformat(),
            ),
        )

        rep2 = hm.check_all()
        self.assertEqual(rep2["overall_status"], "DEGRADED")

        # Register an unavailable subsystem -> escalates to UNAVAILABLE
        hm.register_check(
            "ocr_vision",
            lambda: SubsystemHealth(
                name="ocr_vision",
                status=SystemHealthState.UNAVAILABLE,
                healthy=False,
                diagnostic="Tesseract dependency missing",
                updated_at=datetime.now(timezone.utc).isoformat(),
            ),
        )

        rep3 = hm.check_all()
        self.assertEqual(rep3["overall_status"], "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
