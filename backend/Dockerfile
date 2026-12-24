# syntax=docker/dockerfile:1
FROM python:3.11-slim

ARG PIP_INDEX_URL=https://pypi.org/simple
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121
# Set to "true" to bake PyTorch + CosyVoice inference deps into the image.
# The CosyVoice source tree and model weights are mounted at runtime (not baked in).
ARG INSTALL_COSYVOICE=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app \
    DATA_DIR=/data \
    PYTHONUTF8=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-cosyvoice.txt ./
RUN pip install -i "${PIP_INDEX_URL}" -r requirements.txt

RUN if [ "${INSTALL_COSYVOICE}" = "true" ]; then \
        pip install --index-url "${TORCH_INDEX_URL}" torch==2.3.1 torchaudio==2.3.1 && \
        pip install -i "${PIP_INDEX_URL}" --no-build-isolation -r requirements-cosyvoice.txt ; \
    fi

COPY app ./app
COPY scripts ./scripts

RUN mkdir -p /data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health >/dev/null || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
