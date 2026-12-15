"""YouTube Shorts via Data API v3. Projetos não auditados sobem como privado."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from .base import PostResult, PublishJob

MIN_AHEAD = timedelta(minutes=2)  # o YouTube rejeita/ignora publishAt muito próximo
SCOPES = ["https://www.googleapis.com/auth/youtube"]


class YouTubePublisher:
    name = "youtube"
    needs_public_url = False  # upload direto do arquivo

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, privacy: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.privacy = privacy

    def _service(self):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials(None, refresh_token=self.refresh_token,
                            token_uri="https://oauth2.googleapis.com/token",
                            client_id=self.client_id, client_secret=self.client_secret,
                            scopes=SCOPES)
        return build("youtube", "v3", credentials=creds, cache_discovery=False)

    async def publish(self, job: PublishJob) -> PostResult:
        scheduled: datetime | None = None
        # agendar exige privado + publishAt; só faz sentido no modo public (nos outros, a
        # privacidade configurada é a que vale e o scheduler avisa que não agendou)
        if (self.privacy == "public" and job.publish_at is not None
                and job.publish_at > datetime.now(timezone.utc) + MIN_AHEAD):
            scheduled = job.publish_at.astimezone(timezone.utc)

        def call() -> str:
            from googleapiclient.http import MediaFileUpload

            status = {"privacyStatus": self.privacy, "selfDeclaredMadeForKids": False}
            if scheduled is not None:
                status["privacyStatus"] = "private"  # o YouTube exige privado + publishAt
                status["publishAt"] = scheduled.strftime("%Y-%m-%dT%H:%M:%SZ")
            body = {
                "snippet": {"title": (job.title or "Clipe da live")[:100],
                            "description": job.caption[:5000], "categoryId": "20"},
                "status": status,
            }
            req = self._service().videos().insert(
                part="snippet,status", body=body,
                media_body=MediaFileUpload(str(job.video_path), mimetype="video/mp4",
                                           resumable=True))
            resp = None
            while resp is None:
                _, resp = req.next_chunk()
            return resp["id"]

        vid = await asyncio.to_thread(call)
        return PostResult(self.name, vid, f"https://youtube.com/shorts/{vid}", scheduled)

    async def reschedule(self, post_id: str, at: datetime | None) -> None:
        """Muda o horário de um vídeo ainda agendado; `at` None publica na hora."""
        status = {"privacyStatus": "public" if at is None else "private",
                  "selfDeclaredMadeForKids": False}
        if at is not None:
            status["publishAt"] = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def call() -> None:
            self._service().videos().update(
                part="status", body={"id": post_id, "status": status}).execute()

        await asyncio.to_thread(call)

    async def delete(self, post_id: str) -> bool:
        def call() -> None:
            self._service().videos().delete(id=post_id).execute()

        try:
            await asyncio.to_thread(call)
            return True
        except Exception:
            return False
