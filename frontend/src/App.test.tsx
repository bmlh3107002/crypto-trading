import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

vi.mock("./pages/AccountPage", () => ({ AccountPage: () => <h1>TRANG LỆNH</h1> }));
vi.mock("./pages/MarketPage", () => ({ MarketPage: () => <h1>TRANG THỊ TRƯỜNG</h1> }));
vi.mock("./pages/OrchestratorPage", () => ({ OrchestratorPage: () => <h1>TRANG ĐIỀU PHỐI</h1> }));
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
  await go("#orchestrator");
  expect(screen.getByText("TRANG ĐIỀU PHỐI")).toBeInTheDocument();
  expect(screen.queryByText("TRANG THỊ TRƯỜNG")).not.toBeInTheDocument();
  await go("#orders");
  expect(screen.getByText("TRANG LỆNH")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Lệnh & vị thế" })).toHaveAttribute("aria-current", "page");
  await go("#la");
  expect(screen.getByText("TRANG TỔNG QUAN")).toBeInTheDocument();
  r.unmount();
  authed = false;
  window.location.hash = "#market";
  render(<App />);
  expect(await screen.findByLabelText(/Mật khẩu/)).toBeInTheDocument();
  expect(screen.queryByText("TRANG THỊ TRƯỜNG")).not.toBeInTheDocument();
});
