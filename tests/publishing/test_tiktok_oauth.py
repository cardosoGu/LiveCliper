from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from liveclips.publishing.platforms import PublishError
from liveclips.publishing.platforms.tiktok_oauth import (
    TOKEN_URL, authorize_url, exchange_code, parse_redirect, write_env_value)


def test_authorize_url_has_required_params():
    url = authorize_url("ck", "https://x.test/cb", "st123", "video.upload")
    q = parse_qs(urlparse(url).query)
    assert q["client_key"] == ["ck"] and q["response_type"] == ["code"]
    assert q["redirect_uri"] == ["https://x.test/cb"] and q["state"] == ["st123"]
    assert q["scope"] == ["video.upload"]


def test_parse_redirect_extracts_code_from_full_url():
    url = "https://x.test/cb?code=abc123&scopes=video.upload&state=st123"
    assert parse_redirect(url, "st123") == "abc123"


def test_parse_redirect_accepts_bare_code():
    assert parse_redirect("  abc123 ", "st123") == "abc123"


def test_parse_redirect_rejects_wrong_state():
    with pytest.raises(PublishError, match="state"):
        parse_redirect("https://x.test/cb?code=abc&state=outro", "st123")


def test_parse_redirect_reports_user_denial():
    with pytest.raises(PublishError, match="negada"):
        parse_redirect("https://x.test/cb?error=access_denied&state=st123", "st123")


def test_parse_redirect_requires_code():
    with pytest.raises(PublishError, match="code"):
        parse_redirect("https://x.test/cb?state=st123", "st123")


@pytest.mark.asyncio
async def test_exchange_code_returns_tokens():
    with respx.mock() as mock:
        route = mock.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={
            "access_token": "a", "refresh_token": "r2", "scope": "video.upload"}))
        async with httpx.AsyncClient() as http:
            tokens = await exchange_code(http, "ck", "cs", "abc", "https://x.test/cb")
        body = parse_qs(route.calls.last.request.content.decode())
    assert tokens["refresh_token"] == "r2"
    assert body["grant_type"] == ["authorization_code"] and body["code"] == ["abc"]
    assert body["redirect_uri"] == ["https://x.test/cb"]


@pytest.mark.asyncio
async def test_exchange_code_raises_on_error_response():
    with respx.mock() as mock:
        mock.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={
            "error": "invalid_grant", "error_description": "code expired"}))
        async with httpx.AsyncClient() as http:
            with pytest.raises(PublishError, match="invalid_grant"):
                await exchange_code(http, "ck", "cs", "abc", "https://x.test/cb")


def test_write_env_value_replaces_existing_line(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TIKTOK_CLIENT_KEY=ck\nTIKTOK_REFRESH_TOKEN=velho\nYT_MODE=off\n", encoding="utf-8")
    write_env_value(env, "TIKTOK_REFRESH_TOKEN", "novo")
    assert env.read_text(encoding="utf-8").splitlines() == [
        "TIKTOK_CLIENT_KEY=ck", "TIKTOK_REFRESH_TOKEN=novo", "YT_MODE=off"]


def test_write_env_value_appends_when_missing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("YT_MODE=off\n", encoding="utf-8")
    write_env_value(env, "TIKTOK_REFRESH_TOKEN", "novo")
    assert env.read_text(encoding="utf-8").splitlines() == ["YT_MODE=off", "TIKTOK_REFRESH_TOKEN=novo"]
