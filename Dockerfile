# Optional: run yt2insta in Docker so it keeps going in the background.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
COPY app/pyproject.toml app/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app/ ./
RUN uv sync --frozen --no-dev
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["uv", "run", "--no-sync", "python", "-m", "yt2insta", "--env", "/config/.env"]
