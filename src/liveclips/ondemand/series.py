"""Assunto longo vira série: no máximo 2 partes cortadas em fim de frase."""
from __future__ import annotations

from .snap import sentence_ends, sentence_starts

SINGLE_MAX = 60.0
PART_MIN = 25.0
PART_MAX = 58.0
SERIES_MAX = 116.0  # 2 × PART_MAX


def _next_start(starts: list[float], t: float) -> float | None:
    return next((s for s in starts if s >= t - 1e-6), None)


def split_parts(words, start, end):
    if end - start <= SINGLE_MAX:
        return [(start, end)]
    starts, ends = sentence_starts(words), sentence_ends(words)
    cuts = [e for e in ends if start < e < end]
    options = []
    for c1 in cuts:
        s2 = _next_start(starts, c1)
        if s2 is not None:
            options.append([(start, c1), (s2, end)])
    valid = [o for o in options if all(PART_MIN <= b - a <= PART_MAX for a, b in o)]
    best = min(valid, key=lambda o: max(b - a for a, b in o) - min(b - a for a, b in o)) if valid else None
    return [(round(a, 2), round(b, 2)) for a, b in best] if best else None
