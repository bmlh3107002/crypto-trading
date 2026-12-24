import { describe, expect, it } from "vitest";
import type { AccountPosition, ExitOrder } from "../api/client";
import { priceRuler } from "./priceRuler";

const stop = (trigger: string | null, counted = true): ExitOrder => ({
  kind: "STOP",
  trigger,
  counted,
  closes_all: false,
  qty: "1",
  limit: null,
  notes: [],
});
const at = (side: "LONG" | "SHORT", mark: number, liquidation: number | null, over: Partial<AccountPosition> = {}) =>
  priceRuler({
    symbol: "ETHUSDT",
    side,
    qty: "1",
    entry: "150",
    mark: String(mark),
    liquidation: liquidation === null ? null : String(liquidation),
    leverage: 10,
    isolated: true,
    margin: "10",
    margin_asset: "USDT",
    notional: "100",
    unrealized: "0",
    protection: "FULL",
    covered: "1",
    exits: [],
    other_orders: 0,
    ...over,
  })!;

// Thanh chừa 4% mỗi đầu: giá thấp nhất ở 4, cao nhất ở 96, giữa là 50.
describe("thước giá", () => {
  it("bán: lỗ về bên phải, có SL che hết thì không có đoạn đỏ", () => {
    const r = at("SHORT", 100, 200, { exits: [stop("175")] });
    expect(r).toEqual({ mark: 4, entry: 50, stops: [73], liquidation: 96, covered: [4, 73], open: null });
  });

  it("mua: lỗ về bên trái", () => {
    const r = at("LONG", 200, 100, { exits: [stop("125")] });
    expect(r).toEqual({ mark: 96, entry: 50, stops: [27], liquidation: 4, covered: [27, 96], open: null });
  });

  it("không có SL: đỏ từ giá đang chạy tới giá thanh lý", () => {
    expect(at("SHORT", 100, 200, { protection: "NONE" })).toMatchObject({ covered: null, open: [4, 96] });
    expect(at("LONG", 175, 100, { protection: "NONE" })).toMatchObject({ covered: null, open: [4, 96] });
  });

  it("SL che một phần: xanh tới SL xa nhất, đỏ từ đó tới thanh lý", () => {
    const r = at("SHORT", 100, 200, { protection: "PARTIAL", exits: [stop("175"), stop("160")] });
    expect(r.covered).toEqual([4, 73]);
    expect(r.open).toEqual([73, 96]);
  });

  it("sàn không nêu giá thanh lý: đỏ chạy hết thanh về phía lỗ", () => {
    expect(at("LONG", 100, null, { protection: "NONE" })).toMatchObject({ liquidation: null, open: [0, 4] });
    expect(at("SHORT", 200, null, { protection: "NONE" })).toMatchObject({ liquidation: null, open: [96, 100] });
  });

  it("lệnh không tính là SL thì không vẽ", () => {
    const r = at("SHORT", 100, 200, { protection: "NONE", exits: [stop("175", false), stop(null)] });
    expect(r).toMatchObject({ stops: [], covered: null, open: [4, 96] });
  });

  it("giá đã đi qua SL: không tô xanh về phía lãi", () => {
    const r = at("SHORT", 180, 200, { protection: "PARTIAL", exits: [stop("160")] });
    expect(r.covered).toBeNull();
    expect(r.open).toEqual([r.mark, 96]);
  });

  it("chưa có giá đang chạy hoặc giá vào thì không vẽ", () => {
    const p = { side: "LONG" as const, liquidation: null, exits: [], protection: "NONE" as const };
    expect(priceRuler({ ...p, mark: null, entry: "150" })).toBeNull();
    expect(priceRuler({ ...p, mark: "150", entry: null })).toBeNull();
  });

  it("mọi mức trùng nhau: nằm giữa, không chia cho 0", () => {
    expect(at("LONG", 150, null)).toEqual({ mark: 50, entry: 50, stops: [], liquidation: null, covered: null, open: null });
  });

  it("đồng giá rất nhỏ vẫn đúng chỗ", () => {
    const r = at("LONG", 0.00002, 0.00001, { entry: "0.000015", protection: "NONE" });
    expect(r.entry).toBeCloseTo(50, 6);
    expect(r.open).toEqual([4, 96]);
  });
});
