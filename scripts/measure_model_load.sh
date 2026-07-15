#!/usr/bin/env bash
# Measures cold vs warm model load using Ollama's own load_duration (nanoseconds)
# from /api/generate. Cold = right after container restart; warm = second call.
set -euo pipefail
MODEL="${1:-llama3.2:1b}"
HOST="${OLLAMA_URL:-http://localhost:11434}"

gen() {
  curl -s "$HOST/api/generate" \
    -d "{\"model\":\"$MODEL\",\"prompt\":\"Say OK.\",\"stream\":false}"
}
ns_to_ms() { python3 -c "import sys; print(round(int(sys.argv[1])/1e6,1))" "$1"; }

echo ">> restarting nta-ollama for a cold start..."
docker restart nta-ollama >/dev/null
until curl -s "$HOST/api/tags" >/dev/null 2>&1; do sleep 1; done

echo ">> cold inference ($MODEL)..."
COLD=$(gen)
COLD_LOAD=$(echo "$COLD" | python3 -c "import sys,json; print(json.load(sys.stdin)['load_duration'])")
COLD_TOTAL=$(echo "$COLD" | python3 -c "import sys,json; print(json.load(sys.stdin)['total_duration'])")

echo ">> warm inference..."
WARM=$(gen)
WARM_LOAD=$(echo "$WARM" | python3 -c "import sys,json; print(json.load(sys.stdin)['load_duration'])")
WARM_TOTAL=$(echo "$WARM" | python3 -c "import sys,json; print(json.load(sys.stdin)['total_duration'])")

echo ""
echo "model            : $MODEL"
echo "cold load_ms     : $(ns_to_ms "$COLD_LOAD")"
echo "cold total_ms    : $(ns_to_ms "$COLD_TOTAL")"
echo "warm load_ms     : $(ns_to_ms "$WARM_LOAD")"
echo "warm total_ms    : $(ns_to_ms "$WARM_TOTAL")"
echo ""
echo "(record these in README / report — Setup + Performance sections)"
