"""Lógica do painel de controle (avisos, comandos, botões), independente do Discord."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from pathlib import Path
from typing import Callable, Protocol

from ..core.config import Settings
from ..core.db import DB
from ..core.credits import credit_text
from ..core.models import State
from ..core.timeutil import local_day, local_midnight_utc, utcnow
from .embeds import EmbedData, notice as notice_embed, published_embed
from .runtime import PLATFORMS, RuntimeSettings

log = logging.getLogger(__name__)

HELP = "Comandos: /pause · /resume · /status · /min_score N · /plataforma nome on|off"
OUTBOX_MAX = 200
EMBED_TIMEOUT = 15


class Transport(Protocol):
    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> None: ...
    async def send_file(self, path: Path, text: str) -> None: ...
    async def send_embed(self, embed: EmbedData, channel: str = "alertas",
                         buttons: list[tuple[str, str]] | None = None) -> int | None: ...
    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons: list[tuple[str, str]] | None = None) -> None: ...


class LogTransport:
    """Usado quando o Discord não está configurado: só escreve no log."""

    async def send(self, text, buttons=None):
        log.info("[aviso] %s", text)

    async def send_file(self, path, text):
        log.info("[arquivo %s] %s", path, text)

    async def send_embed(self, embed, channel="alertas", buttons=None):
        log.info("[#%s] %s — %s", channel, embed.title, embed.description)
        return None

    async def edit_embed(self, channel, message_id, embed, buttons=None):
        log.info("[#%s] %s — %s", channel, embed.title,
                 " · ".join(f"{n}: {v}" for n, v, _ in embed.fields))


class Monitor:
    def __init__(self, db: DB, transport: Transport, publishers_by_name: dict, cfg: Settings,
                 runtime: RuntimeSettings | None = None,
                 now_fn=utcnow,
                 clock: Callable[[], float] = time.monotonic):
        self.db = db
        self.transport = transport
        self.publishers = publishers_by_name
        self.cfg = cfg
        self.runtime = runtime or RuntimeSettings(db, cfg)
        self.now_fn = now_fn
        self.clock = clock
        self._last_alert: dict[str, float] = {}
        # Avisos vão para uma fila drenada por `run_sender`: quem avisa (scheduler,
        # supervisor) nunca espera o Discord, mesmo se ele estiver fora do ar.
        self._outbox: asyncio.Queue[tuple] = asyncio.Queue(maxsize=OUTBOX_MAX)

    def _enqueue(self, item: tuple) -> None:
        if self._outbox.full():
            self._outbox.get_nowait()  # descarta o mais antigo
            log.warning("fila de avisos cheia: aviso mais antigo descartado")
        self._outbox.put_nowait(item)

    async def _deliver(self, item: tuple) -> None:
        kind = item[0]
        try:
            if kind == "file":
                _, path, text = item
                try:
                    await self.transport.send_file(Path(path), text)
                except Exception as e:
                    log.warning("falha ao enviar prévia: %s", e)
                    await self.transport.send(text + f"\n(prévia não enviada: {e})", None)
            elif kind == "embed":
                _, embed, channel, buttons = item
                await self.transport.send_embed(embed, channel, buttons)
            else:
                _, text, buttons = item
                await self.transport.send(text, buttons)
        except Exception as e:
            log.warning("falha ao enviar aviso: %s", e)

    async def run_sender(self) -> None:
        while True:
            await self._deliver(await self._outbox.get())

    async def flush(self) -> None:
        """Entrega tudo o que está na fila agora (testes e encerramento)."""
        while not self._outbox.empty():
            await self._deliver(self._outbox.get_nowait())

    async def _send(self, text: str, buttons=None) -> None:
        self._enqueue(("text", text, buttons))

    async def info(self, text: str) -> None:
        await self._send(text)

    async def notice(self, level: str, title: str, text: str, channel: str = "alertas",
                     buttons=None) -> None:
        """Aviso em embed colorido; o mesmo aviso não se repete em 10 minutos."""
        key = f"{channel}|{title}|{text}"
        now = self.clock()
        if now - self._last_alert.get(key, -1e9) < 600:
            return
        self._last_alert[key] = now
        self._enqueue(("embed", notice_embed(level, title, text), channel, buttons))

    async def alert(self, text: str) -> None:
        await self.notice("error", "⚠️ Alerta", text)

    async def post_embed(self, channel: str, embed: EmbedData, buttons=None) -> int | None:
        """Posta já e devolve o id da mensagem (None se falhar). Nunca lança."""
        try:
            return await asyncio.wait_for(
                self.transport.send_embed(embed, channel, buttons), EMBED_TIMEOUT)
        except Exception as e:
            log.warning("embed não enviado para #%s: %s", channel, e)
            return None

    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons=None) -> bool:
        try:
            await asyncio.wait_for(
                self.transport.edit_embed(channel, message_id, embed, buttons), EMBED_TIMEOUT)
            return True
        except Exception as e:
            log.warning("embed %s de #%s não editado: %s", message_id, channel, e)
            return False

    async def post_published(self, c, verdict, results, errors) -> None:
        if results and not errors and getattr(c, "record_message_id", None):
            return  # o registro no #aprovados já mostra os links e tem os botões
        embed = published_embed(c, verdict, results, errors,
                                credit_text(c.platform, c.channel))
        buttons = [("🗑️ Apagar post", f"del:{c.id}")] if results else None
        self._enqueue(("embed", embed, "alertas", buttons))

    def status_text(self) -> str:
        now = self.now_fn()
        day = local_day(now).isoformat()
        counts = self.db.counts_since(now - timedelta(hours=1))
        last_hour = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "nada"
        paused = self.runtime.paused()
        min_score = self.runtime.min_score()
        evals = int(float(self.db.kv_get(f"ai_evals:{day}", "0") or 0))
        return "\n".join([
            f"**Status:** {'⏸️ pausado' if paused else '▶️ ativo'}",
            f"Plataformas: {', '.join(p for p in PLATFORMS if self.runtime.platform_enabled(p)) or 'nenhuma ligada'}",
            f"Última hora: {last_hour}",
            f"Posts hoje: {self.db.publications_count_since(local_midnight_utc(now))}",
            f"Avaliações de IA hoje: {evals}/{self.cfg.ai_daily_budget}",
            f"Nota mínima: {min_score}",
        ])

    def handle_command(self, name: str, arg: str | None = None) -> str:
        name = name.lstrip("/").lower()
        arg = (arg or "").strip() or None
        if name == "pause":
            self.runtime.set_paused(True)
            return "⏸️ Publicações pausadas. Use /resume para retomar."
        if name == "resume":
            self.runtime.set_paused(False)
            return "▶️ Publicações retomadas."
        if name == "status":
            return self.status_text()
        if name == "min_score":
            try:
                value = float((arg or "").replace(",", "."))
            except ValueError:
                return "Uso: /min_score N (0 a 10)"
            if not 0 <= value <= 10:
                return "A nota precisa estar entre 0 e 10."
            self.runtime.set_min_score(value)
            return f"🎯 Nota mínima agora: {value}"
        if name == "plataforma":
            plat, _, state = (arg or "").lower().partition(" ")
            if plat not in PLATFORMS or state.strip() not in ("on", "off"):
                return f"Uso: /plataforma {'|'.join(PLATFORMS)} on|off"
            on = state.strip() == "on"
            self.runtime.set_platform(plat, on)
            return f"{'🟢' if on else '⚪'} {plat} {'ligado' if on else 'desligado'}."
        return HELP

    async def handle_action(self, custom_id: str) -> str:
        kind, _, value = custom_id.partition(":")
        if kind == "del" and value.isdigit():
            c = self.db.get(int(value))
            if c is None:
                return "Clipe não encontrado."
            msgs = []
            parts = (self.db.series_parts(c.series_id) if c.series_id else []) or [c]
            multi = len(parts) > 1
            for part in parts:  # a série toda: o 🗑️ vale para todas as partes
                tag = f"Parte {part.part}: " if multi else ""
                for pub in self.db.publications_for(part.id):
                    where = pub["url"] or pub["post_id"] or "(sem link)"
                    p = self.publishers.get(pub["platform"])
                    if p is not None and hasattr(p, "delete") and pub["post_id"]:
                        ok = await p.delete(pub["post_id"])
                        msgs.append(tag + f"{pub['platform']}: " + ("apagado ✅" if ok
                                    else f"falhou, apague manualmente: {where}"))
                    elif pub["platform"] != "dry_run":
                        msgs.append(tag + f"{pub['platform']}: apague manualmente: {where}")
                part.state = State.DELETED
                part.reason = "apagado pelo Discord"
                self.db.update(part)
            return "🗑️ " + ("\n".join(msgs) if msgs else "Marcado como apagado.")
        return "Ação desconhecida."
