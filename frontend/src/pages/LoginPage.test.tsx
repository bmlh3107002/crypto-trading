import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "./LoginPage";

afterEach(() => vi.unstubAllGlobals());

function stub(status: number) {
  const fn = vi.fn().mockResolvedValue(new Response(JSON.stringify({ authenticated: status === 200 }), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("LoginPage", () => {
  it("đăng nhập đúng → gọi onLoggedIn, ô mật khẩu bị xóa", async () => {
    stub(200);
    const done = vi.fn();
    render(<LoginPage onLoggedIn={done} />);
    const input = screen.getByLabelText(/Mật khẩu/);
    expect(input).toHaveAttribute("type", "password");
    await userEvent.type(input, "mat-khau-dung-123");
    await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
    expect(done).toHaveBeenCalledOnce();
    expect(input).toHaveValue("");
  });

  it.each([
    [401, "Sai mật khẩu."],
    [423, "Tạm khóa do sai nhiều lần. Đợi một lúc rồi thử lại."],
    [403, "Yêu cầu bị từ chối (sai địa chỉ truy cập)."],
    [500, "Máy chủ lỗi. Thử lại sau."],
  ])("lỗi %i → thông báo i18n, không đăng nhập, xóa ô mật khẩu", async (status, msg) => {
    stub(status);
    const done = vi.fn();
    render(<LoginPage onLoggedIn={done} />);
    const input = screen.getByLabelText(/Mật khẩu/);
    await userEvent.type(input, "sai-mat-khau");
    await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(msg);
    expect(done).not.toHaveBeenCalled();
    expect(input).toHaveValue("");
  });

  it("nút bị khóa khi chưa nhập", () => {
    stub(200);
    render(<LoginPage onLoggedIn={() => {}} />);
    expect(screen.getByRole("button", { name: "Đăng nhập" })).toBeDisabled();
  });
});
