import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { Status } from "../../api/client";
import { TelegramCard } from "./TelegramCard";

type Telegram = Status["telegram"];
const good: Telegram = {
  setup: "READY",
  watching: true,
  last_sent_at: "2026-12-23T00:00:00Z",
  error: null,
  last_error: null,
  error_at: null,
  waiting: 0,
  order_strategies: [],
};
function show(over: Partial<Telegram> = {}) {
  render(<TelegramCard telegram={{ ...good, ...over }} />);
  return screen.getByTestId("telegram");
}
const off: Partial<Telegram> = { watching: false, last_sent_at: null, waiting: null };
const badge = (c: HTMLElement) => c.querySelector(".badge")!;

it("đang chạy tốt: xanh, có lần gửi cuối, nói rõ phần vào lệnh đang tắt", () => {
  const c = show();
  expect(badge(c)).toHaveClass("badge--profit");
  expect(c).toHaveTextContent("Đang hoạt động");
  expect(c).toHaveTextContent(/Lần gửi cuối: .*23\/12\/2026/);
  expect(c).toHaveTextContent("Chưa có lỗi nào từ lúc bot khởi động");
  expect(c).toHaveTextContent("Báo vào lệnh: đang tắt, chưa có chiến lược nào đạt bài kiểm");
  expect(c).not.toHaveTextContent("Đang chờ gửi");
});

it("chưa cài: nói rõ, không báo động, không bịa lần gửi", () => {
  const c = show({ ...off, setup: "OFF" });
  expect(c).toHaveTextContent("Chưa cài Telegram");
  expect(c).toHaveTextContent("deploy/README.md");
  expect(badge(c).className).toBe("badge ");
  expect(c).not.toHaveTextContent(/Lần gửi cuối|Báo vào lệnh/);
});

it.each([
  ["NO_TOKEN", "CT_TELEGRAM_BOT_TOKEN"],
  ["NO_CHAT_ID", "ct-telegram chat-id"],
  ["BAD_TOKEN", "sai định dạng"],
  ["BAD_CHAT_ID", "số dương"],
] as const)("cài dở %s: nói thiếu gì", (setup, text) => {
  const c = show({ ...off, setup });
  expect(c).toHaveTextContent("CHƯA CÀI XONG");
  expect(c).toHaveTextContent(text);
  expect(badge(c)).toHaveClass("badge--gold");
});

it.each([
  ["luồng cảnh báo đứng", { watching: false }, "CẢNH BÁO ĐANG ĐỨNG", "badge--loss"],
  ["sai token", { error: "AUTH_FAILED" }, "KHÔNG GỬI ĐƯỢC", "badge--loss"],
  ["bot bị chặn", { error: "FORBIDDEN" }, "bấm Start", "badge--loss"],
  ["mất mạng", { error: "CONNECT_FAILED", waiting: 3 }, "Đang thử gửi lại", "badge--gold"],
  ["mã lạ", { error: "HTTP_599" }, "Mã lỗi: HTTP_599", "badge--gold"],
  ["không đọc được hàng đợi", { waiting: null }, "Không đọc được hàng đợi", "badge--gold"],
  ["chưa gửi tin nào", { last_sent_at: null }, "Lần gửi cuối: chưa có", "badge--gold"],
] as [string, Partial<Telegram>, string, string][])("%s: không tô xanh", (_, over, text, tone) => {
  const c = show(over);
  expect(c).toHaveTextContent(text);
  expect(badge(c)).toHaveClass(tone);
});

it("đã gửi lại được: vẫn thấy lỗi gần nhất", () => {
  const c = show({ last_error: "TIMEOUT", error_at: "2026-12-22T23:00:00Z", waiting: 2 });
  expect(c).toHaveTextContent("Đang hoạt động");
  expect(c).toHaveTextContent(/Lỗi gần nhất: .*2026.* \(TIMEOUT\)/);
  expect(c).toHaveTextContent("Đang chờ gửi: 2 tin");
});

it("có chiến lược đạt: nêu tên", () => {
  expect(show({ order_strategies: ["v9"] })).toHaveTextContent("Báo vào lệnh: đang bật cho v9");
});
