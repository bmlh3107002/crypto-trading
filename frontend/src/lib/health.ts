import type { Status } from "../api/client";
import { telegramState } from "../components/system/TelegramCard";

const HEALTH = ["clock", "disk", "backup", "candles", "sources", "telegram", "key"] as const;
export type Health = (typeof HEALTH)[number];

/** Những phần của máy và dữ liệu đang cần người xem. Không đo được cũng kể là cần xem, trừ phần người dùng
 * cố ý chưa cài (sao lưu, Telegram). Trang Tổng quan chỉ nêu tên, chi tiết ở trang Hệ thống. */
export function needsLook(s: Status): Health[] {
  const telegram = telegramState(s.telegram);
  const bad: Record<Health, boolean> = {
    clock: !s.clock || s.clock.host_state !== "OK" || s.clock.binance_state !== "OK",
    disk: s.disks.some((d) => d.state !== "OK"),
    backup: s.backup.state !== "OK" && s.backup.state !== "DISABLED",
    candles: s.candle_sources.some((c) => c.status !== "HEALTHY"),
    sources: s.official_sources.some((x) => x.status !== "HEALTHY"),
    telegram: telegram !== "OK" && telegram !== "OFF",
    key: s.api_key_check === "FAILED" || s.api_key_check === "UNKNOWN" || s.api_key_warnings.length > 0,
  };
  return HEALTH.filter((k) => bad[k]);
}
