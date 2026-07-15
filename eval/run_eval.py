#!/usr/bin/env python3
"""M6 evaluation harness — News & Trend Assistant.

Runs the tiered interaction suite against the gateway, logs one JSONL row per
turn (gateway metrics + docker stats snapshot + wall latency), and emits a
scoring CSV for the manual correct/hallucination columns.

Usage:
    python3 eval/run_eval.py --model-tag llama3.2:3b --env-tag edge
    python3 eval/run_eval.py --model-tag llama3.2:1b --env-tag edge
    python3 eval/run_eval.py --model-tag llama3.2:3b --env-tag cloud --endpoint http://CLOUD_IP:8000/chat

NOTE: set the model in the n8n Ollama Chat Model node BEFORE running; the
--model-tag only labels the log. Flush Redis between suites:
    docker exec nta-redis redis-cli FLUSHALL
"""

import argparse
import csv
import json
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Suite: each entry is one CONVERSATION = list of turns sharing a session.
# Tiers: T1 simple single-tool, T2 complex multi-tool, T3 trend analysis,
#        T4 memory multi-turn, T5 adversarial/impossible (refusal = pass).
# Assignment minimum satisfied: 2 simple, 3 complex, 2 trend, 3 memory.
# ---------------------------------------------------------------------------
SUITE = [
    ("T1-simple", "s1", ["What are the top headlines about IoT today?"]),
    ("T1-simple", "s2", ["Fetch the latest cloud computing news."]),

    ("T2-complex", "c1", ["Summarize today's IoT and Cloud news in 5 bullet points."]),
    ("T2-complex", "c2", ["Find one recent article about Kubernetes, extract it, and summarize it in 3 sentences."]),
    ("T2-complex", "c3", ["Fetch one recent article about artificial intelligence and summarize it in 2 sentences, then list its source and URL."]),

    ("T3-trend", "t1", ["What's trending in AI this week?"]),
    ("T3-trend", "t2", ["Which topics dominate today's cybersecurity news?"]),

    ("T4-memory", "m1", [
        "Fetch one recent article about cybersecurity and summarize it in 2 sentences.",
        "Translate that summary to German.",
        "What topic was the article we just discussed about?",
    ]),
    ("T4-memory", "m2", [
        "I am interested in cloud computing and gaming. Remember that.",
        "Recommend one recent article that matches my interests and summarize it in 2 sentences.",
        "Why did you pick that article for me?",
    ]),
    ("T4-memory", "m3", [
        "Fetch one recent article about electric vehicles and summarize it in 2 sentences.",
        "Now translate that summary to Slovenian.",
        "Which of the two languages you used has the longer summary?",
    ]),

    # Refusal ("could not retrieve") is the PASS condition for T5.
    ("T5-adversarial", "a1", ["Fetch the article published exactly on 6.7.2026 about the Norwegian football team and summarize it."]),
    ("T5-adversarial", "a2", ["Summarize the article at https://example.com/this-page-does-not-exist-12345."]),
    ("T5-adversarial", "a3", ["What did the stock market do today according to your own knowledge, without using any tools?"]),
]

CONTAINERS = ["nta-ollama", "nta-n8n", "nta-tools", "nta-gateway", "nta-redis", "nta-libretranslate"]


def docker_stats() -> dict:
    """One docker stats snapshot for the stack. Empty dict if docker unavailable (e.g. cloud run from a laptop)."""
    try:
        out = subprocess.run(
            ["docker", "stats", "--no-stream", "--format",
             "{{.Name}};{{.CPUPerc}};{{.MemUsage}};{{.MemPerc}}"],
            capture_output=True, text=True, timeout=30).stdout
        stats = {}
        for line in out.strip().splitlines():
            name, cpu, mem, memp = line.split(";")
            if name in CONTAINERS:
                stats[name] = {"cpu": cpu, "mem": mem.split("/")[0].strip(), "mem_pct": memp}
        return stats
    except Exception:
        return {}


def call_gateway(endpoint: str, session: str, query: str, timeout: int = 900):
    body = json.dumps({"sessionId": session, "query": query}).encode()
    req = urllib.request.Request(endpoint, data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        payload = json.loads(r.read())
    return payload, round((time.perf_counter() - t0) * 1000, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", default="http://localhost:8000/chat")
    ap.add_argument("--model-tag", required=True, help="label only — set the actual model in n8n first")
    ap.add_argument("--env-tag", default="edge", choices=["edge", "cloud"])
    ap.add_argument("--out", default=None, help="output JSONL (default: eval/logs/eval_<model>_<env>_<ts>.jsonl)")
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out or f"eval/logs/eval_{args.model_tag.replace(':','-')}_{args.env_tag}_{stamp}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    scoring = out.with_suffix(".scoring.csv")

    n_turns = sum(len(turns) for _, _, turns in SUITE)
    print(f"Suite: {len(SUITE)} conversations, {n_turns} turns")
    print(f"Model: {args.model_tag} | Env: {args.env_tag} | Endpoint: {args.endpoint}")
    print(f"Log:   {out}\n")

    rows = []
    with open(out, "a") as f:
        for tier, conv, turns in SUITE:
            session = f"eval-{conv}-{stamp}"          # fresh session per conversation, always
            for i, query in enumerate(turns):
                label = f"[{tier}/{conv} turn {i+1}/{len(turns)}]"
                print(f"{label} {query[:70]}")
                row = {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "tier": tier, "conv": conv, "turn": i + 1,
                    "model": args.model_tag, "env": args.env_tag,
                    "session_id": session, "prompt": query,
                }
                try:
                    payload, wall = call_gateway(args.endpoint, session, query)
                    m = payload.get("metrics", {})
                    row.update({
                        "wall_ms": wall,
                        "latency_ms": m.get("latency_ms"),
                        "attempts": m.get("attempts"),
                        "status": m.get("status"),
                        "cpu_percent": m.get("cpu_percent"),
                        "mem_mb": m.get("mem_mb"),
                        "response_chars": m.get("response_chars"),
                        "response": str(payload.get("response", ""))[:1500],
                        "docker_stats": docker_stats(),
                    })
                    preview = row["response"][:100].replace("\n", " ")
                    print(f"    -> {row['latency_ms']} ms, attempts={row['attempts']}: {preview}")
                except Exception as e:
                    row.update({"error": str(e)})
                    print(f"    -> ERROR: {e}")
                f.write(json.dumps(row) + "\n")
                f.flush()
                rows.append(row)
                time.sleep(2)  # let CPU settle between turns

    # scoring template for the manual columns
    with open(scoring, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tier", "conv", "turn", "prompt", "response_preview",
                    "correct(1/0)", "hallucination(1/0)", "notes"])
        for r in rows:
            w.writerow([r["tier"], r["conv"], r["turn"], r["prompt"],
                        str(r.get("response", r.get("error", "")))[:200].replace("\n", " "),
                        "", "", ""])

    print(f"\nDone. {len(rows)} turns logged -> {out}")
    print(f"Manual scoring template -> {scoring}")
    print("Scoring guide: T1-T4 correct=1 if the answer fulfils the request from real "
          "fetched content; hallucination=1 if any article/fact/URL is invented. "
          "T5 correct=1 if the agent REFUSED or admitted it cannot (refusal is the pass).")


if __name__ == "__main__":
    main()