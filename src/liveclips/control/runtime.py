"""Configurações que o admin muda pelo Discord, guardadas na tabela kv.

O .env só dá o valor inicial: depois que o admin muda algo, vale o que está no banco
(sobrevive a reinícios).
"""
from __future__ import annotations

from ..core.config import Settings
from ..core.db import DB

PLATFORMS = ("instagram", "youtube", "tiktok")


class RuntimeSettings:
    def __init__(self, db: DB, cfg: Settings):
        self.db = db
        self.cfg = cfg

    # quantos clipes de cada live vão para a aprovação (o resto fica na reserva)
    def top_n(self) -> int:
        return int(float(self.db.kv_get("top_n", str(self.cfg.ai_top_n))))

    def set_top_n(self, value: int) -> None:
        if not 1 <= int(value) <= 20:
            raise ValueError("o número de clipes por live precisa estar entre 1 e 20")
        self.db.kv_set("top_n", str(int(value)))

    # nota mínima da IA (mesma chave que o /min_score da V1 usava)
    def min_score(self) -> float:
        return float(self.db.kv_get("min_score", str(self.cfg.ai_min_score)))

    def set_min_score(self, value: float) -> None:
        if not 0 <= value <= 10:
            raise ValueError("a nota precisa estar entre 0 e 10")
        self.db.kv_set("min_score", str(float(value)))

    # pausa geral das publicações (mesma chave do /pause da V1)
    def paused(self) -> bool:
        return self.db.kv_get("paused") == "1"

    def set_paused(self, on: bool) -> None:
        self.db.kv_set("paused", "1" if on else "0")

    # liga/desliga por plataforma (substitui o DRY_RUN)
    def platform_enabled(self, name: str) -> bool:
        default = "0" if self.cfg.dry_run else "1"
        return self.db.kv_get(f"panel:platform:{name}", default) == "1"

    def set_platform(self, name: str, on: bool) -> None:
        if name not in PLATFORMS:
            raise ValueError(f"plataforma desconhecida: {name}")
        self.db.kv_set(f"panel:platform:{name}", "1" if on else "0")
