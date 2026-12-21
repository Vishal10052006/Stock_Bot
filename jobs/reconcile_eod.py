"""EOD Reconciliation Job (15:20 IST).

Compares internal SQLite OMS fill ledger (exec_id, cum_qty, avg_price, net_position)
against broker tradebook and net positions, and emits a structured pass/fail JSON report.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from engine.adapters.base import BrokerAdapter
from execution.oms_store import SqliteOmsStore


IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)
class EodDiscrepancy:
    kind: str
    symbol: str
    detail: str


@dataclass(frozen=True, slots=True)
class EodReconciliationReport:
    passed: bool
    reconciled_at: str
    local_fill_count: int
    broker_trade_count: int
    local_net_positions: dict[str, float]
    broker_net_positions: dict[str, float]
    discrepancies: tuple[EodDiscrepancy, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reconciled_at": self.reconciled_at,
            "local_fill_count": self.local_fill_count,
            "broker_trade_count": self.broker_trade_count,
            "local_net_positions": self.local_net_positions,
            "broker_net_positions": self.broker_net_positions,
            "discrepancies": [asdict(d) for d in self.discrepancies],
        }


def reconcile_eod(
    oms_store: SqliteOmsStore,
    adapter: BrokerAdapter,
    *,
    output_path: str | Path | None = None,
    now_ts: datetime | None = None,
) -> EodReconciliationReport:
    ts = (now_ts or datetime.now(IST)).astimezone(IST)
    local_fills = oms_store.all_fills()
    broker_trades = adapter.get_tradebook()
    local_pos = oms_store.net_positions()
    broker_pos = adapter.get_positions()

    discrepancies: list[EodDiscrepancy] = []

    # 1. Net position reconciliation
    for sym in sorted(set(local_pos) | set(broker_pos)):
        lq = float(local_pos.get(sym, 0.0))
        bq = float(broker_pos.get(sym, 0.0))
        if abs(lq - bq) > 1e-6:
            discrepancies.append(
                EodDiscrepancy(
                    kind="POSITION_MISMATCH",
                    symbol=sym,
                    detail=f"local_net_qty={lq}, broker_net_qty={bq}",
                )
            )

    # 2. Fill-by-fill exec_id / qty / price reconciliation
    local_by_exec = {str(f["exec_id"]): f for f in local_fills}
    broker_by_exec = {str(t["exec_id"]): t for t in broker_trades if t.get("exec_id")}

    for exec_id, lf in local_by_exec.items():
        bt = broker_by_exec.get(exec_id)
        if bt is None:
            discrepancies.append(
                EodDiscrepancy(
                    kind="MISSING_BROKER_FILL",
                    symbol=str(lf["symbol"]),
                    detail=f"exec_id={exec_id} present in OMS but missing in broker tradebook",
                )
            )
            continue
        if abs(float(lf["fill_qty"]) - float(bt.get("qty", 0.0))) > 1e-6:
            discrepancies.append(
                EodDiscrepancy(
                    kind="FILL_QTY_MISMATCH",
                    symbol=str(lf["symbol"]),
                    detail=f"exec_id={exec_id} local_qty={lf['fill_qty']} broker_qty={bt.get('qty')}",
                )
            )
        if abs(float(lf["fill_price"]) - float(bt.get("price", 0.0))) > 0.05:
            discrepancies.append(
                EodDiscrepancy(
                    kind="FILL_PRICE_MISMATCH",
                    symbol=str(lf["symbol"]),
                    detail=f"exec_id={exec_id} local_px={lf['fill_price']} broker_px={bt.get('price')}",
                )
            )

    for exec_id, bt in broker_by_exec.items():
        if exec_id not in local_by_exec:
            discrepancies.append(
                EodDiscrepancy(
                    kind="UNRECORDED_BROKER_FILL",
                    symbol=str(bt.get("symbol", "")),
                    detail=f"exec_id={exec_id} present in broker tradebook but missing in OMS",
                )
            )

    report = EodReconciliationReport(
        passed=len(discrepancies) == 0,
        reconciled_at=ts.isoformat(),
        local_fill_count=len(local_fills),
        broker_trade_count=len(broker_trades),
        local_net_positions=local_pos,
        broker_net_positions=broker_pos,
        discrepancies=tuple(discrepancies),
    )

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")

    return report
