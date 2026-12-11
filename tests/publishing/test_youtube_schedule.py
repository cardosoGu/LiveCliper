from datetime import datetime, timedelta, timezone

from liveclips.publishing.platforms import PublishJob, YouTubePublisher


class FakeVideos:
    def __init__(self):
        self.body = None

    def insert(self, part, body, media_body):
        self.body = body

        class Req:
            def next_chunk(self_inner):
                return None, {"id": "yid"}
        return Req()


def make(monkeypatch):
    pub = YouTubePublisher("i", "s", "r", "public")
    videos = FakeVideos()
    monkeypatch.setattr(pub, "_service", lambda: type("S", (), {"videos": lambda s: videos})())
    monkeypatch.setattr("googleapiclient.http.MediaFileUpload", lambda *a, **k: object())
    return pub, videos


async def test_future_publish_at_uploads_private_with_publish_at(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    at = datetime.now(timezone.utc) + timedelta(hours=2)
    res = await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "Título", publish_at=at))
    status = videos.body["status"]
    assert status["privacyStatus"] == "private"
    assert status["publishAt"] == at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert res.scheduled_at == at


async def test_no_publish_at_keeps_the_configured_privacy(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    res = await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "Título"))
    assert videos.body["status"]["privacyStatus"] == "public"
    assert "publishAt" not in videos.body["status"]
    assert res.scheduled_at is None


async def test_past_publish_at_is_ignored(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    at = datetime.now(timezone.utc) - timedelta(minutes=1)
    res = await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "T", publish_at=at))
    assert "publishAt" not in videos.body["status"]
    assert res.scheduled_at is None


async def test_publish_at_inside_the_two_minute_margin_is_ignored(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    at = datetime.now(timezone.utc) + timedelta(seconds=90)
    res = await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "T", publish_at=at))
    assert "publishAt" not in videos.body["status"] and res.scheduled_at is None


async def test_non_public_mode_never_schedules(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    pub.privacy = "unlisted"
    at = datetime.now(timezone.utc) + timedelta(hours=2)
    res = await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "T", publish_at=at))
    assert videos.body["status"]["privacyStatus"] == "unlisted"
    assert "publishAt" not in videos.body["status"] and res.scheduled_at is None
