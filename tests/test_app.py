"""Тесты HTTP-эндпоинтов FastAPI.

DB_PATH задаётся до импорта app, чтобы приложение работало на временной БД,
а не на боевом catalog.db.
"""
import importlib
import os

import pytest
from starlette.testclient import TestClient

from stats import digit_counts


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("CANDIDATE_ID", "test-cand")
    import app as app_module
    app_module = importlib.reload(app_module)  # перечитать env с временной БД
    with TestClient(app_module.app) as c:
        c.app_module = app_module
        yield c


def test_index_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "html" in resp.headers["content-type"]


def test_crawl_status_reports_candidate_id(client):
    resp = client.get("/crawl/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["candidate_id"] == "test-cand"
    assert body["status"] == "idle"


def test_files_empty_initially(client):
    resp = client.get("/files")
    assert resp.status_code == 200
    assert resp.json() == {"files": []}


def test_stats_over_seeded_files(client):
    store = client.app_module.storage
    store.save_file("a.txt", "111", digit_counts("111"))
    store.save_file("b.txt", "220", digit_counts("220"))

    resp = client.post("/stats", json={"names": None})
    assert resp.status_code == 200
    body = resp.json()
    assert body["file_count"] == 2
    assert body["overall"]["1"] == 3
    assert body["overall"]["2"] == 2
    assert body["overall"]["0"] == 1
    assert body["overall_total"] == 6
    per_file = {r["name"]: r for r in body["per_file"]}
    assert per_file["a.txt"]["total"] == 3


def test_stats_filtered_by_names(client):
    store = client.app_module.storage
    store.save_file("a.txt", "111", digit_counts("111"))
    store.save_file("b.txt", "222", digit_counts("222"))

    resp = client.post("/stats", json={"names": ["a.txt"]})
    body = resp.json()
    assert body["file_count"] == 1
    assert body["overall"]["1"] == 3
    assert body["overall"]["2"] == 0


def test_stats_empty_selection(client):
    client.app_module.storage.save_file("a.txt", "111", digit_counts("111"))
    resp = client.post("/stats", json={"names": []})
    body = resp.json()
    assert body["file_count"] == 0
    assert body["overall_total"] == 0