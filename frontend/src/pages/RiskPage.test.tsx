import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RiskExample, RiskProfile, RiskView } from "../api/client";
import { parseAmount } from "../lib/format";
import { budget } from "../test/riskBudget";
import { RiskPage } from "./RiskPage";

afterEach(() => vi.unstubAllGlobals());

const profile = (over: Partial<RiskProfile> = {}): RiskProfile => ({
  version: 1,
  at: "2026-12-23T02:00:00Z",
  actor: "user",
  paper_capital: "1000.00",
  risk_percent: "2.00",
  max_leverage: 30,
  ...over,
});

const order: RiskExample = {
  symbol: "BTCUSDT",
  side: "LONG",
  missing: null,
  refused: null,
  order: {
    symbol: "BTCUSDT",
    side: "LONG",
    qty: "0.040",
    entry: "40000",
    stop: "39600.0",
    leverage: 30,
    notional: "1600.32",
    margin: "53.344",
    liquidation: "38841.769",
    loss_at_stop: "19.975464",
  },
};

function view(p: RiskProfile | null, over: Partial<RiskView> = {}): RiskView {
  return {
    profile: p,
    history: p ? [p] : [],
    budget: p ? budget() : null,
    trades: [],
    example_stop_atr: 2,
    examples: p ? [order] : [],
    limits: {
      policy_version: "risk-policy-1",
      max_leverage: 30,
      max_risk_percent: "2",
      max_open_risk_percent: "2",
      daily_loss_percent: "5",
      weekly_loss_percent: "10",
      liquidation_buffer: "1.5",
      costs: { taker_fee: "0.0005", entry_slippage: "0.0002", stop_slippage: "0.001", funding: "0.001" },
    },
    ...over,
  };
}

/** Máy chủ giả: `views` là các lần GET (lần cuối lặp lại); `post` là mã trả về theo đường dẫn. */
function server(views: RiskView[], post: Record<string, number | "offline"> = {}) {
  const calls: { url: string; body: unknown }[] = [];
  const queue = [...views];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      // Giá hiện tại của thẻ tính thử: không lấy mất lượt của danh sách hồ sơ.
      if (url.startsWith("/api/market/live") || url === "/api/account/ledger") return Promise.resolve(new Response("{}", { status: 500 }));
      if (init?.method !== "POST") {
        const v = queue.length > 1 ? queue.shift() : queue[0];
        return Promise.resolve(new Response(JSON.stringify(v), { status: v ? 200 : 500 }));
      }
      calls.push({ url, body: JSON.parse(String(init.body)) });
      const code = post[url] ?? 200;
      if (code === "offline") return Promise.reject(new TypeError("offline"));
      return Promise.resolve(new Response("{}", { status: code }));
    }),
  );
  return calls;
}

const capital = () => screen.findByLabelText(/^Vốn ở ví Futures/);
const risk = () => screen.getByLabelText(/^Rủi ro mỗi lệnh/);
const leverage = () => screen.getByLabelText(/^Trần đòn bẩy/);
const save = () => screen.getByRole("button", { name: "Lưu" });

async function type(el: HTMLElement, text: string) {
  await userEvent.clear(el);
  await userEvent.type(el, text);
}

async function confirm(password = "mat-khau") {
  await userEvent.click(save());
  const dialog = screen.getByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText(/^Mật khẩu/), password);
  await userEvent.click(within(dialog).getByRole("button", { name: "Lưu hồ sơ" }));
}

it.each([
  ["1000", 1000],
  [" 1000,5 ", 1000.5],
  ["1000.50", 1000.5],
  ["0", 0],
  ["1.000", null],
  ["1,000", null],
  ["1.000,50", null],
  ["1 000", null],
  ["-5", null],
  ["1e3", null],
  ["", null],
  ["1.", null],
])("đọc số %s", (text, value) => {
  expect(parseAmount(text)).toBe(value);
});

describe("chưa có hồ sơ", () => {
  it("nói rõ chưa được duyệt lệnh, không điền sẵn vốn, không có ví dụ", async () => {
    server([view(null)]);
    render(<RiskPage />);
    expect(await capital()).toHaveValue("");
    expect(risk()).toHaveValue("2");
    expect(leverage()).toHaveValue("30");
    expect(screen.getByText(/bot không được duyệt lệnh nào/)).toBeInTheDocument();
    expect(screen.getByText("Chưa lưu lần nào.")).toBeInTheDocument();
    expect(screen.queryByText("Thử với giá hiện tại")).not.toBeInTheDocument();
    expect(save()).toBeDisabled();
  });

  it("lưu bản đầu: nhập lại mật khẩu trước, rồi gửi số đã chuẩn hóa", async () => {
    const calls = server([view(null), view(profile({ paper_capital: "1500.50" }))]);
    render(<RiskPage />);
    await type(await capital(), "1500,50");
    expect(screen.getByText(/lỗ tối đa 30,01 USDT/)).toBeInTheDocument();
    await confirm();
    expect(await screen.findByText("Đã lưu. Đang dùng phiên bản 1.")).toBeInTheDocument();
    expect(calls).toEqual([
      { url: "/api/auth/reauth", body: { password: "mat-khau" } },
      { url: "/api/risk", body: { after: 0, paper_capital: "1500.5", risk_percent: "2", max_leverage: 30 } },
    ]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(save()).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Bỏ thay đổi" })).not.toBeInTheDocument();
  });

  it("lưu tiếp lần nữa thì nối vào bản vừa lưu", async () => {
    const calls = server([view(null), view(profile())]);
    render(<RiskPage />);
    await type(await capital(), "1000");
    await confirm();
    await screen.findByText(/Đã lưu/);
    await type(leverage(), "7");
    await confirm();
    await waitFor(() => expect(calls).toHaveLength(4));
    expect(calls[3].body).toMatchObject({ after: 1, max_leverage: 7 });
  });
});

describe("đã có hồ sơ", () => {
  it.each([
    ["vốn", 0, "1.000", /viết liền không dấu ngăn nghìn/],
    ["vốn", 0, "10000001", /tối đa 10.000.000/],
    ["vốn", 0, "0", /lớn hơn 0/],
    ["rủi ro", 1, "2,01", /tối đa 2, tối đa 2 số lẻ/],
    ["đòn bẩy", 2, "31", /số nguyên từ 1 tới 30/],
    ["đòn bẩy", 2, "0", /số nguyên từ 1 tới 30/],
    ["đòn bẩy", 2, "10,5", /số nguyên từ 1 tới 30/],
    ["đòn bẩy", 2, "1e1", /số nguyên từ 1 tới 30/],
  ])("%s không hợp lệ thì báo và không cho lưu (%#)", async (_, i, text, message) => {
    server([view(profile())]);
    render(<RiskPage />);
    const el = [await capital(), risk(), leverage()][i];
    await type(el, text);
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(save()).toBeDisabled();
  });

  it("để trống thì không lưu được", async () => {
    server([view(profile())]);
    render(<RiskPage />);
    await userEvent.clear(await capital());
    expect(save()).toBeDisabled();
  });

  it("chưa đổi gì thì không lưu được; bỏ thay đổi quay về số cũ", async () => {
    server([view(profile())]);
    render(<RiskPage />);
    expect(await capital()).toHaveValue("1000");
    expect(save()).toBeDisabled();
    for (const [el, v] of [
      [risk(), "1"],
      [leverage(), "5"],
      [await capital(), "2000"],
    ] as const) {
      await type(el, v);
      expect(save()).toBeEnabled();
      await userEvent.click(screen.getByRole("button", { name: "Bỏ thay đổi" }));
      expect(save()).toBeDisabled();
    }
    expect(await capital()).toHaveValue("1000");
  });

  it("hộp xác nhận nêu số cũ và số mới, chưa có mật khẩu thì không lưu", async () => {
    const calls = server([view(profile())]);
    render(<RiskPage />);
    await type(await capital(), "2000");
    await type(leverage(), "10");
    await userEvent.click(save());
    const d = screen.getByRole("dialog");
    expect(d).toHaveTextContent("1.000,00 USDT → 2.000,00 USDT");
    expect(d).toHaveTextContent("x30 → x10");
    expect(d).toHaveTextContent("(% vốn)2,00 %Trần"); // không đổi thì không có mũi tên
    expect(d).toHaveTextContent("Lỗ tối đa mỗi lệnh40,00 USDT");
    expect(within(d).getByRole("button", { name: "Lưu hồ sơ" })).toBeDisabled();
    await userEvent.click(within(d).getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it("gửi phiên bản đang hiện lúc bắt đầu sửa, dù có bản mới chen vào", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const calls = server([view(profile()), view(profile({ version: 2, max_leverage: 20 }))], { "/api/risk": 409 });
      render(<RiskPage />);
      await type(await capital(), "2000");
      await act(() => vi.advanceTimersByTimeAsync(15_000));
      expect(await screen.findByText("x20")).toBeInTheDocument();
      expect(leverage()).toHaveValue("30");
      await confirm();
      expect(await screen.findByText(/Chưa lưu: hồ sơ vừa đổi ở nơi khác/)).toBeInTheDocument();
      expect(calls[1].body).toMatchObject({ after: 1, paper_capital: "2000" });
      expect(await capital()).toHaveValue("1000");
      expect(leverage()).toHaveValue("20");
    } finally {
      vi.useRealTimers();
    }
  });

  it("sai mật khẩu: không gửi hồ sơ, giữ số đang nhập, xóa ô mật khẩu", async () => {
    const calls = server([view(profile())], { "/api/auth/reauth": 401 });
    render(<RiskPage />);
    await type(await capital(), "2000");
    await confirm();
    const d = screen.getByRole("dialog");
    expect(await within(d).findByRole("alert")).toHaveTextContent("Sai mật khẩu.");
    expect(within(d).getByLabelText(/^Mật khẩu/)).toHaveValue("");
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/reauth"]);
    expect(await capital()).toHaveValue("2000");
  });

  it.each([
    ["offline" as const, /chưa rõ đã lưu hay chưa/],
    [500, /chưa rõ đã lưu hay chưa/],
    [503, /Không ghi được vào DB/],
    [403, /cần nhập lại mật khẩu/],
    [422, /chưa lưu/],
  ])("lưu lỗi %s thì nói đúng tình trạng", async (code, message) => {
    server([view(profile())], { "/api/risk": code });
    render(<RiskPage />);
    await type(await capital(), "2000");
    await confirm();
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.queryByText(/Đã lưu/)).not.toBeInTheDocument();
  });
});

it("mất mạng lúc lưu nhưng thật ra đã lưu: bảng phiên bản cho thấy", async () => {
  const v2 = profile({ version: 2, paper_capital: "2000.00" });
  server([view(profile()), view(v2, { history: [v2, profile()] })], { "/api/risk": "offline" });
  render(<RiskPage />);
  await type(await capital(), "2000");
  await confirm();
  expect(await screen.findByRole("alert")).toHaveTextContent(/chưa rõ đã lưu hay chưa/);
  expect(screen.getByRole("row", { name: /^2 Đang dùng/, hidden: true })).toHaveTextContent("2.000,00 USDT");
});

describe("ví dụ", () => {
  const row = async (name: RegExp) => within(await screen.findByRole("row", { name }));

  it("nêu đủ số của một lệnh giả định", async () => {
    server([view(profile())]);
    render(<RiskPage />);
    const cells = (await row(/BTCUSDT Mua/)).getAllByRole("cell").map((c) => c.textContent);
    expect(cells).toEqual([
      "BTCUSDT",
      "Mua",
      "40.000,00",
      "39.600,00",
      "0,04",
      "1.600,32",
      "x30",
      "53,34",
      "38.841,77",
      "19,98",
    ]);
    expect(screen.getByText(/không phải gợi ý mua hay bán/)).toBeInTheDocument();
  });

  it("vốn quá nhỏ: nêu vốn cần, làm tròn lên", async () => {
    const e: RiskExample = {
      symbol: "BTCUSDT",
      side: "SHORT",
      order: null,
      missing: null,
      refused: { reason: "BUDGET_TOO_SMALL", need: "0.9987732" },
    };
    server([view(profile({ risk_percent: "1.50" }), { examples: [e] })]);
    render(<RiskPage />);
    const r = await screen.findByRole("row", { name: /BTCUSDT Bán/ });
    expect(r).toHaveTextContent("Không đặt được");
    expect(r).toHaveTextContent("đã lỗ 1,00 USDT khi chạm SL. Cần vốn từ khoảng 67 USDT");
  });

  it("thiếu dữ liệu thì không có con số nào", async () => {
    const e: RiskExample = { symbol: "ETHUSDT", side: "LONG", order: null, refused: null, missing: "NO_ANALYSIS" };
    server([view(profile(), { examples: [e] })]);
    render(<RiskPage />);
    const r = await screen.findByRole("row", { name: /ETHUSDT Mua/ });
    expect(r).toHaveTextContent("Chưa tính được Chưa có nến mới để tính.");
    expect(r.textContent).not.toMatch(/\d/);
  });

  it("đòn bẩy x1 không có giá thanh lý", async () => {
    const e = { ...order, order: { ...order.order!, leverage: 1, liquidation: null } };
    server([view(profile(), { examples: [e] })]);
    render(<RiskPage />);
    expect((await row(/BTCUSDT Mua/)).getByText("Không có")).toBeInTheDocument();
  });
});

it("hiện luật cứng và bốn mức chi phí, không sửa được", async () => {
  server([view(profile())]);
  render(<RiskPage />);
  await capital();
  for (const [label, value] of [
    ["Tổng rủi ro BTC + ETH", "2,00 %"],
    ["Dừng khi lỗ trong ngày", "5,00 %"],
    ["Dừng khi lỗ trong tuần", "10,00 %"],
    ["Giá thanh lý cách xa ít nhất", "1,5 lần khoảng SL"],
    ["Phí mỗi chiều", "0,05 %"],
    ["Trượt giá lúc vào", "0,02 %"],
    ["Trượt giá khi chạm SL", "0,10 %"],
    ["Funding dự phòng", "0,10 %"],
  ]) {
    expect(screen.getByText(label).nextElementSibling).toHaveTextContent(value);
  }
  const card = screen.getByText("Luật cứng và chi phí").closest(".card") as HTMLElement;
  expect(within(card).queryAllByRole("textbox")).toHaveLength(0);
});

it("các phiên bản: chỉ bản đầu bảng là đang dùng", async () => {
  const old = profile();
  const now = profile({ version: 2, risk_percent: "1.25" });
  server([view(now, { history: [now, old] })]);
  render(<RiskPage />);
  expect(await screen.findAllByText("Đang dùng")).toHaveLength(1);
  expect(screen.getByRole("row", { name: /^2 Đang dùng/ })).toHaveTextContent("1,25 %");
  expect(screen.getByRole("row", { name: /^1 / })).toHaveTextContent("2,00 %");
});

it("không tải được thì báo lỗi, không hiện biểu mẫu", async () => {
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("offline"))));
  render(<RiskPage />);
  await waitFor(() => expect(screen.getByText("Không tải được hồ sơ rủi ro")).toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "Lưu" })).not.toBeInTheDocument();
});
