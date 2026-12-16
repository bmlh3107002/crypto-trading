#!/bin/sh
# Backend trong Docker. Migration + quy tắc khởi động chạy trong create_app_from_env (DB-01, DB-03).
# --no-access-log: access log của uvicorn ghi cả query string (OPS-06 thay bằng log riêng).
# Chỉ nghe trong mạng Docker; ra ngoài qua nginx (frontend) ở 127.0.0.1:8090.
set -eu
exec uvicorn --factory crypto_trading.api.main:create_app_from_env \
  --host 0.0.0.0 --port 8000 --no-access-log --no-server-header
