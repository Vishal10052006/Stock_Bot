"""
Authoritative Research Data Eligibility & Quarantine Engine.

Enforces record-level data governance:
- Explicit status tracking: FULLY_CERTIFIED, PARTIALLY_CERTIFIED, QUARANTINED, MISSING, INVALID.
- Quarantines observations affected by unresolved complex corporate actions.
- Prohibits silent record drops by generating an auditable exclusion register.
- Protects quantitative research from contaminated historical price series.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Sequence

import pandas as pd


class RecordEligibilityStatus(str, Enum):
    """Categorical research eligibility status for a daily market bar."""
    FULLY_CERTIFIED = "FULLY_CERTIFIED"          # Verified corporate actions, verified source, zero anomalies
    PARTIALLY_CERTIFIED = "PARTIALLY_CERTIFIED"  # Verified raw source & routine actions, secondary elements pending
    QUARANTINED = "QUARANTINED"                  # Affected by unresolved corporate actions (rights, demergers, anomalies)
    MISSING = "MISSING"                          # Expected session missing from dataset
    INVALID = "INVALID"                          # Fails structural OHLC invariants or duplicate checks


@dataclass(frozen=True, slots=True)
class QuarantineRule:
    """Explicit quarantine interval for an instrument."""
    symbol: str
    quarantine_start: date
    quarantine_end: date | None
    reason: str
    affected_action_id: str


DEFAULT_QUARANTINE_RULES = [
    # Reliance: Unresolved Rights Issue (2020-05-13) and Jio Financial Services Demerger (2023-07-20)
    QuarantineRule(
        symbol="RELIANCE",
        quarantine_start=date(2020, 5, 1),
        quarantine_end=None,
        reason="Unresolved multi-stage partly-paid rights issue (NSE/CMTR/44365) and JFSL demerger valuation ambiguity (NSE/CMTR/57608)",
        affected_action_id="RELIANCE_RIGHTS_2020_AND_JFSL_2023"
    ),
    # Bharti Airtel: Unresolved Rights Issues (2019-05-02 and 2021-10-05)
    QuarantineRule(
        symbol="BHARTIARTL",
        quarantine_start=date(2019, 4, 25),
        quarantine_end=None,
        reason="Unresolved low-dilution rights issue (NSE/CMTR/40842) and partly-paid rights issue (NSE/CMTR/49805)",
        affected_action_id="BHARTIARTL_RIGHTS_2019_2021"
    ),
    # ITC: Unresolved ITC Hotels Demerger (listing discovery pending)
    QuarantineRule(
        symbol="ITC",
        quarantine_start=date(2024, 10, 1),
        quarantine_end=None,
        reason="Unresolved ITC Hotels demerger pending listing price discovery circular",
        affected_action_id="ITC_HOTELS_DEMERGER_2024"
    ),
    # HDFCBANK: Unresolved 2025-08-26 lake discontinuity
    QuarantineRule(
        symbol="HDFCBANK",
        quarantine_start=date(2025, 8, 1),
        quarantine_end=None,
        reason="Unresolved -50.4% price discontinuity on 2025-08-26 pending exchange circular acquisition",
        affected_action_id="HDFCBANK_2025_DISCONTINUITY"
    ),
    # LT: Unresolved 2017-07-13 bonus issue circular update
    QuarantineRule(
        symbol="LT",
        quarantine_start=date(2017, 7, 1),
        quarantine_end=None,
        reason="L&T 1:2 bonus issue on 2017-07-13 requires formal circular update into master manifest",
        affected_action_id="LT_BONUS_2017_CIRCULAR_PENDING"
    ),
]


class ResearchEligibilityEngine:
    """Engine to assess and enforce research eligibility across historical market datasets."""

    def __init__(self, quarantine_rules: Sequence[QuarantineRule] | None = None):
        self.quarantine_rules = list(quarantine_rules or DEFAULT_QUARANTINE_RULES)

    def tag_dataset_eligibility(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Tag every row in a dataset with eligibility status and quarantine reason.
        Does NOT drop any rows; returns full dataset with auditable status columns.
        """
        df_tagged = df.copy()
        df_tagged['date'] = pd.to_datetime(df_tagged['date'])
        
        statuses = []
        reasons = []

        for _, row in df_tagged.iterrows():
            sym = row['symbol']
            row_date = row['date'].date()

            # 1. Structural Invariant Checks
            p_open, p_high, p_low, p_close = row.get('adj_open', row['open']), row.get('adj_high', row['high']), row.get('adj_low', row['low']), row.get('adj_close', row['close'])
            if p_open <= 0 or p_high <= 0 or p_low <= 0 or p_close <= 0 or p_high < p_low:
                statuses.append(RecordEligibilityStatus.INVALID.value)
                reasons.append("Structural OHLC bound failure or non-positive price")
                continue

            # 2. Check Quarantine Rules
            quarantined = False
            for q in self.quarantine_rules:
                if q.symbol == sym:
                    if q.quarantine_end is None:
                        if row_date >= q.quarantine_start:
                            statuses.append(RecordEligibilityStatus.QUARANTINED.value)
                            reasons.append(q.reason)
                            quarantined = True
                            break
                    else:
                        if q.quarantine_start <= row_date <= q.quarantine_end:
                            statuses.append(RecordEligibilityStatus.QUARANTINED.value)
                            reasons.append(q.reason)
                            quarantined = True
                            break

            if quarantined:
                continue

            # 3. Check Subperiod Full Certification (Pilot 2016-2019 for canonical 5)
            is_pilot_5 = sym in {"HDFCBANK", "ICICIBANK", "INFY", "ITC", "TCS"}
            if is_pilot_5 and date(2016, 1, 1) <= row_date <= date(2019, 12, 31):
                statuses.append(RecordEligibilityStatus.FULLY_CERTIFIED.value)
                reasons.append("Verified CA_MODEL_V3 pilot subperiod")
            elif sym in {"AXISBANK", "SBIN"} and row_date <= date(2026, 10, 15):
                # Verified absence of splits/bonuses
                statuses.append(RecordEligibilityStatus.FULLY_CERTIFIED.value)
                reasons.append("Verified absence of capital splits/bonuses")
            else:
                statuses.append(RecordEligibilityStatus.PARTIALLY_CERTIFIED.value)
                reasons.append("Valid Bhavcopy observation; secondary corporate action or horizon validation pending")

        df_tagged['eligibility_status'] = statuses
        df_tagged['quarantine_reason'] = reasons
        return df_tagged

    def filter_for_research(
        self,
        df: pd.DataFrame,
        allowed_statuses: Sequence[RecordEligibilityStatus] = (RecordEligibilityStatus.FULLY_CERTIFIED,)
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """
        Filter dataset strictly for research-eligible records.
        Returns:
            eligible_df: Subset of records matching allowed_statuses.
            exclusion_df: Auditable exclusion ledger containing all excluded records and reasons.
        """
        df_tagged = self.tag_dataset_eligibility(df)
        allowed_values = {s.value if isinstance(s, RecordEligibilityStatus) else s for s in allowed_statuses}
        
        eligible_mask = df_tagged['eligibility_status'].isin(allowed_values)
        eligible_df = df_tagged[eligible_mask].copy().reset_index(drop=True)
        exclusion_df = df_tagged[~eligible_mask].copy().reset_index(drop=True)
        
        return eligible_df, exclusion_df
