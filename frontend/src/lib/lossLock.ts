import type { RiskBudget } from "../api/client";

/** Câu báo khóa vì lỗ: theo ngày hay tuần, và lỗ tới đúng mức hay chỉ còn không đủ chỗ (DEC-63). */
export function lossLockKey(lock: NonNullable<RiskBudget["lock"]>) {
  return `${lock.by === "WEEK" ? "WEEK" : "DAY"}${lock.no_room ? "_NO_ROOM" : ""}` as const;
}
