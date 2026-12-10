"""Cadastro de streamers pelo Discord: a lógica, sem depender do bot."""
from __future__ import annotations

from ..ai.streamers import channel_key
from ..core.db import DB

LIMITS = {"name": 80, "humor": 600, "rivals": 400, "avoid": 400}


class StreamerDesk:
    def __init__(self, db: DB):
        self.db = db

    @staticmethod
    def keys_from(name: str, handles_text: str) -> list[str]:
        """Uma chave por linha (ou separada por vírgula); o próprio nome também vale, para
        casar quando o vídeo não traz handle."""
        keys: list[str] = []
        for line in (handles_text or "").replace(",", "\n").splitlines():
            k = channel_key(line)
            if k and k not in keys:
                keys.append(k)
        own = channel_key(name)
        if own and own not in keys:
            keys.append(own)
        return keys

    def handles_text(self, streamer: dict) -> str:
        """O que aparece no formulário de edição (sem a chave do nome, que é automática)."""
        own = channel_key(streamer["name"])
        return "\n".join(k for k in streamer["handles"].split("\n") if k and k != own)

    def save(self, name: str, handles_text: str, humor: str, rivals: str, avoid: str,
             streamer_id: int | None = None) -> str:
        name = " ".join((name or "").split())
        if not name:
            return "O nome não pode ficar vazio."
        keys = self.keys_from(name, handles_text)
        for other in self.db.list_streamers():
            if other["id"] != streamer_id and set(keys) & set(other["handles"].split("\n")):
                return f"Esse canal já está cadastrado em \"{other['name']}\"."
        fields = dict(name=name[:LIMITS["name"]], handles="\n".join(keys),
                      humor=(humor or "").strip()[:LIMITS["humor"]],
                      rivals=(rivals or "").strip()[:LIMITS["rivals"]],
                      avoid=(avoid or "").strip()[:LIMITS["avoid"]])
        if streamer_id is None:
            self.db.add_streamer(**fields)
            return f"✅ {name} cadastrado."
        if self.db.get_streamer(streamer_id) is None:
            return "Esse streamer não existe mais."
        self.db.update_streamer(streamer_id, **fields)
        return f"✅ {name} atualizado."

    def remove(self, streamer_id: int) -> str:
        s = self.db.get_streamer(streamer_id)
        if s is None:
            return "Esse streamer não existe mais."
        self.db.delete_streamer(streamer_id)
        return f"🗑️ {s['name']} removido."

    def list_text(self) -> str:
        streamers = self.db.list_streamers()
        head = "## 🎭 Streamers cadastrados"
        if not streamers:
            return head + "\nNenhum ainda. Cadastre o primeiro com o botão abaixo."
        lines = [f"- **{s['name']}** ({', '.join(k for k in s['handles'].split(chr(10)) if k)})"
                 for s in streamers]
        return head + "\n" + "\n".join(lines) + "\nA IA usa esse contexto ao avaliar os cortes do canal."
