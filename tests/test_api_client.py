"""Тесты async-клиента API: троттлинг, обработка Retry-After, разбор ZIP."""
import io
import time
import zipfile

import httpx
import pytest

from api_client import ApiClient, RateLimited, _parse_retry_after


def _make_client(handler) -> ApiClient:
    """ApiClient с подменённым транспортом (без реальной сети)."""
    client = ApiClient("http://api.test", "cand-1", min_interval=0.0)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


def _zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


# -- _parse_retry_after -----------------------------------------------------

def test_parse_retry_after_integer():
    resp = httpx.Response(429, headers={"Retry-After": "1800"})
    assert _parse_retry_after(resp) == 1800


def test_parse_retry_after_float_floored():
    resp = httpx.Response(429, headers={"Retry-After": "2.9"})
    assert _parse_retry_after(resp) == 2


def test_parse_retry_after_missing_defaults_30():
    resp = httpx.Response(429)
    assert _parse_retry_after(resp) == 30


def test_parse_retry_after_garbage_defaults_30():
    resp = httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
    assert _parse_retry_after(resp) == 30


def test_parse_retry_after_never_below_one():
    resp = httpx.Response(429, headers={"Retry-After": "0"})
    assert _parse_retry_after(resp) == 1


# -- get_names / download / mark_downloaded ---------------------------------

async def test_get_names_parses_payload():
    def handler(request):
        assert request.headers["X-Candidate-Id"] == "cand-1"
        return httpx.Response(200, json={"file_names": ["a.txt", "b.txt"]})

    client = _make_client(handler)
    assert await client.get_names() == ["a.txt", "b.txt"]
    await client.aclose()


async def test_download_unzips_content():
    payload = _zip_bytes({"a.txt": "111", "b.txt": "222"})

    def handler(request):
        return httpx.Response(200, content=payload)

    client = _make_client(handler)
    files = await client.download(["a.txt", "b.txt"])
    assert files == {"a.txt": "111", "b.txt": "222"}
    await client.aclose()


async def test_mark_downloaded_returns_json():
    def handler(request):
        return httpx.Response(200, json={"ok": True})

    client = _make_client(handler)
    assert await client.mark_downloaded(["a.txt"]) == {"ok": True}
    await client.aclose()


# -- rate limiting ----------------------------------------------------------

@pytest.mark.parametrize("status", [429, 403])
async def test_rate_limited_raises_with_retry_after(status):
    def handler(request):
        return httpx.Response(status, headers={"Retry-After": "1800"})

    client = _make_client(handler)
    with pytest.raises(RateLimited) as exc:
        await client.get_names()
    assert exc.value.status == status
    assert exc.value.retry_after == 1800
    await client.aclose()


async def test_non_rate_limit_error_raises_http_status_error():
    def handler(request):
        return httpx.Response(500)

    client = _make_client(handler)
    with pytest.raises(httpx.HTTPStatusError):
        await client.get_names()
    await client.aclose()


async def test_throttle_enforces_min_interval():
    def handler(request):
        return httpx.Response(200, json={"file_names": []})

    client = ApiClient("http://api.test", "cand-1", min_interval=0.05)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    start = time.monotonic()
    await client.get_names()
    await client.get_names()
    assert time.monotonic() - start >= 0.05
    await client.aclose()