from pathlib import Path

def test_dashboard_exposes_two_trade_segments():
    html=Path("dashboard/index.html").read_text(encoding="utf-8")
    assert "① NSE TOP TRADE" in html
    assert "② STOCK_BOT ANALYSIS" in html
    assert 'id="nseTopList"' in html
    assert 'id="analysisList"' in html
    assert "nse_top" in html
    assert "analysisDisplaySignal" in html
    assert "BUY / SHORT / WAIT" in html
