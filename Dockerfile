FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/tmp/hf_cache \
    XDG_CACHE_HOME=/tmp/cache \
    MPLCONFIGDIR=/tmp/matplotlib \
    PORT=7860

# System dependencies required for Whisper audio decoding (ffmpeg), soundfile, and native wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    build-essential \
    cmake \
    git \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces runs containers as non-root UID 1000
RUN useradd -m -u 1000 user

WORKDIR /app

# 1. Install Python dependencies first for optimal Docker layer caching
COPY --chown=user:user backend/requirements.txt /app/backend/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/backend/requirements.txt

# 2. Copy Backend application code, SQLite database & lesson media uploads
COPY --chown=user:user backend /app/backend

# 3. Copy pre-built Expo Mobile Web PWA bundle (includes 3D VRM models, animations, audio & icons)
COPY --chown=user:user frontend/dist /app/frontend/dist

# Ensure writable runtime directories for non-root user
RUN mkdir -p /app/backend/data /app/backend/uploads/audio /app/backend/uploads/avatars /app/backend/uploads/tts_cache /tmp/hf_cache /tmp/cache \
    && chown -R user:user /app /tmp/hf_cache /tmp/cache

USER user
WORKDIR /app/backend

EXPOSE 7860

# Hugging Face Spaces forwards traffic to app_port (7860) with reverse-proxy headers
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips='*'"]
