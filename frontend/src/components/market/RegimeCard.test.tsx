import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RegimeView } from "../../api/client";
import { RegimeCard } from "./RegimeCard";

afterEach(() => vi.unstubAllGlobals());

const base: RegimeView = {
  symbol: "BTCUSDT",
  timeframe: "1h",
  version: "regime-2",
  status: "HEALTHY",
  as_of: "2026-12-22T09:00:00Z",
  computed_at: "2026-12-22T09:00:27Z",
  expires_at: "2026-12-22T10:02:00Z",
  bars: 753,
  data_quality: 1,
  drivers: ["REGIME_TREND", "DIRECTION_DOWN"],
  risk_flags: [],
  quality_flags: [],
  features: {
    close: 45519.9,
    regime: "TREND",
    direction: "DOWN",
    near_threshold: false,
    bars_in_regime: 68,
    regime_since: "2026-12-19T14:00:00Z",
    previous_regime: "RANGE",
    bars_in_direction: 5,
    direction_since: "2026-12-22T05:00:00Z",
    adx14: 31.27,
    plus_di: 18.4,
    minus_di: 28.92,
    atr14: 434.2944,
    atr_pct: 0.9541,
    vol_ratio: 0.96,
  },
};
const F = base.features!;
const at = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())} ${p(d.getDate())}/${p(d.getMonth() + 1)}`;
};

function show(features: Partial<typeof F> = {}, over: Partial<RegimeView> = {}) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(
    async () => new Response(JSON.stringify({ ...base, features: { ...F, ...features }, ...over })),
  );
  vi.stubGlobal("fetch", fetch);
  render(<RegimeCard symbol="BTCUSDT" />);
  return fetch;
}
const cell = (key: string) => screen.findByTestId(`regime-${key}`);

it("có xu hướng: hướng có thể mới hơn nhãn, ghi riêng từng mốc", async () => {
  const fetch = show();
  expect(await cell("state")).toHaveTextContent("Có xu hướng");
  expect(fetch.mock.calls[0][0]).toBe("/api/analysis/regime?symbol=BTCUSDT");
  expect(await cell("since")).toHaveTextContent(`từ ${at("2026-12-19T14:00:00Z")}trước đó: đi ngang`);
  expect(await cell("direction")).toHaveTextContent(`Đi xuốnggiữ hướng này từ ${at("2026-12-22T05:00:00Z")}`);
  expect(await cell("adx")).toHaveTextContent("31,3lên 18,4 · xuống 28,9");
  expect(await cell("vol")).toHaveTextContent("1,0 lần");
  expect(screen.getByTestId("regime-source")).toHaveTextContent(/753 nến.*giá đóng 45\.519,90/);
  expect(screen.queryByText(/SÁT NGƯỠNG/)).not.toBeInTheDocument();
});

it("luôn nói rõ có xu hướng không phải là dự báo", async () => {
  show();
  expect(await screen.findByText(/không có nghĩa giá sẽ đi tiếp/)).toBeInTheDocument();
});

it("đi ngang: không xét hướng, sát ngưỡng thì cảnh báo dễ đổi", async () => {
  show({ regime: "RANGE", direction: null, direction_since: null, bars_in_direction: null, near_threshold: true });
  expect(await cell("state")).toHaveTextContent("Đi ngang");
  expect(await cell("state")).toHaveTextContent("SÁT NGƯỠNG, DỄ ĐỔI");
  expect(await cell("direction")).toHaveTextContent("Không xétchỉ xét khi có xu hướng");
});

it("biến động cao: nêu mức so với thường ngày", async () => {
  show({ regime: "HIGH_VOL", direction: null, direction_since: null, vol_ratio: 2.44, previous_regime: "TREND" });
  expect(await cell("state")).toHaveTextContent("Biến động cao");
  expect(await cell("since")).toHaveTextContent("trước đó: có xu hướng");
  expect(await cell("vol")).toHaveTextContent("2,4 lần");
});

it("quá 7 ngày: không bịa mốc bắt đầu", async () => {
  show({ regime_since: null, previous_regime: null, direction_since: null });
  expect(await cell("since")).toHaveTextContent(/^Kéo dàitừ 7 ngày trở lên$/);
  expect(await cell("direction")).toHaveTextContent("Đi xuốnggiữ hướng này từ 7 ngày trở lên");
});

it("có xu hướng nhưng hai phía gần ngang nhau: chưa rõ hướng, không chọn bừa", async () => {
  show({ direction: null, direction_since: null });
  expect(await cell("direction")).toHaveTextContent(/^HướngChưa rõhai phía vừa về gần ngang nhau; nhãn xu hướng đổi chậm hơn giá$/);
});

it("không tô xanh / đỏ cho chiều giá", async () => {
  show();
  const strip = (await cell("direction")).parentElement!;
  expect(strip.querySelector(".badge--profit, .badge--loss, .profit, .loss")).toBeNull();
});

it("thiếu nến: nêu lý do, không có số nào", async () => {
  show({}, { status: "INVALID", drivers: ["INSUFFICIENT_HISTORY"], features: null, data_quality: 0 });
  expect(await screen.findByText("Không phân tích được: chưa đủ lịch sử nến.")).toBeInTheDocument();
  expect(screen.queryByTestId("regime-state")).not.toBeInTheDocument();
});

it("hết hạn: số mờ và có báo", async () => {
  show({}, { status: "STALE" });
  expect(await screen.findByText(/Kết quả đã hết hạn/)).toBeInTheDocument();
  expect((await cell("state")).querySelector("dd")).toHaveClass("live-old");
});
