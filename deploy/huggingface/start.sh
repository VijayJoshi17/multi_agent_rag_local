#!/bin/sh
# Hugging Face Space entrypoint: background helpers, then the API (serving the SPA) on 7860.
set -e
mkdir -p "$DATA_DIR/datasets"

# Local fallback LLM (used only when the hosted model errors or hits its rate limit).
ollama serve >/tmp/ollama.log 2>&1 &

# Code sandbox. Runs from its own folder: its module is also named `app`.
(cd sandbox && DATASETS_DIR="$DATA_DIR/datasets" \
  python -m uvicorn app:app --host 127.0.0.1 --port 8001 --log-level warning) &

exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 7860 \
  --proxy-headers --forwarded-allow-ips '*' --timeout-graceful-shutdown 10
