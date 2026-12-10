"""Obtém o refresh token do YouTube (faz o login OAuth uma vez).

Uso (com o .env já tendo YT_CLIENT_ID e YT_CLIENT_SECRET):
    uv run --env-file .env python scripts/youtube_auth.py

O script abre o navegador. Entre na conta dona do canal e autorize. O retorno é recebido
em http://localhost:PORTA (o cliente OAuth precisa ser do tipo "App para computador").
Ao final grava YT_REFRESH_TOKEN no .env. O token nunca é impresso.
"""
from __future__ import annotations

import argparse
import asyncio
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

from liveclips.core.config import load_settings
from liveclips.publishing.platforms.base import PublishError
from liveclips.publishing.platforms.tiktok_oauth import write_env_value
from liveclips.publishing.platforms.youtube_oauth import (
    authorize_url, exchange_code, parse_redirect)


def wait_for_redirect(port: int) -> str:
    got: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Pronto! Pode fechar esta aba e voltar ao terminal.".encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", port), Handler)
    while not got or "code=" not in got[-1] and "error=" not in got[-1]:
        srv.handle_request()  # ignora ex.: /favicon.ico
    srv.server_close()
    return got[-1]


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--env-file", default=".env")
    args = ap.parse_args()

    cfg = load_settings()
    if not cfg.yt_client_id or not cfg.yt_client_secret:
        print("Faltam YT_CLIENT_ID e YT_CLIENT_SECRET no .env.", file=sys.stderr)
        return 1

    redirect = f"http://localhost:{args.port}"
    state = secrets.token_urlsafe(16)
    url = authorize_url(cfg.yt_client_id, redirect, state)
    print("\nAbrindo o navegador. Se não abrir, copie esta URL:\n")
    print(url, "\n")
    webbrowser.open(url)
    try:
        path = await asyncio.to_thread(wait_for_redirect, args.port)
        code = parse_redirect(path, state)
        async with httpx.AsyncClient(timeout=30) as http:
            tokens = await exchange_code(http, cfg.yt_client_id, cfg.yt_client_secret,
                                         code, redirect)
    except PublishError as e:
        print(f"Falhou: {e}", file=sys.stderr)
        return 1

    write_env_value(Path(args.env_file), "YT_REFRESH_TOKEN", tokens["refresh_token"])
    print("OK. YT_REFRESH_TOKEN gravado no .env. Defina YT_MODE=public (ou private).")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
