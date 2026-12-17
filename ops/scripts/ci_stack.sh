#!/bin/bash
# Kiểm thử CẢ HỆ THỐNG bằng Docker (OPS-05; dùng trong CI, chạy tay cũng được):
#   1. build image, dựng compose với bí mật NGẪU NHIÊN (không in ra)
#   2. e2e_smoke.py: health, Host lạ, origin lạ, đăng nhập, cookie, kill switch, nhập lại mật khẩu
#   3. break-glass HALT từ CLI → khởi động lại backend → vẫn HALTED
#   4. sao lưu → đổi dữ liệu → khôi phục khi backend chạy phải BỊ TỪ CHỐI → dừng backend →
#      khôi phục → dữ liệu về đúng bản sao lưu, trigger chỉ-thêm còn, đăng nhập lại được
#   5. quét log mọi container tìm bí mật
# Container có tên cố định ct-*: chạy tay thì gỡ hệ thống đang có trước (docker compose down — giữ volume).
# Nguồn: gold_trading@72b7dd2 ops/scripts/ci_stack.sh (bỏ Keycloak, MT5, nến mẫu).
set -euo pipefail
cd "$(dirname "$0")/../.."
if docker ps -a --format '{{.Names}}' | grep -qE '^ct-(db|backend|backup|frontend)$'; then
  echo "Đang có container ct-* (kể cả đã dừng) — gỡ trước: docker compose down (giữ volume)" >&2
  exit 1
fi
WORK="$(mktemp -d)"
PROJECT="ct_ci_$$"
rnd() { python3 -c "import secrets; print(secrets.token_hex(24))"; }
DB_PW="$(rnd)"
export CT_E2E_PASSWORD="Dash-$(rnd)"
PORT="${CT_CI_PORT:-8090}"
BASE="http://localhost:$PORT"
mkdir -p "$WORK/backups"
# .env tạm thời đủ biến bắt buộc để compose build / dựng.
write_env() {
  cat > "$WORK/.env" <<EOT
CT_DB_PASSWORD=$DB_PW
CT_BINANCE_ENV=TESTNET
CT_PUBLIC_URL=$BASE
CT_DASHBOARD_PASSWORD_HASH=$1
CT_DASHBOARD_PORT=$PORT
CT_BACKUP_DIR=$WORK/backups
CT_BACKUP_START_DELAY_S=86400
EOT
}
write_env "scrypt:1:1:1:x:y"
DC="docker compose -p $PROJECT --env-file $WORK/.env"
cleanup() {
  $DC logs --no-color > "$WORK/all.log" 2>&1 || true
  $DC down -v >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== 1. Build + dựng hệ thống"
$DC build --quiet
HASH="$(docker run --rm -e CT_E2E_PASSWORD crypto-trading/backend:latest python -c \
  'import os; from crypto_trading.security.password import hash_password; print(hash_password(os.environ["CT_E2E_PASSWORD"]))')"
write_env "$HASH"
$DC up -d --no-build

wait_healthy() {
  local s=""
  for _ in $(seq 1 60); do
    s="$($DC ps --format '{{.Service}}={{.Health}}' | tr '\n' ' ')"
    if [[ "$s" == *"backend=healthy"* && "$s" == *"db=healthy"* ]] \
       && curl -fsS -o /dev/null "$BASE/api/health"; then return 0; fi
    sleep 3
  done
  echo "Dịch vụ không sẵn sàng: $s" >&2
  $DC logs --tail 60 >&2
  return 1
}
wait_healthy
Q() { $DC exec -T db psql -U ct -d crypto_trading -Atc "$1"; }

echo "== 2. Đầu-cuối: đăng nhập + kill switch"
python3 ops/scripts/e2e_smoke.py --base "$BASE" --expect-safety PAUSED --kill-switch

echo "== 3. Break-glass HALT từ CLI, khởi động lại vẫn HALTED"
$DC exec -T backend ct-break-glass halt --reason ci_kiem_thu
python3 ops/scripts/e2e_smoke.py --base "$BASE" --expect-safety HALTED
$DC restart backend
wait_healthy
python3 ops/scripts/e2e_smoke.py --base "$BASE" --expect-safety HALTED

echo "== 4. Sao lưu → đổi dữ liệu → khôi phục"
$DC exec -T backup /usr/local/bin/ct/backup.sh once 2>&1 | grep -v '^pg_dump: ' || true
[ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["result"])' "$WORK/backups/status.json")" = "OK" ] \
  || { echo "LỖI: status.json không OK" >&2; exit 1; }
COUNTS="select (select count(*) from safety_transitions) || ':' || (select count(*) from login_events) || ':' || (select count(*) from audit_log)"
before="$(Q "$COUNTS")"
python3 ops/scripts/e2e_smoke.py --base "$BASE" --expect-safety HALTED > /dev/null  # thêm login_events
changed="$(Q "$COUNTS")"
[ "$before" != "$changed" ] || { echo "LỖI: bước đổi dữ liệu không đổi gì" >&2; exit 1; }
if $DC run --rm -T backup restore latest > "$WORK/restore_running.log" 2>&1; then
  echo "LỖI: khôi phục chạy được khi backend đang chạy" >&2; exit 1
fi
grep -q "docker compose stop backend" "$WORK/restore_running.log" \
  || { echo "LỖI: từ chối nhưng sai lý do" >&2; cat "$WORK/restore_running.log" >&2; exit 1; }
[ "$(Q "$COUNTS")" = "$changed" ] || { echo "LỖI: lần khôi phục bị từ chối vẫn đổi DB" >&2; exit 1; }
$DC stop backend
$DC run --rm -T backup restore latest 2>&1 | grep -v "^pg_restore: \(warning\|detail\|hint\)" | tail -2
$DC up -d --no-build
wait_healthy
after="$(Q "$COUNTS")"
echo "trước=$before đã đổi=$changed sau khôi phục=$after"
[ "$before" = "$after" ] || { echo "LỖI: dữ liệu sau khôi phục không khớp bản sao lưu" >&2; exit 1; }
if Q "update safety_transitions set reason_code='X'" > /dev/null 2>&1; then
  echo "LỖI: mất trigger chỉ-thêm sau khôi phục" >&2; exit 1
fi
[ "$(Q "select count(*) from pg_stat_activity where datname='crypto_trading' and backend_type='TimescaleDB Background Worker Scheduler'")" -ge 1 ] \
  || { echo "LỖI: worker nền TimescaleDB không chạy sau khôi phục" >&2; exit 1; }
python3 ops/scripts/e2e_smoke.py --base "$BASE" --expect-safety HALTED > /dev/null
echo "đạt: khôi phục đúng, trigger còn, worker nền chạy, đăng nhập lại được"

echo "== 5. Quét log tìm bí mật"
$DC logs --no-color > "$WORK/all.log" 2>&1
leak=0
for s in "$DB_PW" "$CT_E2E_PASSWORD" "$HASH"; do
  if grep -qF -- "$s" "$WORK/all.log"; then leak=1; echo "LỖI: một bí mật xuất hiện trong log" >&2; fi
done
if grep -qE "__Host-ct_session=[A-Za-z0-9_-]{8,}" "$WORK/all.log"; then
  leak=1; echo "LỖI: cookie phiên trong log" >&2
fi
if grep -qE "scrypt:[0-9]" "$WORK/all.log"; then leak=1; echo "LỖI: chuỗi băm mật khẩu trong log" >&2; fi
[ "$leak" = 0 ] && echo "Không có bí mật trong log ($(wc -l < "$WORK/all.log") dòng)"
exit "$leak"
