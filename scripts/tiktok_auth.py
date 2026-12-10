"""Obtém o refresh token do TikTok (faz o login OAuth uma vez).

Uso (com o .env carregado):
    yarn tiktok --redirect-uri https://SEU_REDIRECT   (ou TIKTOK_REDIRECT_URI no .env)

O script mostra uma URL. Abra no navegador, entre na conta do TikTok e autorize.
Depois o navegador vai para o redirect (a página pode dar erro; tudo bem) e a barra de
endereço tem ?code=...&state=... . Copie a URL inteira e cole aqui.

Ao final grava o refresh token no banco (kv) e no .env (TIKTOK_REFRESH_TOKEN).
O token nunca é impresso. Use --scope video.upload,video.publish se o app tiver o
scope video.publish (necessário para TIKTOK_MODE=private ou public).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import sys
from pathlib import Path

import httpx

from liveclips.core.config import load_settings
from liveclips.core.db import DB
from liveclips.publishing.platforms.base import PublishError
from liveclips.publishing.platforms.tiktok_oauth import (
    DEFAULT_SCOPE, authorize_url, exchange_code, parse_redirect, write_env_value)

ENV_PATH = Path(".env")


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--redirect-uri", default=os.environ.get("TIKTOK_REDIRECT_URI", ""),
                    help="exatamente a URL de redirect cadastrada no app do TikTok "
                         "(ou TIKTOK_REDIRECT_URI no .env)")
    ap.add_argument("--scope", default=DEFAULT_SCOPE, help="scopes separados por vírgula")
    ap.add_argument("--env-file", default=str(ENV_PATH), help="arquivo .env a atualizar")
    args = ap.parse_args()

    if not args.redirect_uri:
        print("Informe --redirect-uri ou TIKTOK_REDIRECT_URI no .env.", file=sys.stderr)
        return 1
    cfg = load_settings()
    if not cfg.tiktok_client_key or not cfg.tiktok_client_secret:
        print("Faltam TIKTOK_CLIENT_KEY e TIKTOK_CLIENT_SECRET no .env.", file=sys.stderr)
        return 1

    state = secrets.token_urlsafe(16)
    print("\n1) Abra esta URL no navegador e autorize a conta:\n")
    print(authorize_url(cfg.tiktok_client_key, args.redirect_uri, state, args.scope))
    print("\n2) Depois de autorizar, cole aqui a URL inteira da barra de endereço:")
    pasted = input("> ").strip()

    try:
        code = parse_redirect(pasted, state)
        async with httpx.AsyncClient(timeout=30) as http:
            tokens = await exchange_code(http, cfg.tiktok_client_key, cfg.tiktok_client_secret,
                                         code, args.redirect_uri)
    except PublishError as e:
        print(f"Falhou: {e}", file=sys.stderr)
        return 1

    token = tokens["refresh_token"]
    db = DB(str(Path(cfg.data_dir) / "liveclips.db"))
    db.kv_set("tiktok_refresh_token", token)
    write_env_value(Path(args.env_file), "TIKTOK_REFRESH_TOKEN", token)
    print(f"\nOK. Scopes concedidos: {tokens.get('scope', '?')}")
    print("Refresh token salvo no banco e no .env. Agora defina TIKTOK_MODE=draft (ou private/public).")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
