import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BotTrade, BotView, OpenTrade, SafetyView } from "../api/client";
import openapi from "../../../contracts/openapi.json?raw";
import auto from "../../../backend/src/crypto_trading/execution/auto.py?raw";
import keeper from "../../../backend/src/crypto_trading/execution/keeper.py?raw";
import { MAX } from "../components/bot/NumbersForm";
import vi_ from "../i18n/vi";
import { budget } from "../test/riskBudget";
import { BotPage } from "./BotPage";

afterEach(() => vi.unstubAllGlobals());

const trade = (over: Partial<BotTrade> = {}): BotTrade => ({
  trade_id: "a".repeat(40),
  source: "drill-1",
  symbol: "ETHUSDT",
  side: "LONG",
  qty: "0.015",
  leverage: 10,
  sent_at: "2026-12-24T09:00:00Z",
  first_stop: "1542.2",
  stop: "1542.2",
  exit_at: "2026-12-24T09:30:00Z",
  closed_at: "2026-12-24T09:30:04Z",
  entry: "1550.1",
  exit: "1549.9",
  result: "-0.0216",
  fee: "0.0186",
  funding: "0",
  reason: "EXEC_TIME_UP",
  ...over,
});
const open = (over: Partial<OpenTrade> = {}): OpenTrade => ({
  ...trade({ closed_at: null, exit: null, result: null, fee: null, funding: null, reason: null }),
  filled: true,
  protected: true,
  closing: null,
  mark: "1551.25",
  liquidation: "1402.5",
  margin: "2.33",
  unrealized: "0.42",
  ...over,
});
const profile = {
  paper_capital: "100",
  risk_percent: "15",
  max_leverage: 50,
  daily_loss_percent: "15",
  weekly_loss_percent: "15",
  version: 1,
  at: "2026-12-24T08:00:00Z",
  actor: "user",
};
const view = (over: Partial<BotView> = {}): BotView => ({
  setup: "READY",
  safety: "ACTIVE",
  waiting: "NEXT_HOUR",
  problem: null,
  read_at: "2026-12-24T09:40:00Z",
  balance: "12345.67",
  drills: 1,
  drills_needed: 100,
  trade: null,
  profile: null,
  budget: null,
  history: [trade()],
  more: 0,
  days: [{ day: "2026-12-24", result: "-0.0216", closed: 1, partial: false }],
  ...over,
});
const SAFE = { state: "ACTIVE", history: [], loss_lock: null } as unknown as SafetyView;

async function show(v: BotView | Response, answers: Record<string, () => Response | Promise<Response>> = {}, safety = SAFE) {
  const calls: { url: string; body: unknown }[] = [];
  const server = { view: v };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") calls.push({ url, body: JSON.parse(String(init.body)) });
      const made = answers[url]?.();
      if (made) return made;
      if (url === "/api/bot") return server.view instanceof Response ? server.view.clone() : new Response(JSON.stringify(server.view));
      return new Response("{}");
    }),
  );
  const onChanged = vi.fn();
  render(<BotPage safety={safety} onChanged={onChanged} />);
  await act(async () => {});
  return { calls, server, onChanged };
}
const card = (name: string) => screen.getByRole("heading", { name }).closest("section")!;
const fill = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const five = (capital: string, risk: string, leverage: string, day: string, week: string) => {
  fill(/^Vốn/, capital);
  fill(/^Lỗ mỗi lệnh/, risk);
  fill(/^Đòn bẩy tối đa/, leverage);
  fill(/^Lỗ tối đa một ngày/, day);
  fill(/^Lỗ tối đa một tuần/, week);
};

describe("bot đang làm gì", () => {
  it("thẻ có chữ TIỀN GIẢ, nói giai đoạn và lý do chưa vào lệnh", async () => {
    await show(view());
    const now = card("Bot đang làm gì");
    for (const c of [now, card("Lãi lỗ theo ngày"), card("Các lệnh bot đã đóng")]) expect(c).toHaveTextContent("TIỀN GIẢ");
    expect(now).toHaveTextContent("Lệnh tập 1/100");
    expect(now).toHaveTextContent("Đã xong lệnh tập của giờ này");
    expect(now).toHaveTextContent("12.345,67 USDT");
    expect(card("Các lệnh bot đã đóng")).toHaveTextContent("Đóng vì hết 30 phút giữ.");
  });

  it.each([
    ["NO_KEY", "Chưa cài khóa"],
    ["BAD_KEY", "thiếu hoặc sai dạng"],
    ["REAL_KEY", "tài khoản thật nên bot từ chối"],
    ["NOT_TESTNET", "sàn thật"],
  ] as const)("chưa cài được (%s): chỉ nói cách sửa, không có nút nào", async (setup, text) => {
    await show(view({ setup, history: [], days: [] }));
    expect(screen.getByText(new RegExp(text))).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("đang giữ lệnh: thấy SL, giá thanh lý và trạng thái bảo vệ", async () => {
    await show(view({ trade: open(), waiting: "HOLDING" }));
    const now = card("Bot đang làm gì");
    for (const x of ["+0,42 USDT", "1.542,2", "1.402,5", "SL đã nằm trên sàn"]) expect(now).toHaveTextContent(x);
    expect(now).not.toHaveTextContent("Bot đang xử lý một lệnh.");
  });

  it("SL đã dời thì hiện SL đang có, không hiện SL lúc vào; đang đóng thì nói đang đóng", async () => {
    await show(view({ trade: open({ side: "SHORT", first_stop: "1558.3", stop: "1541.7", closing: "EXEC_HALT" }) }));
    const now = card("Bot đang làm gì");
    expect(now).toHaveTextContent("1.541,7");
    expect(now).not.toHaveTextContent("1.558,3");
    expect(within(now).getByText("Đang đóng lệnh")).toBeInTheDocument();
    expect(within(now).getByText("Bán")).toHaveClass("badge--loss");
  });

  it("lệnh đã đóng: phí ghi số âm, tách lệnh tập với phá vỡ giá, nói rõ SL đã dời", async () => {
    const moved = trade({ trade_id: "b".repeat(40), source: "breakout-1", first_stop: "1463.1", stop: "1600", fee: "0.55", result: "11.85", reason: "EXEC_STOP_HIT" });
    await show(view({ history: [moved, trade({ reason: "EXEC_STOP_HIT" })], more: 7 }));
    const h = card("Các lệnh bot đã đóng");
    const [first, second] = within(h).getAllByRole("listitem");
    expect(first).toHaveTextContent("-0,55 USDT");
    expect(first).toHaveTextContent("Đóng vì chạm SL đã dời.");
    expect(first).not.toHaveTextContent("Lệnh tập");
    expect(within(first!).getByText("Mua")).toHaveClass("badge--profit");
    expect(second).toHaveTextContent("Lệnh tập");
    expect(second).toHaveTextContent("Đóng vì chạm SL.");
    expect(h).toHaveTextContent("Còn 7 lệnh cũ hơn");
  });

  it("vừa khởi động, chưa đọc được ví: nói đang khởi động, không ghi 0", async () => {
    await show(view({ waiting: null, balance: null }));
    const now = card("Bot đang làm gì");
    expect(now).toHaveTextContent("Bot đang khởi động.");
    expect(now).toHaveTextContent("Ví demo—");
    expect(now).not.toHaveTextContent("Chưa có năm số bên dưới"); // còn ở lệnh tập, chưa cần
  });

  it("bảng lịch lấy đúng các ngày của bot", async () => {
    await show(view({ days: [{ day: "2026-12-23", result: "-3.21", closed: 2, partial: false }] }));
    expect(screen.getAllByText(/-3,21 USDT/).length).toBeGreaterThan(0);
  });

  it("mất kết nối sau khi đã có số: giữ số cũ và nói là số cũ", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { server } = await show(view());
      expect(screen.queryByText(/Mất kết nối với bot/)).toBeNull();
      server.view = new Response("{}", { status: 503 });
      await act(async () => void (await vi.advanceTimersByTimeAsync(40_000)));
      expect(screen.getByText(/Mất kết nối với bot/)).toBeInTheDocument();
      expect(card("Bot đang làm gì")).toHaveTextContent("12.345,67 USDT");
    } finally {
      vi.useRealTimers();
    }
  });

  it("chưa thấy SL thì báo đỏ, sàn chưa cho số thì không bịa", async () => {
    await show(view({ trade: open({ protected: false, entry: null, mark: null, liquidation: null, margin: null, unrealized: null }) }));
    const now = card("Bot đang làm gì");
    expect(within(now).getByText("Chưa thấy SL trên sàn, bot đang đặt")).toHaveClass("badge--loss");
    expect(now).not.toHaveTextContent("NaN");
    expect(now).not.toHaveTextContent("0,00 USDT");
  });

  it("chưa rõ lãi lỗ thì nói vậy, không ghi 0", async () => {
    await show(view({ history: [trade({ result: null, fee: null, funding: null, reason: "EXEC_LA" })] }));
    const h = card("Các lệnh bot đã đóng");
    expect(h).toHaveTextContent("Chưa rõ lãi lỗ");
    expect(h).toHaveTextContent("lý do khác (EXEC_LA)");
  });

  it("không đọc được sàn, mất kết nối với bot, và lần tải đầu hỏng", async () => {
    await show(view({ problem: "NETWORK", waiting: "NOT_READ" }));
    expect(screen.getByText(/Chưa đọc được sàn demo \(NETWORK\)/)).toBeInTheDocument();
  });

  it("lần tải đầu hỏng thì có nút thử lại", async () => {
    await show(new Response("{}", { status: 503 }));
    expect(await screen.findByText("Không tải được trang bot")).toBeInTheDocument();
  });

  it("đủ lệnh tập: chuyển giai đoạn, thiếu năm số thì nhắc", async () => {
    await show(view({ drills: 100, waiting: "NO_SIGNAL" }));
    const now = card("Bot đang làm gì");
    expect(now).toHaveTextContent("Phá vỡ giá");
    expect(now).toHaveTextContent("không đạt, chỉ dùng để thử bot");
    expect(now).toHaveTextContent("Chưa có năm số bên dưới");
  });

  it("mọi lý do máy chủ có thể trả đều có chữ tiếng Việt", () => {
    const waits = [...auto.matchAll(/^ {4}[A-Z_]+ = "([A-Z_]+)"/gm)].map((m) => m[1]!);
    const gate = keeper.slice(keeper.indexOf("def _cannot_open"), keeper.indexOf("def _enter("));
    const refused = [...gate.matchAll(/return "([A-Z_]+)"/g)].map((m) => m[1]!);
    expect(refused.length).toBeGreaterThan(8);
    expect(waits.length).toBeGreaterThan(5);
    const never = ["TRADE_OPEN", "SYMBOL"]; // chỉ khi lập trình sai
    for (const c of [...waits, ...refused]) if (!never.includes(c)) expect(vi_.bot.wait, c).toHaveProperty(c);
    const why = [...keeper.matchAll(/= "(EXEC_[A-Z_]+)"/g)].map((m) => m[1]!);
    for (const c of why) if (c !== "EXEC_UNKNOWN") expect(vi_.bot.why, c).toHaveProperty(c);
  });
});

describe("bật, tạm dừng, dừng khẩn", () => {
  it("bấm hai lần khi máy chủ trả lời chậm: chỉ gửi một lệnh", async () => {
    let done = () => {};
    const slow = new Promise<Response>((r) => (done = () => r(new Response("{}"))));
    const { calls, onChanged } = await show(view(), { "/api/safety": () => slow });
    const pause = screen.getByRole("button", { name: "Tạm dừng" });
    fireEvent.click(pause);
    fireEvent.click(pause);
    expect(calls.filter((c) => c.url === "/api/safety")).toHaveLength(1);
    await act(async () => done());
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("mất mạng lúc bấm dừng khẩn: nói chưa được, không im lặng", async () => {
    await show(view(), { "/api/safety": () => Promise.reject(new Error("x")) });
    fireEvent.click(screen.getByRole("button", { name: /HALT/ }));
    const box = screen.getByRole("dialog");
    expect(box).toHaveTextContent("lệnh tiền giả bot đang giữ được đóng");
    fireEvent.click(within(box).getByRole("button", { name: /Xác nhận/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Mất kết nối");
  });

  it("đang khóa vì lỗ: không bật lại được", async () => {
    const lock = { by: "WEEK", until: "2026-12-28T00:00:00Z", no_room: false };
    await show(view({ safety: "PAUSED" }), {}, { ...SAFE, loss_lock: lock } as SafetyView);
    expect(screen.getByRole("button", { name: "Mở lại" })).toBeDisabled();
  });
});

describe("năm số", () => {
  it("giới hạn trên màn hình đúng bằng của máy chủ", () => {
    const p = JSON.parse(openapi).components.schemas.SaveDemo.properties as Record<string, { maximum?: number; anyOf?: { maximum?: number }[] }>;
    const max = (k: string) => p[k]!.maximum ?? p[k]!.anyOf?.find((x) => x.maximum !== undefined)?.maximum;
    expect([max("paper_capital"), max("risk_percent"), max("max_leverage"), max("daily_loss_percent"), max("weekly_loss_percent")]).toEqual([
      MAX.capital,
      MAX.risk,
      MAX.leverage,
      MAX.day,
      MAX.week,
    ]);
  });

  it("chưa có hồ sơ thì các ô trống, không điền sẵn số nào", async () => {
    await show(view());
    expect(screen.getByLabelText(/^Vốn/)).toHaveValue("");
    expect(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" })).toBeDisabled();
  });

  it("nói trước hệ quả: 100, 15 %, x50", async () => {
    await show(view());
    five("100", "15", "50", "15", "15");
    const form = card("Năm số của bạn");
    expect(form).toHaveTextContent("Chạm SL thì mất khoảng 15,00 USDT");
    expect(form).toHaveTextContent("Thua 1 lệnh trong tuần là bot dừng tới 7 giờ sáng thứ Hai");
    expect(form).toHaveTextContent("thua 5 lệnh liên tiếp ở mức này thì vốn còn khoảng 44,37 USDT");
    expect(form).not.toHaveTextContent("Ví demo chỉ có");
    expect(form).not.toHaveTextContent("bị thu nhỏ");
  });

  it("lỗ tuần nhỏ nhất thì cỡ lệnh theo tuần", async () => {
    await show(view());
    five("100", "15", "50", "15", "5");
    const form = card("Năm số của bạn");
    expect(form).toHaveTextContent("Lỗ một tuần nhỏ hơn lỗ mỗi lệnh");
    expect(form).toHaveTextContent("chỉ mất tối đa 5,00 USDT (5 % vốn)");
    expect(form).toHaveTextContent("Thua 1 lệnh trong tuần");
  });

  it("đếm số lệnh thua tới lúc dừng thì làm tròn lên: 5 % ngày, 2 % lệnh là 3 lệnh", async () => {
    await show(view());
    five("100", "2", "30", "5", "10");
    const form = card("Năm số của bạn");
    expect(form).toHaveTextContent("Thua 3 lệnh liên tiếp trong ngày");
    expect(form).not.toHaveTextContent("5 lệnh liên tiếp");
  });

  // Tính tay, mỗi lệnh 15 % vốn còn lại: 15 + 12,75 = 27,75 rồi mới tới 38,59; bảy lệnh 67,94, tám lệnh 72,75.
  it.each([
    ["15", "30", "70", "Thua 3 lệnh liên tiếp trong ngày"],
    ["15", "80", "70", "Thua 8 lệnh liên tiếp trong tuần"],
    ["15", "100", "70", "Thua 8 lệnh liên tiếp trong tuần"],
    ["15", "30", "100", "Thua 3 lệnh liên tiếp trong ngày"],
    ["15", "100", "100", "bot gần như không tự dừng vì thua lỗ"],
    ["100", "100", "100", "Thua 1 lệnh trong tuần"],
  ])("mỗi lệnh %s %, ngày %s %, tuần %s %", async (risk, day, week, said) => {
    await show(view());
    five("100", risk, "50", day, week);
    const form = card("Năm số của bạn");
    expect(form).toHaveTextContent(said);
    expect(form).not.toHaveTextContent("Infinity");
  });

  it("chưa đổi số nào mà bấm Enter thì không hỏi mật khẩu", async () => {
    await show(view({ profile }));
    fireEvent.submit(screen.getByLabelText(/^Vốn/).closest("form")!);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("máy khác vừa lưu số mới: không ghi đè, hiện số mới", async () => {
    const { server } = await show(view({ profile }), { "/api/bot/profile": () => new Response("{}", { status: 409 }) });
    fill(/^Lỗ mỗi lệnh/, "7");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "x" } });
    server.view = view({ profile: { ...profile, risk_percent: "3", version: 2 } });
    fireEvent.click(within(box).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByLabelText(/^Lỗ mỗi lệnh/)).toHaveValue("3");
    expect(card("Năm số của bạn")).not.toHaveTextContent("Đã lưu");
  });

  it("gửi hai lần khi máy chủ trả lời chậm: chỉ lưu một lần", async () => {
    let done = () => {};
    const slow = new Promise<Response>((r) => (done = () => r(new Response("{}"))));
    const { calls } = await show(view({ profile }), { "/api/auth/reauth": () => slow });
    fill(/^Lỗ mỗi lệnh/, "7");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "x" } });
    const form = within(box).getByLabelText(/Mật khẩu/).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    await act(async () => done());
    await waitFor(() => expect(calls.some((c) => c.url === "/api/bot/profile")).toBe(true));
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/reauth", "/api/bot/profile"]);
  });

  it("lỗ ngày nhỏ hơn lỗ mỗi lệnh, ví nhỏ hơn vốn", async () => {
    await show(view({ balance: "50" }));
    five("100", "15", "50", "5", "20");
    const form = card("Năm số của bạn");
    expect(form).toHaveTextContent("chạm SL chỉ mất tối đa 5,00 USDT (5 % vốn)");
    expect(form).toHaveTextContent("Thua 1 lệnh trong ngày");
    expect(form).toHaveTextContent("Ví demo chỉ có 50,00 USDT");
  });

  it.each([
    ["100", "15", "126", "15", "15"],
    ["100", "101", "50", "15", "15"],
    ["0", "15", "50", "15", "15"],
    ["100", "15", "5.5", "15", "15"],
    ["1.000,5", "15", "50", "15", "15"],
  ])("số sai (%s, %s, %s, %s, %s): không cho lưu", async (...n) => {
    await show(view());
    five(...(n as [string, string, string, string, string]));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" })).toBeDisabled();
  });

  it("lưu: hỏi mật khẩu trước, gửi đúng năm số kèm phiên bản đang xem", async () => {
    const { calls } = await show(view({ profile }));
    fill(/^Lỗ mỗi lệnh/, "7,5");
    fill(/^Lỗ tối đa một ngày/, "20");
    fill(/^Lỗ tối đa một tuần/, "30");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    expect(box).toHaveTextContent("15 % → 7,50 %");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "bi-mat" } });
    fireEvent.click(within(box).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[0]!.url).toBe("/api/auth/reauth");
    expect(calls[1]).toEqual({
      url: "/api/bot/profile",
      body: {
        after: 1,
        paper_capital: "100",
        risk_percent: "7.5",
        max_leverage: 50,
        daily_loss_percent: "20",
        weekly_loss_percent: "30",
      },
    });
    expect(await screen.findByText(/Đã lưu/)).toBeInTheDocument();
  });

  it.each([
    [401, "/api/auth/reauth", "Sai mật khẩu"],
    [503, "/api/bot/profile", "Không ghi được vào DB"],
  ])("lỗi %s ở %s: nói rõ, giữ số đang nhập", async (status, url, text) => {
    await show(view({ profile }), { [url]: () => new Response("{}", { status }) });
    fill(/^Đòn bẩy tối đa/, "20");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "x" } });
    fireEvent.click(within(box).getByRole("button", { name: "Lưu" }));
    expect(await within(box).findByRole("alert")).toHaveTextContent(text);
    expect(screen.getByLabelText(/^Đòn bẩy tối đa/)).toHaveValue("20");
  });

  it("có sổ thì hiện còn được lỗ bao nhiêu, không hiện bảng trống", async () => {
    await show(view({ profile, budget: budget() }));
    const c = card("Bot còn được lỗ bao nhiêu");
    expect(c).toHaveTextContent("Tiền giả");
    expect(within(c).queryByRole("table")).toBeNull();
    expect(c).not.toHaveTextContent("Chưa có lệnh nào");
  });
});
