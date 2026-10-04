from datetime import date

from nse_universe.sectors import SectorScanner


def test_sector_coverage_distinguishes_available_and_unavailable(tmp_path):
    path = tmp_path / "sector.csv"
    path.write_text(
        "symbol,sector_index_symbol,effective_from,effective_to\n"
        "AAA,NIFTY_IT,2026-01-01,\n"
        "BBB,NIFTY_BANK,2026-01-01,\n",
        encoding="utf-8",
    )

    scanner = SectorScanner(path)
    coverage = scanner.coverage(["AAA", "BBB", "CCC"], date(2026, 10, 4))

    assert coverage.total == 3
    assert coverage.mapped == 2
    assert coverage.unavailable == 1
    assert coverage.ratio == 2 / 3


def test_sector_coverage_is_point_in_time(tmp_path):
    path = tmp_path / "sector.csv"
    path.write_text(
        "symbol,sector_index_symbol,effective_from,effective_to\n"
        "AAA,NIFTY_IT,2026-01-01,2026-06-30\n"
        "AAA,NIFTY_AUTO,2026-07-01,\n",
        encoding="utf-8",
    )

    scanner = SectorScanner(path)

    assert scanner.membership(["AAA"], date(2026, 6, 30))["AAA"] == "NIFTY_IT"
    assert scanner.membership(["AAA"], date(2026, 7, 1))["AAA"] == "NIFTY_AUTO"
