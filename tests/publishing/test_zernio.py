import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from liveclips.core.config import load_settings
from liveclips.publishing.platforms import (PublishError, PublishJob, ZernioTikTokPublisher,
                                            build_publishers)
from liveclips.publishing.platforms.zernio import API

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
UP = "https://up.example/u?assinatura=segredo"


async def nosleep(_):
    return None


def job(tmp_path, publish_at=None, caption="olha isso 😂 #GTA6"):
    p = tmp_path / "final.mp4"
    p.write_bytes(b"0123456789")
    return PublishJob(p, "", caption, "titulo", publish_at=publish_at)


def publisher(http, account_id="acc1"):
    return ZernioTikTokPublisher("sk_chave", http, account_id, nosleep, lambda: NOW)


def upload_routes():
    start = respx.post(f"{API}/media/uploads").mock(return_value=httpx.Response(
        201, json={"id": "m1", "uploadUrl": UP, "url": "https://cdn.example/x", "expiresIn": 3600}))
    put = respx.put(url__startswith="https://up.example/u").mock(return_value=httpx.Response(200))
    respx.post(f"{API}/media/uploads/m1/complete").mock(return_value=httpx.Response(
        200, json={"id": "m1", "url": "https://cdn.example/v.mp4", "status": "ready"}))
    return start, put


def post_state(status, url=None, error=None):
    leg = {"platform": "tiktok", "status": status, "platformPostUrl": url}
    if error:
        leg["error"] = {"message": error}
    return httpx.Response(200, json={"id": "p1", "status": status, "platforms": [leg]})


def body_of(route, i=0):
    return json.loads(route.calls[i].request.content)


@respx.mock
async def test_publishes_now_public_with_caption(tmp_path):
    start, put = upload_routes()
    create = respx.post(f"{API}/posts").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    respx.get(f"{API}/posts/p1").mock(side_effect=[
        post_state("publishing"), post_state("published", "https://tiktok.com/@a/video/1")])
    async with httpx.AsyncClient() as http:
        r = await publisher(http).publish(job(tmp_path))
    assert (r.platform, r.post_id, r.url, r.scheduled_at) == (
        "tiktok", "zernio:p1", "https://tiktok.com/@a/video/1", None)
    assert body_of(start) == {"filename": "final.mp4", "contentType": "video/mp4", "size": 10}
    assert put.calls[0].request.content == b"0123456789"
    assert "Authorization" not in put.calls[0].request.headers  # a chave não vai à URL assinada
    assert create.calls[0].request.headers["Authorization"] == "Bearer sk_chave"
    assert create.calls[0].request.headers["Idempotency-Key"]
    body = body_of(create)
    assert body["publishNow"] is True and "scheduledFor" not in body
    assert body["content"] == "olha isso 😂 #GTA6"
    assert body["mediaItems"] == [{"type": "video", "url": "https://cdn.example/v.mp4"}]
    leg = body["platforms"][0]
    assert (leg["platform"], leg["accountId"]) == ("tiktok", "acc1")
    assert leg["platformOptions"] == {
        "privacyLevel": "PUBLIC_TO_EVERYONE", "allowComment": True, "allowDuet": True,
        "allowStitch": True, "contentPreviewConfirmed": True, "expressConsentGiven": True}


@respx.mock
async def test_future_time_is_scheduled_without_waiting(tmp_path):
    upload_routes()
    create = respx.post(f"{API}/posts").mock(return_value=httpx.Response(201, json={"id": "p1"}))
    at = NOW + timedelta(hours=3)
    async with httpx.AsyncClient() as http:
        r = await publisher(http).publish(job(tmp_path, publish_at=at))
    body = body_of(create)
    assert body["scheduledFor"] == "2026-12-15T15:00:00Z" and "publishNow" not in body
    assert r.scheduled_at == at and r.url == ""


@respx.mock
async def test_past_time_publishes_now(tmp_path):
    upload_routes()
    create = respx.post(f"{API}/posts").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    respx.get(f"{API}/posts/p1").mock(return_value=post_state("published"))
    async with httpx.AsyncClient() as http:
        r = await publisher(http).publish(job(tmp_path, publish_at=NOW - timedelta(minutes=1)))
    assert body_of(create)["publishNow"] is True and r.scheduled_at is None


@respx.mock
async def test_finds_the_only_connected_account(tmp_path):
    upload_routes()
    accounts = respx.get(f"{API}/accounts").mock(return_value=httpx.Response(
        200, json={"data": [{"id": "achada"}]}))
    create = respx.post(f"{API}/posts").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    respx.get(f"{API}/posts/p1").mock(return_value=post_state("published"))
    async with httpx.AsyncClient() as http:
        await publisher(http, account_id="").publish(job(tmp_path))
    assert dict(accounts.calls[0].request.url.params) == {"platform": "tiktok",
                                                          "status": "connected"}
    assert body_of(create)["platforms"][0]["accountId"] == "achada"


@pytest.mark.parametrize("data", [[], [{"id": "a"}, {"id": "b"}]])
@respx.mock
async def test_zero_or_many_accounts_is_an_error(tmp_path, data):
    respx.get(f"{API}/accounts").mock(return_value=httpx.Response(200, json={"data": data}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PublishError, match="ZERNIO_TIKTOK_ACCOUNT_ID|conectada"):
            await publisher(http, account_id="").publish(job(tmp_path))


@respx.mock
async def test_platform_failure_raises_without_separator(tmp_path):
    upload_routes()
    respx.post(f"{API}/posts").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    respx.get(f"{API}/posts/p1").mock(return_value=post_state("failed", error="ruim; muito ruim"))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PublishError) as e:
            await publisher(http).publish(job(tmp_path))
    assert "ruim" in str(e.value) and "; " not in str(e.value)


@respx.mock
async def test_still_processing_or_unreadable_counts_as_sent(tmp_path):
    upload_routes()
    respx.post(f"{API}/posts").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    get = respx.get(f"{API}/posts/p1").mock(side_effect=[httpx.ConnectError("x"),
                                                         httpx.Response(500)]
                                            + [post_state("pending")] * 58)
    async with httpx.AsyncClient() as http:
        r = await publisher(http).publish(job(tmp_path))
    assert (r.post_id, r.url) == ("zernio:p1", "") and get.call_count == 60


@pytest.mark.parametrize("first", [httpx.ReadTimeout("x"), httpx.Response(502)])
@respx.mock
async def test_unknown_outcome_retries_with_the_same_body_and_key(tmp_path, first):
    start, _ = upload_routes()
    create = respx.post(f"{API}/posts").mock(
        side_effect=[first, httpx.Response(202, json={"id": "p1"})])
    respx.get(f"{API}/posts/p1").mock(return_value=post_state("published"))
    async with httpx.AsyncClient() as http:
        pub, clip = publisher(http), job(tmp_path)  # o mesmo arquivo nas duas tentativas
        with pytest.raises(PublishError):
            await pub.publish(clip)
        await pub.publish(clip)
    a, b = create.calls[0].request, create.calls[1].request
    assert a.content == b.content
    assert a.headers["Idempotency-Key"] == b.headers["Idempotency-Key"]
    assert start.call_count == 1


@respx.mock
async def test_refused_post_uploads_again_and_hides_nothing_sensitive(tmp_path):
    start, _ = upload_routes()
    respx.post(f"{API}/posts").mock(return_value=httpx.Response(
        409, json={"error": {"code": "duplicate_content", "message": "dup"}}))
    async with httpx.AsyncClient() as http:
        pub = publisher(http)
        for _ in range(2):
            with pytest.raises(PublishError, match="últimas 24h"):
                await pub.publish(job(tmp_path))
    assert start.call_count == 2


@respx.mock
async def test_upload_error_does_not_leak_the_signed_url(tmp_path):
    respx.post(f"{API}/media/uploads").mock(return_value=httpx.Response(
        201, json={"id": "m1", "uploadUrl": UP}))
    respx.put(url__startswith="https://up.example/u").mock(side_effect=httpx.ConnectError(UP))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PublishError) as e:
            await publisher(http).publish(job(tmp_path))
    assert "segredo" not in str(e.value) and "sk_chave" not in str(e.value)


@respx.mock
async def test_delete_cancels_scheduled_but_not_published(tmp_path):
    respx.delete(f"{API}/posts/p1").mock(return_value=httpx.Response(
        200, json={"id": "p1", "deleted": True}))
    respx.delete(f"{API}/posts/p2").mock(return_value=httpx.Response(
        400, json={"error": {"code": "invalid_resource_state"}}))
    async with httpx.AsyncClient() as http:
        pub = publisher(http)
        assert await pub.delete("zernio:p1") is True
        assert await pub.delete("zernio:p2") is False
        assert await pub.delete("v_pub_antigo") is False  # publicação do modo rascunho


def test_build_publishers_uses_zernio(db):
    cfg = load_settings({"TIKTOK_MODE": "zernio", "ZERNIO_API_KEY": "sk",
                         "ZERNIO_TIKTOK_ACCOUNT_ID": "acc"})
    [pub] = build_publishers(cfg, db, None)
    assert isinstance(pub, ZernioTikTokPublisher) and pub.name == "tiktok"
    assert pub.account_id == "acc" and pub.schedules


def test_zernio_without_key_leaves_tiktok_out(db, caplog):
    cfg = load_settings({"TIKTOK_MODE": "zernio", "TIKTOK_CLIENT_KEY": "k"})
    assert build_publishers(cfg, db, None) == []
    assert "ZERNIO_API_KEY" in caplog.text
