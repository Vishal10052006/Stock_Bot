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

def test_dashboard_exposes_final_valid_setup_segment():
    html=Path("dashboard/index.html").read_text(encoding="utf-8")
    assert "③ FINAL VALID SETUPS" in html
    assert 'id="finalList"' in html
    assert "finalResult()" in html
    assert "finalSelectedSymbol()" in html
    assert "final_candidate" in html
    assert "No candidate survived final Strategy/Risk/Portfolio gates." in html


def test_dashboard_setup_active_tracks_selected_symbol():
    html = Path("dashboard/index.html").read_text(encoding="utf-8")
    assert "cleanSymbol(r.symbol)===selectedSymbol" in html
    assert "cleanSymbol(r.symbol)===finalSelected" in html
    assert "(isSelected?\"active\":\"\")" in html

