# News & Trend Assistant

Autonomous agentic AI system: local SLM (Ollama), N8N orchestration, Redis + SQLite
memory, four external tools, fully containerized, deployed on GCP.

## Architecture

```
user ──HTTP──▶ gateway (FastAPI, psutil, JSONL) ──▶ N8N agent workflow
                                                     ├─ Ollama SLM (llama3.2:1b)
                                                     ├─ Redis chat memory
                                                     └─ tools: GNews/RSS · extract · LibreTranslate · trend analyzer
persistent: SQLite on shared volume (/data/assistant.db)
```

## Environment (fill in for report — Setup section)

| | Edge (local) | Cloud (GCE) |
|---|---|---|
| Machine | `TODO: CPU / RAM / GPU` | e2-standard-4 (4 vCPU / 16 GB) |
| OS | `TODO: e.g. Ubuntu 24.04` | Ubuntu 24.04 LTS |
| Docker | `TODO: docker --version` | `TODO` |
| SLM | llama3.2:1b (temp 0.2, pinned) | same |
| Cold model load | `TODO ms` | `TODO ms` |
| Warm model load | `TODO ms` | `TODO ms` |

> **Before submitting:** verify/bump image tags in `docker-compose.yml`
> (`ollama/ollama`, `n8nio/n8n`, `libretranslate/libretranslate`) to the releases
> you actually ran, and note them in the report.

## Quick start (M1)

```bash
cp .env.example .env          
make up                       # builds tools + gateway, starts all 6 services
make pull-models              # pulls llama3.2:1b into the ollama container
make model-load               # cold vs warm load_duration from Ollama itself
```

Verify each service:

```bash
curl -s http://localhost:11434/api/tags | python3 -m json.tool   # ollama + model present
docker exec nta-redis redis-cli ping                              # PONG
curl -s http://localhost:8001/health                              # tools ok
curl -s http://localhost:5000/languages | head -c 200             # libretranslate ok
curl -s http://localhost:8000/health                              # gateway ok
# n8n UI: http://localhost:5678
```

One raw inference to prove local execution:

```bash
curl -s http://localhost:11434/api/generate \
  -d '{"model":"llama3.2:1b","prompt":"One sentence: what is edge computing?","stream":false}' \
  | python3 -m json.tool
# note: load_duration / total_duration / eval_duration are in NANOSECONDS
```

## N8N workflow setup (M4)

1. Open http://localhost:5678 → Workflows → **Import from File** → `workflows/news-agent.json`
2. Credentials: **Ollama** base URL `http://ollama:11434`; **Redis** host `redis`, port `6379`
3. Attach them to *Ollama Chat Model* / *Redis Chat Memory*, open each HTTP Request Tool
   node to confirm `$fromAI(...)` fields survived, **Save** (pins typeVersions), **Activate**

## Smoke test

```bash
make smoke
# = POST http://localhost:8000/chat {"sessionId":"demo-1","query":"Summarize today's IoT and Cloud news in 5 bullet points."}
```

## Repo layout

```
docker-compose.yml        
workflows/news-agent.json 
services/tools/           
services/gateway/         
scripts/                  
eval/                     
figures/                  
```

## Milestone status

- [x] M0 repo & tooling
- [x] M1 local runtime verified 
- [x] M2 tools service 
- [x] M3 memory (Redis multi-turn demo, SQLite schema is auto-created by gateway)
- [x] M4 agent workflow imported & credentialed
- [x] M5 gateway metrics 
- [x] M6 eval harness 
- [x] M7 GCE deploy + cloud eval run
- [x] M8 report assets
