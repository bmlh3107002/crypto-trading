import type { AccountView, BotView, LedgerView, LossBook } from "../../api/client";
import { dayKey, total } from "../pnl/calendar";

/** Bốn số đầu trang, cho cả tiền thật lẫn tiền giả. ``null`` = chưa biết, không bao giờ thay bằng 0. */
export interface Figures {
  wallet: number | null;
  unrealized: number | null;
  today: number | null;
  week: number | null;
  /** Lịch sử còn thiếu: số hôm nay, tuần này chưa phải số chốt. */
  partial: boolean;
}
const DAY = 86_400_000;
const num = (v: string | null | undefined) => (v == null ? null : Number(v));

/** Lịch sử có thể còn thiếu: không được coi là số chốt. */
export const incomplete = (b: LossBook) =>
  Number(b.unexplained) !== 0 || b.unpriced.length > 0 || b.unknown_kinds.length > 0;

/** Tiền giả: ngày và tuần cộng từ bảng lịch (gồm cả lệnh tập), nên luôn khớp với bảng lịch bên dưới. */
export function botFigures(v: BotView, now = new Date()): Figures {
  const monday = dayKey(new Date(now.getTime() - ((now.getUTCDay() + 6) % 7) * DAY));
  const today = total(v.days.filter((d) => d.day === dayKey(now)));
  const week = total(v.days.filter((d) => d.day >= monday));
  return {
    wallet: num(v.balance),
    unrealized: v.trade ? num(v.trade.unrealized) : v.read_at ? 0 : null,
    today: today.result,
    week: week.result,
    partial: week.partial,
  };
}

/** Tiền thật: số của sàn. ``ledger`` chưa đọc được thì ngày và tuần là chưa biết. */
export function realFigures(v: AccountView | null, ledger: LedgerView | null): Figures {
  const book = ledger?.status === "OK" ? (ledger.book ?? null) : null;
  return {
    wallet: num(v?.account?.wallet),
    unrealized: num(v?.account?.unrealized),
    today: num(book?.day.realized),
    week: num(book?.week.realized),
    partial: book !== null && incomplete(book),
  };
}
