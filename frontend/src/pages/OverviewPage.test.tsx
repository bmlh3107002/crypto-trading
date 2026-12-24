import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SafetyView, Status } from "../api/client";
import { formatDateTime, formatShort } from "../lib/format";
import { lossPeriod, lossView } from "../test/lossBook";
import { polled, status } from "../test/status";
import { OverviewPage } from "./OverviewPage";

afterEach(() => vi.unstubAllGlobals());

const view: SafetyView = { state: "PAUSED", allows_new_orders: false, loss_lock: null, history: [] };

function renderPage(
  s: Status | null,
  opts: Partial<{ loading: boolean; stale: boolean }> = {},
  lock: SafetyView["loss_lock"] = null,
) {
  const refresh = vi.fn();
  render(<OverviewPage status={polled(s, opts)} safety={polled({ ...view, loss_lock: lock })} refresh={refresh} />);
  return refresh;
}

/** fetch giả: ghi lại các lời gọi, trả theo đường dẫn. */
function stubFetch(responses: Record<string, number>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      // Hai thẻ tiền tự hỏi API của chúng; không phải thao tác đang kiểm.
      if (url.startsWith("/api/account") || url === "/api/bot") return new Response("{}", { status: 503 });
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
      const st = responses[url] ?? 200;
      return new Response(JSON.stringify(st === 200 ? view : {}), { status: st });
    }),
  );
  return calls;
}

describe("OverviewPage", () => {
  it("hiện trạng thái thật, banner TESTNET + chưa có dữ liệu giá", () => {
    renderPage(status());
    expect(screen.getByText(/Bot chỉ đánh bằng tiền giả trên sàn demo của Binance \(TESTNET\)/)).toBeInTheDocument();
    expect(screen.getByText(/Chưa có đủ dữ liệu giá/)).toBeInTheDocument();
    expect(screen.getByText("Tạm dừng", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.getByText(/^Chặn lệnh mới\. Mở lại khi đã kiểm tra/)).toBeInTheDocument();
    // Phần kỹ thuật đã sang trang Hệ thống.
    for (const gone of ["Đồng hồ", "Ổ đĩa", "Bộ điều phối", "Nhận định thị trường"]) expect(screen.queryByText(gone)).toBeNull();
  });

  it("MAINNET có banner cảnh báo tiền thật", () => {
    renderPage(status({ binance_env: "MAINNET", api_key_check: "FAILED" }));
    expect(screen.getByText(/MAINNET — tài khoản Binance thật/)).toBeInTheDocument();
    expect(screen.getByText(/Cần xem lại: .*khóa API/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mở trang Hệ thống" })).toHaveAttribute("href", "#system");
  });

  describe("Binance cấm IP (0-C20)", () => {
    const at = (ms: number) => new Date(Date.now() + ms).toISOString();

    it("không bị cấm thì không hiện gì", () => {
      renderPage(status());
      expect(screen.queryByTestId("ip-ban")).toBeNull();
    });

    it("biết giờ hết cấm thì hiện đúng giờ và dặn đừng khởi động lại sớm", () => {
      const until = at(3_600_000);
      renderPage(status({ safety: "HALTED", ip_ban: { until } }));
      const box = screen.getByRole("alert");
      expect(box).toHaveTextContent("Binance đang cấm địa chỉ mạng (IP) của máy này");
      expect(box).toHaveTextContent(`hết cấm lúc ${formatDateTime(until)}.`);
      expect(box).toHaveTextContent("Đừng khởi động lại app khi chưa hết cấm");
    });

    it("không biết thì nói không biết, không đưa giờ nào", () => {
      renderPage(status({ safety: "HALTED", ip_ban: { until: null } }));
      const box = screen.getByTestId("ip-ban");
      expect(box).toHaveTextContent("Binance không cho biết cấm tới lúc nào");
      expect(box).not.toHaveTextContent(/\d\d:\d\d/);
    });

    it("đã qua giờ thì chỉ cách chạy tiếp, không nói là đang bị cấm", () => {
      const until = at(-60_000);
      renderPage(status({ safety: "HALTED", ip_ban: { until } }));
      const box = screen.getByTestId("ip-ban");
      expect(box).toHaveTextContent("nay đã qua giờ hết cấm");
      expect(box).toHaveTextContent(formatDateTime(until));
      expect(box).toHaveTextContent("khởi động lại app, rồi bấm mở lại");
      expect(box).not.toHaveTextContent("đang cấm");
    });
  });

  it("không có dữ liệu → báo lỗi, không hiện số giả", () => {
    stubFetch({});
    renderPage(null);
    expect(screen.getByText("Không tải được trạng thái")).toBeInTheDocument();
    expect(screen.queryByText("Tạm dừng", { selector: ".badge" })).not.toBeInTheDocument();
  });

  it("dữ liệu cũ → banner", () => {
    renderPage(status(), { stale: true });
    expect(screen.getByText(/đã cũ/)).toBeInTheDocument();
  });

  it("HALT cần xác nhận; Hủy không gửi gì", async () => {
    const calls = stubFetch({});
    renderPage(status({ safety: "ACTIVE", allows_new_orders: true }));
    await userEvent.click(screen.getByRole("button", { name: /HALT — dừng khẩn/ }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByRole("button", { name: "Hủy" })).toHaveFocus(); // focus vào nút an toàn
    await userEvent.click(within(dlg).getByRole("button", { name: "Hủy" }));
    expect(calls).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: /HALT — dừng khẩn/ }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Xác nhận HALT" }));
    expect(calls).toEqual([{ url: "/api/safety", body: { action: "HALT" } }]);
  });

  it("mở lại từ HALTED hỏi mật khẩu → reauth rồi RESUME", async () => {
    const calls = stubFetch({});
    const refresh = renderPage(status({ safety: "HALTED" }));
    expect(screen.getByRole("button", { name: /HALT — dừng khẩn/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Mở lại" }));
    const dlg = screen.getByRole("dialog");
    await userEvent.type(within(dlg).getByLabelText(/Mật khẩu/), "mat-khau-dung-123");
    await userEvent.click(within(dlg).getByRole("button", { name: "Mở lại" }));
    expect(calls).toEqual([
      { url: "/api/auth/reauth", body: { password: "mat-khau-dung-123" } },
      { url: "/api/safety", body: { action: "RESUME" } },
    ]);
    expect(refresh).toHaveBeenCalled();
  });

  it("sai mật khẩu khi mở lại → không gửi RESUME, báo lỗi", async () => {
    const calls = stubFetch({ "/api/auth/reauth": 401 });
    renderPage(status({ safety: "HALTED" }));
    await userEvent.click(screen.getByRole("button", { name: "Mở lại" }));
    const dlg = screen.getByRole("dialog");
    await userEvent.type(within(dlg).getByLabelText(/Mật khẩu/), "sai");
    await userEvent.click(within(dlg).getByRole("button", { name: "Mở lại" }));
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/reauth"]);
    expect(await screen.findByText("Sai mật khẩu.")).toBeInTheDocument();
  });

  it("mở lại từ PAUSED không hỏi mật khẩu", async () => {
    const calls = stubFetch({});
    renderPage(status({ safety: "PAUSED" }));
    await userEvent.click(screen.getByRole("button", { name: "Mở lại" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toEqual([{ url: "/api/safety", body: { action: "RESUME" } }]);
  });

  it("409 → báo trạng thái đã đổi", async () => {
    stubFetch({ "/api/safety": 409 });
    renderPage(status({ safety: "ACTIVE", allows_new_orders: true }));
    await userEvent.click(screen.getByRole("button", { name: "Tạm dừng" }));
    expect(await screen.findByText(/vừa đổi ở nơi khác/)).toBeInTheDocument();
  });

  it("503 khi HALT → báo rõ HALT CHƯA có hiệu lực", async () => {
    stubFetch({ "/api/safety": 503 });
    renderPage(status());
    await userEvent.click(screen.getByRole("button", { name: /HALT — dừng khẩn/ }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Xác nhận HALT" }));
    expect(await screen.findByText(/CHƯA có hiệu lực/)).toBeInTheDocument();
  });

});

it("băng lý do chặn lệnh nối với trạng thái; một cặp bị chặn thì nêu cặp còn mở", () => {
  stubFetch({});
  renderPage(
    status({
      safety: "ACTIVE",
      allows_new_orders: true,
      allowed_symbols: ["ETHUSDT"],
      entry_blocks: [{ reason: "DELIST", symbol: "BTCUSDT", event: null, until: null }],
    }),
  );
  expect(screen.getByTestId("entry-blocks")).toHaveTextContent("BTCUSDT: cặp sắp bị sàn gỡ");
  expect(screen.getByText("Được mở lệnh mới: ETHUSDT.")).toBeInTheDocument();
});

describe("khóa vì chạm mức lỗ (LED-02)", () => {
  const until = "2026-12-24T00:00:00Z";

  it.each([
    ["DAY", /mức tối đa trong ngày/],
    ["WEEK", /mức tối đa trong tuần/],
  ] as const)("chạm mức %s: tắt nút Mở lại, nói mở được từ lúc nào", (by, text) => {
    renderPage(status(), {}, { by, until, no_room: false });
    expect(screen.getByRole("button", { name: "Mở lại" })).toBeDisabled();
    expect(screen.getByText(text)).toHaveTextContent(formatShort(until));
    expect(screen.getByRole("button", { name: /HALT/ })).toBeEnabled();
  });

  it("còn chút chỗ nhưng không đủ cho lệnh nhỏ nhất: cũng khóa, nói đúng lý do", () => {
    renderPage(status(), {}, { by: "WEEK", until, no_room: true });
    expect(screen.getByRole("button", { name: "Mở lại" })).toBeDisabled();
    expect(screen.getByText(/Tuần này đã lỗ gần tới mức tối đa, phần còn lại không đủ/)).toHaveTextContent(formatShort(until));
  });

  it("không khóa thì mở lại được, không có thông báo", () => {
    renderPage(status());
    expect(screen.getByRole("button", { name: "Mở lại" })).toBeEnabled();
    expect(screen.queryByText(/mức tối đa trong/)).toBeNull();
  });
});

describe("bot có đang vào lệnh mới được không: chỉ một câu", () => {
  const block = { reason: "DELIST", symbol: "BTCUSDT", event: null, until: null } as const;
  it.each([
    [{ allows_new_orders: true, allowed_symbols: ["BTCUSDT", "ETHUSDT"] }, "Được mở lệnh mới: BTCUSDT, ETHUSDT."],
    [{ allows_new_orders: false, entry_blocks: [block] }, "Bot đang bật nhưng chưa vào lệnh mới, lý do ở ngay bên dưới."],
    [{ allows_new_orders: false, entry_blocks: [] }, "Đang không mở lệnh mới."],
  ])("%o", (over, said) => {
    stubFetch({});
    renderPage(status({ safety: "ACTIVE", ...over } as Partial<Status>));
    expect(screen.getByText(said)).toBeInTheDocument();
  });
});

describe("hai thẻ tiền", () => {
  const position = (over: object = {}) => ({ symbol: "ETHUSDT", side: "LONG", protection: "FULL", ...over });
  const account = (positions: object[] = [], over: object = {}) => ({
    status: "OK",
    env: "MAINNET",
    account: { wallet: "1000", unrealized: "-3.64", positions },
    ...over,
  });
  const bot = (over: object = {}) => ({
    setup: "READY",
    balance: "5000",
    read_at: "2026-12-24T09:40:00Z",
    problem: null,
    trade: null,
    drills: 1,
    drills_needed: 100,
    days: [{ day: new Date().toISOString().slice(0, 10), result: "-1.25", closed: 1, partial: false }],
    ...over,
  });
  async function show(answers: { account?: object | null; ledger?: object | null; bot?: object | null }) {
    const by: Record<string, object | null | undefined> = {
      "/api/account": answers.account,
      "/api/account/ledger": answers.ledger,
      "/api/bot": answers.bot,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => (by[url] ? new Response(JSON.stringify(by[url])) : new Response("{}", { status: 503 }))),
    );
    renderPage(status());
    await act(async () => {});
  }
  const card = (name: string) => screen.getByRole("heading", { name }).closest("section")!;

  it("đủ lệnh tập thì nói tuần này bot chạy luật nào", async () => {
    await show({ bot: bot({ drills: 100, turn: { strategy: "range-1", until: "2027-01-04T00:00:00Z", then: "breakout-1" } }) });
    expect(screen.getByText(/Tuần này: Phá khung đầu ngày\./)).toBeInTheDocument();
    expect(screen.queryByText(/Lệnh tập/)).toBeNull();
  });

  it("mỗi loại tiền đủ bốn số, không cộng vào nhau, bấm sang đúng trang", async () => {
    await show({
      account: account([position()]),
      ledger: lossView({ day: lossPeriod({ realized: "-12.5" }), week: lossPeriod({ realized: "20" }) }),
      bot: bot({ trade: { unrealized: "0.42" } }),
    });
    const real = card("Tiền thật");
    for (const x of ["1.000,00 USDT", "-3,64 USDT", "-12,50 USDT", "+20,00 USDT", "Đang giữ 1 vị thế."]) expect(real).toHaveTextContent(x);
    expect(within(real).getByText("Tài khoản thật")).toHaveClass("badge--info");
    expect(within(real).getByRole("link")).toHaveAttribute("href", "#orders");
    const fake = card("Tiền giả (bot)");
    for (const x of ["TIỀN GIẢ", "5.000,00 USDT", "+0,42 USDT", "-1,25 USDT", "Lệnh tập 1/100"]) expect(fake).toHaveTextContent(x);
    expect(within(fake).getByRole("link")).toHaveAttribute("href", "#bot");
    expect(document.body.textContent).not.toMatch(/6\.000,00|NaN/);
  });

  it("có vị thế thiếu SL thì báo đỏ", async () => {
    await show({ account: account([position(), position({ protection: "PARTIAL" }), position({ protection: "NONE" })]), bot: bot() });
    expect(within(card("Tiền thật")).getByRole("alert")).toHaveTextContent("Có 2 vị thế thiếu SL trên sàn.");
  });

  it("sổ lãi lỗ chưa đọc được: ngày và tuần là gạch ngang, không phải 0", async () => {
    await show({ account: account(), ledger: null, bot: bot() });
    const real = card("Tiền thật");
    expect(real).toHaveTextContent("Hôm nay— ");
    expect(real).toHaveTextContent("Tuần này— ");
    expect(real).toHaveTextContent("Không có vị thế nào đang mở.");
  });

  it.each(["UNREADABLE", "PENDING", "EMPTY", "KEY_UNSAFE", "BAD_CONFIG"])("tài khoản %s: không hiện số, không nói là không có lệnh", async (st) => {
    await show({ account: account([], { status: st }), bot: bot() });
    expect(card("Tiền thật")).toHaveTextContent("Chưa đọc được tài khoản thật");
    expect(card("Tiền thật")).not.toHaveTextContent(/USDT|Không có vị thế/);
  });

  it("chưa cài phần nào thì nói chưa cài", async () => {
    await show({ account: { status: "OFF", env: null, account: null }, bot: { setup: "NO_KEY" } });
    expect(card("Tiền thật")).toHaveTextContent("Chưa cài phần xem tài khoản thật.");
    expect(card("Tiền giả (bot)")).toHaveTextContent("Chưa cài bot tiền giả.");
  });

  it("mất kết nối với bot: nói ra, không giữ số cũ", async () => {
    await show({ account: null, bot: null });
    expect(card("Tiền thật")).toHaveTextContent("Chưa đọc được tài khoản thật");
    expect(card("Tiền giả (bot)")).toHaveTextContent("Mất kết nối với bot nên không hiện số.");
  });
});
