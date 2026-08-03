"""Веб-сервис: скачивает каталог через API и показывает статистику по цифрам."""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from api_client import ApiClient
from crawler import Crawler
from stats import aggregate
from storage import Storage

BASE_URL = os.environ.get("API_BASE_URL", "http://91.199.149.128:18001")
DB_PATH = os.environ.get("DB_PATH", "catalog.db")
REQUEST_INTERVAL = float(os.environ.get("REQUEST_INTERVAL", "0.5"))
STATIC_DIR = Path(__file__).parent / "static"

storage = Storage(DB_PATH)

# Стабильный идентификатор кандидата: генерируется один раз и хранится в БД,
# чтобы прогресс скачивания переживал перезапуск сервиса.
candidate_id = storage.get_meta("candidate_id")
if not candidate_id:
    candidate_id = os.environ.get("CANDIDATE_ID") or f"file-stats-{uuid.uuid4().hex[:12]}"
    storage.set_meta("candidate_id", candidate_id)

client = ApiClient(BASE_URL, candidate_id, min_interval=REQUEST_INTERVAL)
crawler = Crawler(client, storage)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await crawler.aclose()
    await client.aclose()


app = FastAPI(title="Каталог файлов — статистика цифр", lifespan=lifespan)


class StatsRequest(BaseModel):
    names: Optional[list[str]] = None  # None -> все скачанные файлы


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/crawl/start")
async def crawl_start():
    started = crawler.start()
    return {"started": started, **crawler.state.as_dict()}


@app.post("/crawl/stop")
async def crawl_stop():
    crawler.stop()
    return crawler.state.as_dict()


@app.get("/crawl/status")
async def crawl_status():
    state = crawler.state.as_dict()
    state["candidate_id"] = candidate_id
    return state


@app.get("/files")
async def files():
    return {"files": storage.list_files()}


@app.post("/stats")
async def compute_stats(req: StatsRequest):
    records = storage.get_files(req.names)
    per_file = [
        {
            "name": r["name"],
            "counts": r["counts"],
            "total": sum(r["counts"].values()),
        }
        for r in records
    ]
    overall = aggregate([r["counts"] for r in records])
    return {
        "file_count": len(per_file),
        "overall": overall,
        "overall_total": sum(overall.values()),
        "per_file": per_file,
    }