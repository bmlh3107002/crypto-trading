const LOCALE = "vi-VN";

const num2 = new Intl.NumberFormat(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct1 = new Intl.NumberFormat(LOCALE, {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
const dateTime = new Intl.DateTimeFormat(LOCALE, {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const time = new Intl.DateTimeFormat(LOCALE, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

export const EMPTY = "—";

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  if (digits === 2) return num2.format(value);
  return new Intl.NumberFormat(LOCALE, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

const price = new Intl.NumberFormat(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 5 });

/** Giá broker: giữ đủ chữ số thật (2–5 số lẻ), không làm tròn về 2 số như số tiền. */
export function formatPrice(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  return price.format(value);
}

const anyPrice = new Intl.NumberFormat(LOCALE, { maximumSignificantDigits: 8 });
const anyQty = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 10 });

/** Giá của cặp bất kỳ: đồng vài phần triệu USDT vẫn đủ chữ số, không thành 0,00. */
export function formatAnyPrice(value: string): string {
  return anyPrice.format(Number(value));
}

const twoDigits = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 2 });
const sixDigits = new Intl.NumberFormat(LOCALE, { maximumSignificantDigits: 6 });

/** Giá trong ô hẹp: từ 1.000 trở lên lấy 2 số lẻ, dưới đó lấy 6 chữ số. Chỉ để nhìn. */
export function formatShortPrice(value: string): string {
  const v = Number(value);
  return (Math.abs(v) >= 1000 ? twoDigits : sixDigits).format(v);
}

/** Khối lượng đúng như sàn trả, không làm tròn. */
export function formatQty(value: string): string {
  return anyQty.format(Number(value));
}

/** value là tỷ lệ 0..1 */
export function formatPercent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  return pct1.format(value);
}

/** Số tiền kèm đơn vị (USD/USDT không phải lúc nào cũng là mã ISO nên ghép thủ công). */
/** Phần trăm có dấu: +0,8% / -0,8% / 0,0% */
export function formatSignedPercent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  return `${value > 0 ? "+" : ""}${pct1.format(value)}`;
}

export function formatMoney(value: number | null | undefined, unit = "USD"): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  return `${num2.format(value)} ${unit}`;
}

export function formatSignedMoney(value: number | null | undefined, unit = "USD"): string {
  if (value == null || !Number.isFinite(value)) return EMPTY;
  const sign = value > 0 ? "+" : "";
  return `${sign}${formatMoney(value, unit)}`;
}

export type Tone = "profit" | "loss" | "neutral";

export function pnlTone(value: number | null | undefined): Tone {
  if (value == null || !Number.isFinite(value) || value === 0) return "neutral";
  return value > 0 ? "profit" : "loss";
}

function toDate(value: string | Date | null | undefined): Date | null {
  if (value == null) return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatDateTime(value: string | Date | null | undefined): string {
  const d = toDate(value);
  return d ? dateTime.format(d) : EMPTY;
}

export function formatTime(value: string | Date | null | undefined): string {
  const d = toDate(value);
  return d ? time.format(d) : EMPTY;
}

/** dd/MM theo giờ máy người xem (ghép tay để không phụ thuộc cách trình duyệt định dạng vi-VN). */
export function formatDayMonth(value: string | Date | null | undefined): string {
  const d = toDate(value);
  if (!d) return EMPTY;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}`;
}

/** "HH:mm dd/MM" theo giờ máy người xem. */
export function formatShort(value: string | Date | null | undefined): string {
  return toDate(value) ? `${formatDateTime(value).slice(0, 5)} ${formatDayMonth(value)}` : EMPTY;
}

const newYorkDay = new Intl.DateTimeFormat(LOCALE, {
  timeZone: "America/New_York",
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
});

/** Ngày theo New York, cho sự kiện chưa rõ giờ: đổi sang giờ máy sẽ dễ hiểu nhầm là có giờ. */
export function formatNewYorkDay(value: string | Date | null | undefined): string {
  const d = toDate(value);
  return d ? newYorkDay.format(d) : EMPTY;
}

/** "1000", "1000,5", "1000.50". Từ chối dấu ngăn nghìn: "1.000" là một nghìn hay là một? */
export function parseAmount(text: string): number | null {
  const s = text.trim();
  return /^\d{1,9}([.,]\d{1,2})?$/.test(s) ? Number(s.replace(",", ".")) : null;
}

/** Số tiền còn được dùng: làm tròn xuống, để không hiện nhiều hơn thật. */
export const floorUsdt = (v: string) => formatMoney(Math.floor(Number(v) * 100 + 1e-6) / 100, "USDT");
/** Số tiền cần có: làm tròn lên, để không hiện ít hơn thật. */
export const ceilUsdt = (v: string) => formatMoney(Math.ceil(Number(v) * 100 - 1e-6) / 100, "USDT");
