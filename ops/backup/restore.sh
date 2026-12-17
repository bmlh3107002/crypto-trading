#!/bin/bash
# Khôi phục DB từ bản sao lưu (DB-04, case 0-C04, 0-C25).
#
#   docker compose stop backend
#   docker compose run --rm backup restore latest       # hoặc: restore crypto_trading-<giờ>.dump
#   docker compose up -d                                # backend áp quy tắc khởi động (DB-03)
#
# An toàn:
# - Tên file chỉ nhận dạng crypto_trading-YYYYMMDDTHHMMSSZ.dump (không đường dẫn → không đọc
#   file ngoài thư mục sao lưu). Kiểm SHA-256, pg_restore --list, có bảng safety_transitions.
#   Hỏng → TỪ CHỐI, không đụng DB.
# - TỪ CHỐI nếu còn kết nối tới DB (backend đang chạy giữ một kết nối "có mặt" + khóa advisory
#   suốt thời gian chạy — storage/presence.py — nên luôn bị phát hiện).
# - Khôi phục vào DB TẠM (<tên>_khoi_phuc) trước. Chỉ khi xong và kiểm đạt mới đổi tên:
#   DB hiện tại → <tên>_truoc_khoi_phuc (giữ lại để quay về), DB tạm → <tên>. Lỗi giữa chừng
#   → DB hiện tại không bị đụng.
# - Sau khôi phục, backend khởi động theo DB-03: ACTIVE → PAUSED, HALTED giữ, mode → PAPER.
# Nguồn: gold_trading@72b7dd2 ops/backup/restore.sh. Khác: khôi phục vào DB tạm rồi đổi tên (bot
# vàng DROP DB trước rồi mới khôi phục — lỗi giữa chừng là mất DB); chặn đường dẫn trong tên file;
# phát hiện backend bằng kết nối "có mặt".
source /usr/local/bin/ct/common.sh

which="${1:-}"
[ -n "$which" ] || { echo "Dùng: restore latest | crypto_trading-YYYYMMDDTHHMMSSZ.dump" >&2; exit 2; }
if [ "$which" = "latest" ]; then
  name="$(list_dumps | head -n 1)"
  [ -n "$name" ] || die "Không có bản sao lưu nào trong $DUMP_DIR"
else
  name="$which"
fi
[[ "$name" =~ $NAME_RE ]] || die "Tên file không hợp lệ: chỉ nhận crypto_trading-YYYYMMDDTHHMMSSZ.dump (không đường dẫn)"
file="$DUMP_DIR/$name"
[ -f "$file" ] || die "Không tìm thấy $name trong thư mục sao lưu"
[ -f "$file.sha256" ] || die "Thiếu $name.sha256: không khôi phục"
expected="$(awk '{print $1}' "$file.sha256")"
actual="$(sha256sum "$file" | awk '{print $1}')"
[[ "$expected" =~ ^[0-9a-f]{64}$ ]] && [ "$expected" = "$actual" ] \
  || die "SHA-256 KHÔNG KHỚP: file hỏng, không khôi phục"
verify_dump "$file" || die "pg_restore không đọc được file hoặc thiếu bảng $REQUIRED_TABLE: không khôi phục"

target="$PGDATABASE"
[[ "$target" =~ ^[a-z_][a-z0-9_]{0,40}$ ]] || die "Tên DB không hợp lệ"
tmpdb="${target}_khoi_phuc"
olddb="${target}_truoc_khoi_phuc"

sql() { psql -d postgres -v ON_ERROR_STOP=1 -Atqc "$1"; }
clients() {  # kết nối của ứng dụng tới DB $1 (bỏ worker nền TimescaleDB và chính phiên này)
  sql "SELECT count(*) FROM pg_stat_activity WHERE datname = '$1' AND pid <> pg_backend_pid() AND backend_type = 'client backend'"
}
allow() { sql "ALTER DATABASE \"$1\" ALLOW_CONNECTIONS $2" > /dev/null; }
exists() { [ "$(sql "SELECT count(*) FROM pg_database WHERE datname = '$1'")" = "1" ]; }

others="$(clients "$target")"
[ "$others" = "0" ] || die "Còn $others kết nối tới DB $target (backend đang chạy?). Chạy trước: docker compose stop backend"

log "Khôi phục từ $name vào DB tạm $tmpdb"
sql "DROP DATABASE IF EXISTS \"$tmpdb\" WITH (FORCE)" > /dev/null
sql "CREATE DATABASE \"$tmpdb\" OWNER \"$PGUSER\"" > /dev/null
cleanup_tmp() { sql "DROP DATABASE IF EXISTS \"$tmpdb\" WITH (FORCE)" > /dev/null 2>&1 || true; }
if ! { psql -d "$tmpdb" -v ON_ERROR_STOP=1 -qc "CREATE EXTENSION IF NOT EXISTS timescaledb" \
         -c "SELECT timescaledb_pre_restore()" > /dev/null \
       && pg_restore --no-owner --exit-on-error -d "$tmpdb" "$file" \
       && psql -d "$tmpdb" -v ON_ERROR_STOP=1 -qc "SELECT timescaledb_post_restore()" > /dev/null; }; then
  cleanup_tmp
  die "pg_restore lỗi: DB hiện tại KHÔNG bị đụng"
fi
# Kiểm DB vừa khôi phục: có phiên bản migration + đọc được bảng Safety.
if ! [ "$(psql -d "$tmpdb" -Atqc "SELECT count(*) FROM alembic_version" 2>/dev/null)" = "1" ] \
   || ! psql -d "$tmpdb" -Atqc "SELECT count(*) FROM $REQUIRED_TABLE" > /dev/null 2>&1; then
  cleanup_tmp
  die "DB khôi phục thiếu alembic_version / $REQUIRED_TABLE: DB hiện tại KHÔNG bị đụng"
fi

# --- Đổi tên ----------------------------------------------------------------------------------
# Chặn kết nối mới vào cả hai DB, kiểm lại không còn kết nối ứng dụng, dừng worker nền
# TimescaleDB (không vào lại được vì đã chặn), rồi đổi tên.
restore_allow() {  # chạy khi lỗi: mở lại kết nối cho mọi DB còn tồn tại
  for d in "$target" "$tmpdb" "$olddb"; do exists "$d" && allow "$d" true || true; done
}
trap 'restore_allow; log "Đổi tên lỗi — kiểm tra: psql -l (DB cũ nếu đã đổi tên: $olddb)"' ERR
exists "$target" && allow "$target" false
allow "$tmpdb" false
others="$(exists "$target" && clients "$target" || echo 0)"
if [ "$others" != "0" ]; then
  trap - ERR
  restore_allow
  cleanup_tmp
  die "Có $others kết nối mới tới DB $target trong lúc khôi phục: hủy, DB hiện tại KHÔNG bị đụng"
fi
for d in "$target" "$tmpdb"; do
  sql "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '$d' AND pid <> pg_backend_pid()" > /dev/null
done
for _ in $(seq 1 20); do
  [ "$(sql "SELECT count(*) FROM pg_stat_activity WHERE datname IN ('$target', '$tmpdb') AND pid <> pg_backend_pid()")" = "0" ] && break
  sleep 0.5
done
if exists "$target"; then
  sql "DROP DATABASE IF EXISTS \"$olddb\" WITH (FORCE)" > /dev/null
  sql "ALTER DATABASE \"$target\" RENAME TO \"$olddb\"" > /dev/null
  allow "$olddb" true
fi
sql "ALTER DATABASE \"$tmpdb\" RENAME TO \"$target\"" > /dev/null
allow "$target" true
trap - ERR
# Worker nền TimescaleDB của DB vừa đổi tên đã bị dừng ở trên và KHÔNG tự chạy lại (gặp khi diễn
# tập thật) → bật lại, nếu không các tác vụ nền (nén, xóa dữ liệu cũ...) sẽ âm thầm không chạy.
psql -d "$target" -v ON_ERROR_STOP=1 -Atqc "SELECT _timescaledb_functions.start_background_workers()" > /dev/null \
  || log "CẢNH BÁO: không bật lại được worker nền TimescaleDB — khởi động lại container db"
log "Khôi phục xong từ $name. DB trước đó giữ ở $olddb (xóa khi chắc chắn: DROP DATABASE $olddb). Chạy: docker compose up -d"
