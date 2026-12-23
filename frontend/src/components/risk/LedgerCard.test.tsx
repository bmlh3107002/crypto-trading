import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { LedgerTrade, RiskBudget } from "../../api/client";
import { formatShort } from "../../lib/format";
import { budget } from "../../test/riskBudget";
import { LedgerCard } from "./LedgerCard";

const base = budget();
const trade = (over: Partial<LedgerTrade>): LedgerTrade => ({
  trade_id: "0".repeat(40),
  symbol: "BTCUSDT",
  side: "LONG",
  risk: "20.00000000",
  opened_at: "2026-12-23T01:00:00Z",
  ended_at: "2026-12-23T02:00:00Z",
  pnl: null,
  released: null,
  ...over,
});
const show = (over: Partial<RiskBudget> = {}, trades: LedgerTrade[] = []) =>
  render(<LedgerCard budget={budget(over)} trades={trades} />);
const cell = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling;

describe("Sổ rủi ro (LED-01, LED-02)", () => {
  it("chưa có lệnh: nói rõ là trống, vẫn hiện các mức", () => {
    show();
    expect(cell("Vốn hiện tại")).toHaveTextContent(/^1\.000,00 USDT$/);
    expect(cell("Lệnh tới được lỗ tối đa")).toHaveTextContent("20,00 USDT Theo mức rủi ro mỗi lệnh");
    expect(cell("Hôm nay")).toHaveTextContent(
      `Chưa lãi, chưa lỗ Lỗ tới 50,00 USDT là dừng. Tính lại từ ${formatShort(base.day.until)}`,
    );
    expect(cell("Tuần này")).toHaveTextContent("Lỗ tới 100,00 USDT là dừng");
    expect(screen.getByText(/Chưa có lệnh nào/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("đang lỗ, gần chạm mức ngày", () => {
    show({
      realized: "-39.6",
      equity: "960.4",
      day: { ...base.day, pnl: "-39.6", left: "10.4" },
      week: { ...base.week, pnl: "12" },
      allowed: "10.4",
      limited_by: "DAY",
      held: "4",
      open_left: "15.208",
    });
    expect(cell("Vốn hiện tại")).toHaveTextContent("960,40 USDT Đã nhập 1.000,00, lãi lỗ đã chốt -39,60 USDT");
    expect(cell("Lệnh tới được lỗ tối đa")).toHaveTextContent("10,40 USDT Thu nhỏ vì gần mức lỗ trong ngày");
    expect(cell("Lệnh đang mở có thể lỗ")).toHaveTextContent("4,00 USDT Còn chỗ cho 15,21 USDT");
    expect(cell("Hôm nay")).toHaveTextContent(/^Lỗ 39,60 USDT/);
    expect(cell("Tuần này")).toHaveTextContent(/^Lãi 12,00 USDT/);
  });

  it.each([
    ["DAY", "2026-12-24T00:00:00Z", /trong ngày/],
    ["WEEK", "2026-12-28T00:00:00Z", /trong tuần/],
  ] as const)("chạm mức %s: nói không vào lệnh tới lúc nào", (by, until, text) => {
    show({ allowed: "0", limited_by: by, lock: { by, until, no_room: false } });
    expect(screen.getByRole("alert")).toHaveTextContent(text);
    expect(screen.getByRole("alert")).toHaveTextContent(formatShort(until));
    expect(cell("Lệnh tới được lỗ tối đa")).toHaveTextContent("0,00 USDT Đang khóa, không vào lệnh mới");
  });

  it("còn chút chỗ nhưng không đủ cho lệnh nhỏ nhất: không nói là đã lỗ tới đúng mức", () => {
    show({ allowed: "0", limited_by: "DAY", lock: { by: "DAY", until: "2026-12-24T00:00:00Z", no_room: true } });
    expect(screen.getByRole("alert")).toHaveTextContent(/lỗ gần tới mức tối đa, phần còn lại không đủ cho lệnh nhỏ nhất.*bấm Mở lại/);
  });

  it("danh sách lệnh: đang mở, lỗ quá dự tính, lãi, không khớp", () => {
    show({}, [
      trade({ trade_id: "1", ended_at: null, symbol: "ETHUSDT", side: "SHORT" }),
      trade({ trade_id: "2", pnl: "-20.00000001" }),
      trade({ trade_id: "3", pnl: "-20.00000000" }),
      trade({ trade_id: "4", pnl: "31.5" }),
      trade({ trade_id: "5", released: "ORDER_REJECTED" }),
    ]);
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(5);
    expect(rows[0]).toHaveTextContent(/ETHUSDTBán.*Đang mởĐang giữ chỗ/);
    expect(rows[1]).toHaveTextContent("Lỗ hơn mức dự tính");
    expect(rows[2]).toHaveTextContent(/-20,00 USDT$/);
    expect(within(rows[3]!).getByText("+31,50 USDT")).toHaveClass("badge--profit");
    expect(rows[4]).toHaveTextContent(/Không khớp$/);
  });
});
