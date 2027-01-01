"""Market data package for Stock_Bot Phase 1 lossless capture, decode, and replay.

Guarantees:
- Strictly read-only market-data operations; never imports ``execution/`` or
  broker order submission endpoints.
- Preserves immutable raw capture files separately from deterministic decode
  outputs.
"""
