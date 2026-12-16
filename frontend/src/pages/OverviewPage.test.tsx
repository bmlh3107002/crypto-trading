import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SafetyView, Status } from "../api/client";
import { OverviewPage } from "./OverviewPage";

afterEach(() => vi.unstubAllGlobals());

function status(over: Partial<Status> = {}): Status {
  return {
    safety: "PAUSED",
    mode: "PAPER",
    allows_new_orders: false,
    binance_env: "TESTNET",
    api_key_check: "NOT_APPLICABLE",
    api_key_reasons: [],
    api_key_warnings: [],
    market_data: "NONE",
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

const view: SafetyView = { state: "PAUSED", allows_new_orders: false, history: [] };

function renderPage(s: Status | null, opts: Partial<{ loading: boolean; stale: boolean }> = {}) {
  const refresh = vi.fn();
  render(<OverviewPage status={polled(s, opts)} safety={polled(view)} refresh={refresh} />);
  return refresh;
}

/** fetch giả: ghi lại các lời gọi, trả theo đường dẫn. */
function stubFetch(responses: Record<string, number>) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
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
    expect(screen.getByText(/Chưa có dữ liệu giá/)).toBeInTheDocument();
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
});
