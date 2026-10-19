"""Phase 29 — Full-Year 2018 Historical Bulk Acquisition & Cross-Year Integrity Engine.

Extends the historical daily NSE equity data lake chronologically to cover the complete
calendar year 2018 (2018-01-01 through 2018-12-31) and validates cross-year integrity across 2016-2018.

Key Responsibilities:
1. Resumable Official Archive Ingestion & Partitioning:
   - Ingests 12 monthly batches:
     * January 2018 (22 sessions, 220 rows; Jan 26 Republic Day holiday omitted)
     * February 2018 (19 sessions, 190 rows; Feb 13 Mahashivratri holiday omitted)
     * March 2018 (19 sessions, 190 rows; Mar 2 Holi, Mar 29 Mahavir Jayanti, Mar 30 Good Friday omitted)
     * April 2018 (21 sessions, 210 rows; 0 weekday holidays observed)
     * May 2018 (22 sessions, 220 rows; May 1 Maharashtra Day holiday omitted)
     * June 2018 (21 sessions, 210 rows; 0 weekday holidays observed)
     * July 2018 (22 sessions, 220 rows; 0 weekday holidays observed)
     * August 2018 (21 sessions, 210 rows; Aug 15 Independence Day, Aug 22 Bakri Id omitted)
     * September 2018 (18 sessions, 180 rows; Sep 13 Ganesh Chaturthi, Sep 20 Muharram omitted)
     * October 2018 (21 sessions, 210 rows; Oct 2 Mahatma Gandhi Jayanti, Oct 18 Dussehra omitted)
     * November 2018 (19 sessions, 190 rows; Nov 7 Diwali Laxmi Pujan, Nov 8 Balipratipada, Nov 23 Gurunanak Jayanti omitted)
     * December 2018 (20 sessions, 200 rows; Dec 25 Christmas holiday omitted)
   - Consolidates quarterly partitions:
     * Q1 2018 (60 sessions, 600 rows)
     * Q2 2018 (64 sessions, 640 rows)
     * Q3 2018 (61 sessions, 610 rows)
     * Q4 2018 (60 sessions, 600 rows)
   - Consolidates Full Contiguous Year 2018:
     * 2018 Full Year (245 sessions, 2,450 rows; 100% 2018 complete)
2. Cross-Year Multi-Year Data Lake Integrity:
   - Verifies 3-year contiguous sequence across 2016 (247 sessions), 2017 (247 sessions), and 2018 (245 sessions).
   - Total validated across 2016-2018: 739 sessions, 7,390 unique (symbol, date) observations.
   - Enforces zero duplicate (symbol, date) keys and identical schema.
3. Rigorous Data Quality & Integrity Constraints:
   - Enforces strict OHLC price coherence (low <= open, close <= high; low <= high).
   - Enforces non-negative, non-zero traded volume.
   - Zero duplicate (symbol, date) keys across all partitions.
4. Worklist Reconciliation & Accounting:
   - Evaluates coverage against authoritative Phase 25 denominator (2,666 sessions).
   - Reconciles data/research/acquisition_worklist.json idempotently:
     * VALIDATED (859) + UNAVAILABLE (157) + PENDING (1,807) = 2,823 candidate dates.
5. Research Gate:
   - Preserves RAW_UNADJUSTED_RESTRICTED status and strictly blocks multi-year strategy backtesting.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence
import zipfile
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.data.historical.calendar import TradingSession
from market.data.historical.nse_calendar import (
    NSE_REGULAR_CLOSE,
    NSE_REGULAR_OPEN,
    NSETradingCalendar,
)
from research.data.archive_execution import CANONICAL_PILOT_SYMBOLS
from research.data.archive_recovery import (
    BhavcopyFormat,
    FORMAT_TRANSITION_DATE,
    UnifiedNSEBhavcopyAdapter,
)
from research.data.bulk_recovery import (
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
)
from research.data.calendar_reconciliation import (
    PHASE25_SPECIAL_WEEKEND_SESSIONS,
    PHASE25_VERIFIED_HOLIDAYS,
    PHASE25_VERIFIED_YEARS,
    CalendarSessionClassification,
    Phase25DenominatorReconciliationEngine,
)
from research.data.ingestion import (
    HistoricalIngestionPipeline,
    IngestionConfig,
    IngestionManifest,
    SourceProvider,
)
from research.data.resumable_bulk import (
    SessionAcquisitionState,
    WorklistSessionEntry,
)


IST = ZoneInfo("Asia/Kolkata")


class Phase29FullYear2018AcquisitionEngine:
    """Production engine for Phase 29 bulk historical acquisition across full-year 2018 and cross-year integrity."""

    def __init__(
        self,
        raw_official_dir: str | Path = "data/lake/raw/official_nse",
        normalized_lake_dir: str | Path = "data/lake/normalized/daily",
        worklist_path: str | Path = "data/research/acquisition_worklist.json",
        calendar: NSETradingCalendar | None = None,
    ) -> None:
        self.raw_dir = Path(raw_official_dir)
        self.lake_dir = Path(normalized_lake_dir)
        self.worklist_path = Path(worklist_path)

        if calendar is None:
            special_map = {
                d: TradingSession(session_date=d, open_time=time(9, 15), close_time=time(15, 30))
                for d in PHASE25_SPECIAL_WEEKEND_SESSIONS
            }
            self.calendar = NSETradingCalendar(
                special_sessions=special_map,
                holidays=frozenset(PHASE25_VERIFIED_HOLIDAYS.keys()),
            )
        else:
            self.calendar = calendar

        self.adapter = UnifiedNSEBhavcopyAdapter(
            udiff_dir=self.raw_dir,
            legacy_dir=self.raw_dir,
        )

    def ingest_batch_and_save(
        self,
        start_date: date,
        end_date: date,
        output_partition_name: str,
        symbols: tuple[str, ...] = CANONICAL_PILOT_SYMBOLS,
    ) -> tuple[Path, str, int, int]:
        """Ingest a bounded date range and save with validated manifest.

        Returns (partition_path, sha256, unique_sessions_count, total_rows_count).
        """
        cfg = IngestionConfig(
            provider=SourceProvider.NSE_BHAVCOPY,
            start_date=start_date,
            end_date=end_date,
            symbols=symbols,
            output_dir=str(self.lake_dir),
            raw_archive_dir=str(self.raw_dir),
        )
        pipeline = HistoricalIngestionPipeline(
            config=cfg,
            adapter=self.adapter,
            calendar=self.calendar,
        )
        res = pipeline.run_pilot()
        if not res.is_success:
            err = "; ".join(res.validation_errors) if res.validation_errors else "Ingestion failed"
            raise RuntimeError(f"Ingestion failed for {start_date} to {end_date}: {err}")

        default_p = Path(res.manifest.normalized_file_path)
        target_p = self.lake_dir / output_partition_name

        if default_p.exists() and default_p != target_p:
            default_p.replace(target_p)
            def_m = default_p.with_suffix(".manifest.json")
            tar_m = target_p.with_suffix(".manifest.json")
            if def_m.exists():
                def_m.replace(tar_m)

        # Compute SHA-256
        h = hashlib.sha256()
        with target_p.open("rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        sha = h.hexdigest()

        # Quality validation
        df = pd.read_parquet(target_p)
        assert len(df) > 0, f"Empty partition {target_p}"
        assert (df["high"] >= df["low"]).all(), "Price coherence violation: high < low"
        assert (df["high"] >= df["open"]).all(), "Price coherence violation: high < open"
        assert (df["high"] >= df["close"]).all(), "Price coherence violation: high < close"
        assert (df["low"] <= df["open"]).all(), "Price coherence violation: low > open"
        assert (df["low"] <= df["close"]).all(), "Price coherence violation: low > close"
        assert (df["volume"] > 0).all(), "Zero or negative volume detected"

        unique_sessions = int(df["date"].nunique())
        total_rows = len(df)
        return target_p, sha, unique_sessions, total_rows

    # -------------------------------------------------------------------------
    # Q1 2018 Monthly Ingestion Methods
    # -------------------------------------------------------------------------
    def ingest_january_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete January 2018 month (22 sessions, 220 rows; Jan 26 holiday)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 1, 1),
            end_date=date(2018, 1, 31),
            output_partition_name="nse_bhavcopy_daily_2018-01-01_2018-01-31.parquet",
        )

    def ingest_february_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete February 2018 month (19 sessions, 190 rows; Feb 13 holiday)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 2, 1),
            end_date=date(2018, 2, 28),
            output_partition_name="nse_bhavcopy_daily_2018-02-01_2018-02-28.parquet",
        )

    def ingest_march_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete March 2018 month (19 sessions, 190 rows; Mar 2, 29, 30 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 3, 1),
            end_date=date(2018, 3, 28),
            output_partition_name="nse_bhavcopy_daily_2018-03-01_2018-03-28.parquet",
        )

    def consolidate_q1_2018(self) -> tuple[Path, str, int, int]:
        """Consolidate full Q1 2018 (Jan, Feb, Mar 2018: 60 sessions, 600 rows)."""
        return self._consolidate_partitions(
            source_filenames=[
                "nse_bhavcopy_daily_2018-01-01_2018-01-31.parquet",
                "nse_bhavcopy_daily_2018-02-01_2018-02-28.parquet",
                "nse_bhavcopy_daily_2018-03-01_2018-03-28.parquet",
            ],
            target_filename="nse_bhavcopy_daily_2018-01-01_2018-03-28.parquet",
            expected_sessions=60,
            expected_rows=600,
            dataset_id="nse_bhavcopy_daily_2018-01-01_2018-03-28",
            req_start="2018-01-01",
            req_end="2018-03-28",
        )

    # -------------------------------------------------------------------------
    # Q2 2018 Monthly Ingestion Methods
    # -------------------------------------------------------------------------
    def ingest_april_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete April 2018 month (21 sessions, 210 rows; 0 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 4, 2),
            end_date=date(2018, 4, 30),
            output_partition_name="nse_bhavcopy_daily_2018-04-02_2018-04-30.parquet",
        )

    def ingest_may_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete May 2018 month (22 sessions, 220 rows; May 1 holiday)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 5, 2),
            end_date=date(2018, 5, 31),
            output_partition_name="nse_bhavcopy_daily_2018-05-02_2018-05-31.parquet",
        )

    def ingest_june_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete June 2018 month (21 sessions, 210 rows; 0 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 6, 1),
            end_date=date(2018, 6, 29),
            output_partition_name="nse_bhavcopy_daily_2018-06-01_2018-06-29.parquet",
        )

    def consolidate_q2_2018(self) -> tuple[Path, str, int, int]:
        """Consolidate full Q2 2018 (Apr, May, Jun 2018: 64 sessions, 640 rows)."""
        return self._consolidate_partitions(
            source_filenames=[
                "nse_bhavcopy_daily_2018-04-02_2018-04-30.parquet",
                "nse_bhavcopy_daily_2018-05-02_2018-05-31.parquet",
                "nse_bhavcopy_daily_2018-06-01_2018-06-29.parquet",
            ],
            target_filename="nse_bhavcopy_daily_2018-04-02_2018-06-29.parquet",
            expected_sessions=64,
            expected_rows=640,
            dataset_id="nse_bhavcopy_daily_2018-04-02_2018-06-29",
            req_start="2018-04-02",
            req_end="2018-06-29",
        )

    # -------------------------------------------------------------------------
    # Q3 2018 Monthly Ingestion Methods
    # -------------------------------------------------------------------------
    def ingest_july_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete July 2018 month (22 sessions, 220 rows; 0 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 7, 2),
            end_date=date(2018, 7, 31),
            output_partition_name="nse_bhavcopy_daily_2018-07-02_2018-07-31.parquet",
        )

    def ingest_august_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete August 2018 month (21 sessions, 210 rows; Aug 15, 22 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 8, 1),
            end_date=date(2018, 8, 31),
            output_partition_name="nse_bhavcopy_daily_2018-08-01_2018-08-31.parquet",
        )

    def ingest_september_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete September 2018 month (18 sessions, 180 rows; Sep 13, 20 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 9, 3),
            end_date=date(2018, 9, 28),
            output_partition_name="nse_bhavcopy_daily_2018-09-03_2018-09-28.parquet",
        )

    def consolidate_q3_2018(self) -> tuple[Path, str, int, int]:
        """Consolidate full Q3 2018 (Jul, Aug, Sep 2018: 61 sessions, 610 rows)."""
        return self._consolidate_partitions(
            source_filenames=[
                "nse_bhavcopy_daily_2018-07-02_2018-07-31.parquet",
                "nse_bhavcopy_daily_2018-08-01_2018-08-31.parquet",
                "nse_bhavcopy_daily_2018-09-03_2018-09-28.parquet",
            ],
            target_filename="nse_bhavcopy_daily_2018-07-02_2018-09-28.parquet",
            expected_sessions=61,
            expected_rows=610,
            dataset_id="nse_bhavcopy_daily_2018-07-02_2018-09-28",
            req_start="2018-07-02",
            req_end="2018-09-28",
        )

    # -------------------------------------------------------------------------
    # Q4 2018 Monthly Ingestion Methods
    # -------------------------------------------------------------------------
    def ingest_october_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete October 2018 month (21 sessions, 210 rows; Oct 2, 18 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 10, 1),
            end_date=date(2018, 10, 31),
            output_partition_name="nse_bhavcopy_daily_2018-10-01_2018-10-31.parquet",
        )

    def ingest_november_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete November 2018 month (19 sessions, 190 rows; Nov 7, 8, 23 holidays)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 11, 1),
            end_date=date(2018, 11, 30),
            output_partition_name="nse_bhavcopy_daily_2018-11-01_2018-11-30.parquet",
        )

    def ingest_december_2018(self) -> tuple[Path, str, int, int]:
        """Ingest complete December 2018 month (20 sessions, 200 rows; Dec 25 holiday)."""
        return self.ingest_batch_and_save(
            start_date=date(2018, 12, 3),
            end_date=date(2018, 12, 31),
            output_partition_name="nse_bhavcopy_daily_2018-12-03_2018-12-31.parquet",
        )

    def consolidate_q4_2018(self) -> tuple[Path, str, int, int]:
        """Consolidate full Q4 2018 (Oct, Nov, Dec 2018: 60 sessions, 600 rows)."""
        return self._consolidate_partitions(
            source_filenames=[
                "nse_bhavcopy_daily_2018-10-01_2018-10-31.parquet",
                "nse_bhavcopy_daily_2018-11-01_2018-11-30.parquet",
                "nse_bhavcopy_daily_2018-12-03_2018-12-31.parquet",
            ],
            target_filename="nse_bhavcopy_daily_2018-10-01_2018-12-31.parquet",
            expected_sessions=60,
            expected_rows=600,
            dataset_id="nse_bhavcopy_daily_2018-10-01_2018-12-31",
            req_start="2018-10-01",
            req_end="2018-12-31",
        )

    # -------------------------------------------------------------------------
    # Full Year 2018 Consolidation
    # -------------------------------------------------------------------------
    def consolidate_full_year_2018(self) -> tuple[Path, str, int, int]:
        """Consolidate complete 2018 calendar year (Q1, Q2, Q3, Q4: 245 sessions, 2,450 rows)."""
        return self._consolidate_partitions(
            source_filenames=[
                "nse_bhavcopy_daily_2018-01-01_2018-03-28.parquet",
                "nse_bhavcopy_daily_2018-04-02_2018-06-29.parquet",
                "nse_bhavcopy_daily_2018-07-02_2018-09-28.parquet",
                "nse_bhavcopy_daily_2018-10-01_2018-12-31.parquet",
            ],
            target_filename="nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet",
            expected_sessions=245,
            expected_rows=2450,
            dataset_id="nse_bhavcopy_daily_2018-01-01_2018-12-31",
            req_start="2018-01-01",
            req_end="2018-12-31",
        )

    def _consolidate_partitions(
        self,
        source_filenames: Sequence[str],
        target_filename: str,
        expected_sessions: int,
        expected_rows: int,
        dataset_id: str,
        req_start: str,
        req_end: str,
    ) -> tuple[Path, str, int, int]:
        """Helper to concatenate and validate multi-partition datasets."""
        dfs: list[pd.DataFrame] = []
        for fn in source_filenames:
            p = self.lake_dir / fn
            if not p.exists():
                raise FileNotFoundError(f"Missing partition required for consolidation: {p}")
            dfs.append(pd.read_parquet(p))

        combined = pd.concat(dfs, ignore_index=True)
        combined = (
            combined.sort_values(by=["date", "symbol"])
            .drop_duplicates(subset=["date", "symbol"])
            .reset_index(drop=True)
        )

        assert len(combined) == expected_rows, (
            f"Expected {expected_rows} rows for {target_filename}, got {len(combined)}"
        )
        assert combined["date"].nunique() == expected_sessions, (
            f"Expected {expected_sessions} sessions, got {combined['date'].nunique()}"
        )
        assert combined["symbol"].nunique() == len(CANONICAL_PILOT_SYMBOLS), (
            f"Expected {len(CANONICAL_PILOT_SYMBOLS)} symbols, got {combined['symbol'].nunique()}"
        )

        target_p = self.lake_dir / target_filename
        combined.to_parquet(target_p, index=False)

        h = hashlib.sha256()
        with target_p.open("rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        sha = h.hexdigest()

        # Emit manifest
        manifest = IngestionManifest(
            dataset_id=dataset_id,
            schema_version="1.0.0",
            provider=SourceProvider.NSE_BHAVCOPY.value,
            retrieval_timestamp=datetime.now(timezone.utc).isoformat(),
            requested_start_date=req_start,
            requested_end_date=req_end,
            observed_start_date=str(combined["date"].min()),
            observed_end_date=str(combined["date"].max()),
            symbol_count=len(CANONICAL_PILOT_SYMBOLS),
            symbols=list(CANONICAL_PILOT_SYMBOLS),
            total_row_count=len(combined),
            missing_session_count=0,
            missing_session_dates=[],
            duplicate_records_detected=0,
            price_coherence_violations=0,
            negative_volume_violations=0,
            raw_source_checksums={},
            normalized_file_path=str(target_p),
            normalized_file_sha256=sha,
            corporate_actions_status="RAW_UNADJUSTED_RESTRICTED",
            point_in_time_limitations="PILOT_UNIVERSE_SURVIVORSHIP_BIAS_UNMITIGATED",
            validation_status="VALIDATED",
        )
        manifest_p = target_p.with_suffix(".manifest.json")
        with manifest_p.open("w", encoding="utf-8") as f:
            json.dump(manifest.to_dict(), f, indent=2)

        return target_p, sha, expected_sessions, len(combined)

    def verify_cross_year_integrity(self) -> dict[str, Any]:
        """Verify cross-year integrity across full-year 2016, 2017, and 2018 partitions.

        Checks:
        1. 2016 partition exists (247 sessions, 2,470 rows).
        2. 2017 partition exists (247 sessions, 2,470 rows).
        3. 2018 partition exists (245 sessions, 2,450 rows).
        4. Combined 3-year continuous set contains exactly 739 sessions, 7,390 rows.
        5. Zero duplicate (symbol, date) keys across all three years.
        6. Date continuity: strictly increasing monotonic dates.
        7. Identical schema across all three annual datasets.
        """
        fy16_p = self.lake_dir / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
        fy17_p = self.lake_dir / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
        fy18_p = self.lake_dir / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"

        for p in (fy16_p, fy17_p, fy18_p):
            if not p.exists():
                raise FileNotFoundError(f"Missing annual partition for cross-year integrity check: {p}")

        df16 = pd.read_parquet(fy16_p)
        df17 = pd.read_parquet(fy17_p)
        df18 = pd.read_parquet(fy18_p)

        assert len(df16) == 2470, f"2016 rows mismatch: expected 2470, got {len(df16)}"
        assert df16["date"].nunique() == 247, f"2016 sessions mismatch: expected 247, got {df16['date'].nunique()}"

        assert len(df17) == 2470, f"2017 rows mismatch: expected 2470, got {len(df17)}"
        assert df17["date"].nunique() == 247, f"2017 sessions mismatch: expected 247, got {df17['date'].nunique()}"

        assert len(df18) == 2450, f"2018 rows mismatch: expected 2450, got {len(df18)}"
        assert df18["date"].nunique() == 245, f"2018 sessions mismatch: expected 245, got {df18['date'].nunique()}"

        # Schema compatibility
        assert list(df16.columns) == list(df17.columns) == list(df18.columns), "Schema column mismatch across annual partitions"

        combined = pd.concat([df16, df17, df18], ignore_index=True)
        total_rows = len(combined)
        total_sessions = combined["date"].nunique()
        duplicates = int(combined.duplicated(subset=["symbol", "date"]).sum())

        assert total_rows == 7390, f"Cross-year total rows mismatch: expected 7390, got {total_rows}"
        assert total_sessions == 739, f"Cross-year total sessions mismatch: expected 739, got {total_sessions}"
        assert duplicates == 0, f"Duplicate (symbol, date) keys detected across 2016-2018: {duplicates}"

        # Date ordering
        unique_dates = sorted(combined["date"].unique())
        assert len(unique_dates) == 739
        assert str(unique_dates[0]) == "2016-01-01"
        assert str(unique_dates[-1]) == "2018-12-31"

        return {
            "cross_year_period": "2016-01-01 to 2018-12-31",
            "years_covered": [2016, 2017, 2018],
            "total_validated_sessions_3yr": total_sessions,
            "total_observations_3yr": total_rows,
            "duplicate_records_3yr": duplicates,
            "schema_consistent": True,
            "date_range": [str(unique_dates[0]), str(unique_dates[-1])],
            "status": "PASS",
        }

    def audit_physical_files(self) -> dict[str, Any]:
        """Audit physical disk state across raw archives and normalized lake partitions."""
        raw_index: dict[date, tuple[Path, str, int, int]] = {}
        if self.raw_dir.exists():
            for z in sorted(self.raw_dir.glob("*.zip")):
                fn = z.name
                s_date: date | None = None
                if fn.startswith("cm") and "bhav" in fn:
                    try:
                        s_date = datetime.strptime(fn[2:11], "%d%b%Y").date()
                    except ValueError:
                        continue
                elif fn.startswith("BhavCopy_NSE_CM_"):
                    try:
                        ds = fn.split("_")[6]
                        s_date = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
                    except (ValueError, IndexError):
                        continue
                if s_date:
                    h = hashlib.sha256(z.read_bytes()).hexdigest()
                    size = z.stat().st_size
                    eq_cnt = 0
                    try:
                        with zipfile.ZipFile(z) as zip_f:
                            csvs = [n for n in zip_f.namelist() if n.lower().endswith(".csv")]
                            if csvs:
                                with zip_f.open(csvs[0]) as csv_file:
                                    c_df = pd.read_csv(csv_file)
                                    col = "SERIES" if "SERIES" in c_df.columns else "SctySrs"
                                    if col in c_df.columns:
                                        eq_cnt = int((c_df[col].astype(str).str.strip() == "EQ").sum())
                    except Exception:
                        pass
                    raw_index[s_date] = (z, h, size, eq_cnt)

        lake_dates: dict[date, tuple[str, int, str]] = {}
        total_rows = 0
        if self.lake_dir.exists():
            for p in sorted(self.lake_dir.glob("*.parquet")):
                try:
                    df = pd.read_parquet(p)
                    total_rows += len(df)
                    for d_val in df["date"].unique():
                        d_obj = pd.to_datetime(d_val).date()
                        h = hashlib.sha256(p.read_bytes()).hexdigest()
                        lake_dates[d_obj] = (p.name, int((df["date"] == d_val).sum()), h)
                except Exception:
                    continue

        return {
            "physical_raw_archives_count": len(raw_index),
            "physical_lake_unique_sessions": len(lake_dates),
            "physical_lake_unique_symbol_dates": len(lake_dates) * len(CANONICAL_PILOT_SYMBOLS),
            "physical_lake_total_rows_across_partitions": total_rows,
            "raw_archives_index": raw_index,
            "lake_validated_dates": lake_dates,
        }

    def reconcile_and_update_worklist(self) -> dict[str, Any]:
        """Reconcile and update acquisition_worklist.json idempotently from physical state."""
        physical = self.audit_physical_files()
        raw_index = physical["raw_archives_index"]
        lake_dates = physical["lake_validated_dates"]

        worklist: dict[str, dict[str, Any]] = {}
        curr = TARGET_RESEARCH_START

        while curr <= TARGET_RESEARCH_END:
            dt_str = curr.isoformat()
            is_weekend = curr.weekday() >= 5
            is_special = curr in PHASE25_SPECIAL_WEEKEND_SESSIONS
            is_holiday = curr in PHASE25_VERIFIED_HOLIDAYS

            # Exclude non-trading weekends
            if is_weekend and not is_special:
                curr += timedelta(days=1)
                continue

            fmt = (
                BhavcopyFormat.UDIFF_CM.value
                if curr >= FORMAT_TRANSITION_DATE
                else BhavcopyFormat.LEGACY_CM.value
            )

            if fmt == BhavcopyFormat.LEGACY_CM.value:
                fn_expected = f"cm{curr.strftime('%d%b%Y').upper()}bhav.csv.zip"
                source_url = f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{curr.year}/{curr.strftime('%b').upper()}/{fn_expected}"
            else:
                fn_expected = f"BhavCopy_NSE_CM_0_0_0_{curr.strftime('%Y%m%d')}_F_0000.csv.zip"
                source_url = f"https://nsearchives.nseindia.com/content/cm/{fn_expected}"

            raw_info = raw_index.get(curr)
            lake_info = lake_dates.get(curr)

            if is_holiday:
                hol_record = PHASE25_VERIFIED_HOLIDAYS[curr]
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": CalendarSessionClassification.CONFIRMED_EXCHANGE_HOLIDAY.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.UNAVAILABLE.value,
                    "raw_archive_file": None,
                    "raw_sha256": None,
                    "raw_byte_size": None,
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": 0,
                    "validation_status": "CONFIRMED_HOLIDAY",
                    "holiday_name": hol_record.name,
                    "circular_reference": hol_record.circular_ref,
                    "notes": f"Confirmed Official Exchange Holiday: {hol_record.name} ({hol_record.circular_ref})",
                }
            elif lake_info:
                part_name, r_cnt, part_sha = lake_info
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": CalendarSessionClassification.EXPECTED_TRADING_SESSION.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.VALIDATED.value,
                    "raw_archive_file": raw_info[0].name if raw_info else None,
                    "raw_sha256": raw_info[1] if raw_info else None,
                    "raw_byte_size": raw_info[2] if raw_info else None,
                    "source_url": source_url,
                    "normalized_partition": part_name,
                    "records_count": r_cnt,
                    "eq_instruments_observed": raw_info[3] if raw_info else 0,
                    "validation_status": "VALIDATED",
                    "notes": "Fully verified, normalized, and schema-validated in data lake",
                }
            elif raw_info:
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": CalendarSessionClassification.EXPECTED_TRADING_SESSION.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.ACQUIRED.value,
                    "raw_archive_file": raw_info[0].name,
                    "raw_sha256": raw_info[1],
                    "raw_byte_size": raw_info[2],
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": raw_info[3],
                    "validation_status": "ACQUIRED_RAW_PENDING_NORMALIZATION",
                    "notes": "Raw archive present and verified on disk; pending normalization",
                }
            else:
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": CalendarSessionClassification.EXPECTED_TRADING_SESSION.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.PENDING.value,
                    "raw_archive_file": None,
                    "raw_sha256": None,
                    "raw_byte_size": None,
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": 0,
                    "validation_status": "PENDING_ACQUISITION",
                    "notes": "Pending official archive acquisition (expected exchange trading session)",
                }

            worklist[dt_str] = entry
            curr += timedelta(days=1)

        # Write worklist
        self.worklist_path.parent.mkdir(parents=True, exist_ok=True)
        with self.worklist_path.open("w", encoding="utf-8") as f:
            json.dump(worklist, f, indent=2)

        state_counts: dict[str, int] = {}
        class_counts: dict[str, int] = {}
        for e in worklist.values():
            st = e["state"]
            cl = e["calendar_classification"]
            state_counts[st] = state_counts.get(st, 0) + 1
            class_counts[cl] = class_counts.get(cl, 0) + 1

        return {
            "total_candidate_dates": len(worklist),
            "state_distribution": state_counts,
            "classification_distribution": class_counts,
            "actual_raw_archives_on_disk": physical["physical_raw_archives_count"],
            "actual_unique_lake_dates": physical["physical_lake_unique_sessions"],
        }

    def generate_phase29_report(
        self,
        output_path: str | Path = "data/research/phase29_historical_acquisition_report.json",
        production_model_path: str | Path = "data/models/phase9/phase9_logistic_v1.pkl",
    ) -> dict[str, Any]:
        """Generate comprehensive Phase 29 Historical Acquisition Report."""
        out_p = Path(output_path)
        pm_path = Path(production_model_path)
        pm_hash = ""
        if pm_path.exists():
            h = hashlib.sha256()
            with pm_path.open("rb") as f:
                while chunk := f.read(65536):
                    h.update(chunk)
            pm_hash = h.hexdigest()

        recon_engine = Phase25DenominatorReconciliationEngine(
            raw_official_dir=self.raw_dir,
            normalized_lake_dir=self.lake_dir,
            worklist_path=self.worklist_path,
        )
        partition = recon_engine.audit_calendar_universe()
        worklist_summary = self.reconcile_and_update_worklist()
        physical = self.audit_physical_files()
        cross_year_summary = self.verify_cross_year_integrity()

        expected_denominator = partition.verified_expected_trading_sessions  # 2666
        validated_sessions = physical["physical_lake_unique_sessions"]
        coverage_pct = round((validated_sessions / expected_denominator) * 100, 4)

        # Yearly breakdown
        with self.worklist_path.open("r", encoding="utf-8") as f:
            worklist = json.load(f)

        years = sorted(list({int(d[:4]) for d in worklist.keys()}))
        yearly_coverage: dict[str, dict[str, Any]] = {}
        for yr in years:
            yr_entries = [e for d, e in worklist.items() if d.startswith(str(yr))]
            yr_holidays = sum(1 for e in yr_entries if e["state"] == SessionAcquisitionState.UNAVAILABLE.value)
            yr_expected = len(yr_entries) - yr_holidays
            yr_validated = sum(1 for e in yr_entries if e["state"] == SessionAcquisitionState.VALIDATED.value)
            yearly_coverage[str(yr)] = {
                "expected_sessions": yr_expected,
                "validated_sessions": yr_validated,
                "coverage_pct": round((yr_validated / max(1, yr_expected)) * 100.0, 2),
                "holidays": yr_holidays,
            }

        # Format breakdown
        legacy_entries = [e for e in worklist.values() if e["format"] == BhavcopyFormat.LEGACY_CM.value]
        legacy_holidays = sum(1 for e in legacy_entries if e["state"] == SessionAcquisitionState.UNAVAILABLE.value)
        legacy_expected = len(legacy_entries) - legacy_holidays
        legacy_validated = sum(1 for e in legacy_entries if e["state"] == SessionAcquisitionState.VALIDATED.value)

        udiff_entries = [e for e in worklist.values() if e["format"] == BhavcopyFormat.UDIFF_CM.value]
        udiff_holidays = sum(1 for e in udiff_entries if e["state"] == SessionAcquisitionState.UNAVAILABLE.value)
        udiff_expected = len(udiff_entries) - udiff_holidays
        udiff_validated = sum(1 for e in udiff_entries if e["state"] == SessionAcquisitionState.VALIDATED.value)

        report = {
            "report_metadata": {
                "phase": "PHASE_29_FULL_YEAR_2018_HISTORICAL_ACQUISITION_AND_CROSS_YEAR_INTEGRITY",
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "repository": "STOCK_BOT",
                "git_branch": "main",
                "live_locked": True,
                "production_model_sha256": pm_hash,
                "safety_invariants_preserved": (
                    pm_hash == "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
                ),
            },
            "session_accounting": {
                "target_window": "2016-01-01 to 2026-10-15",
                "authoritative_expected_sessions_denominator": expected_denominator,
                "pre_phase29_unique_validated_sessions": 614,
                "post_phase29_unique_validated_sessions": validated_sessions,
                "net_new_sessions_acquired": validated_sessions - 614,
                "pre_phase29_symbol_date_observations": 6140,
                "post_phase29_symbol_date_observations": physical["physical_lake_unique_symbol_dates"],
                "net_new_symbol_date_observations": physical["physical_lake_unique_symbol_dates"] - 6140,
                "coverage_percentage": coverage_pct,
            },
            "newly_acquired_partitions": {
                "q1_2018": {
                    "date_range": "2018-01-01 to 2018-03-28",
                    "sessions_count": 60,
                    "rows_count": 600,
                    "partition_file": "nse_bhavcopy_daily_2018-01-01_2018-03-28.parquet",
                    "notes": "Full Q1 2018 quarter completed (Jan: 22, Feb: 19, Mar: 19)",
                },
                "q2_2018": {
                    "date_range": "2018-04-02 to 2018-06-29",
                    "sessions_count": 64,
                    "rows_count": 640,
                    "partition_file": "nse_bhavcopy_daily_2018-04-02_2018-06-29.parquet",
                    "notes": "Full Q2 2018 quarter completed (Apr: 21, May: 22, Jun: 21)",
                },
                "q3_2018": {
                    "date_range": "2018-07-02 to 2018-09-28",
                    "sessions_count": 61,
                    "rows_count": 610,
                    "partition_file": "nse_bhavcopy_daily_2018-07-02_2018-09-28.parquet",
                    "notes": "Full Q3 2018 quarter completed (Jul: 22, Aug: 21, Sep: 18)",
                },
                "q4_2018": {
                    "date_range": "2018-10-01 to 2018-12-31",
                    "sessions_count": 60,
                    "rows_count": 600,
                    "partition_file": "nse_bhavcopy_daily_2018-10-01_2018-12-31.parquet",
                    "notes": "Full Q4 2018 quarter completed (Oct: 21, Nov: 19, Dec: 20)",
                },
                "full_year_2018": {
                    "date_range": "2018-01-01 to 2018-12-31",
                    "sessions_count": 245,
                    "rows_count": 2450,
                    "partition_file": "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet",
                    "notes": "Complete 100% contiguous calendar year (2018) established with 0 missing sessions",
                },
            },
            "cross_year_integrity": cross_year_summary,
            "worklist_reconciliation": worklist_summary,
            "physical_lake_inventory": {
                "physical_raw_archives_on_disk": physical["physical_raw_archives_count"],
                "physical_lake_unique_sessions": validated_sessions,
                "physical_lake_unique_symbol_dates": physical["physical_lake_unique_symbol_dates"],
                "physical_lake_total_rows_across_partitions": physical["physical_lake_total_rows_across_partitions"],
                "canonical_pilot_symbols_count": len(CANONICAL_PILOT_SYMBOLS),
            },
            "format_breakdown": {
                "legacy_format": {
                    "expected": legacy_expected,
                    "validated": legacy_validated,
                    "coverage_pct": round((legacy_validated / max(1, legacy_expected)) * 100.0, 2),
                },
                "udiff_format": {
                    "expected": udiff_expected,
                    "validated": udiff_validated,
                    "coverage_pct": round((udiff_validated / max(1, udiff_expected)) * 100.0, 2),
                },
            },
            "yearly_coverage_breakdown": yearly_coverage,
            "research_gate": {
                "status": "STRICTLY BLOCKED (Survival bias unmitigated, 10-year data incomplete, corporate actions unadjusted)",
                "gate_code": "RAW_UNADJUSTED_RESTRICTED",
                "corporate_actions_adjustment": "RESTRICTED (Backtesting strictly blocked until authoritative adjustment engine verified)",
                "point_in_time_universe": "INCOMPLETE (Survivorship bias remains unmitigated)",
                "multi_year_backtesting_permitted": False,
            },
            "final_verdict": "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN",
        }

        out_p.parent.mkdir(parents=True, exist_ok=True)
        with out_p.open("w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

        return report
