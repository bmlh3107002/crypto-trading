import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { CalcView, RiskView, TradeMath } from "../../api/client";
import { TradeCalculator } from "./TradeCalculator";

afterEach(() => vi.unstubAllGlobals());

const view: RiskView = {
  profile: null,
  budget: null,
  trades: [],
  history: [],
  example_stop_atr: 2,
  examples: [],
  limits: {
    policy_version: "risk-policy-3",
    max_leverage: 30,
    max_risk_percent: "2",
    max_open_risk_percent: "2",
    daily_loss_percent: "5",
    weekly_loss_percent: "10",
    liquidation_buffer: "1.5",
    costs: { taker_fee: "0.0005", entry_slippage: "0.0002", stop_slippage: "0.001", funding: "0.001" },
  },
};
const math: TradeMath = {
  qty: "0.05",
  notional: "2000",
  margin: "100",
  entry_fee: "1",
  liquidation: "38152.7",
  liquidation_distance: "0.0461825",
  liquidation_after_funding: "38192.8",
  breakeven: "40040.1",
  breakeven_after_funding: "40080.2",
  loss_at_stop: "55.924025",
  loss_if_liquidated: "101",
  loss_percent: "5.5924025",
  profit_at_target: "93.75315",
  reward_ratio: "1.67643781",
  safe_leverage: 23,
  warnings: [],
};
const ok = (over: Partial<TradeMath> = {}): CalcView => ({ missing: null, refused: null, result: { ...math, ...over } });
const refuse = (reason: string, need: string | null = null) =>
  ({ missing: null, refused: { reason, need }, result: null }) as CalcView;

/** `mark`: giá hiện tại theo cặp, thiếu = không có giá. `answers`: lần lượt cho từng lần tính. */
function server(answers: (CalcView | "offline")[], mark: Record<string, string> = {}, status = "HEALTHY") {
  const sent: Record<string, unknown>[] = [];
  const queue = [...answers];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url.startsWith("/api/market/live")) {
        const m = mark[new URL(url, "http://x").searchParams.get("symbol")!];
        const body = { mark: m ? { mark: m, at: "2026-12-23T06:00:00Z" } : null, mark_status: status };
        return Promise.resolve(new Response(JSON.stringify(body)));
      }
      sent.push(JSON.parse(String(init!.body)));
      const a = queue.length > 1 ? queue.shift()! : queue[0];
      if (a === "offline") return Promise.reject(new TypeError("offline"));
      return Promise.resolve(new Response(JSON.stringify(a)));
    }),
  );
  render(<TradeCalculator view={view} />);
  return sent;
}
const box = (name: RegExp) => screen.getByLabelText(name);
async function type(name: RegExp, text: string) {
  await userEvent.clear(box(name));
  if (text) await userEvent.type(box(name), text);
}
const result = () => screen.getByTestId("calc-result");
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

async function byMargin() {
  await press("Ký quỹ (margin)");
  await type(/^Giá vào/, "40000");
  await type(/^Ký quỹ/, "100");
  await type(/^Đòn bẩy/, "20");
}

it("điền sẵn giá thật, chưa đủ số thì nói cần gì và không gọi máy chủ", async () => {
  const sent = server([ok()], { BTCUSDT: "87512.34567" });
  await waitFor(() => expect(box(/^Giá vào/)).toHaveValue("87512.35"));
  expect(screen.getByText(/Giá mark lúc/)).toBeInTheDocument();
  expect(box(/^Đòn bẩy/)).toHaveValue("30");
  expect(result()).toHaveTextContent("Nhập đủ giá vào, SL, vốn");
  await new Promise((r) => setTimeout(r, 400));
  expect(sent).toEqual([]);
});

it("theo số tiền chịu lỗ: gửi đúng số, không gửi ký quỹ", async () => {
  const sent = server([ok()]);
  await type(/^Giá vào/, "40000,5");
  await type(/^SL/, "39000");
  await type(/^Vốn/, "1000");
  await type(/^Chịu lỗ/, "50");
  await type(/^Đòn bẩy/, "125");
  expect(screen.getByText(/Bằng 500,00 USDT/)).toBeInTheDocument();
  await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
  expect(sent.at(-1)).toEqual({
    symbol: "BTCUSDT",
    side: "LONG",
    entry: "40000.5",
    stop: "39000",
    target: null,
    capital: "1000",
    risk_percent: "50",
    leverage: 125,
  });
});

it("theo ký quỹ: không cần SL, hiện đủ các số", async () => {
  const sent = server([ok()]);
  await press("Bán (Short)");
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent("38.152,70"));
  expect(sent.at(-1)).toMatchObject({ side: "SHORT", margin: "100", stop: null, capital: null });
  expect(sent.at(-1)).not.toHaveProperty("risk_percent");
  for (const text of [
    "cách 4,62 %",
    "40.040,10",
    "0,05 BTC",
    "2.000,00 USDT",
    "55,92 USDT",
    "5,59 % vốn",
    "+93,75 USDT",
    "1,68",
    "101,00 USDT",
    "thanh lý ở 38.192,80, hòa vốn ở 40.080,20",
    "0,05 % mỗi chiều",
  ])
    expect(result()).toHaveTextContent(text);
});

it("đổi một ô thì kết quả cũ biến mất ngay", async () => {
  server([ok(), ok({ liquidation: "30000" })]);
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent("38.152,70"));
  await userEvent.type(box(/^SL/), "3");
  expect(result()).not.toHaveTextContent("38.152,70");
  expect(result()).toHaveTextContent("Đang tính");
  await waitFor(() => expect(result()).toHaveTextContent("30.000,00"));
});

it("số viết sai: báo ở ô đó và không tính", async () => {
  const sent = server([ok()]);
  await byMargin();
  await waitFor(() => expect(sent.length).toBe(1));
  await type(/^Giá vào/, "87.500");
  expect(screen.getByRole("alert")).toHaveTextContent("không dấu ngăn nghìn");
  expect(result()).toHaveTextContent("Nhập đủ");
  await new Promise((r) => setTimeout(r, 400));
  expect(sent.length).toBe(1);
});

it("đổi cặp: xóa giá của cặp cũ, lấy giá cặp mới", async () => {
  server([ok()], { BTCUSDT: "40000", ETHUSDT: "1546.23" });
  await waitFor(() => expect(box(/^Giá vào/)).toHaveValue("40000"));
  await type(/^SL/, "39000");
  await press("ETHUSDT");
  await waitFor(() => expect(box(/^Giá vào/)).toHaveValue("1546.23"));
  expect(box(/^SL/)).toHaveValue("");
});

it("giá đã cũ thì không điền; giá người dùng tự nhập không bị ghi đè", async () => {
  server([ok()], { BTCUSDT: "40000" }, "STALE");
  expect(await screen.findByText(/Chưa có giá hiện tại/)).toBeInTheDocument();
  expect(box(/^Giá vào/)).toHaveValue("");
  await type(/^Giá vào/, "41000");
  await press("Lấy giá hiện tại");
  expect(box(/^Giá vào/)).toHaveValue("41000");
});

it("thanh lý trước SL: báo đỏ, không hiện số lỗ ở SL", async () => {
  server([
    ok({ loss_at_stop: null, reward_ratio: null, warnings: ["LIQUIDATED_FIRST", "OVER_RISK", "OVER_LEVERAGE"], safe_leverage: 9 }),
  ]);
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý tới trước SL"));
  expect(result().querySelector(".banner--error")).not.toBeNull();
  expect(result()).toHaveTextContent("Thanh lý trước SL");
  expect(result()).toHaveTextContent("bot chỉ dùng tới x9");
  expect(result()).toHaveTextContent("Có thể lỗ 5,59 % vốn. Bot không được vào lệnh lỗ quá 2 %");
  expect(result()).toHaveTextContent("đòn bẩy quá x30");
});

it("không SL, không bị thanh lý", async () => {
  server([
    ok({ loss_at_stop: null, loss_percent: null, profit_at_target: null, reward_ratio: null, safe_leverage: null,
      liquidation: null, liquidation_distance: null, liquidation_after_funding: "40.1", warnings: ["NO_STOP"] }),
  ]);
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent("Không có SL"));
  expect(result()).toHaveTextContent("Chưa nhập SL");
  expect(result()).not.toHaveTextContent(/thanh lý ở|Lãi khi chạm TP|bot chỉ dùng|x1 cũng/);
});

it.each([
  [refuse("ORDER_TOO_SMALL", "3.991"), "cần ký quỹ từ 4,00 USDT"],
  [refuse("LEVERAGE_TOO_HIGH", "100"), "tối đa x100"],
  [refuse("STOP_WRONG_SIDE"), "SL sai phía"],
  [{ missing: "NO_RULES", refused: null, result: null } as CalcView, "Chưa đọc được quy định"],
])("không tính được: nói vì sao (%#)", async (answer, text) => {
  server([answer]);
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent(text));
  expect(result()).not.toHaveTextContent("Giá thanh lý");
});

it("mất kết nối: không hiện số nào, thử lại được", async () => {
  server(["offline", ok()]);
  await byMargin();
  await waitFor(() => expect(result()).toHaveTextContent("Không tính được"));
  await press("Thử lại");
  await waitFor(() => expect(result()).toHaveTextContent("38.152,70"));
});
