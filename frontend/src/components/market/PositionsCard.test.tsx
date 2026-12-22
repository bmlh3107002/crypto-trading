import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { PositioningView } from "../../api/client";
import { PositionsCard } from "./PositionsCard";

afterEach(() => vi.unstubAllGlobals());

const base: PositioningView = {
  symbol: "BTCUSDT",
  version: "positioning-1",
  status: "HEALTHY",
  as_of: "2026-12-22T09:00:00Z",
  computed_at: "2026-12-22T09:01:06Z",
  expires_at: "2026-12-22T10:30:00Z",
  hours: 672,
  data_quality: 1,
  drivers: ["OI_FLAT", "PRICE_UP", "FUNDING_NORMAL"],
  risk_flags: [],
  quality_flags: [],
  features: {
    price: 45519.9,
    price_change_24h: 2.04,
    price_move: "UP",
    open_interest: 113590.18,
    oi_change_24h: -0.84,
    oi_move: "FLAT",
    global_long: 0.7271,
    global_long_rank: 0.6349,
    global_long_level: "NORMAL",
    top_long: 0.6123,
    top_long_rank: 0.0819,
    top_long_level: "LOW",
    funding_rate: 0.00004217,
    funding_at: "2026-12-22T08:00:00Z",
    funding_interval_hours: 8,
    funding_8h: 0.00004217,
    funding_level: "NORMAL",
  },
};
const F = base.features!;
const at = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())} ${p(d.getDate())}/${p(d.getMonth() + 1)}`;
};
/** Intl chèn dấu cách không ngắt dòng trước %. */
const text = (el: HTMLElement) => el.textContent!.replace(/ /g, " ");

function show(features: Partial<typeof F> = {}, over: Partial<PositioningView> = {}) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(
    async () => new Response(JSON.stringify({ ...base, features: { ...F, ...features }, ...over })),
  );
  vi.stubGlobal("fetch", fetch);
  render(<PositionsCard symbol="BTCUSDT" />);
  return fetch;
}
const cell = async (key: string) => text(await screen.findByTestId(`positions-${key}`));

it("ngày thường: nêu số, mức so với 28 ngày, không cảnh báo", async () => {
  const fetch = show();
  expect(await cell("oi")).toMatch(/^Hợp đồng đang mở \(OI\)Ít đổi \(-0,8 ?%\)so với 24 giờ trước; từ 3 % mới coi là đổi nhiều$/);
  expect(fetch.mock.calls[0][0]).toBe("/api/analysis/positioning?symbol=BTCUSDT");
  expect(await cell("price")).toMatch(/^GiáTăng 2,0 ?%so với 24 giờ trước; từ 1,5 % mới coi là đổi nhiều$/);
  expect(await cell("global")).toMatch(/72,7 ?% cao hơn 63 % số giờ trong 28 ngày qua$/);
  expect(await cell("top")).toMatch(/61,2 ?% THẤP HƠN THƯỜNGthấp hơn 91 % số giờ trong 28 ngày qua$/);
  expect(await cell("funding")).toBe(
    `FundingBình thường0,0042 % / 8 giờ, thu lúc ${at("2026-12-22T08:00:00Z")}; bên mua trả bên bán`,
  );
  expect(text(screen.getByTestId("positions-source"))).toMatch(/^So trên 672 giờ số liệu của Binance, tới .*2026/);
  expect(text(screen.getByTestId("positions-source"))).toContain(`${at("2026-12-22T09:00:00Z").slice(0, 5)}:00`);
  expect(screen.queryByText("OI TĂNG, GIÁ GIẢM")).not.toBeInTheDocument();
});

it("luôn nói rõ không số nào ở đây báo trước hướng giá", async () => {
  show();
  expect(await screen.findByText(/không số nào ở đây cho biết giá sẽ đi hướng nào/)).toBeInTheDocument();
});

it("OI tăng mà giá giảm: báo dao động mạnh hơn, không nói hướng", async () => {
  show(
    { oi_change_24h: 4, oi_move: "UP", price_change_24h: -2, price_move: "DOWN" },
    { risk_flags: ["OI_UP_PRICE_DOWN"] },
  );
  expect(await cell("oi")).toMatch(/Tăng 4,0 ?%OI TĂNG, GIÁ GIẢM .*dao động mạnh hơn, không rõ theo hướng nào$/);
  expect(await cell("price")).toMatch(/Giảm 2,0 ?%/);
});

it("chỉ cảnh báo khi server nói vậy: OI tăng cùng giá tăng thì không", async () => {
  show({ oi_change_24h: 4, oi_move: "UP" });
  expect(await cell("oi")).toMatch(/Tăng 4,0 ?%so với 24 giờ trước; từ 3 %/);
});

it.each([
  [1, "HIGH", "CAO HƠN THƯỜNGcao nhất trong 28 ngày qua"],
  [0.9985, "HIGH", "CAO HƠN THƯỜNGcao hơn 99 % số giờ trong 28 ngày qua"],
  [0.5, "NORMAL", "cao hơn 50 % số giờ trong 28 ngày qua"],
  [0.0015, "LOW", "THẤP HƠN THƯỜNGthấp hơn 99 % số giờ trong 28 ngày qua"],
  [0, "LOW", "THẤP HƠN THƯỜNGthấp nhất trong 28 ngày qua"],
] as const)("thứ hạng %s", async (rank, level, want) => {
  show({ global_long_rank: rank, global_long_level: level });
  expect(await cell("global")).toContain(want);
});

it.each([
  [-0.00001, "NEGATIVE", "Âm-0,0010 % / 4 giờ", "bên bán trả bên mua"],
  [0, "NORMAL", "Bình thường0,0000 % / 4 giờ", "không bên nào trả"],
  [0.0002, "HIGH", "Cao hơn mức gốc0,0200 % / 4 giờ", "bên mua trả bên bán"],
] as const)("funding %s", async (rate, level, value, who) => {
  show({ funding_rate: rate, funding_level: level, funding_interval_hours: 4 });
  const got = await cell("funding");
  expect(got).toContain(value);
  expect(got.endsWith(who)).toBe(true);
});

it("không tô xanh / đỏ cho chiều giá", async () => {
  show();
  const strip = (await screen.findByTestId("positions-price")).parentElement!;
  expect(strip.querySelector(".badge--profit, .badge--loss, .profit, .loss")).toBeNull();
});

it("thiếu số liệu: nêu lý do, không có số nào", async () => {
  show({}, { status: "INVALID", drivers: ["DAY_AGO_MISSING", "FUNDING_GAP"], features: null, data_quality: 0 });
  expect(
    await screen.findByText("Không phân tích được: thiếu số liệu của 24 giờ trước; thiếu một kỳ funding."),
  ).toBeInTheDocument();
  expect(screen.queryByTestId("positions-oi")).not.toBeInTheDocument();
});

it("hết hạn: số mờ và có báo; thiếu vài giờ thì ghi chất lượng thấp", async () => {
  show({}, { status: "STALE", hours: 650, quality_flags: ["HOURS_MISSING"], data_quality: 0.5 });
  expect(await screen.findByText(/Kết quả đã hết hạn/)).toBeInTheDocument();
  expect((await screen.findByTestId("positions-oi")).querySelector("dd")).toHaveClass("live-old");
  expect(screen.getByTestId("positions-source")).toHaveTextContent("thiếu số liệu ở vài giờ");
});
