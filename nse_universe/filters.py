"""U02 — deterministic static tradability filter."""
from __future__ import annotations
from dataclasses import dataclass
from .models import EquityInstrument

@dataclass(frozen=True, slots=True)
class TradabilityPolicy:
    allowed_security_types: tuple[str,...]=("NORMAL","SME","BE","BL")
    exclude_symbols: tuple[str,...]=()
    min_price: float=5.0
    def accepts(self, instrument: EquityInstrument)->bool:
        return (instrument.exchange=="NSE" and instrument.segment=="NSE_EQ" and instrument.instrument_type=="EQ" and instrument.security_type in self.allowed_security_types and instrument.symbol not in {x.upper() for x in self.exclude_symbols})

def filter_instruments(instruments, policy: TradabilityPolicy|None=None)->tuple[EquityInstrument,...]:
    policy=policy or TradabilityPolicy()
    return tuple(x for x in instruments if policy.accepts(x))
