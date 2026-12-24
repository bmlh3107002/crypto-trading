import { vi } from "vitest";
import type { Status } from "../api/client";

/** Trạng thái chung của app; ``over`` đổi từng phần cho từng test. */
export function status(over: Partial<Status> = {}): Status {
  return {
    safety: "PAUSED",
    mode: "PAPER",
    allows_new_orders: false,
    allowed_symbols: [],
    entry_blocks: [],
    binance_env: "TESTNET",
    ip_ban: null,
    api_key_check: "NOT_APPLICABLE",
    api_key_reasons: [],
    api_key_warnings: [],
    market_data: "NONE",
    clock: null,
    disks: [],
    candle_sources: [],
    official_sources: [],
    backup: { state: "DISABLED", finished_at: null, file: null, count: null, interval_hours: null },
    telegram: {
      setup: "OFF",
      watching: false,
      last_sent_at: null,
      error: null,
      last_error: null,
      error_at: null,
      waiting: null,
      order_strategies: [],
    },
    ...over,
  };
}

/** Kết quả hỏi định kỳ như ``usePolling`` trả. */
export function polled<T>(data: T | null, extra: Partial<{ loading: boolean; stale: boolean }> = {}) {
  return {
    data,
    loading: false,
    connection: "live" as const,
    stale: false,
    lastSuccessAt: 0,
    refresh: vi.fn(),
    ...extra,
  };
}
