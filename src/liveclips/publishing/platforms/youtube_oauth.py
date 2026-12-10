"""Fluxo OAuth do YouTube (cliente "App para computador", redirect em localhost).

Usado pelo scripts/youtube_auth.py. Devolve o refresh token que vai no .env (YT_REFRESH_TOKEN).
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .base import PublishError
from .youtube import SCOPES

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    # access_type=offline + prompt=consent: sem isso o Google não devolve refresh token
    query = urlencode({"client_id": client_id, "redirect_uri": redirect_uri,
                       "response_type": "code", "scope": " ".join(SCOPES),
                       "access_type": "offline", "prompt": "consent", "state": state})
    return f"{AUTH_URL}?{query}"


def parse_redirect(path_or_url: str, expected_state: str) -> str:
    params = parse_qs(urlparse(path_or_url).query)
    if "error" in params:
        raise PublishError(f"youtube autorização negada: {params['error'][0]}")
    if params.get("state", [""])[0] != expected_state:
        raise PublishError("youtube: state não confere (retorno não é desta autorização)")
    code = params.get("code", [""])[0]
    if not code:
        raise PublishError("youtube: o retorno não tem o parâmetro code")
    return code


async def exchange_code(http: httpx.AsyncClient, client_id: str, client_secret: str,
                        code: str, redirect_uri: str) -> dict:
    r = await http.post(TOKEN_URL, data={
        "client_id": client_id, "client_secret": client_secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": redirect_uri})
    try:
        j = r.json()
    except ValueError:
        raise PublishError(f"youtube token: resposta inválida ({r.status_code})")
    if "refresh_token" not in j:
        raise PublishError(f"youtube token: {j}")
    return j
