from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class PublishJob:
    video_path: Path
    video_url: str
    caption: str
    title: str
    publish_at: datetime | None = None  # YouTube: agenda a publicação (UTC)


@dataclass
class PostResult:
    platform: str
    post_id: str
    url: str
    scheduled_at: datetime | None = None  # preenchido quando o vídeo ficou agendado


class PublishError(Exception):
    pass
