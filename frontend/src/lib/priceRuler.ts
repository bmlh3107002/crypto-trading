import type { AccountPosition } from "../api/client";

/** Chỉ những gì thước cần. Chưa có giá đang chạy hoặc giá vào thì không vẽ. */
type Priced = Pick<AccountPosition, "side" | "liquidation" | "exits" | "protection"> & { mark: string | null; entry: string | null };

/** Hai đầu thanh chừa một đoạn, để vạch ở mép không bị cắt. Đơn vị: % chiều dài thanh. */
const PAD = 4;

export interface Ruler {
  mark: number;
  entry: number;
  liquidation: number | null;
  stops: number[];
  /** Từ giá đang chạy tới SL xa nhất. */
  covered: [number, number] | null;
  /** Phần không có SL che: từ đó tới giá thanh lý, hoặc tới hết thanh khi sàn không nêu giá thanh lý. */
  open: [number, number] | null;
}

/** Vị trí các mức giá trên thanh, giá thấp bên trái. Chỉ để vẽ, không dùng để tính tiền. */
export function priceRuler(p: Priced): Ruler | null {
  if (p.mark === null || p.entry === null) return null;
  const mark = Number(p.mark);
  const entry = Number(p.entry);
  const liquidation = p.liquidation === null ? null : Number(p.liquidation);
  const stops = countedStops(p).map((x) => Number(x.trigger));
  const all = [mark, entry, ...stops, ...(liquidation === null ? [] : [liquidation])];
  const low = Math.min(...all);
  const high = Math.max(...all);
  const at = (v: number) => (high === low ? 50 : PAD + ((v - low) / (high - low)) * (100 - 2 * PAD));
  const span = (a: number, b: number): [number, number] => [Math.min(a, b), Math.max(a, b)];

  // Đi về phía lỗ: mua thì giá xuống, bán thì giá lên. SL mà giá đã đi qua thì không che gì thêm.
  const down = p.side === "LONG";
  const further = (a: number, b: number) => (down ? Math.min(a, b) : Math.max(a, b));
  const reach = stops.reduce(further, mark);
  const end = liquidation === null ? (down ? 0 : 100) : at(further(reach, liquidation));
  return {
    mark: at(mark),
    entry: at(entry),
    liquidation: liquidation === null ? null : at(liquidation),
    stops: stops.map(at),
    covered: reach === mark ? null : span(at(mark), at(reach)),
    open: p.protection === "FULL" || end === at(reach) ? null : span(at(reach), end),
  };
}

/** Các lệnh máy chủ đã tính là SL. */
export function countedStops(p: Pick<AccountPosition, "exits">) {
  return p.exits.filter((x) => x.counted && x.trigger != null);
}
