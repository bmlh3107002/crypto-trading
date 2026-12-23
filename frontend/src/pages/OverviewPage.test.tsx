import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SafetyView, Status } from "../api/client";
import { formatDateTime, formatShort } from "../lib/format";
import { OverviewPage } from "./OverviewPage";

afterEach(() => vi.unstubAllGlobals());

function status(over: Partial<Status> = {}): Status {
  return {
    safety: "PAUSED",
    mode: "PAPER",
    allows_new_orders: false,
    allowed_symbols: [],
    entry_blocks: [],
    binance_env: "TESTNET",
    ip_ban: null,
    api_key_check: "NOT_APPLICABLE",
    api_key_reasons: [],
    api_key_warnings: [],
    market_data: "NONE",
    clock: null,
    disks: [],
    candle_sources: [],
    official_sources: [],
    backup: { state: "DISABLED", finished_at: null, file: null, count: null, interval_hours: null },
    telegram: {
      setup: "OFF",
      watching: false,
      last_sent_at: null,
      error: null,
      last_error: null,
      error_at: null,
      waiting: null,
      order_strategies: [],
    },
    ...over,
  };
}

function polled<T>(data: T | null, extra: Partial<{ loading: boolean; stale: boolean }> = {}) {
  return {
    data,
    loading: false,
    connection: "live" as const,
    stale: false,
    lastSuccessAt: 0,
    refresh: vi.fn(),
    ...extra,
  };
}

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

it("có ô Telegram", () => {
  stubFetch({});
  renderPage(status());
  expect(screen.getByTestId("telegram")).toHaveTextContent("Chưa cài Telegram");
});

it("có thẻ nhận định thị trường", () => {
  stubFetch({});
  renderPage(status());
  expect(screen.getByRole("heading", { name: "Nhận định thị trường" })).toBeInTheDocument();
});

/** fetch giả: ghi lại các lời gọi, trả theo đường dẫn. */
function stubFetch(responses: Record<string, number>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      // Thẻ lịch tự hỏi API của nó; không phải thao tác đang kiểm.
      if (["/api/official/", "/api/blocks/", "/api/market-views", "/api/strategy"].some((p) => url.startsWith(p))) return new Response("{}", { status: 503 });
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
    expect(screen.getByText(/TESTNET — tiền giả/)).toBeInTheDocument();
    expect(screen.getByText(/Chưa có đủ dữ liệu giá/)).toBeInTheDocument();
    expect(screen.getByText("Tạm dừng", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.getByText("Đang chặn", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.getByText("Paper (giả lập)")).toBeInTheDocument();
    expect(screen.getByText("Không áp dụng (Testnet)")).toBeInTheDocument();
  });

  it("MAINNET có banner cảnh báo tiền thật", () => {
    renderPage(status({ binance_env: "MAINNET", api_key_check: "FAILED" }));
    expect(screen.getByText(/MAINNET — tài khoản Binance thật/)).toBeInTheDocument();
    expect(screen.getByText("KHÔNG ĐẠT")).toBeInTheDocument();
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

  it("kiểm khóa không đạt → hiện lý do dễ hiểu và cảnh báo", () => {
    renderPage(
      status({
        binance_env: "MAINNET",
        api_key_check: "FAILED",
        api_key_reasons: ["ENABLEWITHDRAWALS_ON", "SOMETHING_NEW"],
        api_key_warnings: ["ENABLEMARGIN_ON"],
      }),
    );
    const reasons = screen.getAllByTestId("key-reason").map((e) => e.textContent);
    expect(reasons).toEqual(["Khóa có quyền RÚT TIỀN — tắt trên Binance", "SOMETHING_NEW"]);
    expect(screen.getByTestId("key-warning")).toHaveTextContent("ENABLEMARGIN_ON");
  });

  it("đang kiểm khóa lần đầu", () => {
    renderPage(status({ binance_env: "MAINNET", api_key_check: "RUNNING" }));
    expect(screen.getByText("Đang kiểm…")).toBeInTheDocument();
  });

  it("không có dữ liệu → báo lỗi, không hiện số giả", () => {
    renderPage(null);
    expect(screen.getByRole("alert")).toHaveTextContent("Không tải được trạng thái");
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

  it("đồng hồ chưa theo dõi → nói rõ, không hiện Đồng bộ", () => {
    renderPage(status({ clock: null }));
    expect(screen.getByText("Chưa theo dõi")).toBeInTheDocument();
    expect(screen.queryByText("Đồng bộ")).not.toBeInTheDocument();
  });

  it("đồng hồ: số đo thật + ký request bị chặn khi lệch quá ngưỡng", () => {
    renderPage(
      status({
        clock: {
          host_state: "WARN",
          host_offset_s: 3.5,
          host_sources: 5,
          host_measured_at: "2026-12-17T01:00:00Z",
          binance_state: "SKEW_TOO_HIGH",
          binance_offset_ms: 1500,
          binance_rtt_ms: 80,
          binance_measured_at: "2026-12-17T01:00:00Z",
          max_server_skew_ms: 1000,
          binance_signing_allowed: false,
        },
      }),
    );
    expect(screen.getByText("LỆCH GIỜ > 2 giây")).toBeInTheDocument();
    expect(screen.getByTestId("host-offset")).toHaveTextContent("Lệch 3,5 giây so với giờ chuẩn (5 nguồn)");
    expect(screen.getByText("LỆCH QUÁ NGƯỠNG")).toBeInTheDocument();
    expect(screen.getByTestId("binance-offset")).toHaveTextContent("Lệch 1500 ms · khứ hồi 80 ms · ngưỡng 1000 ms");
    expect(screen.getByTestId("signing")).toHaveTextContent("Đang chặn");
  });

  it("đồng hồ chưa đo được → không hiện số", () => {
    renderPage(
      status({
        clock: {
          host_state: "UNKNOWN",
          host_offset_s: null,
          host_sources: 1,
          host_measured_at: null,
          binance_state: "NOT_MEASURED",
          binance_offset_ms: null,
          binance_rtt_ms: null,
          binance_measured_at: null,
          max_server_skew_ms: 1000,
          binance_signing_allowed: false,
        },
      }),
    );
    expect(screen.getByText("Không đo được")).toBeInTheDocument();
    expect(screen.getByTestId("host-offset")).toHaveTextContent("Không đủ nguồn");
    expect(screen.getByTestId("binance-offset")).toHaveTextContent("Chưa có số đo hợp lệ");
    expect(screen.getByTestId("signing")).toHaveTextContent("Đang chặn");
  });

  it("ổ đĩa: gần đầy cảnh báo, không đọc được → Không rõ", () => {
    renderPage(
      status({
        disks: [
          { name: "docker", state: "WARN", used_pct: 91.2, free_gb: 8.4 },
          { name: "backup", state: "UNKNOWN", used_pct: null, free_gb: null },
        ],
      }),
    );
    const [d1, d2] = screen.getAllByTestId("disk");
    expect(d1).toHaveTextContent("Ổ Docker (chứa DB)");
    expect(d1).toHaveTextContent("GẦN ĐẦY");
    expect(d1).toHaveTextContent("Đã dùng 91,2 % · còn 8,4 GB");
    expect(d1).toHaveTextContent("Trên 85 %");
    expect(d2).toHaveTextContent("Không rõ");
    expect(d2).toHaveTextContent("Không đọc được dung lượng");
    expect(d2).not.toHaveTextContent("Ổn");
    // Màu: gần đầy = đỏ, không rõ = vàng (không bao giờ xanh như "ổn").
    expect(within(d1).getByText("GẦN ĐẦY").closest(".badge")).toHaveClass("badge--loss");
    expect(within(d2).getByText("Không rõ").closest(".badge")).toHaveClass("badge--gold");
  });

  it("sao lưu: lỗi / quá hạn tô đỏ, chưa có thông tin không tô xanh", () => {
    const b = (over: Partial<Status["backup"]>): Status["backup"] => ({
      state: "OK",
      finished_at: "2026-12-17T01:00:00Z",
      file: "crypto_trading-20261217T010000Z.dump",
      count: 3,
      interval_hours: 24,
      ...over,
    });
    const { unmount } = render(
      <OverviewPage status={polled(status({ backup: b({}) }))} safety={polled(view)} refresh={vi.fn()} />,
    );
    expect(screen.getByText("Đã sao lưu").closest(".badge")).toHaveClass("badge--profit");
    expect(screen.getByText("crypto_trading-20261217T010000Z.dump")).toBeInTheDocument();
    expect(screen.getByText("Đang giữ 3 bản")).toBeInTheDocument();
    unmount();
    for (const [state, label, tone] of [
      ["FAILED", "LẦN GẦN NHẤT LỖI", "badge--loss"],
      ["STALE", "QUÁ HẠN", "badge--loss"],
      ["MISSING", "Chưa có thông tin", "badge--gold"],
    ] as const) {
      const r = render(
        <OverviewPage
          status={polled(status({ backup: b({ state, file: null, count: null }) }))}
          safety={polled(view)}
          refresh={vi.fn()}
        />,
      );
      expect(screen.getByText(label).closest(".badge")).toHaveClass(tone);
      expect(screen.queryByText("Đã sao lưu")).not.toBeInTheDocument();
      r.unmount();
    }
  });

  it("nến: cũ / thiếu / chưa có không bao giờ tô xanh; có banner cảnh báo", () => {
    const c = (over: Partial<Status["candle_sources"][number]>): Status["candle_sources"][number] => ({
      symbol: "BTCUSDT",
      timeframe: "1h",
      status: "HEALTHY",
      last_open: "2026-12-22T04:00:00Z",
      missing: 0,
      synced_at: "2026-12-22T05:00:05Z",
      error: null,
      ...over,
    });
    const bad = [
      c({ timeframe: "4h", status: "STALE", error: "TIMEOUT" }),
      c({ timeframe: "1d", status: "INVALID", missing: 2 }),
      c({ symbol: "ETHUSDT", status: "MISSING", last_open: null }),
    ];
    const { unmount } = render(
      <OverviewPage
        status={polled(status({ market_data: "BINANCE", candle_sources: [c({}), ...bad] }))}
        safety={polled(view)}
        refresh={vi.fn()}
      />,
    );
    const cards = screen.getAllByTestId("candle-source");
    const tone = (i: number) => cards[i].querySelector(".badge")!;
    expect(tone(0)).toHaveClass("badge--profit");
    expect(tone(1)).toHaveClass("badge--loss");
    expect(cards[1]).toHaveTextContent("TIMEOUT");
    expect(tone(2)).toHaveClass("badge--loss");
    expect(cards[2]).toHaveTextContent("2 khoảng thiếu");
    expect(tone(3)).toHaveClass("badge--gold");
    expect(screen.getByText(/đang cũ hoặc thiếu/)).toBeInTheDocument();
    unmount();
    renderPage(status({ market_data: "BINANCE", candle_sources: [c({})] }));
    expect(screen.queryByText(/đang cũ hoặc thiếu/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Chưa có đủ dữ liệu giá/)).not.toBeInTheDocument();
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
  expect(screen.getByText("Cặp được mở: ETHUSDT")).toBeInTheDocument();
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
