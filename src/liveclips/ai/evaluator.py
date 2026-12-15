"""Orquestra a avaliação em vídeo pelo Gemini (tenta cada modelo com cada chave)."""
from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import Awaitable, Callable

from ..core.config import Settings
from ..core.db import DB
from .gemini import gemini_evaluate
from .prompt import build_prompt
from .streamers import streamer_block
from .taste import taste_block, titles_block
from .verdict import Verdict, parse_verdict

log = logging.getLogger(__name__)

GeminiFn = Callable[[Path, str], Awaitable[str]]


class AIUnavailable(Exception):
    """A IA não respondeu (cota, rede, sem chave): vale tentar de novo mais tarde."""


class AIBadAnswer(Exception):
    """A IA respondeu, mas fora do formato pedido: repetir a mesma pergunta daria o mesmo
    erro, então não é caso de esperar a IA voltar."""


class Evaluator:
    def __init__(self, cfg: Settings, db: DB, gemini_fn: GeminiFn | None = None):
        self.cfg = cfg
        self.db = db
        self.gemini_fn = gemini_fn or partial(gemini_evaluate, cfg)

    async def evaluate(self, video_path: Path, meta: dict) -> Verdict:
        if not (self.cfg.gemini_api_keys or self.cfg.gemini_api_key):
            raise AIUnavailable("nenhuma chave do Gemini configurada")
        # o crédito (channel) pode ser só "youtube.com"; o nome do canal ainda acha o cadastro
        context = streamer_block(self.db, meta.get("channel"), meta.get("channel_name"))
        blocks = (taste_block(self.db), titles_block(self.db, meta.get("channel")))
        prompt = build_prompt(meta, "\n\n".join(b for b in blocks if b), context)
        try:
            raw = await self.gemini_fn(video_path, prompt)
        except Exception as e:  # cota, rede, sobrecarga: vale tentar de novo mais tarde
            log.warning("Gemini falhou: %s", e)
            raise AIUnavailable(str(e)[:200]) from e
        # Resposta inválida (VerdictError) não é falta de IA: tentar de novo o mesmo
        # clipe daria o mesmo erro e travaria a fila; sobe para o pipeline marcá-lo failed.
        return parse_verdict(raw)
