"""Фоновый обход каталога.

Повторяет цикл names -> download -> downloaded, пока сервис не вернёт
пустой список имён. Уважает ограничение частоты запросов и умеет
продолжать с места обрыва (уже скачанные файлы лежат в хранилище).
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import httpx

from api_client import ApiClient, RateLimited
from stats import digit_counts
from storage import Storage

DOWNLOAD_BATCH = 3       # ограничение сервиса: не более 3 файлов за запрос
MAX_STALLS = 5           # подряд итераций без прогресса -> остановка


@dataclass
class CrawlState:
    status: str = "idle"          # idle|running|rate_limited|done|error|stopped
    message: str = ""
    downloaded: int = 0            # всего файлов в хранилище
    running: bool = False
    done: bool = False
    retry_after: int = 0           # сек ожидания при rate limit (для UI)
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "message": self.message,
            "downloaded": self.downloaded,
            "running": self.running,
            "done": self.done,
            "retry_after": self.retry_after,
            "error": self.error,
        }


class Crawler:
    def __init__(self, client: ApiClient, storage: Storage):
        self.client = client
        self.storage = storage
        self.state = CrawlState(downloaded=storage.count_files())
        self._task: asyncio.Task | None = None
        self._stop = False

    def start(self) -> bool:
        if self._task and not self._task.done():
            return False
        self._stop = False
        self.state = CrawlState(
            status="running", running=True, downloaded=self.storage.count_files()
        )
        self._task = asyncio.create_task(self._run())
        return True

    def stop(self) -> None:
        self._stop = True

    async def aclose(self) -> None:
        self._stop = True
        if self._task:
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # -- внутренняя механика ------------------------------------------------
    async def _call(self, factory):
        """Выполнить запрос, переживая rate limit (ждём Retry-After и повторяем).

        ``factory`` — функция без аргументов, возвращающая свежую корутину.
        Возвращает None, если во время ожидания поступил сигнал остановки.
        """
        while not self._stop:
            try:
                return await factory()
            except RateLimited as exc:
                self.state.status = "rate_limited"
                self.state.retry_after = exc.retry_after
                self.state.message = (
                    f"Ограничение частоты (HTTP {exc.status}): "
                    f"ждём {exc.retry_after} с"
                )
                deadline = time.monotonic() + exc.retry_after
                while time.monotonic() < deadline and not self._stop:
                    await asyncio.sleep(0.5)
                if not self._stop:
                    self.state.status = "running"
                    self.state.message = ""
                    self.state.retry_after = 0
        return None

    async def _safe_mark(self, names: list[str]) -> None:
        """Отметить файлы скачанными; при 404 на пачку — по одному."""
        try:
            await self._call(lambda: self.client.mark_downloaded(names))
        except httpx.HTTPStatusError:
            for name in names:
                try:
                    await self._call(lambda n=name: self.client.mark_downloaded([n]))
                except httpx.HTTPStatusError:
                    pass

    async def _run(self) -> None:
        stalls = 0
        try:
            while not self._stop:
                names = await self._call(lambda: self.client.get_names())
                if self._stop or names is None:
                    break
                if not names:
                    self.state.status = "done"
                    self.state.done = True
                    self.state.message = "Каталог полностью скачан"
                    break

                before = self.storage.count_files()
                todo = [n for n in names if not self.storage.has_file(n)]

                for i in range(0, len(todo), DOWNLOAD_BATCH):
                    if self._stop:
                        break
                    batch = todo[i : i + DOWNLOAD_BATCH]
                    try:
                        files = await self._call(
                            lambda b=batch: self.client.download(b)
                        )
                    except httpx.HTTPStatusError as exc:
                        self.state.message = (
                            f"Ошибка скачивания (HTTP {exc.response.status_code}), "
                            "пропускаем батч"
                        )
                        continue
                    if files is None:  # остановка во время ожидания
                        break
                    for name, content in files.items():
                        self.storage.save_file(name, content, digit_counts(content))
                    self.state.downloaded = self.storage.count_files()

                if self._stop:
                    break

                # Отмечаем скачанными только то, что реально лежит в хранилище,
                # чтобы не потерять файлы, чей батч упал по временной ошибке.
                done_now = [n for n in names if self.storage.has_file(n)]
                if done_now:
                    await self._safe_mark(done_now)

                new_files = self.storage.count_files() - before
                if new_files == 0 and not done_now:
                    stalls += 1
                    if stalls >= MAX_STALLS:
                        self.state.status = "error"
                        self.state.error = "нет прогресса"
                        self.state.message = (
                            "Не удаётся скачать оставшиеся файлы — остановлено"
                        )
                        break
                else:
                    stalls = 0
        except Exception as exc:  # noqa: BLE001 — показываем причину в UI
            self.state.status = "error"
            self.state.error = str(exc)
            self.state.message = f"Ошибка: {exc}"
        finally:
            self.state.running = False
            if self._stop and not self.state.done and self.state.status != "error":
                self.state.status = "stopped"
                self.state.message = "Остановлено пользователем"