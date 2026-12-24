import type { LedgerView, LossBook, LossPeriod } from "../api/client";

/** Vốn 1.000: mức ngày 50, tức 5 %. ``used``, ``left``, ``percent`` tính như máy chủ, trừ khi ghi đè. */
export const lossPeriod = (over: Partial<LossPeriod> = {}): LossPeriod => {
  const realized = Number(over.realized ?? 0);
  const limit = Number(over.limit ?? 50);
  return {
    start: "2026-12-23T00:00:00Z",
    until: "2026-12-24T00:00:00Z",
    base: "1000",
    limit: String(limit),
    percent: String(Number(over.base ?? 1000) > 0 ? (limit / Number(over.base ?? 1000)) * 100 : 5),
    realized: "0",
    fees: "0",
    funding: "0",
    worst: String(Math.min(realized, 0)),
    hit: false,
    used: String(Math.max(-realized, 0)),
    left: String(over.hit ? 0 : Math.max(limit + Math.min(realized, 0), 0)),
    moved: "0",
    ...over,
  };
};

export const lossBook = (over: Partial<LossBook> = {}): LossBook => ({
  env: "MAINNET",
  read_at: "2026-12-23T16:00:05Z",
  history_at: "2026-12-23T15:58:05Z",
  equity: "1000",
  capital: "1000",
  floating: "0",
  open_risk: "0",
  day: lossPeriod(),
  week: lossPeriod({ start: "2026-12-21T00:00:00Z", until: "2026-12-28T00:00:00Z", limit: "100" }),
  unexplained: "0",
  unpriced: [],
  unknown_kinds: [],
  open_risk_partial: false,
  ...over,
});

export const lossView = (over: Partial<LossBook> = {}): LedgerView => ({
  status: "OK",
  env: "MAINNET",
  problem: null,
  book: lossBook(over),
});
