"""Unit tests for the Upstox instrument mapping boundary."""

import pytest

from market.data.ingestion.providers.upstox.instrument_mapper import (
    UpstoxInstrumentMapper,
)


def test_mapper_normalizes_symbols():
    """Internal symbols should be normalized while retaining provider IDs."""
    mapper = UpstoxInstrumentMapper(
        {" reliance ": "NSE_EQ|123", "tcs": "NSE_EQ|456"}
    )

    assert mapper.instrument_key("RELIANCE") == "NSE_EQ|123"
    assert mapper.instrument_key(" tcs ") == "NSE_EQ|456"
    assert mapper.symbols() == ("RELIANCE", "TCS")


def test_mapper_rejects_unknown_symbol():
    """Unknown symbols must fail explicitly instead of guessing identifiers."""
    mapper = UpstoxInstrumentMapper({"RELIANCE": "NSE_EQ|123"})

    with pytest.raises(KeyError, match="No Upstox instrument key"):
        mapper.instrument_key("INFY")


def test_mapper_requires_at_least_one_valid_mapping():
    """An empty mapping cannot support deterministic subscriptions."""
    with pytest.raises(ValueError, match="valid instrument mapping"):
        UpstoxInstrumentMapper({"": ""})


def test_mapper_returns_provider_identity():
    """Identity should contain normalized symbol and provider instrument key."""
    mapper = UpstoxInstrumentMapper(
        {
            " reliance ": " NSE_EQ|123 ",
        }
    )

    identity = mapper.identity(" RELIANCE ")

    assert identity.symbol == "RELIANCE"
    assert identity.instrument_key == "NSE_EQ|123"
    assert identity.isin == "123"


def test_mapper_identity_rejects_malformed_nse_equity_key():
    """Malformed NSE equity keys must not produce an invalid ISIN."""
    mapper = UpstoxInstrumentMapper(
        {"RELIANCE": "NSE_EQ|"}
    )

    with pytest.raises(
        ValueError,
        match="NSE equity instrument key",
    ):
        mapper.identity("RELIANCE")


def test_mapper_identity_rejects_unknown_symbol():
    """Identity lookup must fail rather than guess an identifier."""
    mapper = UpstoxInstrumentMapper(
        {"RELIANCE": "NSE_EQ|123"}
    )

    with pytest.raises(KeyError, match="No Upstox instrument key"):
        mapper.identity("INFY")


def test_mapper_loads_context_instrument_map_from_separate_environment(
    monkeypatch,
):
    """Market context must use a separate provider instrument universe."""
    monkeypatch.setenv(
        "UPSTOX_CONTEXT_INSTRUMENT_MAP",
        '{"NIFTY50":"NSE_INDEX|Nifty 50"}',
    )

    mapper = UpstoxInstrumentMapper.from_env(
        "UPSTOX_CONTEXT_INSTRUMENT_MAP"
    )

    assert mapper.symbols() == ("NIFTY50",)
    assert mapper.instrument_key("NIFTY50") == "NSE_INDEX|Nifty 50"


def test_mapper_resolves_nifty_50_benchmark_aliases():
    """Supported benchmark aliases and whitespace/case variations must resolve."""
    mapper = UpstoxInstrumentMapper(
        {
            "RELIANCE": "NSE_EQ|INE002A01018",
            "ITC": "NSE_EQ|INE154A01025",
            "NIFTY50": "NSE_INDEX|Nifty 50",
        }
    )

    # NIFTY 50 exact alias and case/whitespace variations
    assert mapper.instrument_key("NIFTY 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("  NIFTY   50  ") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("Nifty 50") == "NSE_INDEX|Nifty 50"

    # Other common aliases
    assert mapper.instrument_key("NIFTY50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NIFTY") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NIFTY_50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty_50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NIFTY-50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("^NSEI") == "NSE_INDEX|Nifty 50"

    # Canonical instrument key variations
    assert mapper.instrument_key("NSE_INDEX|Nifty 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nse_index|nifty 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("  NSE_INDEX|Nifty 50  ") == "NSE_INDEX|Nifty 50"

    # Preserved equity symbols
    assert mapper.instrument_key("RELIANCE") == "NSE_EQ|INE002A01018"
    assert mapper.instrument_key(" reliance ") == "NSE_EQ|INE002A01018"
    assert mapper.instrument_key("ITC") == "NSE_EQ|INE154A01025"
    assert mapper.instrument_key(" itc ") == "NSE_EQ|INE154A01025"


def test_mapper_resolves_benchmark_when_configured_with_spaced_key():
    """Mapper must resolve benchmark whether configured with NIFTY 50 or NIFTY50."""
    mapper = UpstoxInstrumentMapper(
        {
            "RELIANCE": "NSE_EQ|INE002A01018",
            "NIFTY 50": "NSE_INDEX|Nifty 50",
        }
    )

    assert mapper.instrument_key("NIFTY 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NIFTY50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty 50") == "NSE_INDEX|Nifty 50"


def test_mapper_falls_back_to_canonical_benchmark_when_unconfigured():
    """Benchmark aliases must resolve to canonical key even if unmapped in dictionary."""
    mapper = UpstoxInstrumentMapper(
        {
            "RELIANCE": "NSE_EQ|INE002A01018",
        }
    )

    assert mapper.instrument_key("NIFTY 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NIFTY50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("nifty 50") == "NSE_INDEX|Nifty 50"
    assert mapper.instrument_key("NSE_INDEX|Nifty 50") == "NSE_INDEX|Nifty 50"


def test_mapper_rejects_unknown_symbols_and_invalid_inputs():
    """Non-benchmark unknown symbols and malformed queries must fail explicitly."""
    mapper = UpstoxInstrumentMapper(
        {
            "RELIANCE": "NSE_EQ|INE002A01018",
            "ITC": "NSE_EQ|INE154A01025",
        }
    )

    with pytest.raises(KeyError, match="No Upstox instrument key for symbol: INFY"):
        mapper.instrument_key("INFY")

    with pytest.raises(KeyError, match="No Upstox instrument key for symbol: UNKNOWN"):
        mapper.instrument_key("UNKNOWN")

    with pytest.raises(KeyError, match="No Upstox instrument key for symbol: NIFTY_AUTO"):
        mapper.instrument_key("NIFTY_AUTO")

    with pytest.raises(KeyError, match="No Upstox instrument key for symbol: NIFTY_BANK"):
        mapper.instrument_key("NIFTY_BANK")

    with pytest.raises(KeyError, match="No Upstox instrument key"):
        mapper.instrument_key("")

    with pytest.raises(KeyError, match="No Upstox instrument key"):
        mapper.instrument_key("   ")

