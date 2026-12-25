"""Phase 1 lossless Upstox V3 raw market-data recorder.

Guarantees:
- Read-only market-data ingestion; zero order execution paths.
- Captures immutable raw protobuf frames into zstd-compressed Parquet partitions.
"""

from market_data.recorder.auth import get_authorized_websocket_uri, read_upstox_access_token, redact_secret
from market_data.recorder.calendar import TradingDayCheck, check_nse_trading_day
from market_data.recorder.client import ReconnectPolicy, UpstoxRawRecorderClient
from market_data.recorder.preopen_check import PreopenCheckReport, run_preopen_health_check
from market_data.recorder.session import RecorderSessionConfig, run_recording_session
from market_data.recorder.universe_loader import (
    ConnectionPlan,
    RecorderUniversePlan,
    resolve_recorder_universe,
    validate_feed_mode,
)
from market_data.recorder.writer import (
    DEFAULT_QUEUE_MAXSIZE,
    RawFrameEnvelope,
    RawFrameWriter,
)

__all__ = [
    "ConnectionPlan",
    "DEFAULT_QUEUE_MAXSIZE",
    "PreopenCheckReport",
    "RawFrameEnvelope",
    "RawFrameWriter",
    "ReconnectPolicy",
    "RecorderSessionConfig",
    "RecorderUniversePlan",
    "TradingDayCheck",
    "UpstoxRawRecorderClient",
    "check_nse_trading_day",
    "get_authorized_websocket_uri",
    "read_upstox_access_token",
    "redact_secret",
    "resolve_recorder_universe",
    "run_preopen_health_check",
    "run_recording_session",
    "validate_feed_mode",
]
