import type { Status } from "../api/client";
import type { BadgeTone } from "../components/ui/Badge";

export const SAFETY_TONE: Record<Status["safety"], BadgeTone> = { ACTIVE: "profit", PAUSED: "gold", HALTED: "loss" };

/** Dữ liệu nến: chỉ HEALTHY được xanh. Dùng chung cho Hệ thống và Thị trường. */
export const CANDLE_TONE: Record<Status["candle_sources"][number]["status"], BadgeTone> = {
  HEALTHY: "profit",
  STALE: "loss",
  INVALID: "loss",
  MISSING: "gold",
};
