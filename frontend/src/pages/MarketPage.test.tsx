import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CandleOut, Status } from "../api/client";
import { toSlots } from "../components/chart/chartData";
import { MarketPage } from "./MarketPage";

// jsdom không có canvas: thay biểu đồ bằng stub, chỉ kiểm dữ liệu đưa vào.
const h = vi.hoisted(() => ({ update: vi.fn(), bars: vi.fn(), vol: vi.fn(), move: null as null | ((p: { time?: number }) => void) }));
vi.mock("lightweight-charts", () => ({
  ColorType: { Solid: "solid" },
  CrosshairMode: { Normal: 0 },
  createChart: () => ({
    addCandlestickSeries: () => ({ setData: h.bars, update: h.update, applyOptions: vi.fn() }),
    addHistogramSeries: () => ({ setData: h.vol, update: vi.fn(), applyOptions: vi.fn() }),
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

const E = "2026-12-22T06:00:00Z";
const live = (over: object = {}) => ({
  env: "MAINNET",
  symbol: "BTCUSDT",
  quote: { at: E, bid: "45795.40", ask: "45795.50", spread_bps: "0.022" },
  quote_status: "HEALTHY",
  mark: { at: E, mark: "45816.40000000", index: "45841.9", funding_rate: "-0.00005894", next_funding_at: "2026-12-22T08:00:00Z" },
  mark_status: "HEALTHY",
  bar: { at: E, timeframe: "1h", open_time: "2026-12-22T03:00:00Z", open: "101", high: "103", low: "100", close: "102.70", volume: "5" },
  bar_status: "HEALTHY",
  errors: [],
  ...over,
});
const rulesOf = (env: string, over: object = {}, r: object = {}) => ({
  env,
  symbol: "BTCUSDT",
  status: "HEALTHY",
  error: null,
  checked_at: E,
  known_since: E,
  rules: { tick_size: "0.10", step_size: "0.001", min_qty: "0.001", market_max_qty: "120", min_notional: "50", percent_up: "1.0300", percent_down: "0.9700", ...r },
  ...over,
});
const GROUPS = ["FUNDING", "OPEN_INTEREST", "GLOBAL_ACCOUNT", "TOP_ACCOUNT", "TOP_POSITION"];
const posOf = (over: object = {}, status: Record<string, string> = {}) => ({
  symbol: "BTCUSDT",
  groups: GROUPS.map((group) => ({ group, status: status[group] ?? "HEALTHY", last_at: E, missing: 0, error: null })),
  funding_rate: "-0.00000905",
  funding_at: E,
  funding_interval_hours: 8,
  funding_unusual: false,
  open_interest: "116093.125",
  open_interest_value: "5319712048.25",
  oi_change_24h: "-0.0312",
  global_long: "0.7455",
  top_account_long: "0.7641",
  top_position_long: "0.6629",
  ...over,
});
let posReply: object = posOf();
let rulesReply: object[] = [];
let spreadReply: object = { minutes: 0, samples: 0, avg_bps: null, max_bps: null };
let liveReply: () => object | Promise<never> = live;
type Reply = { status?: number; candles?: CandleOut[] } | Promise<{ candles: CandleOut[] }>;
function stub(reply: (url: string) => Reply) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/market/live")) return new Response(JSON.stringify(await liveReply()));
      if (url.startsWith("/api/market/positioning")) return new Response(JSON.stringify(posReply));
      if (url.startsWith("/api/analysis/")) return new Response(JSON.stringify({ symbol: "BTCUSDT", timeframe: "1h", version: "x", status: "MISSING", as_of: null, computed_at: null, expires_at: null, bars: 0, data_quality: 0, drivers: [], risk_flags: [], quality_flags: [], features: null }));
      if (url.startsWith("/api/market/rules")) return new Response(JSON.stringify(rulesReply));
      if (url.startsWith("/api/market/spread")) return new Response(JSON.stringify(spreadReply));
      // Lịch tin, bản tin, nhận định tự hỏi API của chúng; có test riêng.
      if (["/api/official/", "/api/market-views"].some((p) => url.startsWith(p))) return new Response("{}", { status: 503 });
      calls.push(url);
      const r = await reply(url);
      return new Response(JSON.stringify(r), { status: "status" in r && r.status ? r.status : 200 });
    }),
  );
  return calls;
}
beforeEach(() => {
  h.bars.mockClear();
  h.update.mockClear();
  liveReply = () => live({ bar: null, bar_status: "MISSING" });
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

  it("giá sống: đủ số, funding âm giữ dấu, nến đang chạy vẽ thêm và ghi rõ", async () => {
    stub(() => ({ candles: [k(1), k(2)] }));
    liveReply = () => live();
    page();
    await waitFor(() => expect(h.update).toHaveBeenCalled());
    const at = (x: string) => screen.getByTestId(`live-${x}`);
    expect(at("price")).toHaveTextContent("102,70");
    expect(at("bid")).toHaveTextContent("45.795,40");
    expect(at("ask")).toHaveTextContent("45.795,50");
    expect(at("spread")).toHaveTextContent("0,022 bps");
    expect(at("mark")).toHaveTextContent("45.816,40");
    expect(at("funding")).toHaveTextContent("-0,0059 %");
    const bar = h.update.mock.calls.at(-1)![0];
    expect(bar.close).toBe(102.7);
    expect(bar.time - lastBars()[1].time).toBe(3600);
    expect(lastBars()).toHaveLength(2); // nến đang chạy không lẫn vào nến đã đóng
    expect(screen.getByTestId("chart-legend")).toHaveTextContent("đang chạy");
    expect(screen.queryByText(/Thiếu/)).not.toBeInTheDocument();
  });

  it("nến đang chạy trùng giờ nến đã lưu → bản đã lưu thắng", async () => {
    stub(() => ({ candles: [k(2), k(3)] }));
    liveReply = () => live();
    page();
    await waitFor(() => expect(screen.getByTestId("live-price")).toHaveTextContent("102,70"));
    expect(h.update).not.toHaveBeenCalled();
    expect(screen.getByTestId("chart-legend")).not.toHaveTextContent("đang chạy");
  });

  it("giá cũ / chưa có ghi rõ tại từng số, nến cũ không vẽ", async () => {
    stub(() => ({ candles: [k(1), k(2)] }));
    liveReply = () => live({ quote_status: "STALE", bar_status: "STALE", mark: null, mark_status: "MISSING", errors: ["public:STREAM_SILENT"] });
    page();
    expect(await screen.findByText(/public:STREAM_SILENT/)).toBeInTheDocument();
    expect(screen.getByTestId("live-bid")).toHaveTextContent("CŨ");
    expect(screen.getByTestId("live-price")).toHaveTextContent("CŨ");
    expect(screen.getByTestId("live-mark")).toHaveTextContent("—Chưa có");
    expect(h.update).not.toHaveBeenCalled();
  });

  it("mất kết nối tới backend → số đang hiện bị đánh dấu cũ", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      stub(() => ({ candles: [k(1), k(2)] }));
      liveReply = () => live();
      page();
      await waitFor(() => expect(screen.getByTestId("live-bid")).toHaveAttribute("data-status", "HEALTHY"));
      liveReply = () => Promise.reject(new Error("đứt"));
      await act(async () => void (await vi.advanceTimersByTimeAsync(8_000)));
      expect(screen.getByTestId("live-bid")).toHaveTextContent("CŨ");
      expect(screen.getByText("Không tải được giá sống")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("luật đặt lệnh: hai sàn hai cột đúng số; cặp bị dừng không bao giờ xanh; chênh lệch đã ghi", async () => {
    stub(() => ({ candles: [k(1)] }));
    rulesReply = [
      rulesOf("TESTNET", {}, { step_size: "0.0001", percent_up: "1.0500", percent_down: "0.9500" }),
      rulesOf("MAINNET", { status: "INVALID", error: "STATUS_TRADING_HALT" }),
    ];
    spreadReply = { minutes: 58, samples: 6900, avg_bps: "0.0218", max_bps: "1.5" };
    page();
    const cells = async (x: string) =>
      [...(await screen.findByTestId(`rule-${x}`)).querySelectorAll("td")].map((c) => c.textContent);
    expect(await cells("tick")).toEqual(["0,1", "0,1"]);
    expect(await cells("step")).toEqual(["0,0001", "0,001"]);
    expect(await cells("minNotional")).toEqual(["50 USDT", "50 USDT"]);
    expect(await cells("band")).toEqual(["−5,0 % / +5,0 %", "−3,0 % / +3,0 %"]);
    const [ok, bad] = screen.getByTestId("rule-state").querySelectorAll(".badge");
    expect(ok).toHaveClass("badge--profit");
    expect(bad).toHaveClass("badge--loss");
    expect(screen.getByText("STATUS_TRADING_HALT")).toBeInTheDocument();
    expect(await screen.findByTestId("spread-summary")).toHaveTextContent("trung bình 0,022 bps, cao nhất 1,500 bps (58 phút");
  });

  it("chưa đọc được luật / chưa ghi chênh lệch → nói rõ, không hiện số 0", async () => {
    stub(() => ({ candles: [k(1)] }));
    rulesReply = [rulesOf("MAINNET", { status: "MISSING", rules: null, known_since: null })];
    spreadReply = { minutes: 0, samples: 0, avg_bps: null, max_bps: null };
    page();
    expect(await screen.findByText("Chưa đọc được")).toBeInTheDocument();
    expect(screen.getByTestId("rule-tick").querySelector("td")).toHaveTextContent("—");
    expect(await screen.findByText(/Chưa ghi được phút chênh lệch/)).toBeInTheDocument();
  });

  it("vị thế: funding âm = bên bán trả; OI, tỷ lệ long đúng số; nhãn từng số", async () => {
    stub(() => ({ candles: [k(1)] }));
    posReply = posOf({}, { TOP_POSITION: "STALE" });
    page();
    await waitFor(() => expect(screen.getByTestId("pos-funding")).toHaveTextContent("-0,0009 % / 8 giờ"));
    const at = (x: string) => screen.getByTestId(`pos-${x}`);
    expect(at("funding")).toHaveTextContent("Bên bán trả cho bên mua");
    expect(at("oi")).toHaveTextContent("116.093 BTC · 5,32 tỷ USDT");
    expect(at("oi")).toHaveTextContent("-3,1% so với 24 giờ trước");
    expect(at("global")).toHaveTextContent("74,6%");
    expect(at("topAccount")).toHaveTextContent("76,4%");
    expect(at("topPosition")).toHaveTextContent("66,3%CŨ");
    expect(screen.queryByText("CAO BẤT THƯỜNG")).not.toBeInTheDocument();
  });

  it("vị thế: funding dương + bất thường; chưa có số thì không hiện 0", async () => {
    stub(() => ({ candles: [k(1)] }));
    posReply = posOf(
      { funding_rate: "0.0015", funding_unusual: true, funding_interval_hours: null, open_interest: null, oi_change_24h: null, global_long: null },
      { OPEN_INTEREST: "MISSING", GLOBAL_ACCOUNT: "MISSING" },
    );
    page();
    await waitFor(() => expect(screen.getByTestId("pos-funding")).toHaveTextContent("0,1500 %"));
    expect(screen.getByTestId("pos-funding")).toHaveTextContent("Bên mua trả cho bên bán CAO BẤT THƯỜNG");
    expect(screen.getByTestId("pos-oi")).toHaveTextContent("—Chưa có");
    expect(screen.getByTestId("pos-global")).toHaveTextContent("—Chưa có");
  });
});
