import numpy as np
from scipy import stats

def compute_stats(name, returns):
    arr = np.array(returns)
    n = len(arr)
    df = n - 1
    mean = np.mean(arr)
    # Sample standard deviation with ddof=1
    std = np.std(arr, ddof=1)
    se = std / np.sqrt(n)
    t_crit = stats.t.ppf(0.975, df) # two-sided 95%
    ci_lower = mean - t_crit * se
    ci_upper = mean + t_crit * se
    t_stat = mean / se
    p_val = 2 * (1 - stats.t.cdf(abs(t_stat), df))
    
    print(f"=== {name} ===")
    print(f"Returns: {returns}")
    print(f"N: {n}, df: {df}")
    print(f"Mean: {mean:.6f} ({mean*100:.4f}%)")
    print(f"Sample Std: {std:.6f} ({std*100:.4f}%)")
    print(f"Standard Error: {se:.6f} ({se*100:.4f}%)")
    print(f"t_crit (95%, df={df}): {t_crit:.4f}")
    print(f"95% CI: [{ci_lower:.6f}, {ci_upper:.6f}] ([{ci_lower*100:.4f}%, {ci_upper*100:.4f}%])")
    print(f"t-statistic: {t_stat:.4f}")
    print(f"p-value: {p_val:.4f}")
    print()

# 1. Candidate 1 Ridge Top-2 Next-Open Net (Standard Upstox: 8.3269%)
compute_stats("Candidate 1 Ridge Top-2 Next-Open Net (Upstox Std)", [0.012155, 0.043394, 0.083269])

# 2. Candidate 1 Ridge Top-2 Next-Open Net (Baseline: 8.3301%)
compute_stats("Candidate 1 Ridge Top-2 Next-Open Net (Baseline)", [0.012155, 0.043394, 0.083301])

# 3. Candidate 1 Ridge Top-2 Same-Close Net (Phase 5.2.24: 8.5721%)
compute_stats("Candidate 1 Ridge Top-2 Same-Close Net (Phase 5.2.24)", [0.012155, 0.043394, 0.085721])

# 4. Candidate 1 Ridge Top-2 C5 Filtered Net (Phase 5.2.24: 9.0528%, B2: 3.667%)
compute_stats("Candidate 1 Top-2 C5 Filtered Net (Phase 5.2.24)", [0.012155, 0.036670, 0.090528])

# 5. What was reported in Phase 5.2.30 text: [1.22%, 1.07%, 8.33%]
compute_stats("Phase 5.2.30 Erroneous Text Formulation", [0.0122, 0.0107, 0.0833])

