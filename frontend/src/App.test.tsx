import { act, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

vi.mock("./pages/AccountPage", () => ({ AccountPage: () => <p>PHẦN TÀI KHOẢN</p> }));
vi.mock("./pages/BotPage", () => ({ BotPage: () => <p>PHẦN BOT</p> }));
vi.mock("./pages/MarketPage", () => ({ MarketPage: () => <h1>TRANG THỊ TRƯỜNG</h1> }));
vi.mock("./pages/SystemPage", () => ({ SystemPage: () => <h1>TRANG HỆ THỐNG</h1> }));
vi.mock("./pages/OverviewPage", () => ({ OverviewPage: () => <h1>TRANG TỔNG QUAN</h1> }));
afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const go = (hash: string) =>
  act(async () => {
    window.location.hash = hash;
    await new Promise((r) => setTimeout(r, 0));
  });

it("chuyển trang theo thanh bên; địa chỉ lạ về Tổng quan; chưa đăng nhập không vào được", async () => {
  let authed = true;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      url === "/api/auth/me" && !authed
        ? new Response("{}", { status: 401 })
        : new Response(JSON.stringify(url === "/api/auth/me" ? { authenticated: true } : {})),
    ),
  );
  const r = render(<App />);
  expect(await screen.findByText("TRANG TỔNG QUAN")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Thị trường" })).toHaveAttribute("href", "#market");
  await go("#market");
  expect(screen.getByText("TRANG THỊ TRƯỜNG")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Thị trường" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("link", { name: "Tổng quan" })).not.toHaveAttribute("aria-current");
  const menu = within(screen.getByRole("navigation")).getAllByRole("link").map((x) => x.textContent);
  expect(menu).toEqual(["Tổng quan", "Lệnh & vị thế", "Thị trường", "Hệ thống"]);
  await go("#system");
  expect(screen.getByText("TRANG HỆ THỐNG")).toBeInTheDocument();
  expect(screen.queryByText("TRANG THỊ TRƯỜNG")).not.toBeInTheDocument();
  await go("#orders");
  expect(screen.getByText("PHẦN TÀI KHOẢN")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Lệnh & vị thế" })).toHaveAttribute("aria-current", "page");
  // Địa chỉ cũ của trang bot vẫn mở được, và menu vẫn sáng đúng mục.
  await go("#bot");
  expect(screen.getByText("PHẦN BOT")).toBeInTheDocument();
  expect(screen.queryByText("PHẦN TÀI KHOẢN")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Lệnh & vị thế" })).toHaveAttribute("aria-current", "page");
  expect(screen.queryByRole("link", { name: "Bot tự đánh" })).not.toBeInTheDocument();
  // Trang đã gộp (DEC-86): địa chỉ cũ mở đúng chỗ mới.
  for (const [old, now] of [["#journal", "PHẦN TÀI KHOẢN"], ["#orchestrator", "TRANG HỆ THỐNG"], ["#risk", "PHẦN TÀI KHOẢN"]] as const) {
    await go(old);
    expect(screen.getByText(now)).toBeInTheDocument();
  }
  await go("#constructor");
  expect(screen.getByText("TRANG TỔNG QUAN")).toBeInTheDocument();
  await go("#la");
  expect(screen.getByText("TRANG TỔNG QUAN")).toBeInTheDocument();
  r.unmount();
  authed = false;
  window.location.hash = "#market";
  render(<App />);
  expect(await screen.findByLabelText(/Mật khẩu/)).toBeInTheDocument();
  expect(screen.queryByText("TRANG THỊ TRƯỜNG")).not.toBeInTheDocument();
});
