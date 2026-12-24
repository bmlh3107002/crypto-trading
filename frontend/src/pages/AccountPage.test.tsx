import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AccountPosition, AccountView, BinanceEnv, ExitOrder, LedgerView, Status } from "../api/client";
import openapi from "../../../contracts/openapi.json?raw";
import { SECTIONS } from "../components/money/MoneyFrame";
import vi_ from "../i18n/vi";
import { formatTime } from "../lib/format";
import { lossPeriod, lossView } from "../test/lossBook";
import { AccountPage } from "./AccountPage";

const AT = "2026-12-23T16:00:05Z";
beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  ledger = lossView();
  profile = NUMBERS;
  down = [];
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const exit = (over: Partial<ExitOrder> = {}): ExitOrder => ({
  kind: "STOP",
  trigger: "1500.00",
  limit: null,
  qty: "0.364",
  closes_all: false,
  counted: true,
  notes: [],
  ...over,
});
const position = (over: Partial<AccountPosition> = {}): AccountPosition => ({
  symbol: "ETHUSDT",
  side: "LONG",
  qty: "0.364",
  entry: "1550.0",
  mark: "1540.00000000",
  liquidation: "1469.75",
  leverage: 18,
  isolated: true,
  margin: "31.35",
  margin_asset: "USDT",
  notional: "560.56",
  unrealized: "-3.64000000",
  protection: "FULL",
  covered: "0.364",
  exits: [exit()],
  other_orders: 0,
  ...over,
});
const view = (over: Partial<AccountView> = {}, positions: AccountPosition[] = [], account = {}): AccountView => ({
  status: "OK",
  setup: "READY",
  env: "MAINNET",
  problem: null,
  detail: null,
  key_reasons: [],
  key_warnings: [],
  key_checked_at: AT,
  last_read_at: AT,
  account: {
    env: "MAINNET",
    read_at: AT,
    wallet: "1000.00000000",
    available: "968.65",
    unrealized: "-3.64",
    other_assets: [],
    hedge_mode: false,
    multi_assets: false,
    positions,
    ...account,
  },
  ...over,
});
const bad = (over: Partial<AccountView>) => view({ account: null, ...over });

let answer: AccountView | null;
let ledger: LedgerView = lossView();
const NUMBERS = {
  paper_capital: "1000.00",
  risk_percent: "15",
  max_leverage: 50,
  daily_loss_percent: "30",
  weekly_loss_percent: "70",
  version: 1,
  at: "2026-12-23T00:00:00Z",
  actor: "user",
};
let profile: typeof NUMBERS | null = NUMBERS;
/** Các đường đang hỏng: máy chủ trả 503. */
let down: string[] = [];
const telegram = (over: Partial<Status["telegram"]> = {}): Status["telegram"] => ({
  setup: "READY",
  watching: true,
  last_sent_at: AT,
  error: null,
  last_error: null,
  error_at: null,
  waiting: 0,
  order_strategies: [],
  ...over,
});
async function show(
  v: AccountView | null,
  botEnv: BinanceEnv | null = "MAINNET",
  tg: Status["telegram"] | null = null,
) {
  answer = v;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (!answer) throw new TypeError("mạng");
      if (down.includes(url)) return new Response("{}", { status: 503 });
      if (url === "/api/account/ledger") return new Response(JSON.stringify(ledger));
      if (url === "/api/account/calendar") return new Response(JSON.stringify(CALENDAR));
      if (url.startsWith("/api/account/review")) return new Response(JSON.stringify({ status: "OFF", env: null, review: null }));
      if (url === "/api/risk") return new Response(JSON.stringify({ profile, versions: [] }));
      expect(url).toBe("/api/account");
      return new Response(JSON.stringify(answer));
    }),
  );
  const r = render(<AccountPage botEnv={botEnv} telegram={tg} />);
  await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
  return r;
}
const CALENDAR = {
  status: "OK",
  env: "MAINNET",
  since: null,
  read_at: AT,
  days: [{ day: "2026-12-22", result: "-7.5", closed: 2, partial: false }],
};
const block = (name: string) => screen.getByRole("heading", { name, level: 2 }).closest("section")!;
const account = () => within(block("Tài khoản"));
const cell = (label: string) => screen.getAllByText(label, { selector: "dt" }).map((x) => x.nextElementSibling);
/** Hai khối đọc thẳng từ sàn: số dư và vị thế. */
const text = () => block("Tài khoản").textContent! + block("Vị thế đang mở").textContent!;
const tiles = () => screen.getAllByRole("article");

describe("Lệnh & vị thế (MAN-03)", () => {
  it("hiện số dư, giờ đọc, vị thế và SL", async () => {
    await show(view({}, [position()]));
    for (const k of SECTIONS) expect(block(vi_.money.section[k])).toHaveTextContent("Tài khoản thật");
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
    expect(block("Tài khoản")).toHaveTextContent(/968,65 USDT/);
    expect(block("Tài khoản")).toHaveTextContent(formatTime(AT));
    expect(tiles()[0]).toHaveTextContent("Bạn tự đánh");
    expect(screen.getByRole("heading", { name: "ETHUSDT Mua" })).toBeInTheDocument();
    expect(screen.getByText("x18 riêng")).toBeInTheDocument();
    expect(cell("Khối lượng")[0]).toHaveTextContent("0,364");
    expect(cell("Giá vào")[0]).toHaveTextContent("1.550");
    expect(cell("Đang chạy")[0]).toHaveTextContent("1.540");
    expect(cell("SL")[0]).toHaveTextContent(/^1\.500$/);
    expect(cell("Thanh lý")[0]).toHaveTextContent("1.469,75");
    expect(cell("Ký quỹ")[0]).toHaveTextContent("31,35 USDT");
    expect(cell("Đang lãi lỗ")[0]).toHaveTextContent("-3,64 USDT");
    expect(within(tiles()[0]).getByText(/3,64/, { selector: "strong" })).toHaveTextContent(/^-3,64 USDT$/);
    expect(screen.getByText(/lãi lỗ tính theo giá đánh dấu/)).toBeInTheDocument();
    expect(screen.getByText(/SL đã nằm trên sàn, che hết/)).toBeInTheDocument();
    expect(within(tiles()[0]).queryByRole("listitem")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByText(/lệnh chờ khác|Không có vị thế nào/)).toBeNull();
  });

  it("nhãn đầu trang của phần tự động khác tài khoản đang xem: nói rõ", async () => {
    const r = await show(view(), "TESTNET");
    expect(screen.getByText(/Đây là tiền thật\. Nhãn "Bot: tiền giả" ở đầu trang nói về bot/)).toBeInTheDocument();
    r.unmount();
    for (const same of ["MAINNET", null] as const) {
      const again = await show(view(), same);
      expect(screen.queryByText(/ở đầu trang/)).toBeNull();
      again.unmount();
    }
  });

  it("Testnet ghi rõ là tiền thử", async () => {
    await show(view({ env: "TESTNET" }));
    expect(screen.getByText(/Đây là tiền thử\. Nhãn "Bot: sàn thật"/)).toBeInTheDocument();
    expect(screen.getAllByText("Testnet, tiền thử")).toHaveLength(SECTIONS.length);
    expect(screen.queryByText("Tài khoản thật")).toBeNull();
  });

  it("không có vị thế nào: nói rõ, kèm giới hạn", async () => {
    await show(view());
    expect(screen.getByText(/Không có vị thế nào đang mở/)).toHaveTextContent(/Lệnh chờ chưa khớp không hiện/);
    expect(screen.queryByText(/lãi lỗ tính theo giá đánh dấu/)).toBeNull();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("thiếu SL và SL thiếu khối lượng: cảnh báo ngay trong ô của lệnh đó", async () => {
    await show(
      view({}, [
        position({ protection: "NONE", covered: "0", exits: [], other_orders: 2 }),
        position({ symbol: "SOLUSDT", side: "SHORT", qty: "10", protection: "PARTIAL", covered: "4" }),
      ]),
    );
    const [eth, sol] = tiles().map((x) => within(x));
    expect(eth.getByRole("alert")).toHaveTextContent("Không có SL trên sàn. Lệnh này có thể lỗ tới khi bị thanh lý");
    expect(cell("SL")[0]).toHaveTextContent("Không có");
    expect(eth.getByText(/Còn 2 lệnh chờ khác/)).toBeInTheDocument();
    expect(sol.getByRole("status")).toHaveTextContent("SL chỉ che 4 trong 10. Phần còn lại không có SL");
    expect(sol.getByRole("heading", { name: "SOLUSDT Bán" })).toBeInTheDocument();
    expect(cell("SL")[1]).toHaveTextContent("1.500");
    expect(screen.queryByText(/che hết khối lượng/)).toBeNull();
  });

  it("ký quỹ chung, không có giá thanh lý, giá rất nhỏ, tài sản khác", async () => {
    await show(
      view({}, [
        position({
          isolated: false,
          margin: null,
          liquidation: null,
          entry: "0.00001234",
          margin_asset: "USDC",
          unrealized: "2",
        }),
      ], { hedge_mode: true, multi_assets: true, other_assets: [{ asset: "BNB", wallet: "0.50000000" }] }),
    );
    expect(screen.getByText("x18 chung")).toBeInTheDocument();
    expect(screen.getByText(/mất cả số dư ví/)).toBeInTheDocument();
    expect(cell("Ký quỹ")[0]).toHaveTextContent("Chung cả ví");
    expect(cell("Thanh lý")[0]).toHaveTextContent("Sàn không nêu");
    expect(cell("Giá vào")[0]).toHaveTextContent("0,00001234");
    expect(within(tiles()[0]).getByText(/2,00/, { selector: "strong" })).toHaveTextContent(/^\+2,00 USDC$/);
    expect(screen.getByText(/chưa cộng vào số trên: 0,5 BNB\./)).toBeInTheDocument();
    expect(screen.getByText(/chế độ hai chiều/)).toBeInTheDocument();
    expect(screen.getByText(/nhiều loại tài sản/)).toBeInTheDocument();
  });

  it("từng loại lệnh chờ và từng điểm yếu có câu riêng", async () => {
    const S = JSON.parse(openapi).components.schemas as Record<string, { enum: string[] }>;
    await show(
      view({}, [
        position({
          exits: [
            exit({ closes_all: true, qty: null }),
            exit({ limit: "1495", notes: S.ExitNote.enum as ExitOrder["notes"] }),
            ...S.ExitKind.enum
              .filter((k) => k !== "STOP")
              .map((k) => exit({ kind: k as ExitOrder["kind"], counted: false, limit: "1700" })),
          ],
        }),
      ]),
    );
    const listed = () => within(tiles()[0]).getAllByRole("listitem");
    const rows = listed().map((x) => x.textContent!);
    expect(rows[0]).toBe("SL: giá chạm 1.500 thì đóng hết");
    expect(rows[1]).toContain("có thể không khớp");
    expect(rows[1]).toContain("đặt lệnh giới hạn ở 1.495");
    expect(within(listed()[1]).getAllByText(/\./).length).toBeGreaterThanOrEqual(5);
    expect(rows).toHaveLength(6);
    expect(new Set(rows).size).toBe(6);
    expect(rows.join(" ")).toMatch(/Chốt lời: giá chạm 1\.500 .*đóng 0,364 ở giá 1\.700\. Không phải SL/);
    for (const r of rows) expect(r).not.toMatch(/[A-Z]{2,}_[A-Z]|\{\{|account\./);
  });
});

describe("chưa đọc được thì không hiện số", () => {
  const S = JSON.parse(openapi).components.schemas as Record<string, { enum: string[] }>;

  it("mỗi lý do có câu riêng, luôn nhắc mở app Binance", async () => {
    const seen = new Set<string>();
    for (const problem of S.ReadProblem.enum) {
      const r = await show(bad({ status: "UNREADABLE", problem: problem as AccountView["problem"], detail: "X-1" }));
      const said = account().getByRole("alert").textContent!;
      expect(said).toMatch(/không biết bạn có đang giữ lệnh hay không: mở app Binance/);
      expect(said).toContain(`Lần đọc được gần nhất: ${formatTime(AT)}`);
      expect(said.includes("X-1")).toBe(problem === "BAD_DATA" || problem === "OTHER");
      expect(said).not.toMatch(/[A-Z]{2,}_[A-Z]|\{\{|account\./);
      expect(text()).not.toMatch(/USDT|Không có vị thế/);
      seen.add(said);
      r.unmount();
    }
    expect(seen.size).toBe(S.ReadProblem.enum.length);
  });

  it("chưa cài và điền sai", async () => {
    const seen = new Set<string>();
    for (const setup of S.AccountSetup.enum.filter((x) => x !== "READY")) {
      const status = setup === "OFF" ? "OFF" : "BAD_CONFIG";
      const r = await show(bad({ status, setup: setup as AccountView["setup"], env: null, last_read_at: null }));
      const said = account().getByRole("status").textContent!;
      expect(said).not.toMatch(/\{\{|account\./);
      expect(text()).not.toMatch(/Tài khoản thật|Testnet, tiền thử/);
      seen.add(said);
      r.unmount();
    }
    expect(seen.size).toBe(S.AccountSetup.enum.length - 1);
  });

  it("khóa không an toàn: nêu từng quyền sai, quyền lạ vẫn nêu mã", async () => {
    await show(
      bad({ status: "KEY_UNSAFE", key_reasons: [...Object.keys(vi_.account.keyReason), "ENABLEXYZ_ON"] }),
    );
    const said = account().getByRole("alert").textContent!;
    for (const words of [/rút tiền/, /giới hạn IP/, /nội bộ/, /giữa các ví/, /chưa bật quyền đọc/, /ENABLEXYZ_ON/])
      expect(said).toMatch(words);
  });

  it("rỗng thì không được nói là không có lệnh", async () => {
    await show(view({ status: "EMPTY" }, [], { wallet: "0" }));
    expect(account().getByRole("status")).toHaveTextContent(/đừng coi đây là không có lệnh/);
    expect(screen.queryByText(/Không có vị thế nào đang mở/)).toBeNull();
  });

  it("rỗng và lần đọc vừa rồi hỏng: lý do chỉ nói một lần, ở đúng chỗ", async () => {
    await show(view({ status: "EMPTY", problem: "NETWORK" }, [], { wallet: "0" }));
    const [empty, failed] = account().getAllByRole("status").map((x) => x.textContent!);
    expect(empty).not.toMatch(/Không kết nối được/);
    expect(failed).toMatch(/Lần đọc vừa rồi hỏng: Không kết nối được/);
  });

  it("bot treo, không trả lời: quá 20 giây thì số mất", async () => {
    await show(view({}, [position()]));
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    await act(async () => void (await vi.advanceTimersByTimeAsync(19_000)));
    expect(text()).toMatch(/USDT/);
    await act(async () => void (await vi.advanceTimersByTimeAsync(3_000)));
    expect(account().getByRole("alert")).toHaveTextContent(/Mất kết nối với bot/);
    expect(text()).not.toMatch(/USDT/);
  });

  it("riêng sổ lãi lỗ hỏng: hôm nay, tuần này thành chưa biết, số dư vẫn hiện", async () => {
    ledger = lossView({ day: lossPeriod({ realized: "-12.5" }), week: lossPeriod({ realized: "20" }) });
    await show(view());
    expect(cell("Hôm nay")[0]).toHaveTextContent("-12,50 USDT");
    down = ["/api/account/ledger"];
    await act(async () => void (await vi.advanceTimersByTimeAsync(26_000)));
    for (const x of ["Hôm nay", "Tuần này"]) expect(cell(x)[0]).toHaveTextContent(/^—\s*$/);
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
  });

  it("riêng năm số không tải lại được: nói là số cũ", async () => {
    await show(view());
    expect(block("Năm số của bạn")).not.toHaveTextContent("Mất kết nối với bot");
    down = ["/api/risk"];
    await act(async () => void (await vi.advanceTimersByTimeAsync(80_000)));
    expect(within(block("Năm số của bạn")).getByRole("alert")).toHaveTextContent("Mất kết nối với bot");
    expect(block("Năm số của bạn")).toHaveTextContent("x50");
  });

  it("sửa năm số: so vốn với số dư ví vừa đọc; chưa đọc được ví thì không so", async () => {
    const edit = () => act(async () => within(block("Năm số của bạn")).getByRole("button", { name: "Sửa" }).click());
    const r = await show(view({}, [], { wallet: "98.6" }));
    await edit();
    expect(block("Năm số của bạn")).toHaveTextContent("Ví Futures chỉ có 98,60 USDT");
    r.unmount();
    await show(bad({ status: "UNREADABLE", problem: "NETWORK" }));
    await edit();
    expect(block("Năm số của bạn")).not.toHaveTextContent("Ví Futures chỉ có");
  });

  it("đang đọc lần đầu", async () => {
    await show(bad({ status: "PENDING", last_read_at: null }));
    expect(account().getByRole("status")).toHaveTextContent("Đang đọc lần đầu");
  });

  it("lần đọc vừa rồi hỏng nhưng số còn mới: hiện số kèm lời báo", async () => {
    await show(view({ problem: "NETWORK", detail: "TIMEOUT" }, [position()]));
    expect(account().getByRole("status")).toHaveTextContent(
      `Lần đọc vừa rồi hỏng: Không kết nối được tới Binance. Số dưới đây đọc lúc ${formatTime(AT)}.`,
    );
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
  });

  it("khóa thừa quyền", async () => {
    const r = await show(view({ key_warnings: ["ENABLEFUTURES_ON"] }));
    expect(account().getByRole("status")).toHaveTextContent(/đặt được lệnh Futures/);
    r.unmount();
    await show(view({ key_warnings: ["ENABLEMARGIN_ON"] }));
    expect(account().getByRole("status")).toHaveTextContent(/quyền không cần/);
  });

  it("mất kết nối với bot: số cũ mất khỏi màn hình, có lại thì hiện", async () => {
    await show(view({}, [position()]));
    const good = answer;
    answer = null;
    await act(async () => void (await vi.advanceTimersByTimeAsync(26_000)));
    expect(account().getByRole("alert")).toHaveTextContent(/Mất kết nối với bot/);
    expect(text()).not.toMatch(/USDT/);
    answer = good;
    await act(async () => void (await vi.advanceTimersByTimeAsync(6_000)));
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("không tải được lần nào: báo lỗi, bấm thử lại được", async () => {
    await show(null);
    expect(account().getByRole("alert")).toHaveTextContent("Không tải được trang này");
    answer = view();
    await act(async () => {
      account().getByRole("button", { name: /Thử lại/ }).click();
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(cell("Số dư ví")).toHaveLength(1);
  });
});

it("không câu nào giống lời khuyên mua bán hay lời bảo đảm", () => {
  const all: string[] = [];
  const walk = (x: unknown) => (typeof x === "string" ? all.push(x) : Object.values(x as object).forEach(walk));
  walk(vi_.account);
  expect(all.length).toBeGreaterThan(60);
  for (const line of all)
    expect(line).not.toMatch(/nên (vào|mua|bán|đặt|giữ|đóng)|an toàn|yên tâm|cơ hội|khuyên|xác suất|chắc chắn|mark price/i);
});

describe("Telegram canh lệnh (MAN-04)", () => {
  const ON = /Telegram đang canh các lệnh này/;
  const OFF = /Telegram chưa canh các lệnh này/;

  it("chỉ nói đang canh khi đã từng gửi được và không có lỗi", async () => {
    await show(view(), "MAINNET", telegram());
    expect(text()).toMatch(ON);
    expect(text()).toMatch(/SL trên sàn mới là thứ bảo vệ bạn/);
  });

  it.each([
    [{ setup: "OFF" }, "Chưa cài Telegram"],
    [{ setup: "BAD_TOKEN" }, "CHƯA CÀI XONG"],
    [{ watching: false }, "CẢNH BÁO ĐANG ĐỨNG"],
    [{ error: "AUTH_FAILED" }, "KHÔNG GỬI ĐƯỢC"],
    [{ error: "NETWORK" }, "Đang thử gửi lại"],
    [{ last_sent_at: null }, "Chưa gửi tin nào"],
  ])("%o: nói rõ là chưa canh", async (over, why) => {
    await show(view(), "MAINNET", telegram(over as Partial<Status["telegram"]>));
    expect(text()).toMatch(OFF);
    expect(text()).toContain(`Tình trạng Telegram: ${why}.`);
    expect(text()).not.toMatch(ON);
  });

  it("chưa cài phần xem tài khoản, hoặc chưa biết Telegram ra sao: không nói gì", async () => {
    const r = await show(view({ status: "OFF", setup: "OFF", env: null, account: null }), null, telegram());
    expect(text()).not.toMatch(ON);
    expect(text()).not.toMatch(OFF);
    r.unmount();
    await show(view());
    expect(text()).not.toMatch(ON);
    expect(text()).not.toMatch(OFF);
  });
});

describe("khung chung (DEC-86)", () => {
  it("đủ sáu khối, đúng thứ tự, đúng tên", async () => {
    await show(view({}, [position()]));
    const names = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(names).toEqual(["Tài khoản", "Bot tự đánh", "Vị thế đang mở", "Lãi lỗ theo ngày", "Lệnh đã đóng", "Năm số của bạn"]);
  });

  it("bot chưa được đánh tiền thật: nói rõ, không có nút dừng hay mở lại nào", async () => {
    await show(view());
    const bot = within(block("Bot tự đánh"));
    expect(bot.getByText("Chưa bật")).toHaveClass("badge");
    expect(bot.getByText(/Bot chưa được đánh tiền thật/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /HALT|Tạm dừng|Mở lại/ })).toBeNull();
    const button = bot.getByRole("button", { name: vi_.check.open });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText(/^Giá vào/)).toBeNull();
    act(() => button.click());
    expect(screen.getByLabelText(/^Giá vào/)).toBeInTheDocument();
    act(() => bot.getByRole("button", { name: vi_.check.close }).click());
    expect(screen.queryByLabelText(/^Giá vào/)).toBeNull();
  });

  it("bốn số đầu trang lấy từ sàn; bảng lịch và mức lỗ nằm chung một khối", async () => {
    ledger = lossView({ day: lossPeriod({ realized: "-12.5" }), week: lossPeriod({ realized: "20" }) });
    await show(view());
    expect(block("Tài khoản")).toHaveTextContent("Hôm nay-12,50 USDT");
    expect(block("Tài khoản")).toHaveTextContent("Tuần này+20,00 USDT");
    const pnl = within(block("Lãi lỗ theo ngày"));
    expect(pnl.getByRole("table")).toBeInTheDocument();
    expect(pnl.getByRole("region", { name: "Mức lỗ hôm nay" })).toHaveTextContent("12,50 USDT");
  });

  it("năm số của tiền thật là bộ số riêng, chưa có thì nói chưa có", async () => {
    const r = await show(view());
    const five = block("Năm số của bạn");
    for (const x of ["1.000,00 USDT", "15 %", "x50", "30 %", "70 %"]) expect(five).toHaveTextContent(x);
    r.unmount();
    profile = null;
    await show(view());
    expect(block("Năm số của bạn")).toHaveTextContent("Số bên tiền giả không tự chép sang đây");
    expect(screen.getByLabelText(/^Vốn/)).toHaveValue("");
  });

  it("chưa có khóa dùng được: các khối lịch sử nói cần khóa, năm số vẫn nhập được", async () => {
    for (const status of ["OFF", "BAD_CONFIG", "KEY_UNSAFE"] as const) {
      const r = await show(bad({ status }));
      for (const name of ["Lãi lỗ theo ngày", "Lệnh đã đóng"]) {
        expect(block(name)).toHaveTextContent("Bot chưa có khóa dùng được");
        expect(block(name)).not.toHaveTextContent("USDT");
      }
      expect(within(block("Năm số của bạn")).getByRole("button", { name: "Sửa" })).toBeEnabled();
      r.unmount();
    }
  });

  it("sổ lãi lỗ hỏng: ngày và tuần là gạch ngang, số dư vẫn còn", async () => {
    ledger = { status: "UNREADABLE", env: "MAINNET", problem: "NETWORK", book: null };
    await show(view());
    expect(block("Tài khoản")).toHaveTextContent("1.000,00 USDT");
    expect(block("Tài khoản")).toHaveTextContent("Hôm nay— Tuần này— ");
    expect(within(block("Lãi lỗ theo ngày")).getByRole("alert")).toHaveTextContent("Chưa đọc được lịch sử lãi lỗ");
  });
});
