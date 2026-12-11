"""O gosto do admin: os últimos ✅ e ❌ (com o motivo, quando ele escreveu) viram exemplos
no prompt, para a IA calibrar a nota e a escolha dos assuntos."""
from __future__ import annotations

from ..core.db import DB
from .taste_profile import get_profile

SNIPPET = 160


def _snippet(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= SNIPPET else text[:SNIPPET].rstrip() + "…"


def _line(r: dict) -> str:
    score = f" (sua nota: {r['ai_score']:.1f})" if r.get("ai_score") is not None else ""
    out = f'- "{r["title"]}"{score}'
    if r.get("ai_reason"):
        out += f' — por que a IA gostou: "{_snippet(r["ai_reason"])}"'
    if r.get("note"):
        out += f' — motivo do admin: "{_snippet(r["note"])}"'
    if r.get("transcript"):
        out += f' — fala: "{_snippet(r["transcript"])}"'
    return out


def taste_block(db: DB | None, approved: int = 5, discarded: int = 8) -> str:
    if db is None:
        return ""
    profile = get_profile(db)
    if profile:  # com o perfil, os exemplos só ilustram a regra
        approved, discarded = min(approved, 3), min(discarded, 3)
    ok = db.recent_feedback("aprovado", approved)
    bad = db.recent_feedback("descartado", discarded)
    if not ok and not bad and not profile:
        return ""
    lines = []
    if profile:
        lines += ["PERFIL DE GOSTO DO ADMIN — padrão aprendido com o que ele aprova e descarta.",
                  "Procure clipes parecidos com o que ele aprova; baixe a nota dos parecidos com",
                  "o que ele descarta:", profile, ""]
    lines += ["GOSTO DO ADMIN — decisões recentes de quem aprova os cortes. Use para calibrar:",
             "pareceu com um descartado, baixe a nota (ou não escolha); pareceu com um aprovado, suba.",
             "Os motivos escritos pelo admin valem como regra."]
    if ok:
        lines += ["APROVADOS:", *(_line(r) for r in ok)]
    if bad:
        lines += ["DESCARTADOS:", *(_line(r) for r in bad)]
    return "\n".join(lines)
