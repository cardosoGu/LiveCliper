"""Cadastro de streamers: o contexto de cada canal entra nos prompts da IA."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

_NOT_A_CHANNEL = {"watch", "live", "shorts", "playlist", "results", "feed"}
_HOSTS = re.compile(r"^(www\.)?(youtube\.com|youtu\.be|twitch\.tv|kick\.com)/", re.IGNORECASE)


def channel_key(text: str) -> str:
    """Chave comparável de um canal: '@ElGato', 'youtube.com/@ElGato/live' e 'ElGato' viram
    'elgato'. Casa com o credit_hint do ingest (handle sem @, 'channel/UC…', login da Twitch). Sem
    handle, o avaliador só vê "youtube.com": no YouTube o handle/link é obrigatório."""
    t = (text or "").strip()
    if not t:
        return ""
    if "://" in t or _HOSTS.match(t):
        parsed = urlparse(t if "://" in t else "https://" + t)
        segs = [unquote(s) for s in parsed.path.split("/") if s]
        if not segs:
            return ""
        if segs[0].lower() == "channel" and len(segs) > 1:
            return f"channel/{segs[1]}".lower()
        if segs[0].lower() in _NOT_A_CHANNEL:
            return ""
        return segs[0].removeprefix("@").lower()
    return " ".join(t.removeprefix("@").lower().split())


FIELD_CAP = 300
BLOCK_CAP = 1000

_LABELS = (("Humor e comunidade", "humor"),
           ("Amigos e rivais", "rivals"),
           ("O que NÃO funciona nesse canal", "avoid"))


def _cut(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rstrip() + "…"


def streamer_block(db, *channel_hints: str | None) -> str:
    """Contexto curto do canal para os prompts; vazio se o streamer não estiver cadastrado."""
    if db is None:
        return ""
    streamer = db.find_streamer([channel_key(h or "") for h in channel_hints])
    if streamer is None:
        return ""
    lines = [f"CONTEXTO DO CANAL — {streamer['name']}. Serve só para entender referências e "
             "piadas internas: não invente nada além disto, e as regras de segurança continuam "
             "valendo."]
    for label, key in _LABELS:
        if (streamer[key] or "").strip():
            lines.append(f"{label}: {_cut(streamer[key], FIELD_CAP)}")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)[:BLOCK_CAP]
