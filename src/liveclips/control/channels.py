"""Canais do bot: os informados por ID no .env, ou criados na categoria "Live Clips".

Os IDs ficam lembrados na tabela kv."""
from __future__ import annotations

import logging

from ..core.db import DB

log = logging.getLogger(__name__)

CATEGORY = "Live Clips"
CHANNELS = ("painel", "gerar-clipes", "aprovação", "streamers", "jobs", "alertas")
LEGACY_KEYS = {"alertas": "logs"}  # o antigo #logs vira #alertas (mesmo canal)


async def ensure_channels(guild, db: DB, preset: dict[str, int] | None = None) -> dict:
    """Devolve {nome: canal}. Usa os IDs de `preset` (vindos do .env) quando existem no
    servidor; o que faltar é criado (inclusive se alguém apagou um canal)."""
    found: dict = {}
    category = None
    for new, old in LEGACY_KEYS.items():
        old_id = db.kv_get(f"discord_channel:{old}")
        if old_id and not db.kv_get(f"discord_channel:{new}"):
            db.kv_set(f"discord_channel:{new}", old_id)
    for name in CHANNELS:
        key = f"discord_channel:{name}"
        wanted = (preset or {}).get(name)
        if wanted and guild.get_channel(wanted) is not None:
            db.kv_set(key, str(wanted))
        saved = db.kv_get(key)
        channel = guild.get_channel(int(saved)) if saved else None
        if channel is None:
            try:
                if category is None:
                    category = next((c for c in guild.categories if c.name == CATEGORY), None) \
                        or await guild.create_category(CATEGORY)
                channel = await guild.create_text_channel(name, category=category)
            except Exception as e:  # sem "Gerenciar canais": os que já existem não podem se perder
                log.warning("não consegui criar o canal #%s (%s); informe o ID no .env ou dê a "
                            "permissão 'Gerenciar canais' ao bot", name, e)
                continue
            db.kv_set(key, str(channel.id))
        found[name] = channel
    return found
