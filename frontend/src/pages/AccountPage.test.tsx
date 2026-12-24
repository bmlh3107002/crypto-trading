import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AccountPosition, AccountView, BinanceEnv, ExitOrder, LedgerView, Status } from "../api/client";
import openapi from "../../../contracts/openapi.json?raw";
import vi_ from "../i18n/vi";
import { formatTime } from "../lib/format";
import { lossView } from "../test/lossBook";
import { AccountPage } from "./AccountPage";

const AT = "2026-12-23T16:00:05Z";
beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  ledger = lossView();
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
      if (url === "/api/account/ledger") return new Response(JSON.stringify(ledger));
      return new Response(JSON.stringify(answer));
    }),
  );
  const r = render(<AccountPage botEnv={botEnv} telegram={tg} />);
  await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
  return r;
}
const cell = (label: string) => screen.getAllByText(label, { selector: "dt" }).map((x) => x.nextElementSibling);
const text = () => document.body.textContent!;
const tiles = () => screen.getAllByRole("article");

describe("Lệnh & vị thế (MAN-03)", () => {
  it("hiện số dư, giờ đọc, vị thế và SL", async () => {
    await show(view({}, [position()]));
    expect(screen.getByText("Tài khoản thật")).toBeInTheDocument();
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
    expect(cell("Còn dùng được")[0]).toHaveTextContent("968,65 USDT");
    expect(cell("Đọc lúc")[0]).toHaveTextContent(formatTime(AT));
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
    expect(screen.getByText(/Có SL trên sàn, che hết/)).toBeInTheDocument();
    expect(screen.queryByRole("listitem")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByText(/lệnh chờ khác|Không có vị thế nào/)).toBeNull();
  });

  it("nhãn đầu trang của phần tự động khác tài khoản đang xem: nói rõ", async () => {
    const r = await show(view(), "TESTNET");
    expect(screen.getByText(/Đây là tiền thật\. Nhãn TESTNET ở đầu trang là của phần tự động/)).toBeInTheDocument();
    r.unmount();
    for (const same of ["MAINNET", null] as const) {
      const again = await show(view(), same);
      expect(screen.queryByText(/ở đầu trang/)).toBeNull();
      again.unmount();
    }
  });

  it("Testnet ghi rõ là tiền thử", async () => {
    await show(view({ env: "TESTNET" }));
    expect(screen.getByText(/Đây là tiền thử\. Nhãn MAINNET/)).toBeInTheDocument();
    expect(screen.getByText("Testnet, tiền thử")).toBeInTheDocument();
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
    const rows = screen.getAllByRole("listitem").map((x) => x.textContent!);
    expect(rows[0]).toBe("SL: giá chạm 1.500 thì đóng hết");
    expect(rows[1]).toContain("có thể không khớp");
    expect(rows[1]).toContain("đặt lệnh giới hạn ở 1.495");
    expect(within(screen.getAllByRole("listitem")[1]).getAllByText(/\./).length).toBeGreaterThanOrEqual(5);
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
      const said = screen.getByRole("alert").textContent!;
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
      const said = screen.getByRole("status").textContent!;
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
    const said = screen.getByRole("alert").textContent!;
    for (const words of [/rút tiền/, /giới hạn IP/, /nội bộ/, /giữa các ví/, /chưa bật quyền đọc/, /ENABLEXYZ_ON/])
      expect(said).toMatch(words);
  });

  it("rỗng thì không được nói là không có lệnh", async () => {
    await show(view({ status: "EMPTY" }, [], { wallet: "0" }));
    expect(screen.getByRole("status")).toHaveTextContent(/đừng coi đây là không có lệnh/);
    expect(screen.queryByText(/Không có vị thế nào đang mở/)).toBeNull();
  });

  it("rỗng và lần đọc vừa rồi hỏng: lý do chỉ nói một lần, ở đúng chỗ", async () => {
    await show(view({ status: "EMPTY", problem: "NETWORK" }, [], { wallet: "0" }));
    const [empty, failed] = screen.getAllByRole("status").map((x) => x.textContent!);
    expect(empty).not.toMatch(/Không kết nối được/);
    expect(failed).toMatch(/Lần đọc vừa rồi hỏng: Không kết nối được/);
  });

  it("bot treo, không trả lời: quá 20 giây thì số mất", async () => {
    await show(view({}, [position()]));
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    await act(async () => void (await vi.advanceTimersByTimeAsync(19_000)));
    expect(text()).toMatch(/USDT/);
    await act(async () => void (await vi.advanceTimersByTimeAsync(3_000)));
    expect(screen.getByRole("alert")).toHaveTextContent(/Mất kết nối với bot/);
    expect(text()).not.toMatch(/USDT/);
  });

  it("đang đọc lần đầu", async () => {
    await show(bad({ status: "PENDING", last_read_at: null }));
    expect(screen.getByRole("status")).toHaveTextContent("Đang đọc lần đầu");
  });

  it("lần đọc vừa rồi hỏng nhưng số còn mới: hiện số kèm lời báo", async () => {
    await show(view({ problem: "NETWORK", detail: "TIMEOUT" }, [position()]));
    expect(screen.getByRole("status")).toHaveTextContent(
      `Lần đọc vừa rồi hỏng: Không kết nối được tới Binance. Số dưới đây đọc lúc ${formatTime(AT)}.`,
    );
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
  });

  it("khóa thừa quyền", async () => {
    const r = await show(view({ key_warnings: ["ENABLEFUTURES_ON"] }));
    expect(screen.getByRole("status")).toHaveTextContent(/đặt được lệnh Futures/);
    r.unmount();
    await show(view({ key_warnings: ["ENABLEMARGIN_ON"] }));
    expect(screen.getByRole("status")).toHaveTextContent(/quyền không cần/);
  });

  it("mất kết nối với bot: số cũ mất khỏi màn hình, có lại thì hiện", async () => {
    await show(view({}, [position()]));
    const good = answer;
    answer = null;
    await act(async () => void (await vi.advanceTimersByTimeAsync(26_000)));
    expect(screen.getByRole("alert")).toHaveTextContent(/Mất kết nối với bot/);
    expect(text()).not.toMatch(/USDT/);
    answer = good;
    await act(async () => void (await vi.advanceTimersByTimeAsync(6_000)));
    expect(cell("Số dư ví")[0]).toHaveTextContent("1.000,00 USDT");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("không tải được lần nào: báo lỗi, bấm thử lại được", async () => {
    await show(null);
    expect(screen.getByRole("alert")).toHaveTextContent("Không tải được trang này");
    answer = view();
    await act(async () => {
      screen.getByRole("button", { name: /Thử lại/ }).click();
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

describe("thẻ lãi lỗ (MAN-05)", () => {
  const card = () => screen.queryByRole("heading", { name: "Lãi lỗ hôm nay và tuần này" });

  it("nằm dưới các ô vị thế", async () => {
    await show(view({}, [position()]));
    const order = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(order).toEqual(["Tài khoản", "ETHUSDT Mua", "Lãi lỗ hôm nay và tuần này"]);
  });

  it("chưa đọc được tài khoản thì không có thẻ này; số dư 0 thì vẫn có", async () => {
    for (const status of ["OFF", "BAD_CONFIG", "PENDING", "KEY_UNSAFE", "UNREADABLE"] as const) {
      const r = await show(bad({ status }));
      expect(card()).toBeNull();
      r.unmount();
    }
    await show(bad({ status: "EMPTY" }));
    expect(card()).not.toBeNull();
  });
});
