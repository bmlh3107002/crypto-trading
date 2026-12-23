import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { StrategyView } from "../../api/client";
import { StrategyCard } from "./StrategyCard";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

type Pair = StrategyView["pairs"][number];
type Result = NonNullable<Pair["result"]>;
const proposal: NonNullable<Result["proposal"]> = {
  proposal_id: "p1",
  strategy: "breakout-1",
  symbol: "BTCUSDT",
  side: "LONG",
  bar_close: "2026-12-22T12:00:00Z",
  created_at: "2026-12-22T12:00:30Z",
  expires_at: "2026-12-22T13:00:00Z",
  close: "47215.10",
  level: "47000.5",
  atr: "659.6487",
  stop: "45895.8026",
  max_drift: "329.82435",
};
const quiet: Result = {
  strategy: "breakout-1",
  symbol: "BTCUSDT",
  timeframe: "4h",
  as_of: "2026-12-22T12:00:00Z",
  computed_at: "2026-12-22T12:07:30Z",
  expires_at: "2026-12-22T16:02:00Z",
  status: "HEALTHY",
  reasons: [],
  quality_flags: [],
  close: "47215.10",
  atr: "659.6487",
  channel_high: "48000.5",
  channel_low: "46100",
  signal: null,
  proposal: null,
  input: {},
};
const pair = (over: Partial<Pair> = {}, result: Partial<Result> | null = {}): Pair => ({
  symbol: "BTCUSDT",
  status: "HEALTHY",
  open: false,
  result: result && { ...quiet, ...result },
  ...over,
});
const signal = pair({ open: true }, { signal: "LONG", proposal, channel_high: "47000.5" });

function show(pairs: Pair[], history: StrategyView["history"] = [], decisions: StrategyView["decisions"] = {}) {
  const body: StrategyView = { strategy: "breakout-1", validated: false, pairs, history_days: 14, history, decisions };
  const fetch = vi.fn<(url: string) => Promise<Response>>(async () => new Response(JSON.stringify(body)));
  vi.stubGlobal("fetch", fetch);
  render(<StrategyCard />);
  return fetch;
}
const card = (s = "BTCUSDT") => screen.findByTestId(`strategy-${s}`);

it("không có tín hiệu: hiện giá đóng, đỉnh, đáy; không có SL hay hạn", async () => {
  const fetch = show([pair()]);
  const c = await card();
  expect(fetch.mock.calls[0][0]).toBe("/api/strategy");
  expect(c).toHaveTextContent("BTCUSDTKhông có tín hiệu");
  expect(c).toHaveTextContent(/Giá đóng nến 4 giờ47\.215,10lúc \d\d:00 22\/12/);
  expect(c).toHaveTextContent("Đỉnh 20 nến trước48.000,50nến đóng cao hơn thì báo mua");
  expect(c).toHaveTextContent("Đáy 20 nến trước46.100,00nến đóng thấp hơn thì báo bán");
  expect(c).not.toHaveTextContent(/SL đề xuất|Hạn vào lệnh/);
  expect(screen.getByText("Chưa có tín hiệu nào.")).toBeInTheDocument();
});

it("nói rõ đã kiểm không đạt, không đặt lệnh; không tô xanh đỏ theo chiều", async () => {
  show([signal, pair({ symbol: "ETHUSDT", open: true }, { signal: "SHORT", proposal: { ...proposal, side: "SHORT" } })]);
  expect(await card()).toHaveTextContent("BTCUSDTTín hiệu mua");
  expect(await card("ETHUSDT")).toHaveTextContent("ETHUSDTTín hiệu bán");
  expect(screen.getByText(/không chứng minh được là có lãi.*bot sẽ không đặt lệnh.*không phải lời khuyên mua bán/)).toBeInTheDocument();
  expect(screen.getByText("Chiến lược v1 (đã kiểm, không đạt)")).toBeInTheDocument();
  expect(document.querySelector(".badge--profit, .badge--loss")).toBeNull();
});

it("tín hiệu còn hạn: có SL, hạn, mức lệch giá", async () => {
  show([signal]);
  const c = await card();
  expect(c).toHaveTextContent("SL đề xuất45.895,80");
  expect(c).toHaveTextContent(/Hạn vào lệnh\d\d:00 22\/12giá không lệch quá 329,82 so với giá đóng/);
  expect(c).not.toHaveTextContent("hết hạn");
});

it("tín hiệu hết hạn: không còn SL và hạn để làm theo", async () => {
  show([{ ...signal, open: false }]);
  const c = await card();
  expect(c).toHaveTextContent("Tín hiệu mua, đã hết hạn");
  expect(c).not.toHaveTextContent(/SL đề xuất|Hạn vào lệnh|quá 60 phút/);
});

it("bot biết quá muộn: nói rõ vì sao không có đề xuất", async () => {
  show([pair({}, { signal: "SHORT" })]);
  const c = await card();
  expect(c).toHaveTextContent("Tín hiệu bán, đã hết hạn");
  expect(c).toHaveTextContent("quá 60 phút nên không có đề xuất");
});

it.each([
  ["chưa xét nến nào", pair({ status: "MISSING" }, null), /Chưa xét nến 4 giờ nào/],
  ["kết quả cũ", pair({ status: "STALE" }, { signal: "LONG", proposal }), /Kết quả đã cũ/],
  ["nến hỏng", pair({ status: "INVALID" }, { reasons: ["MISSING_CANDLES"], close: null }), /Nến 4 giờ không dùng được: (?!MISSING)/],
  ["mã lạ", pair({ status: "INVALID" }, { reasons: ["NEW_CODE"], close: null }), /không dùng được: NEW_CODE/],
])("%s: là chưa biết, không phải không có tín hiệu", async (_, p, text) => {
  show([p]);
  const c = await card();
  expect(c).toHaveTextContent("BTCUSDTCHƯA XÉT ĐƯỢC");
  expect(c.querySelector(".badge--loss")).not.toBeNull();
  expect(c).toHaveTextContent(text);
  expect(c).toHaveTextContent("chưa biết, không phải là không có tín hiệu");
  expect(c).not.toHaveTextContent(/Tín hiệu mua|Không có tín hiệu|47\.215/);
});

it("nến có điểm bất thường thì nói ra", async () => {
  show([pair({}, { quality_flags: ["ZERO_VOLUME"] })]);
  expect(await card()).toHaveTextContent(/Nến có điểm bất thường: (?!ZERO)/);
});

it("bảng tín hiệu gần đây", async () => {
  show([pair()], [{ ...proposal, side: "SHORT", symbol: "ETHUSDT" }, { ...proposal, proposal_id: "p2" }]);
  const h = await screen.findByTestId("strategy-history");
  expect(h).toHaveTextContent("Tín hiệu 14 ngày quaMỗi nến vượt đỉnh hoặc thủng đáy là một dòng");
  const rows = [...h.querySelectorAll("tbody tr")].map((r) => r.textContent);
  expect(rows).toEqual([
    expect.stringMatching(/^\d\d:00 22\/12ETHUSDTBán47\.215,1045\.895,80Chưa xét$/),
    expect.stringMatching(/^\d\d:00 22\/12BTCUSDTMua47\.215,1045\.895,80Chưa xét$/),
  ]);
});

const refused = (...reasons: string[]) => ({ outcome: "REFUSED" as const, reasons, at: "2026-12-22T12:01:00Z", need: null });

it("cổng duyệt: nêu đủ mọi lý do bằng lời, không lộ mã", async () => {
  show([pair()], [proposal], { p1: refused("STRATEGY_NOT_PASSED", "SAFETY:HALTED", "BLOCKED:DELIST", "PRICE:TOO_FAR", "SIZE:BUDGET_TOO_SMALL") });
  const row = (await screen.findByTestId("strategy-history")).querySelector("tbody tr")!;
  expect(row).toHaveTextContent(
    /Không duyệt lúc \d\d:01 22\/12chiến lược chưa qua bài kiểm; bot đang dừng khẩn; cặp sắp bị sàn gỡ; giá đã chạy quá xa; vốn không đủ cho lệnh nhỏ nhất của sàn$/,
  );
});

it("cổng duyệt: đã duyệt thì không kèm lý do; mã lạ thì hiện nguyên mã", async () => {
  show([pair()], [proposal, { ...proposal, proposal_id: "p2" }], {
    p1: { outcome: "APPROVED", reasons: [], at: "2026-12-22T12:01:00Z", need: null },
    p2: refused("NEW_CODE:X"),
  });
  const rows = (await screen.findByTestId("strategy-history")).querySelectorAll("tbody tr");
  expect(rows[0]).toHaveTextContent(/Đã duyệt lúc \d\d:01 22\/12$/);
  expect(rows[1]).toHaveTextContent(/NEW_CODE:X$/);
});

it("mất kết nối: bỏ tín hiệu cũ khỏi màn hình", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show([signal], [proposal]);
  await card();
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("x"))));
  await act(() => vi.advanceTimersByTimeAsync(180_000));
  expect(screen.getByRole("alert")).toHaveTextContent("CHƯA XÉT được cặp nào");
  expect(screen.queryByTestId("strategy-BTCUSDT")).toBeNull();
  expect(screen.queryByTestId("strategy-history")).toBeNull();
});

it("tải hỏng ngay từ đầu: báo lỗi", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 503 })));
  render(<StrategyCard />);
  expect(await screen.findByRole("alert")).toHaveTextContent("CHƯA XÉT được cặp nào");
});
