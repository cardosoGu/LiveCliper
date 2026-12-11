"""Perfil de gosto: o Gemini resume as decisões ✅/❌ do admin em regras curtas, que entram
no prompt do avaliador e da escolha de momentos (ver docs/superpowers/specs/
2026-12-11-perfil-de-gosto-design.md)."""
from __future__ import annotations

import logging

from pydantic import BaseModel

from ..core.db import DB

log = logging.getLogger(__name__)

PROFILE_KEY = "taste_profile"
PROFILE_AT_KEY = "taste_profile_at"  # id da última decisão considerada no perfil
EVERY = 3          # decisões novas para atualizar
MIN_APPROVED = 3   # aprovações para o perfil existir
MAX_CHARS = 1500
SNIPPET = 220


class ProfileAnswer(BaseModel):
    perfil: str


def get_profile(db: DB | None) -> str:
    return (db.kv_get(PROFILE_KEY, "") or "").strip() if db else ""


def set_profile(db: DB, text: str) -> None:
    """Texto escrito pelo admin: vira o perfil e o ponto de partida da próxima atualização."""
    db.kv_set(PROFILE_KEY, text.strip()[:MAX_CHARS])
    db.kv_set(PROFILE_AT_KEY, str(db.last_feedback_id()))


def _snip(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= SNIPPET else text[:SNIPPET].rstrip() + "…"


def _row(r: dict) -> str:
    out = f'- "{r["title"]}"'
    if r.get("ai_score") is not None:
        out += f" (nota da IA {r['ai_score']:.1f})"
    if r.get("ai_reason"):
        out += f' — por que a IA gostou: "{_snip(r["ai_reason"])}"'
    if r.get("note"):
        out += f' — motivo do admin: "{_snip(r["note"])}"'
    if r.get("transcript"):
        out += f' — fala: "{_snip(r["transcript"])}"'
    return out


PROMPT = """Você analisa o gosto de quem aprova cortes de lives para Shorts/Reels/TikTok.
Abaixo estão decisões do admin: APROVADOS (ele postou) e DESCARTADOS (ele recusou).
Escreva o PERFIL DE GOSTO dele: regras curtas e genéricas que ajudem a achar clipes parecidos
com os aprovados e a evitar os parecidos com os descartados.

Regras:
- No máximo 150 palavras, em português, em duas partes: "APROVA:" e "DESCARTA:".
- Descreva o padrão da situação (o que acontece, quem reage, qual o gatilho), não o clipe em si.
- Não cite nomes de pessoas nem de canais. Use "o streamer", "a IA", "o chat".
- Só afirme o que se repete ou o que o admin escreveu como motivo. Com poucos exemplos,
  seja cauteloso e não invente regra.
- Se houver um perfil atual, ele pode ter sido corrigido pelo admin: mantenha o que as
  decisões não contradizem e atualize o resto.

PERFIL ATUAL:
{current}

APROVADOS:
{approved}

DESCARTADOS:
{discarded}
"""


def build_profile_prompt(rows: list[dict], current: str) -> str:
    ok = [_row(r) for r in rows if r["decision"] == "aprovado"]
    bad = [_row(r) for r in rows if r["decision"] == "descartado"]
    return PROMPT.format(current=current or "(nenhum ainda)",
                         approved="\n".join(ok) or "(nenhum)",
                         discarded="\n".join(bad) or "(nenhum)")


async def refresh_profile(cfg, db: DB, ask=None) -> bool:
    """Atualiza o perfil se há decisões novas o bastante. Nunca levanta: falha mantém o perfil
    antigo. Devolve True se gravou um perfil novo."""
    try:
        if ask is None:
            from .text import ask_json  # import tardio: text -> evaluator -> taste -> aqui
            ask = ask_json
        approved, _ = db.feedback_counts()
        if approved < MIN_APPROVED:
            return False
        last = db.last_feedback_id()
        seen = int(db.kv_get(PROFILE_AT_KEY, "0") or 0)
        if db.conn.execute("SELECT COUNT(*) FROM feedback WHERE id > ?",
                           (seen,)).fetchone()[0] < EVERY:
            return False
        prompt = build_profile_prompt(db.latest_feedback(), get_profile(db))
        answer = await ask(cfg, prompt, ProfileAnswer, db=db)
        text = (answer.perfil or "").strip()
        if not text:
            return False
        db.kv_set(PROFILE_KEY, text[:MAX_CHARS])
        db.kv_set(PROFILE_AT_KEY, str(last))
        return True
    except Exception as e:  # aprender nunca pode derrubar nada
        log.warning("atualizar o perfil de gosto falhou: %s", str(e)[:200])
        return False
