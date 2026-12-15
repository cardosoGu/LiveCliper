import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from liveclips.publishing.platforms import PublishError, YouTubePublisher, ZernioTikTokPublisher
from liveclips.publishing.platforms.zernio import API

AT = datetime(2026, 12, 20, 21, 5, tzinfo=timezone.utc)


def youtube(monkeypatch):
    calls = []

    class Videos:
        def update(self, part, body):
            calls.append((part, body))
            return type("Req", (), {"execute": lambda s: {}})()

    pub = YouTubePublisher("i", "s", "r", "public")
    monkeypatch.setattr(pub, "_service", lambda: type("S", (), {"videos": lambda s: Videos()})())
    return pub, calls


async def test_youtube_moves_the_publish_time(monkeypatch):
    pub, calls = youtube(monkeypatch)
    await pub.reschedule("yid", AT)
    assert calls == [("status", {"id": "yid", "status": {
        "privacyStatus": "private", "publishAt": "2026-12-20T21:05:00Z",
        "selfDeclaredMadeForKids": False}})]


async def test_youtube_publishes_a_scheduled_video_now(monkeypatch):
    pub, calls = youtube(monkeypatch)
    await pub.reschedule("yid", None)
    assert calls[0][1]["status"] == {"privacyStatus": "public", "selfDeclaredMadeForKids": False}


@respx.mock
async def test_zernio_moves_the_publish_time():
    route = respx.patch(f"{API}/posts/p1").mock(return_value=httpx.Response(200, json={"id": "p1"}))
    async with httpx.AsyncClient() as http:
        await ZernioTikTokPublisher("sk", http, "acc").reschedule("zernio:p1", AT)
    assert json.loads(route.calls[0].request.content) == {"scheduledFor": "2026-12-20T21:05:00Z"}
    assert route.calls[0].request.headers["Authorization"] == "Bearer sk"


@respx.mock
async def test_zernio_publishes_a_scheduled_post_now():
    route = respx.patch(f"{API}/posts/p1").mock(return_value=httpx.Response(202, json={"id": "p1"}))
    async with httpx.AsyncClient() as http:
        await ZernioTikTokPublisher("sk", http, "acc").reschedule("zernio:p1", None)
    assert json.loads(route.calls[0].request.content) == {"publishNow": True}


@respx.mock
async def test_zernio_refusal_becomes_an_error():
    respx.patch(f"{API}/posts/p1").mock(return_value=httpx.Response(
        409, json={"error": {"code": "invalid_resource_state", "message": "publishing"}}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PublishError, match="já saiu ou está saindo"):
            await ZernioTikTokPublisher("sk", http, "acc").reschedule("zernio:p1", AT)
