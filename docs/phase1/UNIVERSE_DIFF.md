# Point-in-Time Universe Comparison Report (Phase 1 D3)

## 1. Nifty 50 on `2026-10-15`: Vendored Dataset vs. Legacy Ledger v4

- **Vendored source:** `data/reference/nse/india_index_pit_universe/` (`marketcalls/india-index-pit-universe` @ commit `10bd1e25f93327b8b2d5f199ffcdc23bfe4c9b97`)
- **Legacy source:** `data/reference/nse/index_reconstitution/nifty50_point_in_time_ledger_v4.json` (`target_horizon.end = 2026-10-15`)
- **Legacy ledger count (`2026-10-15`):** 50
- **Vendored `NIFTY50` count (`2026-10-15`):** 50 (`symbols="current"`), 50 (`symbols="asof"`)

### Differences (`2026-10-15`)

- **In Legacy Ledger only (`old - vendored_current`):** `['TATAMOTORS', 'WIPRO', 'ZOMATO']`
- **In Vendored Dataset only (`vendored_current - old`):** `['BSE', 'ETERNAL', 'TMPV']`

| Category | Old Ledger (`v4`) | Vendored (`current`) | Effective Date / Evidence |
| --- | --- | --- | --- |
| Ticker Rename | `TATAMOTORS` | `TMPV` (`INE155A01022`) | `2025-10-24` (`symbol_renames.csv`: Tata Motors -> Tata Motors Passenger Vehicles) |
| Ticker Rename | `ZOMATO` | `ETERNAL` (`INE758T01015`) | `2025-04-09` (`symbol_renames.csv`: Zomato Ltd -> Eternal Ltd) |
| Index Reconstitution | `WIPRO` | `BSE` (`INE118H01025`) | `2026-09-30` (`broad/changes/NIFTY50.csv`: WIPRO removed, BSE added; missed in old `v4` ledger) |

## 2. Nifty 100 Multi-Year Drift Check (`universe_as_of`)

- **Coverage:** `2015-01-01` to `2026-12-02`
- **`2020-06-15` count:** 101 | **Latest (`2026-12-02`) count:** 100
- **Exited since `2020-06-15` (36):** `['ACC', 'ASHOKLEY', 'AUROPHARMA', 'BANDHANBNK', 'BERGEPAINT', 'BIOCON', 'COLPAL', 'CONCOR', 'DABUR', 'GICRE', 'HAVELLS', 'HDFC', 'HEROMOTOCO', 'HINDPETRO', 'ICICIGI', 'ICICILIFE', 'INDUSINDBK', 'INDUSTOWER', 'LTF', 'LUPIN', 'MARICO', 'NHPC', 'NIACL', 'NMDC', 'OFSS', 'PAGEIND', 'PEL', 'PETRONET', 'PGHH', 'SAMMAANCAP', 'SHREECEM', 'TATAMTRDVR', 'UBL', 'UNITDSPR', 'UPL', 'ZEEL']`
- **Entered since `2020-06-15` (35):** `['ABB', 'ADANIENT', 'ADANIGREEN', 'ADANIPOWER', 'APOLLOHOSP', 'BEL', 'BSE', 'CANBK', 'CGPOWER', 'CHOLAFIN', 'CUMMINSIND', 'ENRIN', 'ETERNAL', 'HAL', 'HYUNDAI', 'IRFC', 'JINDALSTEL', 'JIOFIN', 'LTM', 'MAXHEALTH', 'MAZDOCK', 'MUTHOOTFIN', 'POLYCAB', 'POWERINDIA', 'SOLARINDS', 'TATACAP', 'TATACONSUM', 'TATAPOWER', 'TMCV', 'TORNTPHARM', 'TRENT', 'TVSMOTOR', 'UNIONBANK', 'VAML', 'VBL']`
