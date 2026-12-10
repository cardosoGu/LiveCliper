import httpx
import pytest
import respx

from liveclips.publishing.platforms import PublishError
from liveclips.publishing.platforms.youtube_oauth import (
    TOKEN_URL, authorize_url, exchange_code, parse_redirect)


def test_authorize_url_asks_offline_consent():
    u = authorize_url("cid", "http://localhost:8765", "st")
    assert "access_type=offline" in u and "prompt=consent" in u and "client_id=cid" in u


def test_parse_redirect():
    assert parse_redirect("/?state=s&code=abc", "s") == "abc"
    with pytest.raises(PublishError):
        parse_redirect("/?state=x&code=abc", "s")
    with pytest.raises(PublishError):
        parse_redirect("/?error=access_denied&state=s", "s")


@respx.mock
async def test_exchange_code_requires_refresh_token():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a"}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PublishError):
            await exchange_code(http, "c", "s", "code", "http://localhost:8765")
