#!/usr/bin/env bash
# Chạy backend dev (127.0.0.1:8000) với biến lấy từ backend/.env.dev.local (git bỏ qua).
# Tạo file đó theo mẫu backend/.env.example; mật khẩu: uv run ct-hash-password.
set -euo pipefail
cd "$(dirname "$0")/../../backend"
if [[ ! -f .env.dev.local ]]; then
  echo "Thiếu backend/.env.dev.local (xem backend/.env.example)" >&2
  exit 2
fi
set -a
# shellcheck disable=SC1091
source .env.dev.local
set +a
exec uv run uvicorn --factory crypto_trading.api.main:create_app_from_env --host 127.0.0.1 --port 8000
