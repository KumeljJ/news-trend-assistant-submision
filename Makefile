SHELL := /bin/bash
-include .env
OLLAMA_MODEL ?= llama3.2:1b

.PHONY: up down logs pull-models model-load smoke eval plots clean

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

pull-models:
	docker exec nta-ollama ollama pull $(OLLAMA_MODEL)
	# optional comparison models:
	# docker exec nta-ollama ollama pull phi3
	# docker exec nta-ollama ollama pull gemma:2b

model-load:
	./scripts/measure_model_load.sh $(OLLAMA_MODEL)

smoke:
	curl -s -X POST http://localhost:8000/chat \
	  -H "Content-Type: application/json" \
	  -d '{"sessionId":"demo-1","query":"Summarize today'\''s IoT and Cloud news in 5 bullet points."}' | head -c 2000; echo

eval:
	python3 eval/run_eval.py --endpoint http://localhost:8000/chat --out eval/logs/eval_$$(date +%Y%m%d_%H%M%S).jsonl

plots:
	python3 eval/plot.py --logs eval/logs --out figures

clean:
	docker compose down -v
