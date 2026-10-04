"""U04 — point-in-time sector context; no sector inference."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from market.data.context.sector_mapping_io import load_sector_mappings_csv
from market.data.context.sector_membership import PointInTimeSectorMembershipProvider


@dataclass(frozen=True, slots=True)
class SectorCoverage:
    """Coverage of explicit PIT sector membership for one symbol set."""

    total: int
    mapped: int
    unavailable: int

    def __post_init__(self) -> None:
        if self.total < 0 or self.mapped < 0 or self.unavailable < 0:
            raise ValueError("sector coverage counts must be non-negative")
        if self.mapped + self.unavailable != self.total:
            raise ValueError("sector coverage counts must sum to total")

    @property
    def ratio(self) -> float:
        return self.mapped / self.total if self.total else 0.0


class SectorScanner:
    def __init__(
        self,
        mapping_path: str | Path = (
            "data/reference/nse/sector_membership/sector_membership.csv"
        ),
    ):
        self.mapping_path = Path(mapping_path)
        self.provider = PointInTimeSectorMembershipProvider(
            load_sector_mappings_csv(self.mapping_path)
        )

    def membership(self, symbols, as_of: date) -> dict[str, str | None]:
        """Resolve one deterministic sector context per symbol.

        Multiple valid index memberships are reduced by the existing explicit
        model-side priority policy in PointInTimeSectorMembershipProvider.
        Missing mappings remain None and are never inferred.
        """
        return {
            resolution.symbol: resolution.sector_index_symbol
            for resolution in self.provider.resolve_many(
                symbols=symbols,
                as_of=as_of,
                require_complete=False,
            )
        }

    def coverage(self, symbols, as_of: date) -> SectorCoverage:
        """Return explicit PIT sector coverage without changing membership."""
        membership = self.membership(symbols, as_of)
        total = len(membership)
        mapped = sum(value is not None for value in membership.values())
        return SectorCoverage(
            total=total,
            mapped=mapped,
            unavailable=total - mapped,
        )

    def strength(self, quotes, membership):
        groups = {}
        for q in quotes:
            sector = membership.get(q.symbol)
            if not sector:
                continue
            change = (
                q.net_change / q.prev_close
                if q.net_change is not None and q.prev_close
                else 0.0
            )
            groups.setdefault(sector, []).append(change)

        if not groups:
            return {}

        raw = {
            sector: (
                sum(values) / len(values),
                sum(value > 0 for value in values) / len(values),
                len(values),
            )
            for sector, values in groups.items()
        }
        ordered = sorted(
            raw,
            key=lambda sector: (
                raw[sector][0],
                raw[sector][1],
                raw[sector][2],
            ),
            reverse=True,
        )
        n = len(ordered)
        return {
            sector: 1.0 - (i / max(n - 1, 1)) if n > 1 else 1.0
            for i, sector in enumerate(ordered)
        }
