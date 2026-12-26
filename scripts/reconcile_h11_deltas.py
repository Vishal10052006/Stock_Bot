#!/usr/bin/env python3
import json
import pandas as pd
import sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backtesting.broker_simulator import BrokerSimulator, BrokerSimulatorConfig
from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from trading.risk.engine import RiskConfig, RiskEngine
from trading.strategy.models import StrategyDecision, StrategyDirection

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
BENCHMARK_PATH = REPO_ROOT / "data/research_archive/nifty50_5min_20260803_20260915.parquet"

df_eq = pd.read_parquet(DATASET_PATH)
df_nifty = pd.read_parquet(BENCHMARK_PATH)
df_eq["timestamp"] = pd.to_datetime(df_eq["timestamp"], utc=True)
df_nifty["timestamp"] = pd.to_datetime(df_nifty["timestamp"], utc=True)
df_nifty = df_nifty.sort_values("timestamp").reset_index(drop=True)

df_nifty["date"] = df_nifty["timestamp"].dt.date
day_opens = df_nifty.groupby("date")["open"].transform("first")
df_nifty["nifty_day_return"] = (df_nifty["close"] - day_opens) / day_opens
nifty_dict = df_nifty.set_index("timestamp").to_dict(orient="index")

H11_WINDOWS = {
    "W1_EARLY_AUG": {"start": pd.Timestamp("2026-08-03 00:00:00+00:00"), "end": pd.Timestamp("2026-08-15 00:00:00+00:00")},
    "W2_LATE_AUG": {"start": pd.Timestamp("2026-08-15 00:00:00+00:00"), "end": pd.Timestamp("2026-09-01 00:00:00+00:00")},
    "W3_SEP_OOS": {"start": pd.Timestamp("2026-09-01 00:00:00+00:00"), "end": pd.Timestamp("2026-09-16 00:00:00+00:00")},
}

def evaluate_rule(rule_key: str, df_subset: pd.DataFrame):
    risk_config = RiskConfig(risk_per_trade=0.005, max_gross_exposure=0.75, allow_resize=True)
    engine = HistoricalBacktestEngine(
        config=BacktestConfig(starting_equity=500_000.0),
        broker=BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=5.0, fee_bps=2.0)),
        risk_engine=RiskEngine(config=risk_config),
    )
    orig_decide = engine.strategy_engine.decide
    def wrapped_decide(strategy_input):
        decision, trace = orig_decide(strategy_input)
        if decision.direction == StrategyDirection.NO_TRADE:
            return decision, trace
        n_ctx = nifty_dict.get(strategy_input.timestamp)
        if not n_ctx:
            return decision, trace
        reject_reason = None
        if rule_key == "RULE_2_DAY_RETURN":
            if decision.direction == StrategyDirection.LONG and n_ctx["nifty_day_return"] < 0:
                reject_reason = "opposes LONG"
            elif decision.direction == StrategyDirection.SHORT and n_ctx["nifty_day_return"] > 0:
                reject_reason = "opposes SHORT"
        elif rule_key == "RULE_4_MACRO_TREND_SHORTS_ONLY":
            if decision.direction == StrategyDirection.LONG:
                reject_reason = "suppresses LONG"
        if reject_reason:
            return StrategyDecision(
                timestamp=decision.timestamp,
                symbol=decision.symbol,
                direction=StrategyDirection.NO_TRADE,
                strategy_version=decision.strategy_version,
                rationale=reject_reason,
            ), trace
        return decision, trace

    engine.strategy_engine.decide = wrapped_decide
    res = engine.run(df_subset)
    return res

for r_key in ["RULE_2_DAY_RETURN", "RULE_4_MACRO_TREND_SHORTS_ONLY"]:
    print(f"\n==================================================")
    print(f"AUDITING {r_key}")
    print(f"==================================================")
    full_res = evaluate_rule(r_key, df_eq)
    full_trades = full_res.outcomes
    
    win_trades = []
    for w_name, w_bounds in H11_WINDOWS.items():
        sub_df = df_eq[(df_eq["timestamp"] >= w_bounds["start"]) & (df_eq["timestamp"] < w_bounds["end"])].copy()
        w_res = evaluate_rule(r_key, sub_df)
        for t in w_res.outcomes:
            win_trades.append((w_name, t))
            
    print(f"Full trade count: {len(full_trades)}, Window trade count: {len(win_trades)}")
    full_net = sum(t.net_pnl for t in full_trades)
    win_net = sum(t.net_pnl for _, t in win_trades)
    print(f"Full Net P&L: ₹{full_net:.2f}, Window Net P&L: ₹{win_net:.2f}, Delta: ₹{win_net - full_net:.2f}")
    
    full_keys = {(t.symbol, t.entry_time.isoformat()): t for t in full_trades}
    win_keys = {(t.symbol, t.entry_time.isoformat()): (w, t) for w, t in win_trades}
    
    common = set(full_keys.keys()) & set(win_keys.keys())
    only_full = set(full_keys.keys()) - set(win_keys.keys())
    only_win = set(win_keys.keys()) - set(full_keys.keys())
    
    print(f"Common trades: {len(common)}")
    print(f"Only in Full ({len(only_full)}): {sorted(list(only_full))}")
    print(f"Only in Windows ({len(only_win)}): {sorted(list(only_win))}")
    
    if only_full:
        for k in sorted(only_full):
            t = full_keys[k]
            print(f"  Only in Full details: {k} dir={t.direction} net={t.net_pnl:.2f} qty={t.quantity} entry={t.entry_price} exit={t.exit_price}")
            
    if only_win:
        for k in sorted(only_win):
            w, t = win_keys[k]
            print(f"  Only in Win details: [{w}] {k} dir={t.direction} net={t.net_pnl:.2f} qty={t.quantity} entry={t.entry_price} exit={t.exit_price}")
            
    pnl_diffs = []
    for k in sorted(common):
        tf = full_keys[k]
        w, tw = win_keys[k]
        if abs(tf.net_pnl - tw.net_pnl) > 0.01:
            pnl_diffs.append((k, w, tf, tw))
            print(f"  P&L diff on {k} [{w}]: Full net={tf.net_pnl:.2f} (qty={tf.quantity}), Win net={tw.net_pnl:.2f} (qty={tw.quantity}), diff={tw.net_pnl - tf.net_pnl:.2f}")
    print(f"Total trades with P&L differences: {len(pnl_diffs)}")
