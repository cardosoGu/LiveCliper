"""Cadastro de streamers: o contexto de cada canal entra nos prompts da IA."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

_NOT_A_CHANNEL = {"watch", "live", "shorts", "playlist", "results", "feed", "videos", "clip"}
_HOSTS = re.compile(r"^((www|m)\.)?(youtube\.com|youtu\.be|twitch\.tv|kick\.com)/", re.IGNORECASE)


def channel_key(text: str) -> str:
    """Chave comparável de um canal: '@ElGato', 'youtube.com/@ElGato/live' e 'ElGato' viram
    'elgato'. Casa com o credit_hint do ingest (handle sem @, 'channel/UC…', login da Twitch). Sem
    handle, o avaliador só vê "youtube.com": no YouTube o handle/link é obrigatório."""
    t = (text or "").strip()
    if not t:
        return ""
    if "://" in t or _HOSTS.match(t):
        parsed = urlparse(t if "://" in t else "https://" + t)
        if parsed.netloc.lower().removeprefix("www.") == "youtu.be":
            return ""  # youtu.be/<id> é um vídeo, não um canal
        segs = [unquote(s) for s in parsed.path.split("/") if s]
        if not segs:
            return ""
        first = segs[0].lower()
        if first == "channel":
            return f"channel/{segs[1]}".lower() if len(segs) > 1 else ""
        if first in ("c", "user"):  # youtube.com/c/Nome e /user/Nome
            return segs[1].removeprefix("@").lower() if len(segs) > 1 else ""
        if first in _NOT_A_CHANNEL:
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


def find_registered(db, keys: list[str]) -> dict | None:
    """O streamer cujo handle OU nome (como chave) bate com alguma das chaves. O nome não é
    guardado junto dos handles: renomear não deixa chave velha e vírgula no nome não quebra nada."""
    wanted = {k for k in keys if k}
    if not wanted:
        return None
    for s in db.list_streamers():  # poucos cadastros: comparar em Python basta
        own = {k for k in s["handles"].split("\n") if k} | {channel_key(s["name"])}
        if wanted & own:
            return s
    return None


def streamer_block(db, *channel_hints: str | None) -> str:
    """Contexto curto do canal para os prompts; vazio se o streamer não estiver cadastrado."""
    if db is None:
        return ""
    streamer = find_registered(db, [channel_key(h or "") for h in channel_hints])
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
