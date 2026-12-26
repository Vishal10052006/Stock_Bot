import pandas as pd
import numpy as np

# Let's inspect PHASE5_2_22_BLOCK_PERFORMANCE_RECONCILIATION.csv
b22 = pd.read_csv("docs/PHASE5_2_22_BLOCK_PERFORMANCE_RECONCILIATION.csv")
print("=== Phase 5.2.22 Block Performance Reconciliation ===")
print(b22[["strategy_id", "block_1_gross_pct", "block_1_net_pct", "block_2_gross_pct", "block_2_net_pct"]])

# Let's inspect Phase 5.2.24 Three Block Performance
b24 = pd.read_csv("docs/PHASE5_2_24_THREE_BLOCK_PERFORMANCE_RECONCILIATION.csv")
print("\n=== Phase 5.2.24 Three Block Performance Reconciliation ===")
print(b24[["strategy_or_benchmark_id", "block_01_net_twr_pct", "block_02_net_twr_pct", "block_03_gross_twr_pct", "block_03_net_twr_pct", "arithmetic_mean_block_twr_pct"]])

# Let's inspect Phase 5.2.26 Next-Open Return Reconciliation
b26 = pd.read_csv("docs/PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv")
print("\n=== Phase 5.2.26 Next-Open Return Reconciliation ===")
print(b26)
