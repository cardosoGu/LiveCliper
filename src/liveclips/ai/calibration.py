"""Regra de acerto do conjunto rotulado: clipe "bom" tem que ser publicado; "ruim", não."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    arquivo: str
    esperado: str  # "bom" | "ruim"
    score: float
    safe: bool


def failures(results: list[Result], min_score: float) -> list[Result]:
    """Publicaria (seguro e nota >= mínimo) um "ruim", ou barraria um "bom"."""
    out = []
    for r in results:
        published = r.safe and r.score >= min_score
        if (r.esperado == "bom") != published:
            out.append(r)
    return out
