FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
# Dev group included so the test suite runs inside the container (docker compose exec api pytest)
RUN uv sync --frozen
COPY . .
CMD ["sh", "start.sh"]
