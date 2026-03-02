"""Versioned retrieval ranking weights (N512/HC5).

Explicit, auditable weight struct for hybrid channel scoring.
Version bump required when any weight changes (auditability mandate HC5).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

# Bump when any weight changes; tracked in learnings for auditability.
RANKING_VERSION: str = "v1"


@dataclass(frozen=True, slots=True)
class RankWeights:
    """Channel weights for hybrid score fusion (N512/HC5).

    w_lex   : lexical FTS channel (ts_rank_cd)
    w_sem   : semantic cosine channel (HNSW <=> distance)
    w_time  : temporal recency bias (valid_range lower bound proximity)
    w_struct: structural graph signal (edge-count or in-degree of fact_rel)
    version : immutable label; must match RANKING_VERSION at construction time.
    """

    w_lex: float
    w_sem: float
    w_time: float
    w_struct: float
    version: str = RANKING_VERSION

    def as_debug(self) -> dict[str, object]:
        """Return weight map with version for logging/tracing (N512 debug output)."""
        return {
            "version": self.version,
            "w_lex": self.w_lex,
            "w_sem": self.w_sem,
            "w_time": self.w_time,
            "w_struct": self.w_struct,
        }


@dataclass(frozen=True, slots=True)
class ChannelBreakdown:
    """Per-hit weighted channel contribution map."""

    lex: float = 0.0
    sem: float = 0.0
    time: float = 0.0
    struct: float = 0.0

    @property
    def total(self) -> float:
        return self.lex + self.sem + self.time + self.struct

    def as_dict(self) -> dict[str, float]:
        return {
            "lex": self.lex,
            "sem": self.sem,
            "time": self.time,
            "struct": self.struct,
        }


@dataclass(frozen=True, slots=True)
class HybridHit:
    """Ranked fact row with cursor sort key and channel contributions."""

    fact_id: UUID
    score: float
    upper_ts: float | None
    channels: ChannelBreakdown


# Default weights for v1; override per-request by constructing a new instance.
DEFAULT_WEIGHTS: RankWeights = RankWeights(
    w_lex=0.30,
    w_sem=0.50,
    w_time=0.10,
    w_struct=0.10,
)
