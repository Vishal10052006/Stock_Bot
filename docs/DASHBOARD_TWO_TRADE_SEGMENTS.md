# V1 Dashboard — Two Trade-Selection Segments

## Segment 1 — NSE TOP TRADE

Source: U01-U05 whole-NSE scanner.

Purpose: answer **which NSE stocks are currently the strongest market-level candidates to trade?**

Display convention:
- `BUY` = scanner direction is LONG.
- `SELL` = scanner direction is SHORT/negative momentum.
- Score = U05 opportunity score.

This segment is a broad-market screen. It is not the final STOCK_BOT trade authorization.

## Segment 2 — STOCK_BOT ANALYSIS

Source: completed canonical V1 analysis for the selected NSE candidates.

Pipeline:
`Research -> Market/Sector -> Prediction -> Strategy -> Risk -> V1 Signal`

Display convention:
- `BUY` = canonical V1 BUY.
- `SHORT` = canonical V1 SELL displayed as the user's short-side terminology.
- `WAIT` = no actionable canonical setup.

Confidence is the canonical V1 signal confidence. Entry, stop-loss, target and R:R remain the canonical V1 values.

## Selection behavior

Clicking a Segment-1 stock selects that symbol. The main desk then shows the full Segment-2 analysis when the runtime has produced a canonical signal. Until then, the dashboard explicitly shows that full analysis is waiting; it does not fabricate a signal.

Clicking a Segment-2 stock selects its canonical V1 signal and enables ACCEPT/REJECT only when that signal exists and remains valid.

## Execution boundary

Neither segment submits broker orders. Segment 1 discovers opportunities. Segment 2 performs the complete STOCK_BOT analysis and presents the human-review decision. Manual execution remains the V1 authority.
