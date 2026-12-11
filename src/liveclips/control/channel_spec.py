"""Layout do servidor, declarativo: para ter um canal novo basta acrescentar uma linha."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    key: str
    name: str


@dataclass(frozen=True)
class ChannelSpec:
    key: str  # chave interna (kv, config, código)
    name: str  # nome no Discord
    section: str
    topic: str = ""
    legacy: tuple[str, ...] = ()  # chaves antigas no kv


SECTIONS = (Section("controle", "🎛️ CONTROLE"), Section("clipes", "🎬 CLIPES"),
            Section("registros", "📋 REGISTROS"))

LAYOUT = (
    ChannelSpec("painel", "painel", "controle", "Controle do Live Clips"),
    ChannelSpec("streamers", "streamers", "controle", "Streamers cadastrados"),
    ChannelSpec("gerar-clipes", "gerar-clipes", "clipes", "Cole aqui o link de uma live"),
    ChannelSpec("para-aprovar", "para-aprovar", "clipes", "Clipes esperando sua decisão",
                legacy=("aprovação",)),
    ChannelSpec("aprovados", "aprovados", "clipes", "Histórico dos clipes aprovados"),
    ChannelSpec("reprovados", "reprovados", "clipes", "Clipes reprovados, com o motivo"),
    ChannelSpec("jobs", "jobs", "registros", "Um cartão por job"),
    ChannelSpec("alertas", "alertas", "registros", "Problemas e avisos do sistema",
                legacy=("logs",)),
)
CHANNEL_KEYS = tuple(c.key for c in LAYOUT)
