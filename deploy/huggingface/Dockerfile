# Single-container image for a free Hugging Face Docker Space (2 vCPU / 16 GB, one port).
# The Compose setup in the repo root stays the production deployment; this packs the same app
# into one container: FastAPI serves the built SPA + API, Qdrant runs embedded, and the sandbox
# and a small Ollama model (fallback when the free hosted LLM is rate-limited) run alongside.
# Build context: repository root (the deploy workflow copies this file to ./Dockerfile).

# ---------- 1. frontend ----------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 2. python env + embedding/reranker models ----------
FROM python:3.12-slim AS py
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HOME=/opt/hf
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY backend/pyproject.toml /build/
COPY backend/app /build/app
# Backend deps already cover the sandbox (fastapi, uvicorn, pandas, openpyxl, tabulate).
RUN pip install /build
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

# ---------- 3. ollama + fallback model ----------
FROM ollama/ollama:latest AS ollama
ARG FALLBACK_MODEL=qwen2.5:1.5b-instruct
RUN (ollama serve >/dev/null 2>&1 &) && sleep 8 && ollama pull ${FALLBACK_MODEL} \
    && rm -rf /usr/lib/ollama/cuda* /usr/lib/ollama/rocm* /usr/lib/ollama/vulkan*

# ---------- runtime ----------
FROM python:3.12-slim
RUN useradd -m -u 1000 user
COPY --from=py /opt/venv /opt/venv
COPY --from=py --chown=user /opt/hf /opt/hf
COPY --from=ollama /usr/bin/ollama /usr/bin/ollama
COPY --from=ollama /usr/lib/ollama /usr/lib/ollama
COPY --from=ollama --chown=user /root/.ollama/models /opt/ollama/models

ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/opt/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    OLLAMA_MODELS=/opt/ollama/models OLLAMA_HOST=127.0.0.1:11434 OLLAMA_KEEP_ALIVE=30m \
    ENVIRONMENT=prod LOG_JSON=true \
    DEMO_MODE=true DEMO_UPLOADS=true MAX_UPLOAD_MB=8 MAX_ZIP_UNCOMPRESSED_MB=40 \
    DATA_DIR=/home/user/data DATABASE_URL=sqlite+aiosqlite:////home/user/data/app.db \
    QDRANT_PATH=/home/user/data/qdrant STATIC_DIR=/home/user/app/static \
    SANDBOX_URL=http://127.0.0.1:8001 \
    LLM_FALLBACK_BASE_URL=http://127.0.0.1:11434/v1 LLM_FALLBACK_MODEL=qwen2.5:1.5b-instruct \
    RATE_LIMIT_CHAT=6/minute RATE_LIMIT_UPLOAD=10/minute CORS_ORIGINS=

WORKDIR /home/user/app
COPY --chown=user backend/app ./app
COPY --chown=user backend/eval/corpus ./eval/corpus
COPY --chown=user backend/demo ./demo
COPY --chown=user sandbox/app.py sandbox/runner.py ./sandbox/
COPY --chown=user --from=web /web/dist ./static
COPY --chown=user deploy/huggingface/start.sh ./start.sh
RUN chmod +x start.sh
USER user

EXPOSE 7860
CMD ["./start.sh"]
