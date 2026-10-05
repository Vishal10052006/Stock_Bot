from nse_universe.manager import NSEUniverseManager

def test_manager_uses_upstox_fallback_when_nse_archive_unavailable(tmp_path, monkeypatch):
    manager = NSEUniverseManager(cache_dir=tmp_path, retries=1)
    provider = [{
        "segment": "NSE_EQ",
        "instrument_type": "EQ",
        "trading_symbol": "AAA",
        "isin": "INE000A00000",
        "instrument_key": "NSE_EQ|INE000A00000",
        "name": "AAA LTD",
        "security_type": "NORMAL",
        "lot_size": 1,
        "tick_size": 0.05,
    }]
    monkeypatch.setattr(manager, "_read_upstox", lambda refresh: provider)
    monkeypatch.setattr(
        manager,
        "_read_non_stock_symbols",
        lambda refresh: (set(), "test-classification"),
    )
    def fail_nse(refresh):
        raise RuntimeError("NSE archive timeout")
    monkeypatch.setattr(manager, "_read_nse", fail_nse)

    snapshot = manager.refresh(refresh=True)

    assert snapshot.source.startswith("UPSTOX_FALLBACK:")
    assert [item.symbol for item in snapshot.instruments] == ["AAA"]
