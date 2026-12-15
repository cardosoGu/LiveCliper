"""Embeds neutros (sem Discord): título, descrição, cor, campos, rodapé e link.

O transporte do Discord converte `EmbedData` em `discord.Embed`; aqui só há dados."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..core.timeutil import parse_iso
from .schedule import fmt_local

BLUE, GREEN, RED, YELLOW, GRAY = 0x3498DB, 0x2ECC71, 0xE74C3C, 0xF1C40F, 0x95A5A6
LEVEL_COLOR = {"info": BLUE, "ok": GREEN, "error": RED, "warn": YELLOW, "off": GRAY}
JOB_COLOR = {"running": BLUE, "done": GREEN, "failed": RED, "cancelled": GRAY}
LABEL = {"instagram": "Reels", "youtube": "Shorts", "tiktok": "TikTok"}

Field = tuple[str, str, bool]


@dataclass(frozen=True)
class EmbedData:
    title: str
    description: str = ""
    color: int = BLUE
    fields: tuple[Field, ...] = ()
    footer: str = ""
    url: str = ""


def fmt_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {sec:02d} s"
    return f"{sec} s"


def notice(level: str, title: str, text: str) -> EmbedData:
    return EmbedData(title=title[:256], description=text[:4000],
                     color=LEVEL_COLOR.get(level, BLUE))


def job_card(job: dict, state: str, stage: str, now: datetime, result: str = "") -> EmbedData:
    start = parse_iso(job["created_at"])
    fields: list[Field] = [
        ("Etapa", (stage or "—")[:1000], True),
        ("Início", f"<t:{int(start.timestamp())}:t>", True),
        ("Duração", fmt_duration((now - start).total_seconds()), True),
    ]
    if result:
        fields.append(("Resultado", result[:1000], False))
    return EmbedData(title=(job.get("title") or job["url"])[:256], color=JOB_COLOR[state],
                     fields=tuple(fields), footer=f"job #{job['id']}", url=job["url"])


def thread_status(job_id: int, text: str) -> EmbedData:
    return EmbedData(title=f"Cortes #{job_id}", description=text[:4000], color=BLUE,
                     footer=f"job #{job_id}")


def published_embed(c, verdict, results, errors, credit: str) -> EmbedData:
    if not results:
        color, title = RED, "❌ Falhou ao publicar"
    elif errors:
        color, title = YELLOW, "⚠️ Publicado em parte"
    else:
        color, title = GREEN, "✅ Publicado"
    fields: list[Field] = []
    if results:
        fields.append(("Nota", f"{c.ai_score:.1f}" if c.ai_score is not None else "—", True))
    for r in results:
        label = LABEL.get(r.platform, r.platform)
        if r.url:
            value = f"[abrir]({r.url})\n{r.url}"
        elif r.scheduled_at is not None:
            value = f"🕒 agendado para {fmt_local(r.scheduled_at)}"
        elif r.post_id.startswith("zernio:"):
            value = "✅ enviado pelo Zernio (o link aparece no perfil)"
        elif r.platform == "tiktok":
            value = "📥 na caixa de entrada do app"
        else:
            value = "🔒 enviado (privado)"
        fields.append((label, value[:1000], True))
    if errors:
        fields.append(("Falhas", "; ".join(errors)[:1000], False))
    return EmbedData(title=title, description=verdict.title if results else "",
                     color=color, fields=tuple(fields), footer=credit)


def _record_footer(c, verdict) -> str:
    score = f"nota {c.ai_score:.1f}" if c.ai_score is not None else f"nota {verdict.score:.1f}"
    return f"{score} · clipe #{c.id}"


def approved_record(c, verdict, lines: list[str], origin: str, failures: str = "",
                    scheduled: str = "") -> EmbedData:
    waiting = f"🕒 agendado para {scheduled}" if scheduled else "na fila de publicação"
    color = YELLOW if failures else GREEN if lines else BLUE
    fields: list[Field] = [
        ("Publicação", "\n".join(lines)[:1000] if lines else waiting, False),
        ("Legenda", (verdict.caption or "—")[:1000], False),
        ("Origem", origin[:1000], False),
    ]
    if failures:
        fields.append(("Falhas", failures[:1000], False))
    return EmbedData(title=f"✅ {verdict.title}"[:256], color=color, fields=tuple(fields),
                     footer=_record_footer(c, verdict), url=c.clip_url or "")


def rejected_record(c, verdict, reason: str, origin: str) -> EmbedData:
    return EmbedData(title=f"❌ {verdict.title}"[:256], color=RED, fields=(
        ("Motivo", (reason or "sem motivo informado")[:1000], False),
        ("Origem", origin[:1000], False)), footer=_record_footer(c, verdict),
        url=c.clip_url or "")


def panel_embed(paused: bool, platforms_on: list[str], min_score: float, top_n: int,
                extra: list[tuple[str, str]]) -> EmbedData:
    fields: list[Field] = [
        ("Publicação", "⏸️ pausada" if paused else "▶️ ativa", True),
        ("Plataformas", ", ".join(platforms_on) or "nenhuma", True),
        ("Nota mínima", f"{min_score:g}", True),
        ("Clipes por live", str(top_n), True),
    ]
    fields += [(name, value[:1000] or "—", False) for name, value in extra]
    return EmbedData(title="🎛️ Painel Live Clips", color=YELLOW if paused else GREEN,
                     fields=tuple(fields))
