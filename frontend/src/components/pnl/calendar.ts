import type { PnlDay } from "../../api/client";

/** Ngày của sổ bắt đầu 00:00 UTC (7 giờ sáng Việt Nam) nên mọi phép tính ngày ở đây đều theo UTC. */
const DAY = 86_400_000;
const pad = (n: number) => String(n).padStart(2, "0");
export const dayKey = (d: Date) => `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
export const monthKey = (key: string) => key.slice(0, 7);
/** "2026-12-24" → "24/12" */
export const shortDay = (key: string) => `${key.slice(8)}/${key.slice(5, 7)}`;

export function addMonths(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  return dayKey(new Date(Date.UTC(y!, m! - 1 + n, 1))).slice(0, 7);
}

/** Các tuần của tháng, thứ Hai đứng đầu; ``null`` = ô của tháng khác. */
export function weeksOf(month: string): (string | null)[][] {
  const first = new Date(`${month}-01T00:00:00Z`);
  const count = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  const cells: (string | null)[] = Array<null>((first.getUTCDay() + 6) % 7).fill(null);
  for (let d = 1; d <= count; d++) cells.push(`${month}-${pad(d)}`);
  while (cells.length % 7) cells.push(null);
  return Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
}

export interface Total {
  result: number;
  closed: number;
  won: number;
  lost: number;
  partial: boolean;
  /** Có ngày chưa rõ số lệnh nên ``closed`` là ít nhất. */
  unsure: boolean;
}

/** Dưới nửa xu thì coi là hòa. */
export const sign = (v: number) => (Math.abs(v) < 0.005 ? 0 : Math.sign(v));

export function total(days: PnlDay[]): Total {
  const out: Total = { result: 0, closed: 0, won: 0, lost: 0, partial: false, unsure: false };
  for (const d of days) {
    const v = Number(d.result);
    out.result += v;
    out.closed += d.closed ?? 0;
    out.unsure ||= d.closed === null;
    out.won += sign(v) > 0 ? 1 : 0;
    out.lost += sign(v) < 0 ? 1 : 0;
    out.partial ||= d.partial;
  }
  return out;
}

/** ``n`` ngày gần nhất, tính cả hôm nay. */
export function lastDays(days: PnlDay[], n: number, now: Date): PnlDay[] {
  const from = dayKey(new Date(now.getTime() - (n - 1) * DAY));
  return days.filter((d) => d.day >= from);
}

const two = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const none = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });
const one = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });

/** Số trong ô hẹp, luôn có dấu. Số đủ nằm ở dòng chi tiết. */
export function cellText(v: number): string {
  if (sign(v) === 0) return "0";
  const a = Math.abs(v);
  const text = a < 100 ? two.format(a) : a < 10_000 ? none.format(a) : a < 1e6 ? `${one.format(a / 1000)}k` : `${one.format(a / 1e6)}tr`;
  return `${v > 0 ? "+" : "-"}${text}`;
}
