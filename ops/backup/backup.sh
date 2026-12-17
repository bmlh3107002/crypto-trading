#!/bin/bash
# Sao lưu DB định kỳ ra BACKUP_DIR (bind mount ra máy người dùng — CT_BACKUP_DIR).
#   backup.sh loop     chạy nền: đợi CT_BACKUP_START_DELAY_S giây (mặc định 300), sao lưu nếu bản
#                      gần nhất đã cũ hơn CT_BACKUP_INTERVAL_HOURS giờ (mặc định 24); kiểm lại mỗi
#                      15 phút
#   backup.sh once     sao lưu một lần rồi thoát (mã thoát ≠ 0 nếu lỗi)
#   backup.sh restore  chuyển sang restore.sh
# Mỗi bản: .dump (pg_dump -Fc) + .sha256. Ghi ra file tạm, kiểm bằng pg_restore --list (và phải
# có bảng safety_transitions), rồi mới đổi tên: bản dở dang không bao giờ mang tên hợp lệ.
# Giữ CT_BACKUP_KEEP bản (mặc định 14). Trạng thái cho Dashboard: BACKUP_DIR/status.json.
# Nguồn: gold_trading@72b7dd2 ops/backup/backup.sh. Khác: bỏ Keycloak; kiểm số KEEP (=0 sẽ xóa
# sạch); sắp theo tên thay vì giờ sửa file; kiểm bảng bắt buộc; status.json ghi nguyên tử.
source /usr/local/bin/ct/common.sh
INTERVAL_H="${CT_BACKUP_INTERVAL_HOURS:-24}"
KEEP="${CT_BACKUP_KEEP:-14}"
START_DELAY="${CT_BACKUP_START_DELAY_S:-300}"
int_in_range CT_BACKUP_INTERVAL_HOURS "$INTERVAL_H" 1 168
int_in_range CT_BACKUP_KEEP "$KEEP" 1 365
int_in_range CT_BACKUP_START_DELAY_S "$START_DELAY" 0 86400

prepare_dirs() {
  mkdir -p "$DUMP_DIR"
  # Thư mục gốc đọc được (backend đọc status.json, chỉ đọc); thư mục chứa bản sao lưu thì không.
  chmod 755 "$BACKUP_DIR"
  chmod 700 "$DUMP_DIR"
  rm -f "$DUMP_DIR"/.tmp-* 2>/dev/null || true
}

dump_one() {
  local ts final tmp
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  final="$DUMP_DIR/$PREFIX-$ts.dump"
  tmp="$DUMP_DIR/.tmp-$PREFIX-$ts.dump"
  pg_dump -Fc --no-password -f "$tmp" || { rm -f "$tmp"; return 1; }
  verify_dump "$tmp" || { rm -f "$tmp"; log "Bản vừa tạo không đọc được / thiếu bảng $REQUIRED_TABLE"; return 1; }
  ( cd "$DUMP_DIR" && printf '%s  %s\n' "$(sha256sum "$(basename "$tmp")" | awk '{print $1}')" \
      "$(basename "$final")" > "$final.sha256" )
  mv "$tmp" "$final"
  # Xoay vòng: giữ KEEP bản mới nhất (theo tên). Bản vừa tạo luôn đứng đầu nên không bị xóa.
  list_dumps | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f "$DUMP_DIR/$old" "$DUMP_DIR/$old.sha256"
  done
  echo "$final"
}

write_status() {
  local result="$1" detail="$2" file="$3" tmp="$BACKUP_DIR/.status.json.tmp"
  printf '{"result":"%s","detail":"%s","finished_at":"%s","file":"%s","count":%s,"disk_used_pct":%s,"interval_hours":%s,"keep":%s}\n' \
    "$result" "$detail" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "$file")" \
    "$(list_dumps | wc -l)" "$(disk_pct)" "$INTERVAL_H" "$KEEP" > "$tmp"
  chmod 644 "$tmp"
  mv "$tmp" "$BACKUP_DIR/status.json"
}

run_once() {
  prepare_dirs
  local file
  if ! file="$(dump_one)"; then
    log "Sao lưu THẤT BẠI"
    write_status FAILED "DUMP_FAILED" ""
    return 1
  fi
  write_status OK "" "$file"
  log "Sao lưu xong: $(basename "$file"); ổ đĩa $(disk_pct)%"
  if [ "$(disk_pct)" -gt 85 ]; then log "CẢNH BÁO: ổ chứa bản sao lưu đã dùng $(disk_pct)%"; fi
}

# Giờ (epoch) của bản mới nhất, lấy từ TÊN file.
latest_epoch() {
  local latest ts
  latest="$(list_dumps | head -n 1)"
  [ -n "$latest" ] || return 1
  ts="${latest#"$PREFIX"-}"; ts="${ts%.dump}"
  date -u -d "${ts:0:4}-${ts:4:2}-${ts:6:2} ${ts:9:2}:${ts:11:2}:${ts:13:2}" +%s
}

is_due() {
  local last
  last="$(latest_epoch)" || return 0
  [ "$(( $(date -u +%s) - last ))" -ge "$(( INTERVAL_H * 3600 ))" ]
}

case "${1:-loop}" in
  once) run_once ;;
  due) prepare_dirs; if is_due; then echo yes; else echo no; fi ;;  # dùng trong test
  restore) shift; exec /usr/local/bin/ct/restore.sh "$@" ;;
  loop)
    log "Bắt đầu: mỗi ${INTERVAL_H} giờ, giữ ${KEEP} bản, thư mục $BACKUP_DIR"
    # Đợi backend chạy migration xong rồi mới sao lưu.
    sleep "$START_DELAY"
    while true; do
      if is_due; then run_once || log "Sẽ thử lại sau 15 phút"; fi
      sleep 900
    done ;;
  *) echo "Dùng: backup.sh loop|once|restore ..." >&2; exit 2 ;;
esac
