import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Status } from "../api/client";
import { needsLook } from "../lib/health";
import { polled, status } from "../test/status";
import { SystemPage } from "./SystemPage";

beforeEach(() => vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 503 }))));
afterEach(() => vi.unstubAllGlobals());
const renderPage = (s: Status | null, opts: Partial<{ loading: boolean; stale: boolean }> = {}) =>
  render(<SystemPage status={polled(s, opts)} safety={null} refresh={vi.fn()} />);

it("mọi phần kỹ thuật nằm một chỗ, không có nút điều khiển bot", async () => {
  renderPage(status());
  for (const name of ["Đồng hồ", "Ổ đĩa", "Sao lưu", "Kiểm quyền khóa API", "Chế độ"]) expect(screen.getByText(name)).toBeInTheDocument();
  expect(screen.getByTestId("telegram")).toHaveTextContent("Chưa cài Telegram");
  expect(screen.getByText("Paper (giả lập)")).toBeInTheDocument();
  expect(screen.getByText("Không áp dụng (Testnet)")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Bộ điều phối" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /HALT|Tạm dừng|Mở lại/ })).toBeNull();
  // Bộ điều phối hỏng thì các thẻ khác vẫn còn.
  expect((await screen.findAllByText(/Không tải được/)).length).toBeGreaterThan(1);
});

it("không có trạng thái thì báo lỗi, không hiện thẻ trống; số cũ thì nói là cũ", () => {
  const r = renderPage(null);
  expect(screen.getByText("Không tải được trạng thái")).toBeInTheDocument();
  expect(screen.queryByText("Đồng hồ")).toBeNull();
  r.unmount();
  renderPage(status(), { stale: true });
  expect(screen.getByText(/đã cũ/)).toBeInTheDocument();
});

describe("từng thẻ", () => {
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
      <SystemPage status={polled(status({ backup: b({}) }))} safety={null} refresh={vi.fn()} />,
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
        <SystemPage
          status={polled(status({ backup: b({ state, file: null, count: null }) }))}
          safety={null}
          refresh={vi.fn()}
        />,
      );
      expect(screen.getByText(label).closest(".badge")).toHaveClass(tone);
      expect(screen.queryByText("Đã sao lưu")).not.toBeInTheDocument();
      r.unmount();
    }
  });

  it("nến: cũ / thiếu / chưa có không bao giờ tô xanh", () => {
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
    render(
      <SystemPage
        status={polled(status({ market_data: "BINANCE", candle_sources: [c({}), ...bad] }))}
        safety={null}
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
  });
});

describe("phần nào cần người xem", () => {
  const clock = {
    host_state: "OK",
    host_offset_s: 0.1,
    host_sources: 5,
    host_measured_at: null,
    binance_state: "OK",
    binance_offset_ms: 80,
    binance_rtt_ms: 200,
    binance_measured_at: null,
    max_server_skew_ms: 1000,
    binance_signing_allowed: true,
  } as NonNullable<Status["clock"]>;
  const good = status({ clock });
  const candle = { symbol: "BTCUSDT", timeframe: "1h", status: "HEALTHY", last_open: null, missing: 0, synced_at: null, error: null };
  const source = { source: "CALENDAR", status: "HEALTHY", last_ok_at: null, error: null };
  const backup = (state: string) => ({ ...good.backup, state }) as Status["backup"];
  const telegram = (over: object) => ({ ...good.telegram, ...over }) as Status["telegram"];

  it("mọi thứ ổn, hoặc cố ý chưa cài, thì không có gì", () => {
    expect(needsLook(good)).toEqual([]);
    const ok = { setup: "READY", watching: true, waiting: 0, last_sent_at: "2026-12-24T00:00:00Z" };
    expect(
      needsLook({
        ...good,
        backup: backup("OK"),
        api_key_check: "OK",
        telegram: telegram(ok),
        candle_sources: [candle] as Status["candle_sources"],
        official_sources: [source] as Status["official_sources"],
        disks: [{ name: "docker", state: "OK", used_pct: 10, free_gb: 100 }],
      }),
    ).toEqual([]);
  });

  it.each([
    ["clock", { clock: null }],
    ["clock", { clock: { ...clock, host_state: "UNKNOWN" } }],
    ["clock", { clock: { ...clock, binance_state: "SKEW_TOO_HIGH" } }],
    ["disk", { disks: [{ name: "docker", state: "UNKNOWN", used_pct: null, free_gb: null }] }],
    ["backup", { backup: backup("STALE") }],
    ["backup", { backup: backup("MISSING") }],
    ["candles", { candle_sources: [candle, { ...candle, status: "STALE" }] }],
    ["sources", { official_sources: [{ ...source, status: "MISSING" }] }],
    ["telegram", { telegram: telegram({ setup: "BAD_TOKEN" }) }],
    ["telegram", { telegram: telegram({ setup: "READY", watching: false }) }],
    ["key", { api_key_check: "FAILED" }],
    ["key", { api_key_check: "UNKNOWN" }],
    ["key", { api_key_warnings: ["ENABLEMARGIN_ON"] }],
  ])("%s: %o", (name, over) => {
    expect(needsLook({ ...good, ...over } as Status)).toEqual([name]);
  });
});
