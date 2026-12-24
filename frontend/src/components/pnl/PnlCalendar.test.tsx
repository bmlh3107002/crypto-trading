import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PnlDay } from "../../api/client";
import { addMonths, cellText, dayKey, lastDays, total, weeksOf } from "./calendar";
import { PnlCalendar } from "./PnlCalendar";

const day = (d: string, result: string, closed: number | null = 1, partial = false): PnlDay => ({ day: d, result, closed, partial });
const DAYS = [
  day("2026-11-30", "-40", 2),
  day("2026-12-17", "5", 1),
  day("2026-12-18", "-14.65", 1),
  day("2026-12-24", "2.345", 9),
];
beforeEach(() => vi.useFakeTimers({ now: new Date("2026-12-24T10:00:00Z") }));
afterEach(() => vi.useRealTimers());
const show = (days = DAYS, over: Partial<Parameters<typeof PnlCalendar>[0]> = {}) =>
  render(<PnlCalendar title="Lịch" desc="x" days={days} since={null} {...over} />);
const cell = (name: RegExp) => screen.getByRole("button", { name });

describe("phép tính của lịch", () => {
  it("tuần bắt đầu thứ Hai, đủ mọi ngày, đúng mọi tháng của ba năm", () => {
    for (let i = 0; i < 36; i++) {
      const month = addMonths("2026-01", i);
      const weeks = weeksOf(month);
      const flat = weeks.flat().filter((x): x is string => x !== null);
      const [y, m] = month.split("-").map(Number);
      expect(flat).toHaveLength(new Date(y!, m!, 0).getDate());
      weeks.forEach((w) =>
        w.forEach((k, j) => k && expect((new Date(`${k}T12:00:00Z`).getUTCDay() + 6) % 7).toBe(j)),
      );
    }
    expect(addMonths("2026-01", -1)).toBe("2025-12");
    expect(addMonths("2026-12", 1)).toBe("2027-01");
  });

  it("7 ngày qua tính cả hôm nay; hòa không phải ngày lãi", () => {
    const now = new Date("2026-12-24T10:00:00Z");
    expect(lastDays(DAYS, 7, now).map((d) => d.day)).toEqual(["2026-12-18", "2026-12-24"]);
    expect(lastDays(DAYS, 8, now)).toHaveLength(3);
    // 6:30 sáng 25/12 ở Việt Nam vẫn là ngày 24/12 của sổ.
    expect(dayKey(new Date("2026-12-24T23:30:00Z"))).toBe("2026-12-24");
    expect(total([day("2026-12-01", "0.001"), day("2026-12-02", "-3"), day("2026-12-03", "1", 2, true)])).toEqual({
      result: expect.closeTo(-1.999, 6),
      closed: 4,
      won: 1,
      lost: 1,
      partial: true,
      unsure: false,
    });
  });

  it.each([
    [0.001, "0"],
    [2.345, "+2,35"],
    [-14.65, "-14,65"],
    [-99.99, "-99,99"],
    [1234.5, "+1.235"],
    [-45678, "-45,7k"],
    [2_500_000, "+2,5tr"],
  ])("ô hẹp: %s → %s", (v, text) => expect(cellText(v)).toBe(text));
});

describe("bảng lịch", () => {
  it("mở ở tháng này: mỗi ngày một ô có dấu và số lệnh, tổng ở trên", () => {
    show();
    const table = screen.getByRole("table", { name: "Tháng 12/2026" });
    expect(within(table).getAllByRole("columnheader").map((x) => x.textContent)).toEqual([
      "T2", "T3", "T4", "T5", "T6", "T7", "CN",
    ]);
    expect(within(table).getAllByRole("button")).toHaveLength(3);
    const loss = cell(/^Ngày 18\/12: -14,65 USDT\. Đóng 1 lệnh\.$/);
    expect(loss).toHaveClass("pnl-cal__day--loss");
    expect(cell(/^Ngày 24\/12/)).toHaveClass("pnl-cal__day--profit");
    expect(cell(/^Ngày 24\/12/).closest("td")).toHaveAttribute("aria-current", "date");
    const [d7, d30, d90] = screen.getAllByRole("definition").map((x) => x.textContent);
    expect(d7).toBe("-12,31 USDT10 lệnh");
    expect(d30).toBe("-47,31 USDT13 lệnh");
    expect(d90).toBe(d30);
    expect(screen.getByText(/11 lệnh, 2 ngày lãi, 1 ngày lỗ/)).toHaveTextContent("-7,31 USDT");
  });

  it("bấm một ô thì hiện số đủ của ngày đó", () => {
    const { container } = show();
    const detail = () => container.querySelector(".pnl-cal__detail");
    expect(detail()).toHaveTextContent("Ngày 24/12: +2,35 USDT. Đóng 9 lệnh.");
    fireEvent.click(cell(/^Ngày 18\/12/));
    expect(detail()).toHaveTextContent("Ngày 18/12: -14,65 USDT");
    expect(cell(/^Ngày 18\/12/)).toHaveAttribute("aria-pressed", "true");
  });

  it("lùi về tháng cũ, không vượt quá tháng đầu có số hay tháng này", () => {
    show();
    const prev = screen.getByRole("button", { name: "Tháng trước" });
    const next = screen.getByRole("button", { name: "Tháng sau" });
    expect(next).toBeDisabled();
    fireEvent.click(prev);
    expect(screen.getByRole("table", { name: "Tháng 11/2026" })).toBeInTheDocument();
    expect(cell(/^Ngày 30\/11: -40,00 USDT\. Đóng 2 lệnh/)).toBeInTheDocument();
    expect(prev).toBeDisabled();
    fireEvent.click(next);
    expect(next).toBeDisabled();
    expect(screen.getByRole("table", { name: "Tháng 12/2026" })).toBeInTheDocument();
  });

  it("ngày trước khi có lịch sử là chưa biết, không phải 0; số thiếu được nói rõ", () => {
    show([day("2026-12-22", "3", 1, true)], { since: "2026-12-20" });
    expect(screen.getAllByTitle("Bot chưa có lịch sử ngày này")).toHaveLength(19);
    expect(screen.getByText(/Bot chỉ có lịch sử từ 20\/12/)).toBeInTheDocument();
    expect(cell(/Số này còn thiếu\.$/)).toHaveAttribute("data-partial", "true");
    expect(screen.getAllByText(/còn thiếu/).length).toBeGreaterThan(1);
    expect(screen.queryByText("0")).toBeNull();
  });

  it("ngày chưa tới thì mờ, ngày đã qua không có lệnh thì không mờ", () => {
    show();
    const box = (n: string) => screen.getByText(n, { selector: "span.pnl-cal__day--off *, span.pnl-cal__day--empty *" }).parentElement;
    expect(box("25")).toHaveClass("pnl-cal__day--off");
    expect(box("23")).toHaveClass("pnl-cal__day--empty");
  });

  it("có lịch sử từ tháng 10 thì lùi được tới tháng 10, dù tháng đó không có lệnh", () => {
    show([day("2026-12-22", "3")], { since: "2026-10-05" });
    const prev = screen.getByRole("button", { name: "Tháng trước" });
    fireEvent.click(prev);
    fireEvent.click(prev);
    expect(screen.getByRole("table", { name: "Tháng 10/2026" })).toBeInTheDocument();
    expect(prev).toBeDisabled();
  });

  it("chưa rõ số lệnh thì không ghi 0; ngày chỉ có phí thì nói vậy", () => {
    show([day("2026-12-21", "-11.11", null), day("2026-12-22", "-0.28", 0), day("2026-12-23", "4", 2)]);
    expect(cell(/^Ngày 21\/12: -11,11 USDT\. Chưa rõ số lệnh/)).toHaveTextContent("? lệnh");
    expect(cell(/^Ngày 22\/12: -0,28 USDT\. Không đóng lệnh nào, chỉ có phí hoặc funding\.$/)).not.toHaveTextContent("lệnh");
    expect(screen.getAllByText("≥ 2 lệnh")).toHaveLength(3);
    expect(screen.getByText(/≥ 2 lệnh, 1 ngày lãi, 2 ngày lỗ/)).toBeInTheDocument();
    cleanup();
    show([day("2026-12-21", "-11.11", null)]);
    expect(screen.getAllByText("? lệnh")).toHaveLength(4); // ba kỳ và ô của ngày đó
    expect(screen.queryByText(/≥/)).toBeNull();
  });

  it("chưa có gì", () => {
    show([], { warning: "Đang tải" });
    expect(screen.getByText("Tháng này chưa có gì.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Đang tải");
    expect(screen.getByRole("button", { name: "Tháng trước" })).toBeDisabled();
  });

  it("trước 7 giờ sáng Việt Nam vẫn là ngày hôm trước", () => {
    vi.setSystemTime(new Date("2026-12-31T23:30:00Z")); // 6:30 ngày 1/1 giờ Việt Nam
    show();
    expect(screen.getByRole("table", { name: "Tháng 12/2026" })).toBeInTheDocument();
  });
});
