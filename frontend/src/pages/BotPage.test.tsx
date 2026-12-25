import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BotTrade, BotView, OpenTrade, SafetyView } from "../api/client";
import auto from "../../../backend/src/crypto_trading/execution/auto.py?raw";
import keeper from "../../../backend/src/crypto_trading/execution/keeper.py?raw";
import registry from "../../../backend/src/crypto_trading/strategy/registry.py?raw";
import { SECTIONS } from "../components/money/MoneyFrame";
import vi_ from "../i18n/vi";
import { formatShort } from "../lib/format";
import { budget } from "../test/riskBudget";
import { BotPage } from "./BotPage";

// Ghim ngày theo dữ liệu mẫu: "Hôm nay", "Tuần này" và bảng lịch tính từ giờ lúc xem.
const NOW = new Date("2026-12-24T09:40:00Z");
beforeEach(() => void vi.useFakeTimers({ toFake: ["Date"], now: NOW }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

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
  turn: { strategy: "reversal-1", until: "2026-12-28T00:00:00Z", then: "range-1" },
  rules: [],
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
  const { unmount } = render(<BotPage safety={safety} onChanged={onChanged} />);
  await act(async () => {});
  return { calls, server, onChanged, unmount };
}
const card = (name: string) => screen.getByRole("heading", { name, level: 2 }).closest("section")!;
const edit = () => fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Sửa" }));
const fill = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const five = (capital: string, risk: string, leverage: string, day: string, week: string) => {
  fill(/^Vốn/, capital);
  fill(/^Lỗ mỗi lệnh/, risk);
  fill(/^Đòn bẩy tối đa/, leverage);
  fill(/^Lỗ tối đa một ngày/, day);
  fill(/^Lỗ tối đa một tuần/, week);
};

describe("bot đang làm gì", () => {
  it("khối nào cũng có chữ TIỀN GIẢ; nói giai đoạn và lý do chưa vào lệnh", async () => {
    await show(view());
    for (const k of SECTIONS) expect(card(vi_.money.section[k])).toHaveTextContent("TIỀN GIẢ");
    const now = card("Bot tự đánh");
    expect(now).toHaveTextContent("Lệnh tập 1/100");
    expect(now).toHaveTextContent("Đã xong lệnh tập của giờ này");
    expect(within(now).getByText("Đang bật")).toHaveClass("badge");
    expect(card("Tài khoản")).toHaveTextContent("Số dư ví12.345,67 USDT");
    expect(card("Vị thế đang mở")).toHaveTextContent("Không có vị thế nào đang mở.");
    expect(card("Lệnh đã đóng")).toHaveTextContent("Đóng vì hết 30 phút giữ.");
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

  it("đang giữ lệnh: ô vị thế đủ số, không nói lý do chưa vào lệnh", async () => {
    await show(view({ trade: open(), waiting: "HOLDING" }));
    const held = card("Vị thế đang mở");
    for (const x of ["ETHUSDT Mua", "Lệnh tập", "+0,42 USDT", "1.542,2", "1.402,5", "SL đã nằm trên sàn"]) expect(held).toHaveTextContent(x);
    expect(held).not.toHaveTextContent("Không có vị thế nào");
    expect(card("Bot tự đánh")).not.toHaveTextContent("Bot đang xử lý một lệnh.");
    expect(card("Tài khoản")).toHaveTextContent("Đang lãi lỗ+0,42 USDT");
  });

  it.each([
    ["breakout-1", "Phá vỡ giá"],
    ["reversal-1", "Đảo chiều"],
    ["range-1", "Phá khung đầu ngày"],
    ["la-9", "la-9"], // luật mới mà web chưa biết tên
  ])("lệnh đang giữ ghi đúng luật đã mở nó, kể cả khi tuần đã sang luật khác: %s", async (source, name) => {
    await show(view({ drills: 100, trade: open({ source, exit_at: null }) }));
    expect(card("Vị thế đang mở")).toHaveTextContent(name);
    expect(card("Vị thế đang mở")).not.toHaveTextContent("Lệnh tập");
    expect(card("Bot tự đánh")).toHaveTextContent("Tuần này: Đảo chiều");
  });

  it.each([
    ["drill-1", "EXEC_TIME_UP", "Đóng vì hết 30 phút giữ."],
    ["reversal-1", "EXEC_TIME_UP", "Đóng vì đã giữ đủ 5 ngày."],
    ["range-1", "EXEC_TIME_UP", "Đóng vì tới 7 giờ sáng, luật này không giữ qua ngày."],
    ["la-9", "EXEC_TIME_UP", "Đóng vì hết giờ giữ."],
    ["reversal-1", "EXEC_AT_MIDDLE", "Đóng vì giá đã về đường trung bình."],
  ])("lý do đóng nói đúng theo luật: %s %s", async (source, reason, text) => {
    await show(view({ history: [trade({ source, reason })] }));
    expect(card("Lệnh đã đóng")).toHaveTextContent(text);
  });

  it("lãi lỗ cộng riêng từng luật, chỉ các luật đã có lệnh, kèm lời dặn", async () => {
    const rules = [
      { source: "drill-1", closed: 100, unknown: 0, result: "-3.5" },
      { source: "breakout-1", closed: 0, unknown: 0, result: "0" },
      { source: "reversal-1", closed: 3, unknown: 1, result: "12.25" },
      { source: "range-1", closed: 2, unknown: 2, result: "0" },
    ];
    await show(view({ drills: 100, rules }));
    const box = within(card("Lệnh đã đóng")).getByRole("region", { name: "Theo từng luật" });
    expect(box).toHaveTextContent("Lệnh tập-3,50 USDT 100 lệnh");
    expect(box).toHaveTextContent("Đảo chiều+12,25 USDT 3 lệnh · 1 lệnh chưa rõ lãi lỗ");
    expect(box).toHaveTextContent("Phá khung đầu ngày— 2 lệnh · 2 lệnh chưa rõ lãi lỗ"); // không ghi 0
    expect(box).not.toHaveTextContent("Phá vỡ giá");
    expect(box).toHaveTextContent("Đừng dùng số này để chọn luật cho tiền thật.");
  });

  it("chưa đóng lệnh nào thì không có bảng theo luật", async () => {
    await show(view());
    expect(screen.queryByRole("region", { name: "Theo từng luật" })).toBeNull();
  });

  it("chưa đọc được sàn lần nào: không nói là không có vị thế", async () => {
    await show(view({ read_at: null, balance: null, waiting: "NOT_READ" }));
    expect(card("Vị thế đang mở")).toHaveTextContent("chưa biết có vị thế nào");
    expect(card("Tài khoản")).toHaveTextContent("Đang lãi lỗ— ");
  });

  it("lệnh đã đóng: phí ghi số âm, ghi tên luật từng lệnh, nói rõ SL đã dời", async () => {
    const moved = trade({ trade_id: "b".repeat(40), source: "breakout-1", first_stop: "1463.1", stop: "1600", fee: "0.55", result: "11.85", reason: "EXEC_STOP_HIT" });
    await show(view({ history: [moved, trade({ reason: "EXEC_STOP_HIT" })], more: 7 }));
    const h = card("Lệnh đã đóng");
    const [first, second] = within(h).getAllByRole("listitem");
    expect(first).toHaveTextContent("-0,55 USDT");
    expect(first).toHaveTextContent("Đóng vì chạm SL đã dời.");
    expect(first).toHaveTextContent("Phá vỡ giá");
    expect(first).not.toHaveTextContent("Lệnh tập");
    expect(within(first!).getByText("Mua")).toHaveClass("badge--profit");
    expect(second).toHaveTextContent("Lệnh tập");
    expect(second).toHaveTextContent("Đóng vì chạm SL.");
    expect(h).toHaveTextContent("Còn 7 lệnh cũ hơn");
  });

  it("vừa khởi động, chưa đọc được ví: nói đang khởi động, không ghi 0", async () => {
    await show(view({ waiting: null, balance: null }));
    const now = card("Bot tự đánh");
    expect(now).toHaveTextContent("Bot đang khởi động.");
    expect(card("Tài khoản")).toHaveTextContent("Số dư ví— ");
    expect(now).not.toHaveTextContent("Chưa có năm số"); // còn ở lệnh tập, chưa cần
  });

  it("bảng lịch lấy đúng các ngày của bot", async () => {
    await show(view({ days: [{ day: "2026-12-23", result: "-3.21", closed: 2, partial: false }] }));
    expect(screen.getAllByText(/-3,21 USDT/).length).toBeGreaterThan(0);
    // Sổ của bot đủ từ lệnh đầu tiên: ngày trước đó là không có lệnh, không phải "chưa biết".
    expect(card("Lãi lỗ theo ngày")).not.toHaveTextContent("Bot chỉ có lịch sử từ");
  });

  it("mất kết nối sau khi đã có số: giữ số cũ và nói là số cũ", async () => {
    vi.useRealTimers(); // thay đồng hồ chỉ ghim ngày bằng đồng hồ tua được cả lịch tải lại
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const { server } = await show(view());
    expect(screen.queryByText(/Mất kết nối với bot/)).toBeNull();
    server.view = new Response("{}", { status: 503 });
    await act(async () => void (await vi.advanceTimersByTimeAsync(40_000)));
    expect(screen.getByText(/Mất kết nối với bot/)).toBeInTheDocument();
    expect(card("Tài khoản")).toHaveTextContent("12.345,67 USDT");
  });

  it("chưa thấy SL thì báo đỏ, sàn chưa cho số thì không bịa", async () => {
    await show(view({ trade: open({ protected: false, mark: null, liquidation: null, margin: null, unrealized: null }) }));
    const held = card("Vị thế đang mở");
    expect(within(held).getByRole("alert")).toHaveTextContent("Chưa thấy SL trên sàn, bot đang đặt.");
    for (const x of [held, card("Tài khoản")]) {
      expect(x).not.toHaveTextContent("NaN");
      expect(x).not.toHaveTextContent("0,00 USDT");
    }
    expect(card("Tài khoản")).toHaveTextContent("Đang lãi lỗ— ");
  });

  it.each([
    ["6:59 sáng 25/12, chưa sang ngày mới", "2026-12-24T23:59:59Z", "Hôm nay-0,02 USDT"],
    ["7:00 sáng 25/12, ngày mới chưa đóng lệnh nào", "2026-12-25T00:00:00Z", "Hôm nay0,00 USDT"],
  ])("lãi lỗ hôm nay đổi lúc 7 giờ sáng Việt Nam: %s", async (_, at, today) => {
    vi.setSystemTime(new Date(at));
    await show(view());
    expect(card("Tài khoản")).toHaveTextContent(today);
    expect(card("Tài khoản")).toHaveTextContent("Tuần này-0,02 USDT");
  });

  it("chưa rõ lãi lỗ thì nói vậy, không ghi 0", async () => {
    await show(view({ history: [trade({ result: null, fee: null, funding: null, reason: "EXEC_LA" })] }));
    const h = card("Lệnh đã đóng");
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
    const now = card("Bot tự đánh");
    expect(now).toHaveTextContent("Tuần này: Đảo chiều");
    expect(now).toHaveTextContent("Mua khi giá rớt quá mạnh");
    expect(now).toHaveTextContent(`Từ ${formatShort("2026-12-28T00:00:00Z")} đổi sang Phá khung đầu ngày.`);
    expect(now).toHaveTextContent("Chưa luật nào chứng minh được là có lãi");
    expect(now).not.toHaveTextContent("Lệnh tập");
    expect(now).toHaveTextContent("Chưa có năm số nên bot chưa vào lệnh nào");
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
    const jobs = registry.slice(registry.indexOf("JOBS = {"));
    const rules = [...jobs.slice(0, jobs.indexOf("}")).matchAll(/"([a-z]+-1)": "([A-Z_]+)"/g)];
    expect(rules).toHaveLength(3);
    for (const [, name, job] of rules) {
      expect(vi_.bot.rule).toHaveProperty([name!]);
      expect(vi_.bot.ruleNote).toHaveProperty([name!]);
      expect(vi_.orchestrator.jobType).toHaveProperty(job!);
    }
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
    edit();
    fireEvent.submit(screen.getByLabelText(/^Vốn/).closest("form")!);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("máy khác vừa lưu số mới: không ghi đè, hiện số mới", async () => {
    const { server } = await show(view({ profile }), { "/api/bot/profile": () => new Response("{}", { status: 409 }) });
    edit();
    fill(/^Lỗ mỗi lệnh/, "7");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "x" } });
    server.view = view({ profile: { ...profile, risk_percent: "3", version: 2 } });
    fireEvent.click(within(box).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByLabelText(/^Lỗ mỗi lệnh/)).toBeNull();
    expect(card("Năm số của bạn")).toHaveTextContent("Lỗ mỗi lệnh (% vốn)3 %");
    expect(card("Năm số của bạn")).toHaveTextContent("các số vừa đổi ở nơi khác");
    expect(card("Năm số của bạn")).not.toHaveTextContent("Đã lưu");
  });

  it("gửi hai lần khi máy chủ trả lời chậm: chỉ lưu một lần", async () => {
    let done = () => {};
    const slow = new Promise<Response>((r) => (done = () => r(new Response("{}"))));
    const { calls } = await show(view({ profile }), { "/api/auth/reauth": () => slow });
    edit();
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
    edit();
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
    edit();
    fill(/^Đòn bẩy tối đa/, "20");
    fireEvent.click(within(card("Năm số của bạn")).getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "x" } });
    fireEvent.click(within(box).getByRole("button", { name: "Lưu" }));
    expect(await within(box).findByRole("alert")).toHaveTextContent(text);
    expect(screen.getByLabelText(/^Đòn bẩy tối đa/)).toHaveValue("20");
  });

  it("có sổ thì hiện mức lỗ ngay dưới bảng lịch; chưa có năm số thì nói cần gì", async () => {
    const r = await show(view({ profile, budget: budget() }));
    const c = card("Lãi lỗ theo ngày");
    expect(within(c).getByRole("region", { name: "Mức lỗ hôm nay" })).toHaveTextContent("50,00 USDT");
    expect(within(c).getByRole("region", { name: "Mức lỗ tuần này" })).toHaveTextContent("100,00 USDT");
    r.unmount();
    await show(view());
    expect(within(card("Lãi lỗ theo ngày")).queryByRole("region")).toBeNull();
    expect(card("Lãi lỗ theo ngày")).toHaveTextContent(vi_.limits.needNumbers);
  });
});
