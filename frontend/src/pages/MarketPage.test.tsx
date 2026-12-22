import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CandleOut, Status } from "../api/client";
import { toSlots } from "../components/chart/chartData";
import { MarketPage } from "./MarketPage";

// jsdom không có canvas: thay biểu đồ bằng stub, chỉ kiểm dữ liệu đưa vào.
const h = vi.hoisted(() => ({ bars: vi.fn(), vol: vi.fn(), move: null as null | ((p: { time?: number }) => void) }));
vi.mock("lightweight-charts", () => ({
  ColorType: { Solid: "solid" },
  CrosshairMode: { Normal: 0 },
  createChart: () => ({
    addCandlestickSeries: () => ({ setData: h.bars, applyOptions: vi.fn() }),
    addHistogramSeries: () => ({ setData: h.vol, applyOptions: vi.fn() }),
    priceScale: () => ({ applyOptions: vi.fn() }),
    applyOptions: vi.fn(),
    subscribeCrosshairMove: (fn: (p: { time?: number }) => void) => (h.move = fn),
    remove: vi.fn(),
  }),
}));

const k = (hour: number, close = "101.50"): CandleOut => ({
  open_time: `2026-12-22T${String(hour).padStart(2, "0")}:00:00Z`,
  open: "100.10",
  high: "102",
  low: "99",
  close,
  volume: "7945.307",
  flags: [],
});
const source = (over: object) =>
  ({ candle_sources: [{ symbol: "BTCUSDT", timeframe: "1h", status: "HEALTHY", last_open: null, missing: 0, synced_at: null, error: null, ...over }] }) as unknown as Status;

type Reply = { status?: number; candles?: CandleOut[] } | Promise<{ candles: CandleOut[] }>;
function stub(reply: (url: string) => Reply) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      calls.push(url);
      const r = await reply(url);
      return new Response(JSON.stringify(r), { status: "status" in r && r.status ? r.status : 200 });
    }),
  );
  return calls;
}
beforeEach(() => {
  h.bars.mockClear();
  h.vol.mockClear();
});
afterEach(() => vi.unstubAllGlobals());
const page = (s: Status | null = source({})) => render(<MarketPage status={s} theme="dark" />);
const lastBars = () => h.bars.mock.calls.at(-1)![0];

describe("toSlots", () => {
  it("chỗ thiếu thành ô trống đúng vị trí, không dồn sát, không bù giá", () => {
    const s = toSlots([k(1), k(2), k(5)], "1h", () => 0);
    expect(s.map((x) => x.candle?.open_time.slice(11, 13) ?? null)).toEqual(["01", "02", null, null, "05"]);
    expect(s.map((x) => x.time)).toEqual([1, 2, 3, 4, 5].map((n) => Date.UTC(2026, 11, 22, n) / 1000));
  });
  it("dời theo giờ máy bằng một số cố định → luôn tăng dần khi đổi giờ mùa hè", () => {
    const vn = toSlots([k(1)], "1h", () => -420);
    expect(vn[0].time).toBe(Date.UTC(2026, 11, 22, 8) / 1000);
    const dst = toSlots([k(1), k(2), k(3)], "1h", (d) => (d.getUTCHours() < 2 ? 0 : 60)).map((x) => x.time as number);
    expect(dst[1] - dst[0]).toBe(3600);
    expect(dst[2] - dst[1]).toBe(3600);
  });
  it("khung 4h và 1d dùng đúng bước", () => {
    expect(toSlots([k(0), k(12)], "4h", () => 0)).toHaveLength(4);
    expect(toSlots([], "1d")).toEqual([]);
  });
});

describe("MarketPage", () => {
  it("vẽ nến đúng số, ghi chú nến cuối; rê chuột đổi ghi chú", async () => {
    const calls = stub(() => ({ candles: [k(1, "99.5"), k(2)] }));
    page();
    await waitFor(() => expect(h.bars).toHaveBeenCalled());
    expect(calls[0]).toBe("/api/market/candles?symbol=BTCUSDT&timeframe=1h&limit=500");
    expect(lastBars()[1]).toMatchObject({ open: 100.1, high: 102, low: 99, close: 101.5 });
    expect(h.vol.mock.calls.at(-1)![0][1].value).toBe(7945.307);
    expect(screen.getByTestId("chart-legend")).toHaveTextContent("101,50");
    act(() => h.move!({ time: lastBars()[0].time }));
    expect(screen.getByTestId("chart-legend")).toHaveTextContent("99,50");
  });

  it("đổi cặp: phản hồi BTC về trễ không bao giờ hiện dưới tên ETH", async () => {
    let releaseBtc: (v: { candles: CandleOut[] }) => void = () => {};
    stub((url) =>
      url.includes("BTC") ? new Promise((r) => (releaseBtc = r)) : { candles: [k(1, "3000.25")] },
    );
    page();
    await userEvent.click(screen.getByRole("button", { name: "ETHUSDT" }));
    await waitFor(() => expect(screen.getByTestId("chart-legend")).toHaveTextContent("3.000,25"));
    await act(async () => releaseBtc({ candles: [k(1, "45000.5")] }));
    expect(screen.getByTestId("chart-legend")).toHaveTextContent("3.000,25");
    expect(h.bars.mock.calls.flat(2).some((b) => b.close === 45000.5)).toBe(false);
  });

  it("đổi khung gọi đúng khung", async () => {
    const calls = stub(() => ({ candles: [k(0)] }));
    page();
    await userEvent.click(screen.getByRole("button", { name: "D1" }));
    await waitFor(() => expect(calls.at(-1)).toContain("timeframe=1d"));
    expect(screen.getByRole("button", { name: "D1" })).toHaveAttribute("aria-pressed", "true");
  });

  it("thiếu nến → báo số nến thiếu và đưa ô trống vào biểu đồ", async () => {
    stub(() => ({ candles: [k(1), k(4)] }));
    page();
    expect(await screen.findByText(/Thiếu 2 nến/)).toBeInTheDocument();
    expect(lastBars().map((b: object) => "close" in b)).toEqual([true, false, false, true]);
  });

  it("chưa có nến / lỗi tải → nói rõ, không vẽ gì", async () => {
    stub(() => ({ candles: [] }));
    const r = page(null);
    expect(await screen.findByText("Chưa có nến nào")).toBeInTheDocument();
    r.unmount();
    stub(() => ({ status: 503 }));
    page();
    expect(await screen.findByText("Không tải được nến")).toBeInTheDocument();
    expect(h.bars).not.toHaveBeenCalled();
  });

  it("nguồn cũ → banner + nhãn đỏ ngay trên trang", async () => {
    stub(() => ({ candles: [k(1)] }));
    page(source({ status: "STALE", last_open: "2026-12-22T01:00:00Z", error: "TIMEOUT" }));
    expect(await screen.findByText(/TIMEOUT/)).toHaveTextContent("CŨ");
    expect(document.querySelector(".market-title .badge")).toHaveClass("badge--loss");
  });
});
