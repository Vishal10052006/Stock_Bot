"""Mapping between Stock Bot symbols and Upstox instrument keys."""

from __future__ import annotations

import json
import os
from pathlib import Path
from dataclasses import dataclass

from core.environment import load_environment


CANONICAL_BENCHMARK_INSTRUMENT_KEY: str = "NSE_INDEX|Nifty 50"
CANONICAL_BENCHMARK_SYMBOL: str = "NIFTY50"

SUPPORTED_BENCHMARK_ALIASES: frozenset[str] = frozenset({
    "NIFTY 50",
    "NIFTY50",
    "NIFTY",
    "NIFTY_50",
    "NIFTY-50",
    "^NSEI",
    "NSE_INDEX|NIFTY 50",
    "NSE_INDEX|NIFTY50",
})


def is_benchmark_symbol(symbol: str) -> bool:
    """Determine whether a symbol string refers to the Nifty 50 benchmark."""
    if not isinstance(symbol, str):
        return False
    cleaned = symbol.strip().upper()
    if not cleaned:
        return False
    if cleaned in SUPPORTED_BENCHMARK_ALIASES:
        return True
    squashed = " ".join(cleaned.split())
    if squashed in SUPPORTED_BENCHMARK_ALIASES:
        return True
    collapsed = cleaned.replace(" ", "").replace("_", "").replace("-", "")
    if collapsed in ("NIFTY50", "NIFTY", "^NSEI", "NSEINDEX|NIFTY50"):
        return True
    return False


@dataclass(frozen=True, slots=True)
class UpstoxInstrumentIdentity:
    """Stable provider identity for one configured instrument."""

    symbol: str
    instrument_key: str
    isin: str

    def __post_init__(self) -> None:
        """Validate the provider identity contract."""
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("symbol must be a non-empty string")

        if (
            not isinstance(self.instrument_key, str)
            or not self.instrument_key.strip()
        ):
            raise ValueError(
                "instrument_key must be a non-empty string"
            )

        if not isinstance(self.isin, str) or not self.isin.strip():
            raise ValueError("isin must be a non-empty string")

        object.__setattr__(
            self,
            "symbol",
            self.symbol.strip().upper(),
        )
        object.__setattr__(
            self,
            "instrument_key",
            self.instrument_key.strip(),
        )
        object.__setattr__(
            self,
            "isin",
            self.isin.strip().upper(),
        )


class UpstoxInstrumentMapper:
    """Resolve internal symbols to provider-specific instrument keys."""

    def __init__(self, mapping: dict[str, str]) -> None:
        """Normalize and validate the provider mapping."""
        normalized = {
            symbol.strip().upper(): instrument_key.strip()
            for symbol, instrument_key in mapping.items()
            if symbol.strip() and instrument_key.strip()
        }
        if not normalized:
            raise ValueError("at least one valid instrument mapping is required")
        self._mapping = normalized

    @classmethod
    def from_env(
        cls,
        env_var: str = "UPSTOX_INSTRUMENT_MAP",
        env_file: Path | str | None = None,
    ) -> "UpstoxInstrumentMapper":
        """Build an instrument mapper from a JSON environment variable.

        Expected format:
            UPSTOX_INSTRUMENT_MAP='{"RELIANCE":"NSE_EQ|INE002A01018"}'

        Provider-specific identifiers stay in runtime configuration rather
        than being hard-coded into the trading core.
        """
        if env_file is not None:
            load_environment(env_file)
        if not isinstance(env_var, str) or not env_var.strip():
            raise ValueError("env_var must be a non-empty string")

        env_var = env_var.strip()

        raw_mapping = os.getenv(env_var, "").strip()
        if not raw_mapping:
            raise ValueError(
                "UPSTOX_INSTRUMENT_MAP is required for the live market feed"
            )

        try:
            mapping = json.loads(raw_mapping)
        except json.JSONDecodeError as exc:
            raise ValueError("UPSTOX_INSTRUMENT_MAP must contain valid JSON") from exc

        if not isinstance(mapping, dict):
            raise ValueError("UPSTOX_INSTRUMENT_MAP must decode to a JSON object")

        return cls(mapping)

    def instrument_key(self, symbol: str) -> str:
        """Return the Upstox instrument key for an internal symbol."""
        if not isinstance(symbol, str) or not symbol.strip():
            raise KeyError(f"No Upstox instrument key for symbol: {symbol}")

        normalized_symbol = symbol.strip().upper()

        # 1. Direct match in configured mapping
        if normalized_symbol in self._mapping:
            return self._mapping[normalized_symbol]

        # 2. Whitespace-normalized match in configured mapping
        squashed_symbol = " ".join(normalized_symbol.split())
        if squashed_symbol in self._mapping:
            return self._mapping[squashed_symbol]

        # 3. Benchmark alias resolution
        if is_benchmark_symbol(normalized_symbol):
            # If any benchmark alias is explicitly configured, use its key
            for configured_symbol, key in self._mapping.items():
                if is_benchmark_symbol(configured_symbol):
                    return key
            # Otherwise return the canonical repository benchmark instrument key
            return CANONICAL_BENCHMARK_INSTRUMENT_KEY

        raise KeyError(f"No Upstox instrument key for symbol: {symbol}")

    def as_dict(self) -> dict[str, str]:
        """Return a defensive copy of the configured symbol mapping."""
        return dict(self._mapping)

    def symbols(self) -> tuple[str, ...]:
        """Return configured internal symbols in deterministic order."""
        return tuple(sorted(self._mapping))

    def identity(self, symbol: str) -> UpstoxInstrumentIdentity:
        """Return the provider identity for an internal symbol."""
        normalized_symbol = symbol.strip().upper()

        instrument_key = self.instrument_key(normalized_symbol)

        parts = instrument_key.split("|", 1)

        if len(parts) != 2 or parts[0] not in ("NSE_EQ", "NSE_INDEX") or not parts[1].strip():
            raise ValueError(
                "NSE equity instrument key must have the format "
                "NSE_EQ|<ISIN> or NSE_INDEX|<INDEX_NAME>"
            )

        return UpstoxInstrumentIdentity(
            symbol=normalized_symbol,
            instrument_key=instrument_key,
            isin=parts[1].strip().upper(),
        )
