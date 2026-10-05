from nse_universe.manager import NSEUniverseManager


def _provider(symbol="AAA", isin="INE000A00000"):
    return {
        "segment": "NSE_EQ",
        "instrument_type": "EQ",
        "trading_symbol": symbol,
        "isin": isin,
        "instrument_key": f"NSE_EQ|{isin}",
        "name": f"{symbol} LTD",
        "security_type": "NORMAL",
        "lot_size": 1,
        "tick_size": 0.05,
    }


def test_read_nse_normalizes_whitespace_and_bom_headers(tmp_path):
    manager = NSEUniverseManager(cache_dir=tmp_path)

    payload = (
        "\ufeff SYMBOL , NAME OF COMPANY ,  SERIES , ISIN NUMBER \n"
        "AAA,AAA LTD,EQ,INE000A00000\n"
    ).encode("utf-8")

    manager._cached_or_download = lambda url, path, refresh: payload

    rows = manager._read_nse(refresh=True)

    assert rows == [
        {
            "SYMBOL": "AAA",
            "NAME OF COMPANY": "AAA LTD",
            "SERIES": "EQ",
            "ISIN NUMBER": "INE000A00000",
        }
    ]


def test_from_nse_prefers_authoritative_isin_match():
    manager = NSEUniverseManager()

    instruments = manager._from_nse(
        [
            {
                "SYMBOL": "AAA",
                "NAME OF COMPANY": "AAA LTD",
                "SERIES": "EQ",
                "ISIN NUMBER": "INE000A00000",
            }
        ],
        [_provider()],
    )

    assert len(instruments) == 1
    assert instruments[0].symbol == "AAA"
    assert instruments[0].isin == "INE000A00000"
    assert instruments[0].instrument_key == "NSE_EQ|INE000A00000"


def test_from_nse_uses_symbol_fallback_when_isin_is_missing():
    manager = NSEUniverseManager()

    instruments = manager._from_nse(
        [
            {
                "SYMBOL": "AAA",
                "NAME OF COMPANY": "AAA LTD",
                "SERIES": "EQ",
                "ISIN NUMBER": "",
            }
        ],
        [_provider()],
    )

    assert len(instruments) == 1
    assert instruments[0].symbol == "AAA"
    assert instruments[0].isin == "INE000A00000"


def test_from_nse_rejects_conflicting_isin_even_when_symbol_matches():
    manager = NSEUniverseManager()

    instruments = manager._from_nse(
        [
            {
                "SYMBOL": "AAA",
                "NAME OF COMPANY": "AAA LTD",
                "SERIES": "EQ",
                "ISIN NUMBER": "INE999Z99999",
            }
        ],
        [_provider()],
    )

    assert instruments == ()
