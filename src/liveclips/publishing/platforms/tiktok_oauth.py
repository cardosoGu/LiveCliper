"""Fluxo OAuth do TikTok para obter o primeiro refresh token.

Usado pelo scripts/tiktok_auth.py. O refresh token gerado vai para o banco (kv) e para o .env;
o TikTokPublisher renova e regrava o token sozinho a partir daí.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .base import PublishError

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
DEFAULT_SCOPE = "video.upload"  # draft (caixa de entrada). private/public também pedem video.publish.


def authorize_url(client_key: str, redirect_uri: str, state: str,
                  scope: str = DEFAULT_SCOPE) -> str:
    query = urlencode({"client_key": client_key, "scope": scope, "response_type": "code",
                       "redirect_uri": redirect_uri, "state": state})
    return f"{AUTH_URL}?{query}"


def parse_redirect(value: str, expected_state: str) -> str:
    """Aceita a URL inteira de retorno (com ?code=...) ou só o código. Confere o state."""
    value = value.strip()
    if "code=" not in value and "://" not in value:
        return value
    params = parse_qs(urlparse(value).query)
    if "error" in params:
        desc = params.get("error_description", [""])[0]
        raise PublishError(f"tiktok autorização negada: {params['error'][0]} {desc}".strip())
    if params.get("state", [""])[0] != expected_state:
        raise PublishError("tiktok: state não confere (a URL colada não é desta autorização)")
    code = params.get("code", [""])[0]
    if not code:
        raise PublishError("tiktok: a URL colada não tem o parâmetro code")
    return code


async def exchange_code(http: httpx.AsyncClient, client_key: str, client_secret: str,
                        code: str, redirect_uri: str) -> dict:
    r = await http.post(TOKEN_URL, data={
        "client_key": client_key, "client_secret": client_secret,
        "code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri,
    })
    try:
        j = r.json()
    except ValueError:
        raise PublishError(f"tiktok token: resposta inválida ({r.status_code})")
    if "access_token" not in j or "refresh_token" not in j:
        raise PublishError(f"tiktok token: {j}")
    return j


def write_env_value(env_path: Path, key: str, value: str) -> None:
    """Troca KEY=... no .env (ou acrescenta no fim) sem mexer nas outras linhas."""
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key and "=" in line:
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{key}={value}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
