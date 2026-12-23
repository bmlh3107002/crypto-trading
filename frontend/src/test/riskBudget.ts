import type { RiskBudget } from "../api/client";

/** Vốn 1.000, chưa có lệnh nào; ``over`` đổi từng số cho từng test. */
export const budget = (over: Partial<RiskBudget> = {}): RiskBudget => ({
  at: "2026-12-23T03:00:00Z",
  capital: "1000.00",
  realized: "0",
  equity: "1000.00",
  per_trade: "20",
  held: "0",
  open_left: "20",
  day: {
    start: "2026-12-23T00:00:00Z",
    until: "2026-12-24T00:00:00Z",
    base: "1000.00",
    limit: "50",
    pnl: "0",
    left: "50",
  },
  week: {
    start: "2026-12-21T00:00:00Z",
    until: "2026-12-28T00:00:00Z",
    base: "1000.00",
    limit: "100",
    pnl: "0",
    left: "100",
  },
  allowed: "20",
  limited_by: "PER_TRADE",
  lock: null,
  ...over,
});
