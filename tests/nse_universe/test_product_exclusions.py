from nse_universe.manager import NSEUniverseManager


def test_nse_universe_excludes_etf_reit_invit_symbols(tmp_path):
    manager = NSEUniverseManager(cache_dir=tmp_path)
    provider = [
        {
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "trading_symbol": "GOODCO",
            "isin": "INE000A00001",
            "instrument_key": "NSE_EQ|INE000A00001",
            "name": "GOODCO LIMITED",
            "security_type": "NORMAL",
            "lot_size": 1,
            "tick_size": 0.05,
        },
        {
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "trading_symbol": "ETFONE",
            "isin": "INE000A00002",
            "instrument_key": "NSE_EQ|INE000A00002",
            "name": "ETF ONE",
            "security_type": "NORMAL",
            "lot_size": 1,
            "tick_size": 0.05,
        },
    ]
    nse_rows = [
        {"SYMBOL": "GOODCO", "ISIN NUMBER": "INE000A00001", " SERIES": "EQ", "NAME OF COMPANY": "GOODCO LIMITED"},
        {"SYMBOL": "ETFONE", "ISIN NUMBER": "INE000A00002", " SERIES": "EQ", "NAME OF COMPANY": "ETF ONE"},
    ]

    instruments = manager._from_nse(
        nse_rows,
        provider,
        excluded_symbols={"ETFONE"},
    )

    assert [item.symbol for item in instruments] == ["GOODCO"]


def test_read_symbol_list_uses_first_column_and_skips_header(tmp_path):
    manager = NSEUniverseManager(cache_dir=tmp_path)
    path = tmp_path / "classification.csv"
    path.write_text("SYMBOL,NAME\nETFONE,ETF ONE\nREITONE,REIT ONE\n", encoding="utf-8")

    assert manager._read_symbol_list(
        "https://example.invalid/classification.csv",
        "classification.csv",
        refresh=False,
    ) == {"ETFONE", "REITONE"}

def test_upstox_fallback_excludes_exchange_traded_products():
    manager = NSEUniverseManager()
    provider = [
        {
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "trading_symbol": "GOODCO",
            "isin": "INE000A00001",
            "instrument_key": "NSE_EQ|INE000A00001",
            "name": "GOODCO LIMITED",
            "security_type": "NORMAL",
            "lot_size": 1,
            "tick_size": 0.05,
        },
        {
            "segment": "NSE_EQ",
            "instrument_type": "EQ",
            "trading_symbol": "ETFONE",
            "isin": "INE000A00002",
            "instrument_key": "NSE_EQ|INE000A00002",
            "name": "ETF ONE",
            "security_type": "NORMAL",
            "lot_size": 1,
            "tick_size": 0.05,
        },
    ]

    instruments = manager._from_upstox_fallback(provider, {"ETFONE"})

    assert [item.symbol for item in instruments] == ["GOODCO"]
