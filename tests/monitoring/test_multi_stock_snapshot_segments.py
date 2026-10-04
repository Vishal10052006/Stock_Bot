from pathlib import Path

def test_snapshot_writer_has_nse_segment():
    source=Path("monitoring/multi_stock_snapshot.py").read_text(encoding="utf-8")
    assert '"nse_top"' in source
    assert "nse_candidates" in source
