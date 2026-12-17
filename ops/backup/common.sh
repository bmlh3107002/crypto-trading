#!/bin/bash
# Dùng chung cho backup.sh và restore.sh. Không bao giờ in mật khẩu (PGPASSWORD).
set -euo pipefail
# Bản sao lưu chứa toàn bộ DB (lịch sử Safety, audit, đăng nhập): chỉ chủ sở hữu đọc được.
umask 077
BACKUP_DIR="${BACKUP_DIR:-/backups}"
DUMP_DIR="$BACKUP_DIR/db"
# Biến PG* do compose đặt. Thiếu → dừng ngay, không đoán.
: "${PGHOST:?thiếu PGHOST}" "${PGUSER:?thiếu PGUSER}" "${PGDATABASE:?thiếu PGDATABASE}" \
  "${PGPASSWORD:?thiếu PGPASSWORD}"
export PGHOST PGUSER PGDATABASE PGPASSWORD
PREFIX="crypto_trading"
# Tên hợp lệ: crypto_trading-YYYYMMDDTHHMMSSZ.dump (UTC). Sắp theo TÊN, không theo giờ sửa file
# (chép / đồng bộ OneDrive làm đổi giờ sửa → "bản mới nhất" sai).
NAME_RE='^crypto_trading-[0-9]{8}T[0-9]{6}Z\.dump$'
# Bảng bắt buộc phải có trong bản sao lưu: chặn nhầm DB khác.
REQUIRED_TABLE="safety_transitions"

log() { printf '{"ts":"%s","logger":"backup","msg":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { log "LỖI: $*"; echo "$*" >&2; exit 1; }

# int_in_range <tên> <giá trị> <min> <max>: số nguyên dương trong khoảng, không thì dừng.
int_in_range() {
  [[ "$2" =~ ^[0-9]+$ ]] && [ "$2" -ge "$3" ] && [ "$2" -le "$4" ] \
    || { echo "$1 phải là số nguyên trong [$3, $4], nhận '$2'" >&2; exit 2; }
}

disk_pct() { df -P "$BACKUP_DIR" | awk 'NR==2 {gsub("%","",$5); print $5}'; }

# Danh sách bản sao lưu hợp lệ, mới nhất trước. Image là Alpine (BusyBox): không dùng
# ``find -printf`` (không có) — lỗi này làm danh sách luôn rỗng (gặp khi test thật).
list_dumps() {
  [ -d "$DUMP_DIR" ] || return 0
  local f
  for f in "$DUMP_DIR"/"$PREFIX"-*.dump; do
    [ -f "$f" ] || continue
    f="${f##*/}"
    [[ "$f" =~ $NAME_RE ]] && printf '%s\n' "$f"
  done | sort -r
}

# verify_dump <file>: pg_restore đọc được + có bảng bắt buộc.
verify_dump() {
  local list
  list="$(pg_restore --list "$1" 2>/dev/null)" || return 1
  grep -Eq "TABLE DATA public $REQUIRED_TABLE " <<<"$list"
}
