"""Cartão do job no #jobs: posta no início, edita a cada etapa e fecha com uma mensagem nova."""
from __future__ import annotations

import logging
import time

from ..core.db import DB
from ..core.models import State
from ..core.timeutil import utcnow
from .embeds import job_card

log = logging.getLogger(__name__)

RESERVE_JOB_PREFIX = "job:reserve:"
MIN_EDIT_GAP_S = 3.0  # o Discord limita edições; o fim nunca é cortado


def reserve_units(db: DB, job_id: int) -> int:
    return len({c.series_id or c.id for c in db.job_candidates(job_id)
                if c.state is State.RESERVE})


class JobLogNotifier:
    """Implementa o `JobNotifier` do runner sob demanda sobre o `Monitor`."""

    def __init__(self, db: DB, monitor, now_fn=utcnow, clock=time.monotonic):
        self.db = db
        self.monitor = monitor
        self.now_fn = now_fn
        self.clock = clock
        self._last: dict[int, tuple[str, str, float]] = {}

    async def _card(self, job: dict, state: str, stage: str, result: str = "",
                    buttons=None, force: bool = False) -> None:
        last = self._last.get(job["id"])
        if not force and last is not None and last[0] == stage:
            return  # texto idêntico
        fresh = self.db.get_job(job["id"]) or job
        step = fresh.get("step") or ""
        if (not force and last is not None and fresh.get("state") == "running"
                and step == last[1] and self.clock() - last[2] < MIN_EDIT_GAP_S):
            return  # o limite de frequência só vale para a mesma etapa
        embed = job_card(fresh, state, stage, self.now_fn(), result)
        mid = fresh.get("log_message_id")
        if not (mid and await self.monitor.edit_embed("jobs", mid, embed, buttons)):
            new = await self.monitor.post_embed("jobs", embed, buttons)
            if new:
                self.db.update_job(job["id"], log_message_id=new)
        self._last[job["id"]] = (stage, step, self.clock())

    async def progress(self, job, text):
        await self._card(job, "running", text)

    async def finished(self, job, ok, text):
        try:
            reserve = reserve_units(self.db, job["id"]) if ok else 0
        except Exception as e:  # falha de banco não pode sumir com o cartão final
            log.warning("reserva do job %s não contada: %s", job.get("id"), e)
            reserve = 0
        buttons = ([(f"📦 Ver reserva ({reserve})", f"{RESERVE_JOB_PREFIX}{job['id']}")]
                   if reserve else None)
        try:
            await self._card(job, "done" if ok else "failed", "concluído" if ok else "falhou",
                             text, buttons, force=True)
        except Exception as e:  # o aviso (e o alerta vermelho) abaixo não podem depender do cartão
            log.warning("cartão final do job %s não atualizado: %s", job.get("id"), e)
        name = job.get("title") or job["url"]
        head = f"{'✅' if ok else '❌'} Job #{job['id']}: {name}"
        await self.monitor.notice("ok" if ok else "error", head, text, channel="jobs")
        if not ok:
            await self.monitor.notice("error", f"❌ Job #{job['id']} falhou",
                                      f"{name}\n{text}", channel="alertas")
        self._last.pop(job["id"], None)

    async def cancelled(self, job):
        try:
            await self._card(job, "cancelled", "cancelado", force=True)
        except Exception as e:
            log.warning("cartão de cancelamento do job %s não atualizado: %s", job.get("id"), e)
        name = job.get("title") or job["url"]
        await self.monitor.notice("off", f"🛑 Job #{job['id']} cancelado: {name}",
                                  "O admin cancelou este job.", channel="jobs")
        self._last.pop(job["id"], None)


class CompositeJobNotifier:
    """Repassa cada evento a vários notificadores; um que falha não derruba os outros."""

    def __init__(self, *notifiers):
        self.notifiers = notifiers

    async def _all(self, name: str, *args) -> None:
        for n in self.notifiers:
            try:
                await getattr(n, name)(*args)
            except Exception as e:
                log.warning("notificador %s.%s falhou: %s", type(n).__name__, name, e)

    async def progress(self, job, text):
        await self._all("progress", job, text)

    async def finished(self, job, ok, text):
        await self._all("finished", job, ok, text)

    async def cancelled(self, job):
        await self._all("cancelled", job)
