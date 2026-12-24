# syntax=docker/dockerfile:1
# Build context = GỐC repo (cần cả binance_gateway/). Xem docker-compose.yml.
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.13.15

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app/backend

# Cài dependency trước để tận dụng cache khi chỉ sửa code
COPY binance_gateway/pyproject.toml binance_gateway/uv.lock /app/binance_gateway/
COPY binance_gateway/src /app/binance_gateway/src
COPY binance_orders/pyproject.toml binance_orders/uv.lock /app/binance_orders/
COPY binance_orders/src /app/binance_orders/src
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/src ./src
COPY backend/scripts ./scripts
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
RUN uv sync --frozen --no-dev && chmod 0555 scripts/entrypoint.sh

# /state: chỗ ghi nhớ của ct-watchdog (docker-compose.canh-app.yml); backend không dùng.
RUN useradd --system --uid 10001 app && install -d -o app /state
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["/app/backend/scripts/entrypoint.sh"]
