import { describe, expect, it } from "vitest";
import type { AccountView, BotView } from "../../api/client";
import { lossPeriod, lossView } from "../../test/lossBook";
import { botFigures, realFigures } from "./figures";

const day = (d: string, result: string | null, partial = false) => ({ day: d, result, closed: 1, partial });
const bot = (over: object = {}) =>
  ({ balance: "5000", read_at: "2026-12-24T09:00:00Z", trade: null, days: [], ...over }) as unknown as BotView;

describe("tiền giả", () => {
  // 21/12/2026 là thứ Hai.
  const days = [day("2026-12-20", "-100"), day("2026-12-21", "-3"), day("2026-12-23", "1.5"), day("2026-12-24", "-0.25")];

  it("ngày đổi lúc 7 giờ sáng Việt Nam (00:00 UTC), tuần từ thứ Hai", () => {
    expect(botFigures(bot({ days }), new Date("2026-12-24T23:59:59Z"))).toMatchObject({ today: -0.25, week: -1.75 });
    expect(botFigures(bot({ days }), new Date("2026-12-25T00:00:00Z"))).toMatchObject({ today: 0, week: -1.75 });
    // Chủ nhật vẫn thuộc tuần trước; 00:00 UTC thứ Hai là tuần mới.
    expect(botFigures(bot({ days }), new Date("2026-12-27T23:59:59Z")).week).toBe(-1.75);
    expect(botFigures(bot({ days }), new Date("2026-12-28T00:00:00Z")).week).toBe(0);
    expect(botFigures(bot({ days }), new Date("2026-12-20T12:00:00Z"))).toMatchObject({ today: -100 });
  });

  it("đang giữ lệnh mà sàn chưa cho lãi lỗ: chưa biết, không phải 0", () => {
    expect(botFigures(bot()).unrealized).toBe(0);
    expect(botFigures(bot({ trade: { unrealized: null } })).unrealized).toBeNull();
    expect(botFigures(bot({ trade: { unrealized: "0.42" } })).unrealized).toBe(0.42);
    expect(botFigures(bot({ read_at: null, balance: null }))).toMatchObject({ unrealized: null, wallet: null });
  });

  it("có lệnh chưa rõ lãi lỗ trong tuần thì ghi còn thiếu", () => {
    const now = new Date("2026-12-24T10:00:00Z");
    expect(botFigures(bot({ days }), now).partial).toBe(false);
    expect(botFigures(bot({ days: [...days, day("2026-12-22", "1", true)] }), now).partial).toBe(true);
    expect(botFigures(bot({ days: [day("2026-12-20", "1", true)] }), now).partial).toBe(false);
  });
});

describe("tiền thật", () => {
  const view = (over: object = {}) => ({ account: { wallet: "1000", unrealized: "-3.64" }, ...over }) as unknown as AccountView;

  it("số của sàn, thiếu phần nào thì phần đó là chưa biết", () => {
    const l = lossView({ day: lossPeriod({ realized: "-12.5" }), week: lossPeriod({ realized: "20" }) });
    expect(realFigures(view(), l)).toEqual({ wallet: 1000, unrealized: -3.64, today: -12.5, week: 20, partial: false });
    expect(realFigures(view(), null)).toEqual({ wallet: 1000, unrealized: -3.64, today: null, week: null, partial: false });
    expect(realFigures(view({ account: null }), l)).toMatchObject({ wallet: null, unrealized: null, today: -12.5 });
    expect(realFigures(null, { ...l, status: "UNREADABLE" })).toEqual({
      wallet: null, unrealized: null, today: null, week: null, partial: false,
    });
  });

  it.each([{ unexplained: "-3" }, { unpriced: ["BNB"] }, { unknown_kinds: ["X"] }])("lịch sử còn thiếu (%o) thì ghi còn thiếu", (over) => {
    expect(realFigures(view(), lossView(over)).partial).toBe(true);
  });
});
