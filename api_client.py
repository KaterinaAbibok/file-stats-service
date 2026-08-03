"""Асинхронный клиент к API каталога файлов.

Инкапсулирует три ручки сервиса, троттлинг запросов и распознавание
ограничения частоты (429 / 403 c заголовком ``Retry-After``).
"""
from __future__ import annotations

import asyncio
import io
import time
import zipfile

import httpx


class RateLimited(Exception):
    """Сервис ограничил частоту запросов (429) или временно заблокировал (403).

    ``retry_after`` — сколько секунд подождать до следующей попытки.
    """

    def __init__(self, retry_after: int, status: int):
        super().__init__(f"rate limited (HTTP {status}), retry after {retry_after}s")
        self.retry_after = retry_after
        self.status = status


class ApiClient:
    def __init__(
        self,
        base_url: str,
        candidate_id: str,
        min_interval: float = 0.5,
        timeout: float = 30.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.candidate_id = candidate_id
        self.min_interval = min_interval
        self._client = httpx.AsyncClient(timeout=timeout)
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Candidate-Id": self.candidate_id}

    async def _throttle(self) -> None:
        """Выдержать минимальный интервал между запросами."""
        async with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        await self._throttle()
        resp = await self._client.request(
            method, self.base_url + path, headers=self._headers, **kwargs
        )
        if resp.status_code in (429, 403):
            retry_after = _parse_retry_after(resp)
            raise RateLimited(retry_after, resp.status_code)
        resp.raise_for_status()
        return resp

    async def get_names(self) -> list[str]:
        """Порция имён файлов, ещё не отмеченных скачанными (3–9 шт, либо пусто)."""
        resp = await self._request("GET", "/api/files/names")
        return resp.json()["file_names"]

    async def download(self, names: list[str]) -> dict[str, str]:
        """Скачать файлы (не более 3) и распаковать ZIP в словарь имя -> содержимое."""
        resp = await self._request(
            "POST", "/api/files/download", json={"file_names": names}
        )
        result: dict[str, str] = {}
        with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
            for info in archive.infolist():
                result[info.filename] = archive.read(info.filename).decode(
                    "utf-8", errors="replace"
                )
        return result

    async def mark_downloaded(self, names: list[str]) -> dict:
        """Отметить файлы скачанными, чтобы они больше не выдавались в /names."""
        resp = await self._request(
            "POST", "/api/files/downloaded", json={"file_names": names}
        )
        return resp.json()

    async def aclose(self) -> None:
        await self._client.aclose()


def _parse_retry_after(resp: httpx.Response) -> int:
    raw = resp.headers.get("Retry-After", "")
    try:
        return max(1, int(float(raw)))
    except (TypeError, ValueError):
        return 30