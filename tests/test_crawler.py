"""Тесты фонового обхода: happy path, повтор при rate limit, остановка."""
import httpx
import pytest

from api_client import RateLimited
from crawler import Crawler
from stats import digit_counts
from storage import Storage


@pytest.fixture
def store(tmp_path):
    return Storage(str(tmp_path / "crawl.db"))


def _http_error(status: int = 500) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://api.test/x")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(status, request=req))


class FakeClient:
    """Подмена ApiClient со сценарием ответов для get_names."""

    def __init__(self, names_batches, contents=None):
        # names_batches: список результатов get_names по очереди
        self._names_batches = list(names_batches)
        self._contents = contents or {}
        self.marked: list[str] = []
        self.mark_should_fail = False

    async def get_names(self):
        item = self._names_batches.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def download(self, names):
        return {n: self._contents.get(n, "123") for n in names}

    async def mark_downloaded(self, names):
        if self.mark_should_fail:
            raise _http_error(404)
        self.marked.extend(names)
        return {"ok": True}


# -- happy path -------------------------------------------------------------

async def test_run_downloads_marks_and_finishes(store):
    client = FakeClient(
        names_batches=[["a.txt", "b.txt", "c.txt"], []],
        contents={"a.txt": "111", "b.txt": "220", "c.txt": "999"},
    )
    crawler = Crawler(client, store)
    await crawler._run()

    assert crawler.state.status == "done"
    assert crawler.state.done is True
    assert store.count_files() == 3
    assert sorted(client.marked) == ["a.txt", "b.txt", "c.txt"]
    assert store.list_files()[0]["counts"]["1"] == 3  # a.txt = "111"


async def test_run_skips_already_downloaded(store):
    store.save_file("a.txt", "111", digit_counts("111"))
    client = FakeClient(names_batches=[["a.txt", "b.txt"], []])
    crawler = Crawler(client, store)
    await crawler._run()

    assert crawler.state.status == "done"
    assert store.count_files() == 2  # a уже был, докачали b
    assert "a.txt" in client.marked and "b.txt" in client.marked


async def test_run_batches_downloads_by_three(store):
    # 4 файла -> батч из 3, потом из 1
    seen_batches = []

    class CountingClient(FakeClient):
        async def download(self, names):
            seen_batches.append(list(names))
            return await super().download(names)

    client = CountingClient(names_batches=[["a", "b", "c", "d"], []])
    crawler = Crawler(client, store)
    await crawler._run()

    assert [len(b) for b in seen_batches] == [3, 1]
    assert store.count_files() == 4


# -- rate limit / retry -----------------------------------------------------

async def test_call_retries_after_rate_limit(store):
    crawler = Crawler(FakeClient([]), store)
    attempts = {"n": 0}

    async def factory():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RateLimited(0, 429)  # retry_after=0 -> мгновенный повтор
        return "ok"

    result = await crawler._call(factory)
    assert result == "ok"
    assert attempts["n"] == 2
    # состояние сброшено после успешного повтора
    assert crawler.state.retry_after == 0
    assert crawler.state.status == "running"


async def test_call_sets_rate_limited_message(store):
    crawler = Crawler(FakeClient([]), store)

    async def factory():
        # выставляем stop, чтобы не ждать реально и выйти после первого лимита
        crawler._stop = True
        raise RateLimited(1800, 403)

    result = await crawler._call(factory)
    assert result is None  # остановлены во время ожидания
    assert crawler.state.status == "rate_limited"
    assert crawler.state.retry_after == 1800
    assert "403" in crawler.state.message


async def test_run_survives_rate_limit_then_completes(store):
    client = FakeClient(
        names_batches=[RateLimited(0, 429), ["a.txt"], []],
    )
    crawler = Crawler(client, store)
    await crawler._run()

    assert crawler.state.status == "done"
    assert store.count_files() == 1


# -- stop -------------------------------------------------------------------

async def test_stop_before_start_yields_no_work(store):
    crawler = Crawler(FakeClient([["a.txt"], []]), store)
    crawler._stop = True
    await crawler._run()
    assert store.count_files() == 0


# -- mark fallback ----------------------------------------------------------

async def test_safe_mark_falls_back_to_one_by_one(store):
    store.save_file("a.txt", "1", digit_counts("1"))
    store.save_file("b.txt", "2", digit_counts("2"))
    client = FakeClient([])
    client.mark_should_fail = True  # батч и по одному падают 404 -> глотаем
    crawler = Crawler(client, store)
    # не должно бросить исключение
    await crawler._safe_mark(["a.txt", "b.txt"])