"""Canais do bot: criados, renomeados e movidos para as seções da lista declarativa.

Os IDs ficam lembrados na tabela kv."""
from __future__ import annotations

import logging

from ..core.db import DB
from .channel_spec import LAYOUT, SECTIONS

log = logging.getLogger(__name__)


def _find(guild, db: DB, spec, preset) -> object | None:
    wanted = (preset or {}).get(spec.key)
    if wanted and guild.get_channel(wanted) is not None:
        return guild.get_channel(wanted)
    for key in (spec.key, *spec.legacy):
        saved = db.kv_get(f"discord_channel:{key}")
        channel = guild.get_channel(int(saved)) if saved else None
        if channel is not None:
            return channel
    names = {spec.name, spec.key, *spec.legacy}
    return next((c for c in guild.text_channels if getattr(c, "name", None) in names), None)


async def ensure_channels(guild, db: DB, preset: dict[str, int] | None = None) -> dict:
    """Devolve {chave: canal}. Acha cada canal da lista (id do .env, id salvo, chave antiga
    ou nome), cria o que falta e garante nome, tópico e seção. O que não puder ser criado
    ou editado (sem permissão) é pulado sem perder os outros."""
    categories: dict[str, object] = {}

    async def category(section) -> object | None:
        if section.key in categories:
            return categories[section.key]
        cat = next((c for c in guild.categories if c.name == section.name), None)
        if cat is None:
            try:
                cat = await guild.create_category(section.name)
            except Exception as e:
                log.warning("não consegui criar a seção %s (%s)", section.name, e)
        categories[section.key] = cat
        return cat

    sections = {s.key: s for s in SECTIONS}
    found: dict = {}
    for spec in LAYOUT:
        channel = _find(guild, db, spec, preset)
        cat = await category(sections[spec.section])
        if channel is None:
            if cat is None:  # sem a seção não há onde criar o canal
                log.warning("canal #%s não criado: a seção não existe e não pude criá-la", spec.name)
                continue
            try:
                channel = await guild.create_text_channel(spec.name, category=cat,
                                                          topic=spec.topic or None)
            except Exception as e:
                log.warning("não consegui criar o canal #%s (%s); informe o ID no .env ou dê a "
                            "permissão 'Gerenciar canais' ao bot", spec.name, e)
                continue
        else:
            changes = {}
            if channel.name != spec.name:
                changes["name"] = spec.name
            if cat is not None and getattr(channel, "category", None) is not cat:
                changes["category"] = cat
            if spec.topic and getattr(channel, "topic", None) != spec.topic:
                changes["topic"] = spec.topic
            if changes:
                try:
                    await channel.edit(**changes)
                except Exception as e:
                    log.warning("canal #%s não ajustado (%s)", channel.name, e)
        db.kv_set(f"discord_channel:{spec.key}", str(channel.id))
        found[spec.key] = channel
    return found
