import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { usePage } from "../hooks/usePage";
import { TradingPage, isMoney } from "./TradingPage";

const account = vi.hoisted(() => vi.fn());
const bot = vi.hoisted(() => vi.fn());
vi.mock("./AccountPage", () => ({ AccountPage: (p: unknown) => (account(p), (<p>PHẦN TÀI KHOẢN</p>)) }));
vi.mock("./BotPage", () => ({ BotPage: (p: unknown) => (bot(p), (<p>PHẦN BOT</p>)) }));

beforeEach(() => {
  account.mockClear();
  bot.mockClear();
});
afterEach(() => {
  window.location.hash = "";
});

const TELEGRAM = { setup: "READY" };
const DATA = { binance_env: "TESTNET", telegram: TELEGRAM } as never;
function Host({ stale = false }: { stale?: boolean }) {
  const page = usePage();
  return isMoney(page) ? (
    <TradingPage money={page} status={{ data: DATA, stale }} safety={null} onChanged={() => {}} />
  ) : null;
}
async function at(hash: string, stale = false) {
  window.location.hash = hash;
  render(<Host stale={stale} />);
  await act(async () => {});
}
const title = () => screen.getByRole("heading", { level: 1 });
const pick = (name: string) => within(screen.getByRole("group", { name: "Xem tiền thật hay tiền giả" })).getByRole("button", { name });

it("Tiền thật: chỉ dựng phần tài khoản, tiêu đề không có chữ TIỀN GIẢ", async () => {
  await at("#orders");
  expect(title()).toHaveTextContent(/^Lệnh & vị thế$/);
  expect(screen.getByText(/Lệnh bạn tự đặt trên Binance Futures/)).toBeInTheDocument();
  expect(screen.getByText("PHẦN TÀI KHOẢN")).toBeInTheDocument();
  expect(bot).not.toHaveBeenCalled();
  expect(pick("Tiền thật")).toHaveAttribute("aria-pressed", "true");
  expect(pick("Tiền giả (bot)")).toHaveAttribute("aria-pressed", "false");
  expect(account).toHaveBeenCalledWith({ botEnv: "TESTNET", telegram: TELEGRAM });
});

it("Tiền giả: chỉ dựng phần bot, tiêu đề luôn có chữ TIỀN GIẢ", async () => {
  await at("#bot");
  expect(title()).toHaveTextContent("Lệnh & vị thế TIỀN GIẢ");
  expect(screen.getByText(/Không dùng tiền thật/)).toBeInTheDocument();
  expect(pick("Tiền giả (bot)")).toHaveAttribute("aria-pressed", "true");
  expect(pick("Tiền thật")).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByText("PHẦN BOT")).toBeInTheDocument();
  expect(account).not.toHaveBeenCalled();
});

it("bấm qua lại: đổi địa chỉ, đổi cả phần dưới, không mất chỗ đang đứng của bàn phím", async () => {
  await at("#orders");
  const button = pick("Tiền giả (bot)");
  button.focus();
  await act(async () => {
    fireEvent.click(button);
    await new Promise((r) => setTimeout(r, 0));
  });
  expect(window.location.hash).toBe("#bot");
  expect(screen.getByText("PHẦN BOT")).toBeInTheDocument();
  expect(screen.queryByText("PHẦN TÀI KHOẢN")).toBeNull();
  expect(pick("Tiền giả (bot)")).toHaveFocus();
  await act(async () => {
    fireEvent.click(pick("Tiền thật"));
    await new Promise((r) => setTimeout(r, 0));
  });
  expect(window.location.hash).toBe("#orders");
  expect(screen.queryByText("PHẦN BOT")).toBeNull();
  expect(title()).not.toHaveTextContent("TIỀN GIẢ");
});

it("mất kết nối thì không đưa trạng thái Telegram đã cũ", async () => {
  await at("#orders", true);
  expect(account).toHaveBeenLastCalledWith({ botEnv: "TESTNET", telegram: null });
});
