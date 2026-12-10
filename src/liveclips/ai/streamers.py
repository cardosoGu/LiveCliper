"""Cadastro de streamers: o contexto de cada canal entra nos prompts da IA."""
from __future__ import annotations

import re
from urllib.parse import urlparse

_NOT_A_CHANNEL = {"watch", "live", "shorts", "playlist", "results", "feed"}
_HOSTS = re.compile(r"^(www\.)?(youtube\.com|youtu\.be|twitch\.tv|kick\.com)/", re.IGNORECASE)


def channel_key(text: str) -> str:
    """Chave comparável de um canal: '@ElGato', 'youtube.com/@ElGato/live' e 'ElGato' viram
    'elgato'. Casa com o credit_hint do ingest (handle sem @, 'channel/UC…', login da Twitch)."""
    t = (text or "").strip()
    if not t:
        return ""
    if "://" in t or _HOSTS.match(t):
        parsed = urlparse(t if "://" in t else "https://" + t)
        segs = [s for s in parsed.path.split("/") if s]
        if not segs:
            return ""
        if segs[0].lower() == "channel" and len(segs) > 1:
            return f"channel/{segs[1]}".lower()
        if segs[0].lower() in _NOT_A_CHANNEL:
            return ""
        return segs[0].removeprefix("@").lower()
    return " ".join(t.removeprefix("@").lower().split())
