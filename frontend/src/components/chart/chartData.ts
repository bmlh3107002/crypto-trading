import type { UTCTimestamp } from "lightweight-charts";
import type { CandleOut, Timeframe } from "../../api/client";

const STEP: Record<Timeframe, number> = { "1h": 3600, "4h": 14400, "1d": 86400 };

export interface Slot {
  /** Mốc trên trục: đã dời theo giờ máy người xem. */
  time: UTCTimestamp;
  /** ``null`` = sàn / hệ thống thiếu nến ở mốc này. */
  candle: CandleOut | null;
}

/**
 * Nến → các ô liền nhau theo khung. Chỗ thiếu thành ô trống: thư viện vẽ các điểm sát nhau nên nếu
 * không chèn, nến trước và sau chỗ thiếu sẽ dính liền, che mất lỗ hổng.
 *
 * Thư viện hiểu mốc là UTC; dời theo độ lệch múi giờ **của nến mới nhất** (một số cố định nên mốc
 * luôn tăng dần, kể cả khi đổi giờ mùa hè). Nguồn ý tưởng: gold_trading@72b7dd2 ``chartTime.ts``.
 */
export function toSlots(
  candles: CandleOut[],
  tf: Timeframe,
  offsetMinutes: (d: Date) => number = (d) => d.getTimezoneOffset(),
): Slot[] {
  if (candles.length === 0) return [];
  const secs = candles.map((c) => Math.floor(Date.parse(c.open_time) / 1000));
  const shift = offsetMinutes(new Date(secs[secs.length - 1] * 1000)) * 60;
  const out: Slot[] = [];
  candles.forEach((candle, i) => {
    if (i > 0) {
      for (let s = secs[i - 1] + STEP[tf]; s < secs[i]; s += STEP[tf]) {
        out.push({ time: (s - shift) as UTCTimestamp, candle: null });
      }
    }
    out.push({ time: (secs[i] - shift) as UTCTimestamp, candle });
  });
  return out;
}
