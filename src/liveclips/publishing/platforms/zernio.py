"""TikTok pelo Zernio (API v2): publica público e com legenda, na hora ou agendado.

Existe porque a API do próprio TikTok só publica em público depois de uma auditoria que não
aceita ferramenta de uso pessoal. Contrato: https://docs.zernio.com/v2
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

import httpx

from ...core.timeutil import utcnow
from .base import PostResult, PublishError, PublishJob

API = "https://api.zernio.com/v2"
PREFIX = "zernio:"  # no post_id gravado: distingue do rascunho pela API do TikTok
MIN_AHEAD = timedelta(minutes=2)  # mais perto que isso, publica na hora
CAPTION_MAX = 2200
POLL_S = 5
POLL_TRIES = 60
UPLOAD_TIMEOUT = 600


class ZernioTikTokPublisher:
    name = "tiktok"  # o painel, o liga/desliga e o 🔁 continuam os mesmos
    needs_public_url = False
    schedules = True

    def __init__(self, api_key: str, http: httpx.AsyncClient, account_id: str = "",
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 now_fn: Callable[[], datetime] = utcnow):
        self.api_key = api_key
        self.http = http
        self.account_id = account_id
        self.sleep = sleep
        self.now_fn = now_fn
        # corpo de um envio cujo resultado não se sabe: a repetição manda o mesmo corpo e a
        # mesma chave de idempotência, e o Zernio devolve o primeiro post em vez de duplicar
        self._unknown: dict[tuple, dict] = {}

    async def publish(self, job: PublishJob) -> PostResult:
        key = (str(job.video_path), job.video_path.stat().st_mtime_ns, job.caption,
               job.publish_at)
        body = self._unknown.get(key) or await self._body(job)
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        self._unknown[key] = body
        r = await self._request("POST", f"{API}/posts", "criar o post", json=body,
                                headers={**self._auth(), "Idempotency-Key": digest})
        if r.status_code >= 500 or _code(r) == "idempotency_conflict":
            raise PublishError(_error("criar o post", r))  # resultado desconhecido
        if r.status_code not in (200, 201, 202):
            self._unknown.pop(key, None)  # recusa definitiva: nada foi criado
            raise PublishError(_error("criar o post", r))
        post_id = _field(r, "id", "criar o post")
        self._unknown.pop(key, None)
        if "scheduledFor" in body:
            return PostResult(self.name, PREFIX + post_id, "", scheduled_at=job.publish_at)
        return PostResult(self.name, PREFIX + post_id, await self._wait(post_id))

    async def reschedule(self, post_id: str, at: datetime | None) -> None:
        """Muda o horário de um post ainda agendado; `at` None publica na hora."""
        body = {"publishNow": True} if at is None else {"scheduledFor": _utc(at)}
        step = "mudar o horário"
        r = await self._request("PATCH", f"{API}/posts/{post_id.removeprefix(PREFIX)}", step,
                                json=body, headers=self._auth())
        if _code(r) == "invalid_resource_state":
            raise PublishError("o post já saiu ou está saindo")
        if r.status_code not in (200, 202):
            raise PublishError(_error(step, r))

    async def delete(self, post_id: str) -> bool:
        """Cancela um post agendado. Vídeo já publicado no TikTok não se apaga por API."""
        if not post_id.startswith(PREFIX):
            return False
        try:
            r = await self.http.delete(f"{API}/posts/{post_id.removeprefix(PREFIX)}",
                                       headers=self._auth())
            return r.status_code == 200 and bool(r.json().get("deleted"))
        except (httpx.HTTPError, ValueError):
            return False

    async def _body(self, job: PublishJob) -> dict:
        account = self.account_id or await self._find_account()
        body = {
            "content": job.caption[:CAPTION_MAX],
            "mediaItems": [{"type": "video", "url": await self._upload(job)}],
            "platforms": [{"platform": "tiktok", "accountId": account, "platformOptions": {
                "privacyLevel": "PUBLIC_TO_EVERYONE",
                "allowComment": True, "allowDuet": True, "allowStitch": True,
                # o consentimento que o TikTok exige é a aprovação do admin no Discord
                "contentPreviewConfirmed": True, "expressConsentGiven": True,
            }}],
        }
        if job.publish_at is not None and job.publish_at > self.now_fn() + MIN_AHEAD:
            body["scheduledFor"] = _utc(job.publish_at)
        else:
            body["publishNow"] = True
        return body

    async def _find_account(self) -> str:
        r = await self._request("GET", f"{API}/accounts", "listar as contas",
                                headers=self._auth(),
                                params={"platform": "tiktok", "status": "connected"})
        accounts = _field(r, "data", "listar as contas")
        if not accounts:
            raise PublishError("nenhuma conta do TikTok conectada no Zernio")
        if len(accounts) > 1:
            raise PublishError("há mais de uma conta do TikTok no Zernio: informe "
                               "ZERNIO_TIKTOK_ACCOUNT_ID no .env")
        self.account_id = accounts[0]["id"]
        return self.account_id

    async def _upload(self, job: PublishJob) -> str:
        data = job.video_path.read_bytes()
        r = await self._request(
            "POST", f"{API}/media/uploads", "abrir o upload",
            headers={**self._auth(), "Idempotency-Key": uuid.uuid4().hex},
            json={"filename": job.video_path.name, "contentType": "video/mp4",
                  "size": len(data)})
        upload_id = _field(r, "id", "abrir o upload")
        url = _field(r, "uploadUrl", "abrir o upload")
        # URL assinada: vai sem a chave da API
        put = await self._request("PUT", url, "enviar o vídeo", content=data,
                                  headers={"Content-Type": "video/mp4"},
                                  timeout=UPLOAD_TIMEOUT)
        if put.status_code not in (200, 201):
            raise PublishError(f"zernio enviar o vídeo: HTTP {put.status_code}")
        done = await self._request("POST", f"{API}/media/uploads/{upload_id}/complete",
                                   "confirmar o upload", headers=self._auth())
        return _field(done, "url", "confirmar o upload")

    async def _wait(self, post_id: str) -> str:
        """Link do vídeo publicado. O post já existe no Zernio: só uma falha declarada pela
        plataforma é erro; o resto conta como enviado, senão o agendador duplicaria."""
        for _ in range(POLL_TRIES):
            try:
                r = await self.http.get(f"{API}/posts/{post_id}", headers=self._auth())
                legs = r.json().get("platforms", []) if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                legs = []
            leg = next((p for p in legs if p.get("platform") == "tiktok"), {})
            if leg.get("status") == "published":
                return leg.get("platformPostUrl") or ""
            if leg.get("status") in ("failed", "cancelled"):
                why = (leg.get("error") or {}).get("message") or leg["status"]
                raise PublishError(f"zernio: o TikTok não publicou: {_clean(why)}")
            await self.sleep(POLL_S)
        return ""

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    async def _request(self, method: str, url: str, step: str, **kw) -> httpx.Response:
        try:
            return await self.http.request(method, url, **kw)
        except httpx.HTTPError as e:  # a mensagem do httpx pode levar a URL assinada
            raise PublishError(f"zernio {step}: falha de rede ({type(e).__name__})") from None


def _utc(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _code(r: httpx.Response) -> str:
    try:
        return r.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return ""


def _clean(text: str) -> str:
    return str(text).replace(";", ",")[:200]  # "; " separa as falhas no card


def _error(step: str, r: httpx.Response) -> str:
    if _code(r) == "duplicate_content":
        return "o Zernio já recebeu esse vídeo nas últimas 24h"
    try:
        detail = r.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = ""
    return f"zernio {step}: HTTP {r.status_code} {_clean(detail)}".strip()


def _field(r: httpx.Response, name: str, step: str):
    if r.status_code not in (200, 201, 202):
        raise PublishError(_error(step, r))
    try:
        return r.json()[name]
    except (ValueError, KeyError, TypeError):
        raise PublishError(f"zernio {step}: resposta sem '{name}'") from None
