from __future__ import annotations

import logging

import httpx

from ...core.config import Settings
from ...core.db import DB
from .base import PostResult, PublishError, PublishJob
from .instagram import InstagramPublisher
from .tiktok import TikTokPublisher
from .youtube import YouTubePublisher
from .zernio import ZernioTikTokPublisher

__all__ = ["PostResult", "PublishError", "PublishJob", "build_publishers",
           "InstagramPublisher", "TikTokPublisher", "YouTubePublisher", "ZernioTikTokPublisher"]

log = logging.getLogger(__name__)


def build_publishers(cfg: Settings, db: DB, http: httpx.AsyncClient) -> list:
    pubs: list = []
    if cfg.ig_user_id and cfg.ig_access_token:
        pubs.append(InstagramPublisher(cfg.ig_user_id, cfg.ig_access_token, http,
                                       cfg.ig_graph_version))
    if cfg.tiktok_mode == "zernio":
        if cfg.zernio_api_key:
            pubs.append(ZernioTikTokPublisher(cfg.zernio_api_key, http,
                                              cfg.zernio_tiktok_account_id))
        else:
            log.warning("TIKTOK_MODE=zernio sem ZERNIO_API_KEY: o TikTok fica desligado")
    elif cfg.tiktok_mode != "off" and cfg.tiktok_client_key:
        pubs.append(TikTokPublisher(
            cfg.tiktok_client_key, cfg.tiktok_client_secret,
            db.kv_get("tiktok_refresh_token") or cfg.tiktok_refresh_token,
            "PUBLIC_TO_EVERYONE" if cfg.tiktok_mode == "public" else "SELF_ONLY",
            http, on_refresh=lambda t: db.kv_set("tiktok_refresh_token", t),
            draft=cfg.tiktok_mode == "draft"))
    if cfg.yt_mode != "off" and cfg.yt_client_id:
        pubs.append(YouTubePublisher(cfg.yt_client_id, cfg.yt_client_secret,
                                     cfg.yt_refresh_token, cfg.yt_mode))
    return pubs
