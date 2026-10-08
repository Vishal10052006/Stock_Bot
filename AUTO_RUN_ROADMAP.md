# STOCK_BOT — COMPLETE AUTONOMOUS BUILD ROADMAP
Version: 2.0
Status: AUTHORITATIVE IMPLEMENTATION PLAN
Scope: complete real-market decision-support + paper-trading system; live broker execution remains LOCKED.

## 0. NON-NEGOTIABLE ARCHITECTURE
DATA -> RESEARCH -> MARKET -> ANALYSIS -> PREDICTION -> STRATEGY -> RISK -> SAFETY -> EXECUTION -> MONITORING -> LEARNING

Authority:
DATA/SAFETY > RISK > STRATEGY > PREDICTION.
Research, Market, Analysis, Prediction never place trades.
Strategy decides opportunity.
Risk can veto.
Execution may only execute an already authorized paper action.
Human remains live execution authority.

## 1. DATA FOUNDATION
D01 provider abstraction and contracts
D02 NSE equity universe refresh + versioning
D03 symbol/instrument master
D04 trading calendar/session validation
D05 5-minute OHLCV ingestion
D06 quote/tick ingestion
D07 L1 order-book ingestion when provider supports it
D08 trades/tape ingestion when provider supports it
D09 corporate actions / adjustment handling
D10 market/index data: NIFTY and major indices
D11 sector/index data with point-in-time membership
D12 F&O futures/options/OI data where available
D13 participant/bulk/block deal data
D14 fundamentals with publication timestamps
D15 news/event feed with publication/arrival timestamps
D16 source health/freshness/latency metrics
D17 cache, retry, rate-limit, circuit-breaker
D18 immutable raw snapshots + normalized datasets
D19 dataset versioning + checksums
D20 missing/duplicate/OHLC/timezone/staleness validation
D21 data provenance for every feature
D22 causal availability timestamps
D23 no synthetic replacement of unavailable market facts

## 2. RESEARCH / KNOWLEDGE ENGINE
R01 source registry
R02 research document ingestion
R03 academic-paper ingestion
R04 market-structure knowledge base
R05 institutional trading research
R06 behavioral-finance / market-psychology research
R07 trend/regime research
R08 order-flow / microstructure research
R09 liquidity / market-impact research
R10 volume/auction/accumulation-distribution research
R11 F&O/OI positioning research
R12 event/news reaction research
R13 strategy hypotheses registry
R14 evidence grading: primary/secondary/weak
R15 contradiction tracking
R16 hypothesis -> feature mapping
R17 hypothesis -> measurable test mapping
R18 research versioning and provenance
R19 prevent LLM narrative from becoming unsupported signal
R20 research freshness and expiration policy

## 3. MARKET UNDERSTANDING / MARKET BOT
M01 market regime classifier
M02 trend state across 1m/5m/15m/30m/1h/daily context where causal
M03 market structure: HH/HL/LH/LL
M04 support/resistance and structure zones
M05 volatility regime
M06 ATR and realized-volatility context
M07 VWAP/session VWAP
M08 anchored VWAP where event anchor is defined causally
M09 volume profile / relative volume where data permits
M10 volume expansion/contraction
M11 accumulation/distribution features
M12 order-flow imbalance
M13 bid/ask pressure
M14 spread/depth/liquidity state
M15 liquidity sweep / absorption proxies
M16 imbalance persistence and decay
M17 institutional footprint inference
M18 bulk/block deal intelligence
M19 F&O futures basis / OI / price-OI relationships
M20 options OI / IV / PCR / max-pain only as contextual features, never standalone authority
M21 market breadth
M22 sector breadth
M23 sector rotation
M24 stock-vs-index relative strength
M25 stock-vs-sector relative strength
M26 participant-behavior inference: institutions/retail/market makers as probabilistic states
M27 psychology state: calm/uncertain/fear/panic/recovery/greed/FOMO/euphoria/capitulation/accumulation/distribution
M28 event reaction and post-event stabilization
M29 cross-timeframe conflict detection
M30 market narrative object with evidence and contradictions
M31 institutional behavior score with calibrated uncertainty
M32 market-understanding quality/confidence score
M33 feature-level provenance and timestamp audit

## 4. ANALYSIS ENGINE
A01 technical indicator layer
A02 price-action layer
A03 market-structure layer
A04 volume/flow layer
A05 volatility layer
A06 liquidity layer
A07 market/sector context layer
A08 F&O context layer
A09 fundamental context layer
A10 news/event context layer
A11 cross-sectional ranking features
A12 contradiction analysis
A13 confluence scoring
A14 feature quality gating
A15 causal timestamp alignment
A16 missing-data semantics
A17 explainable analysis evidence graph

## 5. PREDICTION ENGINE
P01 target definitions frozen and versioned
P02 multi-horizon targets
P03 direction probability
P04 return/magnitude prediction
P05 expected adverse/favorable excursion
P06 confidence calibration
P07 probability calibration: Platt/isotonic where justified
P08 uncertainty estimates
P09 regime-conditional models
P10 cross-sectional model
P11 time-series model
P12 baseline models
P13 model registry
P14 reproducible training
P15 feature snapshot identity
P16 train/validation/test separation
P17 purge/embargo where label overlap requires it
P18 leakage audit
P19 OOS evaluation
P20 walk-forward evaluation
P21 stability by symbol, sector, regime, session time
P22 calibration by regime
P23 prediction drift
P24 challenger/candidate lifecycle
P25 promotion governance
P26 reject model when evidence is insufficient

## 6. STRATEGY ENGINE
S01 validated context gate
S02 baseline deterministic strategy
S03 prediction policy
S04 regime eligibility
S05 analysis confluence filter
S06 research evidence filter
S07 institutional-footprint filter
S08 liquidity filter
S09 cost/slippage filter
S10 long policy
S11 short policy
S12 NO_TRADE taxonomy
S13 entry reference policy
S14 structure+ATR stop construction
S15 minimum 1.5R target policy
S16 max 60-minute hold
S17 expected-value gate
S18 conflict-resolution policy
S19 final candidate object
S20 strategy versioning/fingerprint
S21 experiment definition
S22 evaluation metrics
S23 OOS
S24 walk-forward
S25 failure analysis
S26 monitoring/drift
S27 lineage
S28 controlled self-learning

## 7. RISK ENGINE
K01 risk-first sizing
K02 0.5% max planned risk/trade
K03 1.5% max daily loss
K04 max 5 entries/day
K05 max 3 open positions
K06 max 75% gross exposure
K07 duplicate-symbol/exposure checks
K08 liquidity/impact checks
K09 gap/abnormal-volatility veto
K10 stale-data veto
K11 invalid-stop/invalid-target veto
K12 portfolio concentration
K13 correlated-exposure control
K14 sector concentration control
K15 event-risk controls
K16 kill switch
K17 emergency flatten/review contract
K18 independent risk calculations
K19 immutable risk decision record
K20 fail-closed behavior

## 8. EXECUTION / PAPER SIMULATION
E01 paper execution adapter
E02 decision-to-order timestamp semantics
E03 realistic fill model
E04 bid/ask-aware fill where available
E05 partial fills
E06 slippage model
E07 transaction-cost model
E08 rejected-order model
E09 latency model
E10 order lifecycle
E11 cancel/replace semantics
E12 position accounting
E13 realized/unrealized P&L
E14 reconciliation
E15 restart recovery
E16 exit lifecycle
E17 intraday forced exit
E18 audit trail
E19 live broker adapter remains disabled by default
E20 no unattended live orders

## 9. BACKTEST / VALIDATION
B01 chronological engine
B02 point-in-time datasets
B03 realistic costs
B04 realistic slippage
B05 latency sensitivity
B06 partial fill sensitivity
B07 parameter freeze
B08 train/validation/test split
B09 purged OOS
B10 walk-forward
B11 regime segmentation
B12 symbol/sector segmentation
B13 time-of-day segmentation
B14 turnover
B15 expectancy
B16 win/loss distributions
B17 profit factor
B18 Sharpe/Sortino only with correct sampling assumptions
B19 max drawdown
B20 recovery time
B21 tail loss
B22 exposure utilization
B23 trade clustering
B24 false-signal analysis
B25 missed-opportunity analysis
B26 robustness under cost/slippage perturbation
B27 benchmark comparison
B28 multiple-hypothesis awareness
B29 experiment lineage
B30 reproducible reports

## 10. LIVE-MARKET OBSERVATION / PAPER LOOP
L01 session manager
L02 pre-market validation
L03 live data health
L04 whole-NSE scan
L05 tradability filter
L06 candidate ranking
L07 deep analysis on top candidates
L08 refresh every 5 minutes during regular session
L09 event-driven refresh for material news if provider supports it
L10 signal valid-until timestamp
L11 stale-signal invalidation
L12 paper execution
L13 monitoring
L14 outcome capture
L15 manual review journal
L16 daily report
L17 end-of-day reconciliation
L18 no overnight intraday positions

## 11. DASHBOARD / HUMAN REVIEW
H01 current market state
H02 top-ranked opportunities
H03 BUY/SELL/WAIT
H04 Entry
H05 Stop
H06 Target
H07 R:R
H08 prediction probabilities
H09 research evidence
H10 institutional behavior evidence
H11 technical evidence
H12 fundamental evidence
H13 market/sector evidence
H14 supporting factors
H15 contradicting factors
H16 risk blockers
H17 data freshness
H18 valid-until
H19 provenance
H20 decision timeline
H21 accept/reject journal
H22 paper/live mode indicator
H23 never present synthetic data as live state

## 12. SELF-LEARNING
SL01 outcome capture
SL02 trade attribution
SL03 error taxonomy
SL04 missed-trade attribution
SL05 regime-conditioned failure analysis
SL06 feature drift
SL07 prediction calibration drift
SL08 strategy drift
SL09 dataset growth
SL10 candidate generation
SL11 immutable experiment proposals
SL12 retraining schedule
SL13 unseen validation
SL14 walk-forward revalidation
SL15 paper validation
SL16 explicit promotion review
SL17 retirement
SL18 rollback
SL19 lineage
SL20 no automatic rule mutation after individual trades

## 13. OPERABILITY / AUTOMATION CONTROL PLANE
AUTO01 run identity
AUTO02 scheduler
AUTO03 event bus
AUTO04 orchestrator
AUTO05 stage lifecycle
AUTO06 freshness/causality gates
AUTO07 research seam
AUTO08 market seam
AUTO09 analysis seam
AUTO10 prediction seam
AUTO11 strategy seam
AUTO12 risk seam
AUTO13 idempotency
AUTO14 failure boundary
AUTO15 monitoring seam
AUTO16 paper execution admission
AUTO17 training scheduling
AUTO18 learning scheduling
AUTO19 validation contract
AUTO20 production automation contract
AUTO21 single-command local runner
AUTO22 lock file / single instance
AUTO23 resume from checkpoint
AUTO24 timeout + retry policy
AUTO25 structured logs
AUTO26 artifact manifest
AUTO27 final status report
AUTO28 stop-safe shutdown
AUTO29 explicit provider capability reporting
AUTO30 credentials check without printing secrets

## 14. SECURITY / GOVERNANCE
G01 .env and credentials ignored
G02 secret scanning
G03 no credentials in logs
G04 provider scopes documented
G05 broker write capability disabled unless explicitly authorized later
G06 audit log append-only
G07 deterministic artifacts
G08 configuration fingerprint
G09 dataset fingerprint
G10 model fingerprint
G11 strategy fingerprint
G12 environment fingerprint
G13 reproducible build metadata
G14 live activation requires explicit multi-gate evidence
G15 current exchange/broker/regulatory verification external to code assumptions

## 15. RESEARCH HYPOTHESES TO TEST
X01 order-flow imbalance predicts short-horizon price movement
X02 effect depends on market depth/liquidity
X03 institutional bulk/block activity carries information
X04 accumulation/distribution signatures persist after event
X05 sector leadership improves stock-selection quality
X06 relative strength improves continuation selection
X07 regime filters improve signal quality
X08 volume confirmation reduces false breakouts
X09 VWAP alignment improves execution/context
X10 options/futures positioning adds conditional context
X11 market psychology states improve regime classification
X12 multi-factor confluence outperforms isolated indicators
X13 news reaction + price confirmation improves event trades
X14 contradiction-aware decisions reduce bad trades
X15 calibrated probabilities improve threshold decisions
X16 realistic cost/slippage changes ranking
X17 signal quality varies strongly by time-of-day
X18 signal quality varies across volatility regimes
X19 institutional footprints are inferential, not ground truth
X20 every hypothesis must pass backtest -> OOS -> walk-forward -> paper

## 16. SINGLE COMMAND
Create and maintain a root script:
    ./run_all.sh

Required behavior:
1. acquire single-instance lock
2. validate Python environment/dependencies
3. validate config without printing secrets
4. discover available provider capabilities
5. validate data/calendar/universe
6. run unit tests
7. run focused causal/leakage tests
8. run integration tests only when credentials/providers are available
9. refresh research/market context if enabled
10. run historical validation available from local datasets
11. run OOS and walk-forward available from frozen datasets
12. run current-session observation/paper pipeline when market is open
13. rank candidates
14. write dashboard/operator snapshot
15. append manual-review evidence
16. run monitoring checks
17. run learning update from closed outcomes
18. generate artifacts/reports
19. never submit live broker orders
20. fail closed on missing critical inputs
21. continue independent stages when a non-critical stage fails
22. finish with a machine-readable JSON status
23. finish with concise terminal summary:
    PASS / WARN / BLOCKED / FAIL
24. exit non-zero for failed mandatory gates

## 17. ONE-HOUR MODE
Command:
    ./run_all.sh --one-hour

Behavior:
- bounded execution for approximately one hour
- repeat live observation/paper cycles at configured 5-minute decision cadence
- re-scan whole NSE candidates each cycle subject to provider/rate limits
- invalidate stale signals
- paper-track fills/outcomes
- update monitoring
- run lightweight learning/outcome processing
- maintain checkpoints so process can resume
- no live broker order placement
- graceful shutdown on timeout

## 18. COMPLETION / DEFINITION OF DONE
A roadmap item is COMPLETE only when:
- implementation exists;
- unit/integration tests exist as applicable;
- causal timestamp behavior is tested;
- leakage is tested where applicable;
- failure behavior is tested;
- provenance is recorded;
- downstream contract is integrated;
- documentation is updated;
- limitation is recorded;
- reproducible artifact exists.

A system-level release is COMPLETE only when:
- full regression is green;
- causal/leakage audits are green;
- OOS/walk-forward evidence exists for claimed models;
- paper evidence exists;
- risk gates are green;
- monitoring is green;
- live execution is still locked unless every separate release gate is explicitly passed.

## 19. CURRENT PROJECT ALIGNMENT
Preserve existing completed AUTO-00..20, Strategy S0..S28, Monitoring M01..M24, Self-Learning SL00..SL26, Execution safeguards, V1 whole-NSE workflow, and manual-review boundary. Extend rather than replace them.

## 20. SAFETY
This automation is for research, observation and paper trading.
No command, model confidence score, dashboard action, or automated scheduler may bypass Risk, Safety, or the human live-execution boundary.
