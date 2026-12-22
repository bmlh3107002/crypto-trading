import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MarketView } from "../../api/client";
import { MarketViewCard } from "./MarketViewCard";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const good: MarketView = {
  view_id: "v1",
  version: "market-view-1",
  symbol: "BTCUSDT",
  computed_at: "2026-12-22T09:01:10Z",
  expires_at: "2026-12-22T10:02:00Z",
  usable: true,
  reasons: [],
  data_quality: 1,
  state: {
    bar_close: "2026-12-22T09:00:00Z",
    regime: "TREND",
    recent_direction: "DOWN",
    near_threshold: false,
    h1_trend: "DOWN",
    higher_timeframes: "ALIGNED",
  },
  risk_flags: [],
  quality_flags: [],
  inputs: [],
};
const none: MarketView = { ...good, usable: false, state: null, expires_at: null, data_quality: 0 };

function show(first: Partial<MarketView> = {}, ...rest: Partial<MarketView>[]) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(
    async () => new Response(JSON.stringify([first, ...rest].map((v) => ({ ...good, ...v })))),
  );
  vi.stubGlobal("fetch", fetch);
  render(<MarketViewCard />);
  return fetch;
}
const pair = (s = "BTCUSDT") => screen.findByTestId(`market-view-${s}`);

it("đủ dữ liệu: mô tả giá vừa qua, xu hướng, rủi ro, hạn dùng", async () => {
  const fetch = show();
  const p = await pair();
  expect(fetch.mock.calls[0][0]).toBe("/api/market-views");
  expect(p).toHaveTextContent("BTCUSDTCó nhận định");
  expect(p).toHaveTextContent("Giá vừa quaCó xu hướngvừa đi xuống");
  expect(p).toHaveTextContent("Xu hướng H1Đi xuốngH1 cùng chiều cả hai khung lớn");
  expect(p).toHaveTextContent("Không có cờ nàokhông có nghĩa là an toàn");
  expect(p).toHaveTextContent("Đủ, không có điểm bất thường");
  expect(p).toHaveTextContent(/Theo nến đóng lúc \d\d:00 22\/12\. Dùng được tới \d\d:02 22\/12/);
});

it("nói rõ không phải lời khuyên mua bán, không tô xanh đỏ theo chiều giá", async () => {
  show();
  const p = await pair();
  expect(screen.getByText(/không nói nên mua hay bán/)).toBeInTheDocument();
  expect(p.querySelectorAll(".badge")).toHaveLength(1); // chỉ nhãn "Có nhận định"
  expect(p.querySelector(".badge--profit, .badge--loss")).toBeNull();
});

it("chưa rõ hướng, sát ngưỡng; ngoài xu hướng thì không nhắc hướng", async () => {
  show(
    { state: { ...good.state!, recent_direction: null, near_threshold: true } },
    { symbol: "ETHUSDT", state: { ...good.state!, regime: "RANGE", recent_direction: null } },
  );
  expect(await pair()).toHaveTextContent("Có xu hướngchưa rõ hướng · sát ngưỡng, nhãn dễ đổi");
  expect(await pair("ETHUSDT")).toHaveTextContent(/Giá vừa quaĐi ngangXu hướng H1/);
});

it("thiếu phần bắt buộc: nêu đủ lý do, không có số nào, không trông như yên ổn", async () => {
  show({ ...none, reasons: ["TECHNICAL:STALE", "REGIME:INVALID", "EVENT:MISSING"] });
  const p = await pair();
  expect(p).toHaveTextContent("KHÔNG CÓ NHẬN ĐỊNH");
  expect(within(p).getByRole("status")).toHaveTextContent(
    "Phân tích kỹ thuật: kết quả đã cũ; Trạng thái thị trường: kết quả không dùng được; Sự kiện: chưa có kết quả",
  );
  expect(p).toHaveTextContent("không phải là yên ổn");
  expect(p).not.toHaveTextContent(/Có nhận định|Dùng được|Rủi ro|Không có cờ/);
  expect(p.querySelector(".badge")).toHaveClass("badge--loss");
});

it("hai bản nói về hai nến khác nhau", async () => {
  show({ ...none, reasons: ["BARS_DIFFER"] });
  expect(await pair()).toHaveTextContent("hai nến khác nhau");
  expect(await pair()).not.toHaveTextContent("Thiếu phần bắt buộc");
});

it("một cặp hỏng không che cặp kia", async () => {
  show({ ...none, reasons: ["EVENT:STALE"] }, { symbol: "ETHUSDT" });
  expect(await pair()).toHaveTextContent("KHÔNG CÓ NHẬN ĐỊNH");
  expect(await pair("ETHUSDT")).toHaveTextContent("ETHUSDTCó nhận định");
});

it("mọi cờ rủi ro và chất lượng backend có thể trả đều có tiếng Việt", async () => {
  const risk = ["HIGH_VOLATILITY", "EVENT_WINDOW", "OI_UP_PRICE_DOWN", "FED_HOLD"];
  const quality = [
    "POSITIONING:STALE", "NEWS:MISSING", "TECHNICAL:EXTREME_BAR", "TECHNICAL:HIGHER_TF_UNKNOWN", "REGIME:ZERO_VOLUME",
    "EVENT:EVENT_TIME_UNKNOWN", "POSITIONING:HOURS_MISSING", "NEWS:NEWS_TIME_UNKNOWN", "NEWS:FED_CALENDAR_UNKNOWN",
    "NEWS:NEWS_TRUNCATED",
  ];
  show({ risk_flags: risk, quality_flags: quality, data_quality: 0.5 });
  const p = await pair();
  expect(p).toHaveTextContent("Biến động caoSát giờ ra tin kinh tế Mỹ");
  expect(p).toHaveTextContent("Có điểm yếuVị thế: kết quả đã cũ; Tin Fed: chưa có kết quả; Phân tích kỹ thuật: có nến biên độ rất lớn");
  expect(p.textContent).not.toMatch(/[A-Z]{2,}_[A-Z]/);
  expect(p).not.toHaveTextContent(/Không có cờ nào|không có nghĩa là an toàn|Đủ, không có/);
});

it("chỉ giải thích open interest khi có đúng cờ đó", async () => {
  show({ risk_flags: ["OI_UP_PRICE_DOWN"] }, { symbol: "ETHUSDT", risk_flags: ["FED_HOLD"] });
  expect(await pair()).toHaveTextContent("OI tăng, giá giảmOI (open interest) tăng mà giá giảm: 24 giờ sau");
  expect(await pair("ETHUSDT")).not.toHaveTextContent("24 giờ sau");
});

it("API lỗi ngay từ đầu → coi như chưa có nhận định", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 503 })));
  render(<MarketViewCard />);
  expect(await screen.findByRole("alert")).toHaveTextContent("CHƯA CÓ nhận định");
});

it("mất kết nối quá lâu → bỏ hẳn nhận định cũ khỏi màn hình", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await pair();
  vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("mất mạng"))));
  await vi.advanceTimersByTimeAsync(200_000);
  expect(await screen.findByRole("alert")).toHaveTextContent("CHƯA CÓ nhận định");
  expect(screen.queryByTestId("market-view-BTCUSDT")).not.toBeInTheDocument();
});
