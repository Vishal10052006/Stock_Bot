import json

with open("docs/C6_C9_CHALLENGER_RESULTS.json") as f:
    d = json.load(f)

cands = d["candidates"]
header = "Candidate  | N   | Wins | Losses | WR%    | Net R   | Exp (R)  | PF    | MaxDD  | Boot 95% CI          | P(E<=0)"
print(header)
print("-" * len(header))
for cid in ["C5", "C6", "C7", "C8", "C9"]:
    m = cands[cid]["summary"]
    b = cands[cid]["bootstrap"]
    c0 = b["expectancy_95_ci"][0]
    c1 = b["expectancy_95_ci"][1]
    ci_str = f"[{c0:+.3f}, {c1:+.3f}]"
    tc = m["trade_count"]
    wc = m["win_count"]
    lc = m["loss_count"]
    wr = m["win_rate_pct"]
    nr = m["net_pnl_r"]
    exp = m["net_expectancy_r"]
    pf = m["profit_factor"]
    mdd = m["max_drawdown_r"]
    p_np = b["p_non_positive"]
    print(f"{cid:10s} | {tc:3d} | {wc:4d} | {lc:6d} | {wr:5.1f}% | {nr:+6.2f}R | {exp:+8.4f}R | {pf:5.2f} | {mdd:5.2f}R | {ci_str:20s} | {p_np:6.4f}")

print("\n=== MULTIPLE TESTING CORRECTION (HOLM-BONFERRONI) ===")
for h in d["multiple_testing_correction"]["hypotheses_tested"]:
    sig = "YES" if h["significant_after_correction"] else "NO"
    cid = h["candidate_id"]
    d_r = h["observed_delta_r"]
    raw_p = h["p_value_raw"]
    h_alpha = h["holm_bonferroni_threshold"]
    print(f"{cid:4s} | Delta vs C5: {d_r:+.4f}R | Raw p-val: {raw_p:.4f} | Holm Alpha: {h_alpha:.4f} | Sig: {sig}")

print("\n=== WALK-FORWARD FOLD PERFORMANCE ===")
for cid in ["C5", "C6", "C7", "C8", "C9"]:
    folds = d["candidates"][cid]["walk_forward_folds"]
    print(f"\n--- {cid} Folds ---")
    for fname, m in folds.items():
        tc = m["trade_count"]
        wr = m["win_rate_pct"]
        nr = m["net_pnl_r"]
        exp = m["net_expectancy_r"]
        mdd = m["max_drawdown_r"]
        print(f"  {fname:20s} | N={tc:2d} | WR={wr:5.1f}% | Net R={nr:+6.2f}R | Exp={exp:+6.3f}R | MaxDD={mdd:4.2f}R")
