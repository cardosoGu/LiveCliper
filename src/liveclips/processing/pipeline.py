"""Leva candidatos já preparados (corte + transcrição do sob demanda) de `detected` até
`awaiting_approval` (ou rejeitado) avaliando-os com a IA.

Aqui NÃO se baixa nem se renderiza: a IA avalia o vídeo original (e devolve onde está a
webcam), e o render final (tela dividida + título) só roda nos clipes aprovados.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from ..ai.evaluator import AIUnavailable, Evaluator
from ..ai.verdict import Verdict
from ..core.config import Settings
from ..core.db import DB
from ..core.models import Candidate, State
from ..control.embeds import fmt_duration
from ..control.runtime import RuntimeSettings
from ..core.timeutil import local_day, utcnow

log = logging.getLogger(__name__)


@dataclass
class Pipeline:
    db: DB
    cfg: Settings
    evaluator: Evaluator
    media_dir: Path
    now_fn: Callable = utcnow
    concurrency: int = 2
    ai_down: bool = False
    runtime: RuntimeSettings | None = None
    notice: Callable[[str, str, str], Awaitable[None]] | None = None
    _down_streak: int = 0
    _reported_down: bool = False
    _down_since: object = None
    _down_reason: str = ""

    def __post_init__(self) -> None:
        if self.runtime is None:
            self.runtime = RuntimeSettings(self.db, self.cfg)

    def next_delay(self) -> float:
        """Segundos até o próximo tick: 5 s normalmente; com a IA fora do ar (cota
        esgotada, sobrecarga) 1, 2, 4, 8 e no máximo 15 min, para não gastar a cota
        tentando de novo a cada minuto."""
        if not self.ai_down:
            self._down_streak = 0
            return 5
        self._down_streak += 1
        return min(60 * 2 ** (self._down_streak - 1), 900)

    def _evals_key(self) -> str:
        return f"ai_evals:{local_day(self.now_fn()).isoformat()}"

    def evals_today(self) -> int:
        return int(float(self.db.kv_get(self._evals_key(), "0") or 0))

    def min_score(self) -> float:
        return self.runtime.min_score()

    def budget_exhausted(self) -> bool:
        return self.evals_today() >= self.cfg.ai_daily_budget

    def _settle_orphans(self) -> None:
        """Parte 2+ DETECTED cuja Parte 1 já não está na fila (recorte órfão): herda a
        decisão da Parte 1 ou falha, para o pedido não ficar esperando para sempre."""
        for c in self.db.by_state(State.DETECTED, 500):
            if not (c.series_id and c.part and c.part > 1):
                continue
            first = next((x for x in self.db.series_parts(c.series_id) if x.part == 1), None)
            if first and first.state in (State.DETECTED, State.PROCESSING):
                continue
            if first and first.state in (State.REJECTED_AI, State.AWAITING_APPROVAL, State.RESERVE):
                c.ai_score = first.ai_score
                c.ai_json = self._part_json(first.ai_json, c.part)
                self._set(c, first.state, first.reason)
            else:
                self._set(c, State.FAILED, "a série já foi decidida sem esta parte")

    @staticmethod
    def _part_json(ai_json: str | None, n: int) -> str | None:
        if not ai_json:
            return ai_json
        v = Verdict.model_validate_json(ai_json)
        return v.model_copy(update={"title": v.series_recap or v.title}).model_dump_json()

    async def tick(self) -> int:
        self._settle_orphans()
        # partes 2+ de uma série esperam: quem decide é a Parte 1, com a série inteira
        live = [c for c in self.db.by_state(State.DETECTED, 500) if c.part in (None, 1)]
        budget = self.cfg.ai_daily_budget - self.evals_today()
        batch = live[:max(0, min(self.concurrency, budget))]
        for c in batch:
            self._set(c, State.PROCESSING)
        self.ai_down = False
        await asyncio.gather(*(self.process(c) for c in batch))
        await self._report_ai(len(batch))
        return len(batch)

    async def _report_ai(self, batch_size: int) -> None:
        """Avisa a queda e a volta da IA, uma vez cada. Tick sem nada para avaliar não
        prova que a IA voltou."""
        if self.notice is None:
            return
        try:
            if self.ai_down and not self._reported_down:
                self._reported_down, self._down_since = True, self.now_fn()
                waiting = len(self.db.by_state(State.DETECTED, 500))
                await self.notice("error", "🧠 IA fora do ar",
                                  f"{self._down_reason or 'sem resposta'}\n"
                                  f"{waiting} corte(s) esperando; tento de novo sozinho.")
            elif not self.ai_down and self._reported_down and batch_size:
                self._reported_down = False
                secs = (self.now_fn() - self._down_since).total_seconds()
                await self.notice("ok", "🧠 IA voltou",
                                  f"Ficou fora do ar por {fmt_duration(secs)}.")
        except Exception as e:
            log.warning("aviso da IA não enviado: %s", e)

    async def process(self, c: Candidate) -> None:
        group = [c]
        try:
            if c.series_id:
                parts = [c if x.id == c.id else x for x in self.db.series_parts(c.series_id)]
                group = [x for x in parts if x.state in (State.DETECTED, State.PROCESSING)]
            if c.series_id and len(parts) < (c.parts or 0):
                for x in group:
                    self._set(x, State.FAILED, "série incompleta")
                return
            if not all(x.raw_path and Path(x.raw_path).exists() and x.transcript is not None
                       for x in group):
                # o corte e a transcrição vêm do sob demanda; nunca baixar nada aqui
                for x in group:
                    self._set(x, State.FAILED, "trecho sumiu antes da avaliação")
                return
            meta = {"platform": c.platform, "channel": c.channel,
                    "channel_name": c.channel_name, "viewers": c.viewers,
                    "source": c.source, "language": None,
                    "transcript": " … ".join(x.transcript for x in group)}
            if c.series_id:
                meta["parts"] = c.parts
            verdict = await self.evaluator.evaluate(Path(c.raw_path), meta)
        except AIUnavailable as e:
            self.ai_down = True
            self._down_reason = str(e)[:200]
            self._set(c, State.DETECTED, "IA indisponível, aguardando")
            return
        except Exception as e:
            log.warning("candidato %s falhou: %s", c.id, e)
            for x in group:
                self._set(x, State.FAILED, str(e)[:500])
            return
        self.db.kv_incr_float(self._evals_key(), 1)
        if not verdict.safe:
            state, reason = State.REJECTED_AI, f"inseguro: {verdict.reason}"
        elif verdict.score < self.min_score():
            state, reason = State.REJECTED_AI, f"nota {verdict.score:.1f}: {verdict.reason}"
        else:
            # sob demanda: o job manda só os N melhores; o resto fica na reserva
            state = State.RESERVE if c.job_id is not None else State.AWAITING_APPROVAL
            reason = verdict.reason
        for x in group:
            fresh = self.db.get(x.id)
            if fresh is not None and fresh.state is State.DISCARDED:
                continue  # job cancelado durante a avaliação
            n = x.part or 1
            v = verdict if n == 1 else verdict.model_copy(
                update={"title": verdict.series_recap or verdict.title})
            x.ai_score = verdict.score
            x.ai_json = v.model_dump_json()
            self._set(x, state, reason)
        if state in (State.AWAITING_APPROVAL, State.RESERVE):
            log.info("aguardando aprovação: %s (%s, nota %.1f)",
                     c.clip_id, c.channel, verdict.score)

    def _set(self, c: Candidate, state: State, reason: str | None = None) -> None:
        c.state = state
        if reason is not None:
            c.reason = reason
        self.db.update(c)

    async def run(self) -> None:
        while True:
            await self.tick()
            await asyncio.sleep(self.next_delay())
