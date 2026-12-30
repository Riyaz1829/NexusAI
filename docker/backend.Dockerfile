# NexusAI API (also used for the A2A bridge). CPU-only PyTorch.
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf
WORKDIR /app

COPY backend/requirements.lock.txt /tmp/requirements.lock.txt
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -r /tmp/requirements.lock.txt

# Bake the embedding model into the image so the container works offline.
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('${EMBEDDING_MODEL}')" \
    && chmod -R a+rX /opt/hf

COPY backend/ /app/backend/
COPY a2a_bridge/ /app/a2a_bridge/
COPY mcp_server/ /app/mcp_server/

RUN useradd --create-home --uid 10001 nexus && mkdir -p /data && chown nexus:nexus /data
USER nexus
WORKDIR /app/backend
ENV NEXUS_DATA_DIR=/data PYTHONPATH=/app HF_HUB_OFFLINE=1
# PORT: Render sets it (10000); Docker Compose leaves it unset, so 8000.
# FORWARDED_ALLOW_IPS: which proxies may set X-Forwarded-For (uvicorn reads it). Behind Render's proxy set it
# to "*" so rate limits and audit logs see client IPs; the default trusts only localhost.
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/v1/health').status==200 else 1)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --proxy-headers"]
