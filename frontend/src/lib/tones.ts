import type { Status } from "../api/client";
import type { BadgeTone } from "../components/ui/Badge";

/** Dữ liệu nến: chỉ HEALTHY được xanh. Dùng chung cho Tổng quan và Thị trường. */
export const CANDLE_TONE: Record<Status["candle_sources"][number]["status"], BadgeTone> = {
  HEALTHY: "profit",
  STALE: "loss",
  INVALID: "loss",
  MISSING: "gold",
};
