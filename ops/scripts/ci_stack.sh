#!/bin/bash
# Kiểm thử CẢ HỆ THỐNG bằng Docker (OPS-05; dùng trong CI, chạy tay cũng được):
#   1. build image, dựng compose với bí mật NGẪU NHIÊN (không in ra)
#   2. e2e_smoke.py: health, Host lạ, origin lạ, đăng nhập, cookie, kill switch, nhập lại mật khẩu
#   3. break-glass HALT từ CLI → khởi động lại backend → vẫn HALTED
#   4. sao lưu → đổi dữ liệu → khôi phục khi backend chạy phải BỊ TỪ CHỐI → dừng backend →
#      khôi phục → dữ liệu về đúng bản sao lưu, trigger chỉ-thêm còn, đăng nhập lại được
#   5. quét log mọi container, kể cả phần canh app, tìm bí mật (scan_logs.py)
# Container có tên cố định ct-*: chạy tay thì gỡ hệ thống đang có trước (docker compose down — giữ volume).
# Nguồn: gold_trading@72b7dd2 ops/scripts/ci_stack.sh (bỏ Keycloak, MT5, nến mẫu).
set -euo pipefail
cd "$(dirname "$0")/../.."
if docker ps -a --format '{{.Names}}' | grep -qE '^ct-(db|backend|backup|frontend|canh-app)$'; then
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
mkdir -p "$WORK/backups" "$WORK/log"
# Bí mật GIẢ, đúng dạng thật, để bước 5 có cái mà tìm. TESTNET nên khóa Binance không được dùng tới;
# khóa xem tài khoản thì được gửi thật tới Testnet và bị từ chối (đường hay lọt khóa vào log nhất).
pick() { python3 -c "import secrets,string,sys; print(''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(int(sys.argv[1]))))" "$1"; }
digits() { python3 -c "import secrets; print(secrets.randbelow(9 * 10**9) + 10**9)"; }
TG_TOKEN="$(digits):$(pick 35)"
TG_CHAT="$(digits)"
API_KEY="$(pick 64)"
API_SECRET="$(pick 64)"
ACC_KEY="$(pick 64)"
ACC_SECRET="$(pick 64)"
DEMO_KEY="$(pick 64)"
DEMO_SECRET="$(pick 64)"
BEAT_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
export CT_E2E_COOKIES_OUT="$WORK/secrets"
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
CT_TELEGRAM_BOT_TOKEN=$TG_TOKEN
CT_TELEGRAM_CHAT_ID=$TG_CHAT
CT_BINANCE_API_KEY=$API_KEY
CT_BINANCE_API_SECRET=$API_SECRET
CT_ACCOUNT_ENV=TESTNET
CT_ACCOUNT_API_KEY=$ACC_KEY
CT_ACCOUNT_API_SECRET=$ACC_SECRET
CT_DEMO_TRADE_API_KEY=$DEMO_KEY
CT_DEMO_TRADE_API_SECRET=$DEMO_SECRET
CT_HEARTBEAT_URL=https://hc-ping.com/$BEAT_ID
EOT
}
write_env "scrypt:1:1:1:x:y"
DC="docker compose -p $PROJECT --env-file $WORK/.env"
DCW="docker compose -p ${PROJECT}_canh --env-file $WORK/.env -f docker-compose.canh-app.yml"
# Nhật ký CI phải đăng nhập GitHub mới xem được; ghi chú ``::error`` thì ai cũng đọc được. Bí mật ở
# đây đều là giả và chỉ sống trong lần chạy này.
LINE="?"
trap 'LINE=$LINENO' ERR
exec 2> >(tee -a "$WORK/stderr.txt" >&2)
tell() {
  sleep 1
  echo "::error::ci_stack.sh dừng ở dòng $LINE (mã $1)%0A$(tail -c 3000 "$WORK/stderr.txt" \
    | python3 -c 'import sys; print(sys.stdin.read().replace("%", "%25").replace(chr(13), "").replace(chr(10), "%0A"))')"
}
cleanup() {
  local code=$?
  [ "$code" = 0 ] || [ -z "${GITHUB_ACTIONS:-}" ] || tell "$code" || true
  $DCW down -v >/dev/null 2>&1 || true
  $DC down -v >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== 1. Build + dựng hệ thống"
$DC build --quiet
HASH="$(docker run --rm -e CT_E2E_PASSWORD crypto-trading/backend:latest python -c \
  'import os; from crypto_trading.security.password import hash_password; print(hash_password(os.environ["CT_E2E_PASSWORD"]))')"
write_env "$HASH"
cat > "$WORK/secrets" <<EOT
mật khẩu DB=$DB_PW
mật khẩu Dashboard=$CT_E2E_PASSWORD
chuỗi băm=$HASH
token Telegram=$TG_TOKEN
chat ID=$TG_CHAT
khóa Binance=$API_KEY
khóa bí mật Binance=$API_SECRET
khóa xem tài khoản=$ACC_KEY
khóa bí mật xem tài khoản=$ACC_SECRET
khóa sàn demo=$DEMO_KEY
khóa bí mật sàn demo=$DEMO_SECRET
địa chỉ báo mất điện=$BEAT_ID
EOT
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
$DCW up -d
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

echo "== 5. Quét log tìm bí mật (0-C11)"
# Buộc các đường dễ lộ phải chạy thật: gửi tin (token nằm trong URL) và hỏi phần canh app. Token giả
# nên Telegram phải từ chối; chữ in ra màn hình cũng quét như log.
if $DC exec -T backend ct-telegram test > "$WORK/log/ct-telegram.log" 2>&1; then
  echo "LỖI: token giả mà gửi được tin" >&2; exit 1
fi
$DCW exec -T canh-app ct-watchdog --check > "$WORK/log/ct-watchdog.log" 2>&1 || true
for s in db backend backup frontend; do
  $DC logs --no-color --no-log-prefix "$s" > "$WORK/log/$s.log" 2>&1
done
$DCW logs --no-color --no-log-prefix canh-app > "$WORK/log/canh-app.log" 2>&1
SCAN="python3 ops/scripts/scan_logs.py --secrets $WORK/secrets"
$SCAN "$WORK"/log/*.log
# Thử lại chính bộ quét: cấy từng bí mật vào log thật thì phải báo lộ (mã 1), không thì nó vô dụng.
n=0
while IFS= read -r line; do
  { cat "$WORK/log/backend.log"; echo "x ${line#*=} y"; } > "$WORK/planted.log"
  code=0; $SCAN "$WORK/planted.log" > /dev/null 2>&1 || code=$?
  [ "$code" = 1 ] || { echo "LỖI: cấy ${line%%=*} vào log mà không bị phát hiện (mã $code)" >&2; exit 1; }
  n=$((n + 1))
done < "$WORK/secrets"
[ "$n" -ge 9 ] || { echo "LỖI: chỉ có $n bí mật để tìm" >&2; exit 1; }
echo "đạt: không có bí mật trong log; cấy thử $n bí mật đều bị phát hiện"
