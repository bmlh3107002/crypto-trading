import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { TechnicalView } from "../../api/client";
import { TechnicalCard } from "./TechnicalCard";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

// Kết quả thật của BTCUSDT trên hệ thống dev, nến đóng 09:00 UTC ngày 22/12/2026.
const base: TechnicalView = {
  symbol: "BTCUSDT",
  timeframe: "1h",
  version: "technical-2",
  status: "HEALTHY",
  as_of: "2026-12-22T09:00:00Z",
  computed_at: "2026-12-22T09:36:20Z",
  expires_at: "2026-12-22T10:02:00Z",
  bars: 500,
  data_quality: 1,
  drivers: ["TREND_DOWN", "STRUCTURE_BULLISH"],
  risk_flags: [],
  quality_flags: [],
  features: {
    close: 45519.9,
    trend: "DOWN",
    structure: "BULLISH",
    alignment: "AGAINST",
    higher: [
      { timeframe: "4h", status: "HEALTHY", reasons: [], as_of: "2026-12-22T08:00:00Z", trend: "DOWN", ema20: 1, ema50: 2 },
      { timeframe: "1d", status: "HEALTHY", reasons: [], as_of: "2026-12-22T00:00:00Z", trend: "UP", ema20: 2, ema50: 1 },
    ],
    ema20: 45219.313,
    ema50: 45542.3658,
    rsi14: 53.66,
    atr14: 434.2944,
    atr_pct: 0.9541,
    vol_ratio: 0.8,
    support: { low: 45054.3, high: 45470, touches: 8, distance_atr: 0.11 },
    resistance: { low: 46045.3, high: 46363.2, touches: 9, distance_atr: 1.21 },
    swings: [],
  },
};
const F = base.features!;

function show(over: Partial<TechnicalView> = {}, status = 200) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(async () => new Response(JSON.stringify({ ...base, ...over }), { status }));
  vi.stubGlobal("fetch", fetch);
  render(<TechnicalCard symbol="BTCUSDT" />);
  return fetch;
}

it("hiện đủ số, khoảng cách tính từ mép vùng gần giá nhất", async () => {
  const fetch = show();
  expect(await screen.findByTestId("tech-trend")).toHaveTextContent("Đi xuốngEMA20 45.219,31 · EMA50 45.542,37");
  expect(fetch.mock.calls[0][0]).toBe("/api/analysis/technical?symbol=BTCUSDT");
  expect(screen.getByTestId("tech-structure")).toHaveTextContent("Cao dần");
  // (45519,9 − 45470) / 45519,9 = 0,11 %; (46045,3 − 45519,9) / 45519,9 = 1,15 %
  expect(screen.getByTestId("tech-support")).toHaveTextContent("45.054,30 – 45.470,00dưới giá 0,11 % · giá đã quay đầu 8 lần");
  expect(screen.getByTestId("tech-resistance")).toHaveTextContent("trên giá 1,15 % · giá đã quay đầu 9 lần");
  expect(screen.getByTestId("tech-rsi")).toHaveTextContent("53,7trong khoảng 30–70");
  expect(screen.getByTestId("tech-atr")).toHaveTextContent("0,95 %434,29 USDT · bằng 0,8 lần");
  expect(screen.getByTestId("tech-source")).toHaveTextContent("500 nến");
  expect(screen.getByText("Mới")).toBeInTheDocument();
  expect(screen.getByText(/Không phải dự báo/)).toBeInTheDocument();
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

it("khung lớn: nêu từng khung và H1 thuận hay ngược", async () => {
  show();
  expect(await screen.findByTestId("tech-higher")).toHaveTextContent("H4: Đi xuốngD1: Đi lênH1 NGƯỢC chiều ít nhất một khung lớn");
});

it("khung lớn chưa biết: nói chưa biết và vì sao, không bỏ trống", async () => {
  show({
    quality_flags: ["HIGHER_TF_UNKNOWN"],
    features: {
      ...F,
      alignment: "UNKNOWN",
      higher: [{ ...F.higher[0], status: "STALE", reasons: ["STALE_INPUT"], trend: null, ema20: null, ema50: null }, F.higher[1]],
    },
  });
  const cell = await screen.findByTestId("tech-higher");
  expect(cell).toHaveTextContent("H4: chưa biếtD1: Đi lên");
  expect(cell).toHaveTextContent("chưa biết H1 thuận hay ngượcH4: thiếu nến vừa đóng");
  expect(screen.getByTestId("tech-source")).toHaveTextContent("chưa biết xu hướng khung lớn");
});

it("chiều giá không tô xanh / đỏ", async () => {
  show();
  const strip = (await screen.findByTestId("tech-trend")).parentElement!;
  expect(strip.querySelector(".badge--profit, .badge--loss, .profit, .loss")).toBeNull();
});

it("kết quả hết hạn: số mờ, báo rõ, không có huy hiệu tốt", async () => {
  show({ status: "STALE" });
  expect(await screen.findByText(/Kết quả đã hết hạn/)).toBeInTheDocument();
  expect(screen.getByText("CŨ").className).toContain("badge--loss");
  expect(screen.getByTestId("tech-trend").querySelector("dd")).toHaveClass("live-old");
});

it("dữ liệu đầu vào hỏng: nêu lý do, không có số nào", async () => {
  show({ status: "INVALID", drivers: ["MISSING_CANDLES", "MA_LA"], features: null, data_quality: 0 });
  expect(await screen.findByText("Không phân tích được: thiếu nến ở giữa; MA_LA.")).toBeInTheDocument();
  expect(screen.getByText("KHÔNG DÙNG ĐƯỢC")).toBeInTheDocument();
  expect(screen.queryByTestId("tech-trend")).not.toBeInTheDocument();
  expect(screen.queryByTestId("tech-source")).not.toBeInTheDocument();
});

it("chưa phân tích lần nào khác với đã chạy mà không có nến", async () => {
  show({ status: "MISSING", as_of: null, features: null, drivers: [] });
  expect(await screen.findByText(/Chưa có kết quả nào/)).toBeInTheDocument();
  show({ status: "MISSING", features: null, drivers: ["NO_CANDLES"] });
  expect(await screen.findByText("Không phân tích được: chưa có nến nào.")).toBeInTheDocument();
});

it("cờ rủi ro, cờ dữ liệu, RSI cực trị, không có vùng giá", async () => {
  show({
    risk_flags: ["HIGH_VOLATILITY"],
    quality_flags: ["EXTREME_BAR"],
    drivers: ["TREND_UP", "STRUCTURE_UNKNOWN", "RSI_OVERBOUGHT"],
    features: { ...F, support: null, rsi14: 74 },
  });
  expect(await screen.findByText("BIẾN ĐỘNG CAO")).toBeInTheDocument();
  expect(screen.getByTestId("tech-support")).toHaveTextContent("Không có");
  expect(screen.getByTestId("tech-rsi")).toHaveTextContent("từ 70 trở lên");
  expect(screen.getByTestId("tech-source")).toHaveTextContent("có nến biên độ rất lớn trong 24 giờ qua");
});

it("lỗi tải lần đầu thì báo lỗi, không hiện như chưa có kết quả", async () => {
  show({}, 500);
  expect(await screen.findByText("Không tải được kết quả phân tích")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Thử lại" })).toBeInTheDocument();
});

it("mất kết nối: kết quả đang hiện chuyển thành cũ", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByText("Mới");
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new Error("mạng"))));
  await act(() => vi.advanceTimersByTimeAsync(130_000));
  expect(screen.getByRole("status")).toHaveTextContent("Không cập nhật được");
  expect(screen.getByText("CŨ")).toBeInTheDocument();
  expect(screen.getByTestId("tech-trend").querySelector("dd")).toHaveClass("live-old");
});
