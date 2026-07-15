
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psutil
from fastapi import FastAPI
from pydantic import BaseModel

N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "http://n8n:5678/webhook/news-agent")
SQLITE_PATH = os.getenv("SQLITE_PATH", "/data/assistant.db")
METRICS_PATH = os.getenv("METRICS_PATH", "/data/metrics.jsonl")

app = FastAPI(title="nta-gateway", version="1.0.0")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT UNIQUE,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS interest_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    topic TEXT,
    weight REAL DEFAULT 1.0,
    updated_at TEXT,
    UNIQUE(session_id, topic)
);
CREATE TABLE IF NOT EXISTS articles_cache (
    url TEXT PRIMARY KEY,
    title TEXT,
    source TEXT,
    category TEXT,
    fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    session_id TEXT,
    prompt TEXT,
    response_chars INTEGER,
    tools_used TEXT,
    latency_ms REAL,
    cpu_percent REAL,
    mem_mb REAL,
    tokens INTEGER,
    status INTEGER
);
"""


def db() -> sqlite3.Connection:
    Path(SQLITE_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.executescript(SCHEMA)
    return conn


@app.on_event("startup")
def startup():
    db().close()
    psutil.cpu_percent(interval=None)  # prime the sampler


class ChatIn(BaseModel):
    sessionId: str
    query: str


@app.get("/health")
def health():
    return {"status": "ok", "service": "nta-gateway", "webhook": N8N_WEBHOOK_URL}


@app.post("/chat")
async def chat(inp: ChatIn):
    ts = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    status, resp_text, tools_used, tokens = 0, "", None, None
    attempts = 0

    for attempt in range(2):  # one automatic retry on empty agent output
        attempts = attempt + 1
        status, resp_text, tools_used, tokens = 0, "", None, None
        try:
            async with httpx.AsyncClient(timeout=600) as client:
                r = await client.post(N8N_WEBHOOK_URL,
                                      json={"sessionId": inp.sessionId, "query": inp.query})
            status = r.status_code
            try:
                payload = r.json()
                resp_text = payload.get("output") or payload.get("text") or json.dumps(payload)
                tools_used = payload.get("tools_used")
                tokens = payload.get("tokens")
            except Exception:
                resp_text = r.text
        except Exception as e:
            status, resp_text = 599, f"gateway error: {e}"

        # success = non-empty, non-placeholder output -> no retry needed
        if resp_text and resp_text.strip() not in ("", "{}", '{"output": ""}', '{"output":""}'):
            break

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    cpu = psutil.cpu_percent(interval=None)          # system-wide since last call
    vm = psutil.virtual_memory()
    mem_mb = round((vm.total - vm.available) / 1024 / 1024, 1)

    record = {
        "ts": ts, "session_id": inp.sessionId, "prompt": inp.query,
        "status": status, "latency_ms": latency_ms, "attempts": attempts,
        "cpu_percent": cpu, "mem_percent": vm.percent, "mem_mb": mem_mb,
        "tools_used": tools_used, "tokens": tokens,
        "response_chars": len(resp_text),
    }
    Path(METRICS_PATH).parent.mkdir(parents=True, exist_ok=True)
    with open(METRICS_PATH, "a") as f:
        f.write(json.dumps(record) + "\n")

    conn = db()
    conn.execute(
        "INSERT INTO interactions (ts,session_id,prompt,response_chars,tools_used,"
        "latency_ms,cpu_percent,mem_mb,tokens,status) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (ts, inp.sessionId, inp.query, len(resp_text),
         json.dumps(tools_used) if tools_used else None,
         latency_ms, cpu, mem_mb, tokens, status))
    conn.execute("INSERT OR IGNORE INTO users (session_id, created_at) VALUES (?,?)",
                 (inp.sessionId, ts))
    conn.commit()
    conn.close()

    return {"sessionId": inp.sessionId, "response": resp_text, "metrics": record}


@app.get("/metrics/summary")
def metrics_summary():
    conn = db()
    row = conn.execute(
        "SELECT COUNT(*), AVG(latency_ms), MIN(latency_ms), MAX(latency_ms), "
        "AVG(cpu_percent), AVG(mem_mb) FROM interactions").fetchone()
    conn.close()
    n, avg_l, min_l, max_l, avg_cpu, avg_mem = row
    return {"interactions": n or 0,
            "latency_ms": {"avg": avg_l, "min": min_l, "max": max_l},
            "avg_cpu_percent": avg_cpu, "avg_mem_mb": avg_mem}
