import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CheckFinding, CheckView, LedgerView, RiskProfile } from "../../api/client";
import checkSource from "../../../../backend/src/crypto_trading/risk/check.py?raw";
import sizing from "../../../../backend/src/crypto_trading/risk/sizing.py?raw";
import openapi from "../../../../contracts/openapi.json?raw";
import vi_ from "../../i18n/vi";
import { formatTime } from "../../lib/format";
import { lossPeriod, lossView } from "../../test/lossBook";
import { TradeCheck } from "./TradeCheck";

const START = new Date("2026-12-23T06:30:00Z");
beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(START);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const profile = (version = 1) => ({ version, paper_capital: "1000.00", max_leverage: 30 }) as RiskProfile;

const order = {
  symbol: "ETHUSDT",
  side: "LONG",
  qty: "0.364",
  entry: "1550",
  stop: "1500",
  leverage: 18,
  notional: "564.31284",
  margin: "31.3507",
  liquidation: "1471.6184",
  loss_at_stop: "19.97803626",
};
const find = (code: string, over: Partial<CheckFinding> = {}): CheckFinding => ({
  code,
  event: null,
  until: null,
  limit: null,
  left: null,
  need: null,
  ...over,
});

function answer(over: Record<string, unknown> = {}, market: Record<string, unknown> = {}): CheckView {
  return {
    check: {
      at: "2026-12-23T06:30:00Z",
      expires_at: "2026-12-23T06:31:00Z",
      verdict: "CLEAR",
      capital: "1000.00",
      room: "20",
      max_leverage: 30,
      order,
      costs_at_stop: "1.77803626",
      blocked: [],
      unchecked: [],
      warned: [],
      coming: [],
      ...over,
    },
    market: { state: { regime: "RANGE" }, risk_flags: [], ...market },
  } as unknown as CheckView;
}
const blocked = (rows: CheckFinding[], over: Record<string, unknown> = {}) =>
  answer({ verdict: "BLOCKED", blocked: rows, ...over });
const unchecked = (rows: CheckFinding[], over: Record<string, unknown> = {}) =>
  answer({ verdict: "INCOMPLETE", unchecked: rows, ...over });

type Answer = CheckView | "offline" | Promise<CheckView>;
/** Sổ của tài khoản; ``null`` = máy chủ không trả lời. Mặc định: chưa cài khóa. */
let ledger: LedgerView | null = { status: "OFF" };
afterEach(() => void (ledger = { status: "OFF" }));
function server(answers: Answer[], mark?: string) {
  const sent: Record<string, unknown>[] = [];
  const queue = [...answers];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/api/market/live")) {
        const body = { mark: mark ? { mark, at: "2026-12-23T06:30:00Z" } : null, mark_status: "HEALTHY" };
        return new Response(JSON.stringify(body));
      }
      if (url === "/api/account/ledger") {
        if (!ledger) throw new TypeError("offline");
        return new Response(JSON.stringify(ledger));
      }
      expect(url).toBe("/api/risk/check");
      sent.push(JSON.parse(String(init!.body)));
      const a = queue.length > 1 ? queue.shift()! : queue[0];
      if (a === "offline") throw new TypeError("offline");
      return new Response(JSON.stringify(await a));
    }),
  );
  return { sent, ...render(<TradeCheck profile={profile()} />) };
}
const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
const box = (name: RegExp) => screen.getByLabelText(name);
async function type(name: RegExp, text: string) {
  await user.clear(box(name));
  if (text) await user.type(box(name), text);
}
const result = () => screen.getByTestId("check-result");
const button = () => screen.getByRole("button", { name: "Tính lệnh" });
async function fill() {
  await user.click(screen.getByRole("button", { name: "ETHUSDT" }));
  await type(/^Giá vào/, "1550");
  await type(/^SL/, "1500");
}
async function ask() {
  await fill();
  await user.click(button());
}

it("gửi đúng số; ô để trống gửi là chưa biết chứ không phải 0", async () => {
  const { sent } = server([answer()]);
  expect(button()).toBeDisabled();
  expect(result()).toHaveTextContent("Nhập giá vào và SL");
  await user.click(screen.getByRole("button", { name: "Bán (Short)" }));
  await fill();
  await type(/^Đã lỗ hôm nay/, "0");
  await type(/^Đã lỗ tuần này/, "12,5");
  expect(sent).toEqual([]); // chỉ kiểm khi bấm
  expect(result()).toHaveTextContent("Bấm Tính lệnh");
  await user.click(button());
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({
    symbol: "ETHUSDT",
    side: "SHORT",
    entry: "1550",
    stop: "1500",
    open_risk: null,
    lost_today: "0",
    lost_week: "12.5",
  });
});

it("không vướng gì: hiện đủ số, không tô xanh, nói rõ giới hạn", async () => {
  server([answer()]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("Không vướng gì trong những điều bot kiểm được"));
  for (const text of ["0,364 ETH", "564,31 USDT", "x18", "Bạn đặt tối đa x30. Với SL này bot tính x18", "31,35 USDT", "1.471,62", "19,98 USDT", "gồm 1,78 USDT phí",
    "được lỗ tối đa 20,00 USDT, tính trên vốn 1.000,00 USDT bạn nhập", "Bot không biết lệnh này sẽ lãi hay lỗ",
    "có thể bị thanh lý trước khi SL khớp", "chỉ để xem: Đi ngang."])
    expect(result()).toHaveTextContent(text);
  expect(result().querySelector(".banner--info")).not.toBeNull();
  expect(result().innerHTML).not.toMatch(/profit|success/);
  expect(result()).not.toHaveTextContent(/thu nhỏ|Cảnh báo|Sắp tới giờ|Chưa kiểm được|check\./);
});

it("vướng nhiều điều: báo đỏ, nêu đủ, kèm phần chưa kiểm được và cảnh báo", async () => {
  server([
    blocked(
      [
        find("STOP_PASSED"),
        find("CALENDAR_HIGH", { event: "CPI", until: "2026-12-23T13:45:00Z" }),
        find("FUNDING_HIGH"),
      ],
      {
        order: null,
        costs_at_stop: null,
        room: "0",
        unchecked: [find("NO_LOST_WEEK")],
        warned: [find("CAP_DAY", { limit: "50", left: "0", until: "2026-12-24T00:00:00Z" })],
      },
    ),
  ]);
  await ask();
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveClass("banner--error");
  expect(alert).toHaveTextContent("Đang vướng");
  expect([...alert.querySelectorAll("li")].map((x) => x.textContent)).toEqual([
    "Giá đang chạy đã chạm hoặc qua SL: vào bây giờ là SL khớp ngay.",
    expect.stringMatching(/^Sắp hoặc vừa ra tin mạnh: Lạm phát CPI \(tới \d\d:45 23\/12\)$/),
    "Funding dự kiến từ 0,03% mỗi kỳ trở lên (dương hoặc âm)",
    "Ô đã lỗ tuần này để trống: số liệu tính như tuần này chưa lỗ gì trước hôm nay.",
    expect.stringMatching(/dùng hết mức ngày 50,00 USDT bạn đặt\. Tính lại từ \d\d:\d\d \d\d\/12/),
  ]);
  expect(alert).toHaveTextContent("Cảnh báo");
  expect(alert).toHaveTextContent("Chưa kiểm được");
  expect(result()).not.toHaveTextContent("Giá thanh lý");
});

it.each([
  [find("CAP_PER_TRADE", { limit: "0.6", left: "0.6", need: "0.7135" }), "mỗi lệnh chỉ được lỗ 0,60 USDT"],
  [find("CAP_PER_TRADE", { limit: "0", left: "0", need: "0.7135" }), "Số đã lỗ bằng hoặc hơn vốn"],
  [find("MARGIN_TOO_SMALL", { need: "120.001" }), "cần 120,01 USDT"],
  [find("STOP_OFF_TICK"), "SL không đúng bước giá của sàn"],
  [find("LA_LAM"), "LA_LAM"],
])("lý do %# nói bằng số thật", async (row, text) => {
  server([blocked([row], { order: null })]);
  await ask();
  expect(await screen.findByRole("alert")).toHaveTextContent(text);
});

it.each([
  [find("CAP_OPEN", { limit: "150", left: "50.005", need: "149.99" }), "chỉ còn chừa 50,00 USDT, chạm SL lệnh này mất 149,99 USDT"],
  [find("CAP_OPEN", { limit: "150", left: "0", need: "149.99" }), "đã dùng hết mức 150,00 USDT cho mọi lệnh"],
  [find("CAP_DAY", { limit: "300", left: "100", need: "149.99", until: "2026-12-24T00:00:00Z" }), "Hôm nay còn được lỗ 100,00 USDT, chạm SL lệnh này mất 149,99 USDT: vượt mức ngày 300,00 USDT"],
  [find("CAP_WEEK", { limit: "700", left: "0.1", need: "149.99", until: "2026-12-28T00:00:00Z" }), "Tuần này còn được lỗ 0,10 USDT"],
])("vượt mức %#: báo vàng, vẫn hiện đủ số của lệnh", async (row, text) => {
  server([answer({ verdict: "WARNED", warned: [row] })]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("Tính được, có cảnh báo"));
  const box_ = result().querySelector(".banner--warn")!;
  expect(box_).toHaveTextContent(text);
  expect(screen.queryByRole("alert")).toBeNull();
  for (const said of ["0,364 ETH", "x18", "19,98 USDT"]) expect(result()).toHaveTextContent(said);
  expect(result()).not.toHaveTextContent("Không vướng");
});

it("đòn bẩy bằng đúng số người dùng đặt thì không giải thích thêm", async () => {
  server([answer({ max_leverage: 18 })]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("x18"));
  expect(result()).not.toHaveTextContent("Bạn đặt tối đa");
});

it("chưa kiểm đủ: báo vàng, gộp các tin cùng lý do", async () => {
  server([
    unchecked([find("CALENDAR_UNKNOWN", { event: "CPI" }), find("CALENDAR_UNKNOWN", { event: "NFP" }), find("ENTRY_FAR")]),
  ]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("Chưa kiểm đủ"));
  const box_ = result().querySelector(".banner--warn")!;
  expect([...box_.querySelectorAll("li")].map((x) => x.textContent)).toEqual([
    "Chưa biết lịch tin: Lạm phát CPI, Việc làm phi nông nghiệp (NFP)",
    expect.stringContaining("Kiểm lại có gõ nhầm số không"),
  ]);
  expect(result()).not.toHaveTextContent("Không vướng luật");
  expect(result()).toHaveTextContent("Giá thanh lý");
});

it("sắp tới giờ tin trong 4 giờ tới, có cờ rủi ro", async () => {
  server([
    answer(
      {
        coming: [{ code: "CALENDAR_HIGH", event: "CPI", start: "2026-12-23T13:15:00Z", end: "2026-12-23T13:45:00Z" }],
      },
      { risk_flags: ["OI_UP_PRICE_DOWN"] },
    ),
  ]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("Sắp tới giờ tin trong 4 giờ tới"));
  expect(result()).toHaveTextContent(/Lạm phát CPI: không vào lệnh mới từ \d\d:15 23\/12 tới \d\d:45 23\/12/);
  expect(result()).toHaveTextContent("Đi ngang; OI tăng, giá giảm");
});

it("không có nhận định thị trường, không bị thanh lý, chưa có hồ sơ", async () => {
  server([
    answer({ order: { ...order, leverage: 1, liquidation: null } }, { state: null }),
    unchecked([find("NO_PROFILE")], { order: null, capital: null, room: null, max_leverage: null, costs_at_stop: null }),
  ]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("chưa có nhận định"));
  expect(result()).toHaveTextContent("Giá thanh lýKhông có");
  await user.click(button());
  await waitFor(() => expect(result()).toHaveTextContent("Chưa có năm số nên không tính được"));
  expect(result()).not.toHaveTextContent(/được lỗ tối đa|Giá thanh lý|x18/);
});

describe("kết quả cũ không được ở lại màn hình", () => {
  it("quá 1 phút thì mất, kể cả khi máy vừa ngủ dậy", async () => {
    server([answer()]);
    await ask();
    await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
    act(() => vi.advanceTimersByTime(57_000));
    expect(result()).toHaveTextContent("Giá thanh lý");
    // Máy ngủ: giờ nhảy tới, bộ hẹn giờ chỉ chạy tiếp một nhịp.
    vi.setSystemTime(new Date(START.getTime() + 3_600_000));
    act(() => vi.advanceTimersByTime(1000));
    expect(result()).toHaveTextContent("đã quá 1 phút");
    expect(result()).not.toHaveTextContent(/Giá thanh lý|Không vướng/);
    await user.click(button());
    await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
  });

  it("máy chủ trả lời chậm thì hạn vẫn tính từ lúc bấm", async () => {
    let reply!: (v: CheckView) => void;
    server([new Promise<CheckView>((r) => (reply = r))]);
    await ask();
    expect(result()).toHaveTextContent("Đang tính");
    act(() => vi.advanceTimersByTime(61_000));
    await act(async () => reply(answer()));
    await waitFor(() => expect(result()).toHaveTextContent("đã quá 1 phút"));
  });

  it.each([
    ["đổi SL", () => type(/^SL/, "1400")],
    ["đổi chiều", () => user.click(screen.getByRole("button", { name: "Bán (Short)" }))],
    ["đổi số đã lỗ", () => type(/^Đã lỗ hôm nay/, "5")],
  ])("%s thì mất ngay", async (_, change) => {
    server([answer()]);
    await ask();
    await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
    await change();
    expect(result()).not.toHaveTextContent("Giá thanh lý");
    expect(result()).toHaveTextContent("Bấm Tính lệnh");
  });

  it("lưu năm số mới thì mất", async () => {
    const { rerender } = server([answer()]);
    await ask();
    await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
    rerender(<TradeCheck profile={profile(2)} />);
    expect(result()).not.toHaveTextContent("Giá thanh lý");
  });

  it("câu trả lời của bộ số cũ về muộn không hiện cho bộ số mới", async () => {
    let reply!: (v: CheckView) => void;
    server([new Promise<CheckView>((r) => (reply = r)), answer({ room: "7" })]);
    await ask();
    await type(/^SL/, "1400");
    expect(button()).toBeEnabled(); // không phải chờ câu trả lời của bộ số cũ
    await act(async () => reply(answer()));
    expect(result()).not.toHaveTextContent("Giá thanh lý");
    await user.click(button());
    await waitFor(() => expect(result()).toHaveTextContent("được lỗ tối đa 7,00 USDT"));
  });
});

it("mất kết nối: nói là chưa biết, bấm lại được", async () => {
  server(["offline", answer()]);
  await ask();
  await waitFor(() => expect(result()).toHaveTextContent("Đây là chưa biết"));
  expect(result().querySelector(".banner--error")).not.toBeNull();
  await user.click(button());
  await waitFor(() => expect(result()).toHaveTextContent("Giá thanh lý"));
});

it("số viết sai: báo ở ô đó, không cho kiểm", async () => {
  const { sent } = server([answer()]);
  await fill();
  await type(/^Lệnh đang mở/, "1.000");
  expect(screen.getByRole("alert")).toHaveTextContent("Nhập 0 hoặc số lớn hơn");
  expect(button()).toBeDisabled();
  await type(/^Lệnh đang mở/, "");
  await type(/^SL/, "0");
  expect(screen.getByRole("alert")).toHaveTextContent("Nhập số lớn hơn 0");
  fireEvent.submit(button().closest("form")!);
  expect(sent).toEqual([]);
});

it("lấy giá hiện tại; đổi cặp thì xóa giá cũ nhưng giữ số đã lỗ", async () => {
  server([answer()], "87512.34567");
  await user.click(screen.getByRole("button", { name: "Lấy giá hiện tại" }));
  await waitFor(() => expect(box(/^Giá vào/)).toHaveValue("87512.35"));
  await type(/^SL/, "87000");
  await type(/^Đã lỗ hôm nay/, "5");
  await user.click(screen.getByRole("button", { name: "ETHUSDT" }));
  expect(box(/^Giá vào/)).toHaveValue("");
  expect(box(/^SL/)).toHaveValue("");
  expect(box(/^Đã lỗ hôm nay/)).toHaveValue("5");
});

it("không có giá hiện tại thì nói ra và không xóa số đang nhập", async () => {
  server([answer()]);
  await type(/^Giá vào/, "1550");
  await user.click(screen.getByRole("button", { name: "Lấy giá hiện tại" }));
  expect(await screen.findByText(/Chưa có giá hiện tại/)).toBeInTheDocument();
  expect(box(/^Giá vào/)).toHaveValue("1550");
});

it("mọi mã máy chủ có thể trả đều có chữ tiếng Việt", async () => {
  const enums = JSON.parse(openapi).components.schemas as Record<string, { enum: string[] }>;
  // Mã riêng của phần này nằm trong check.py: code="X" và danh sách ("X", điều kiện).
  const own = [...checkSource.matchAll(/code="([A-Z_]+)"|\("([A-Z_]+)", /g)].map((m) => m[1] ?? m[2]);
  expect(own).toEqual(expect.arrayContaining(["ENTRY_REJECTED", "STOP_PASSED", "NO_PROFILE", "NO_LOST_WEEK"]));
  const levels = (c: string) =>
    ["0", "0.5"].map((left, i) => find(`CAP_${c}`, { limit: "20", left, need: "1", until: `2026-12-2${4 + i}T00:00:00Z` }));
  // Mức mỗi lệnh nằm ở phần vướng, ba mức còn lại chỉ cảnh báo (DEC-87).
  const caps = levels("PER_TRADE");
  const warned = enums.Cap.enum.filter((c) => c !== "PER_TRADE").flatMap(levels);
  // BUDGET_TOO_SMALL: máy chủ luôn đổi thành CAP_* để nói rõ vướng mức nào.
  const refusals = [...sizing.slice(sizing.indexOf("class Refusal"), sizing.indexOf("class Refused")).matchAll(/= "([A-Z_]+)"/g)]
    .map((m) => m[1]!)
    .filter((c) => c !== "BUDGET_TOO_SMALL");
  expect(refusals.length).toBeGreaterThan(6);
  const rows = [...enums.BlockReason.enum, ...refusals, ...own].map((c) => find(c, { need: "1" }));
  server([blocked([...rows, ...caps], { order: null, warned })]);
  await ask();
  const lines = [...(await screen.findByRole("alert")).querySelectorAll("li")].map((x) => x.textContent!);
  expect(lines).toHaveLength(rows.length + caps.length + warned.length);
  expect(warned).toHaveLength(6);
  for (const line of lines) expect(line).not.toMatch(/[A-Z]{2,}_[A-Z]|^[A-Z]{4,}$|\{\{/);
  expect(new Set(lines).size).toBe(lines.length);
});

it("không câu nào giống lời khuyên mua bán hay lời bảo đảm", () => {
  const all: string[] = [];
  const walk = (x: unknown) => (typeof x === "string" ? all.push(x) : Object.values(x as object).forEach(walk));
  walk(vi_.check);
  expect(all.length).toBeGreaterThan(50);
  for (const text of all)
    expect(text).not.toMatch(/nên (vào|mua|bán|đặt|giữ|đóng)|an toàn|yên tâm|(?<!không )đạt|đáng vào|cơ hội|khuyên|xác suất|chắc chắn|\bAPI\b|mark price/i);
});

describe("số đã lỗ lấy từ tài khoản thật (MAN-05)", () => {
  const auto = () => screen.findByTestId("from-account");
  const three = () => screen.queryAllByLabelText(/^(Lệnh đang mở|Đã lỗ)/);

  it("đọc đủ thì ẩn ba ô, nêu số đang dùng; máy chủ tự lấy số", async () => {
    ledger = lossView({ day: lossPeriod({ realized: "-12.345" }), week: lossPeriod({ realized: "8" }), open_risk: "19.02" });
    const { sent } = server([answer({ account_at: "2026-12-23T06:29:55Z", capital: "950.00" })]);
    expect(await auto()).toHaveTextContent(
      "hôm nay đã lỗ 12,35 USDT, tuần này đang lãi 8,00 USDT, các lệnh đang mở có thể lỗ 19,02 USDT.",
    );
    expect(three()).toEqual([]);
    await ask();
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ open_risk: null, lost_today: null, lost_week: null });
    expect(result()).toHaveTextContent("tính trên vốn 950,00 USDT: số nhỏ hơn giữa số dư ví và phần còn lại của vốn bạn nhập");
    expect(result()).toHaveTextContent(`lấy từ tài khoản thật, đọc lúc ${formatTime("2026-12-23T06:29:55Z")}`);
  });

  it("đã chạm mức thì nói ngay, chưa cần bấm kiểm", async () => {
    ledger = lossView({ day: lossPeriod({ realized: "3", worst: "-60", hit: true }) });
    server([answer()]);
    expect(await auto()).toHaveTextContent("Hôm nay đã chạm mức lỗ.");
    expect(await auto()).not.toHaveTextContent("Tuần này đã chạm");
  });

  it.each([
    ["còn khoản chưa rõ", { unexplained: "-3" }],
    ["đồng chưa quy đổi", { unpriced: ["BNB"] }],
    ["loại lạ", { unknown_kinds: ["X"] }],
    ["lệnh không tính được rủi ro", { open_risk_partial: true }],
  ])("đọc chưa đủ (%s): vẫn hiện ba ô", async (_, over) => {
    ledger = lossView(over);
    server([answer()]);
    expect(await screen.findByText(/đọc được tài khoản thật nhưng chưa đủ/)).toBeInTheDocument();
    expect(three()).toHaveLength(3);
    expect(screen.queryByTestId("from-account")).toBeNull();
  });

  it.each([
    ["tài khoản thử", { ...lossView(), env: "TESTNET" as const }],
    ["chưa đọc được", { status: "UNREADABLE" as const, env: "MAINNET" as const, problem: "NETWORK" as const, book: null }],
    ["không trả lời", null],
  ])("%s: khai tay như cũ", async (_, view) => {
    ledger = view;
    server([answer()]);
    await act(async () => void (await vi.advanceTimersByTimeAsync(50)));
    expect(three()).toHaveLength(3);
    expect(screen.queryByText(/tài khoản thật/)).toBeNull();
  });

  it("số gõ trước khi ô bị ẩn không được âm thầm dùng", async () => {
    ledger = null;
    const { sent } = server([answer()]);
    await type(/^Đã lỗ hôm nay/, "abc");
    await fill();
    expect(button()).toBeDisabled();
    ledger = lossView();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_000)));
    await auto();
    await user.click(button());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ lost_today: null });
  });

  it("số gõ đúng trước khi ô bị ẩn cũng không gửi đi", async () => {
    ledger = null;
    const { sent } = server([answer()]);
    await user.type(box(/^Lệnh đang mở/), "1");
    await type(/^Đã lỗ hôm nay/, "2");
    await type(/^Đã lỗ tuần này/, "3");
    await fill();
    ledger = lossView();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_000)));
    await auto();
    await user.click(button());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ open_risk: null, lost_today: null, lost_week: null });
  });

  it("mất kết nối lâu thì hiện lại ba ô", async () => {
    ledger = lossView();
    server([answer()]);
    await auto();
    ledger = null;
    await act(async () => void (await vi.advanceTimersByTimeAsync(60_000)));
    expect(three()).toHaveLength(3);
  });
});
