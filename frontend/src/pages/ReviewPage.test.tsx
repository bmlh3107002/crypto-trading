import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CalendarView, Review, ReviewTrade, ReviewView } from "../api/client";
import openapi from "../../../contracts/openapi.json?raw";
import entries from "../../../backend/src/crypto_trading/account/entries.py?raw";
import check from "../../../backend/src/crypto_trading/risk/check.py?raw";
import gate from "../../../backend/src/crypto_trading/safety/entry_gate.py?raw";
import vi_ from "../i18n/vi";
import { formatShort, formatTime } from "../lib/format";
import { ReviewPage } from "./ReviewPage";

const OPENED = "2026-12-23T16:29:24Z";
const CLOSED = "2026-12-23T16:31:35Z";
beforeEach(() => {
  calendar.now = NO_DAYS;
  vi.useFakeTimers({ shouldAdvanceTime: true });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const trade = (over: Partial<ReviewTrade> = {}): ReviewTrade => ({
  symbol: "ETHUSDT",
  side: "LONG",
  opened_at: OPENED,
  closed_at: CLOSED,
  qty: "0.364",
  entry: "1550.5",
  exit: "1500.25",
  result: "-18.9012",
  fees: "-0.5553",
  funding: "0",
  unpriced: false,
  stops: [],
  rules: { broken: [], unknown: [], settled: true, share: "1.90" },
  ...over,
});
const review = (over: Partial<Review> = {}): Review => ({
  env: "MAINNET",
  days: 30,
  start: "2026-11-25T00:00:00Z",
  read_at: "2026-12-24T03:00:00Z",
  closed: 1,
  wins: 0,
  losses: 1,
  result: "-18.9012",
  fees: "-0.5553",
  funding: "0",
  enough: false,
  need: 30,
  booked: "-18.9012",
  slips: null,
  assumed_slip: "0.100",
  judged: 1,
  broke: 0,
  rules: [],
  trades: [trade()],
  more: 0,
  partial: 0,
  missing: 0,
  odd: [],
  ...over,
});

const NO_DAYS: CalendarView = { status: "PENDING", env: null, since: null, read_at: null, days: [] };
const calendar = { now: NO_DAYS };

async function show(v: ReviewView | Response | Error) {
  const urls: string[] = [];
  const answer = { now: v };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url === "/api/account/calendar") return new Response(JSON.stringify(calendar.now));
      urls.push(url);
      if (answer.now instanceof Error) throw answer.now;
      return answer.now instanceof Response ? answer.now.clone() : new Response(JSON.stringify(answer.now));
    }),
  );
  render(<ReviewPage />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(50);
  });
  return { urls, answer };
}
const ok = (over: Partial<Review> = {}): ReviewView => ({ status: "OK", env: "MAINNET", review: review(over) });
const summary = () => screen.getByRole("heading", { name: "Tổng kết" }).closest("section")!;
const rows = () => within(document.querySelector<HTMLElement>(".trade-list")!).getAllByRole("listitem").filter((x) => x.className === "trade-row");

describe("tổng kết", () => {
  it("chưa có lệnh nào: nói vậy, không hiện số 0 như một kết quả", async () => {
    await show(ok({ closed: 0, wins: 0, losses: 0, result: "0", fees: "0", booked: "0", judged: 0, trades: [] }));
    expect(screen.getByText("Không có lệnh nào trong khoảng này.")).toBeVisible();
    expect(summary()).toHaveTextContent("Đã đóng0 lệnh");
    expect(summary()).not.toHaveTextContent("Lãi lỗ0");
    expect(screen.queryByText(/chưa đủ để kết luận/)).toBeNull();
  });

  it("ít lệnh: chưa đủ để kết luận; đủ 30 thì thôi", async () => {
    const { answer } = await show(ok());
    expect(summary()).toHaveTextContent("Mới có 1 lệnh đã đóng, chưa đủ để kết luận");
    expect(summary()).toHaveTextContent("ít nhất 30 lệnh");
    answer.now = ok({ closed: 30, enough: true });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(screen.queryByText(/chưa đủ để kết luận/)).toBeNull();
  });

  it("đủ các số", async () => {
    await show(
      ok({
        closed: 40,
        wins: 22,
        losses: 17,
        enough: true,
        result: "-12.345",
        fees: "-9.87",
        funding: "-1.5",
        booked: "-15.345",
        judged: 38,
        broke: 5,
        slips: { count: 6, mean: "0.1534", worst: "0.61", over: 2 },
      }),
    );
    const s = summary();
    for (const said of [
      "40 lệnh 22 lãi, 17 lỗ",
      "-12,35 USDT",
      "-9,87 USDT funding -1,50 USDT",
      "0,153 % trung bình 6 lần chạm, tệ nhất 0,610 %. Bot đang tính 0,100 %, có 2 lần tệ hơn",
      "5 / 38 lệnh 2 lệnh không rõ",
      "Sổ lãi lỗ cùng khoảng thời gian: -15,35 USDT. Lệch 3,00 USDT",
    ])
      expect(s).toHaveTextContent(said);
    expect(s).toHaveTextContent("Tài khoản thật");
  });

  it("không có tỉ lệ thắng hay dự báo nào", async () => {
    await show(ok({ closed: 40, wins: 22, losses: 18, enough: true }));
    expect(document.body.textContent).not.toMatch(/tỉ lệ thắng|xác suất|khả năng thắng|\b55\b/i);
  });

  it("chưa có SL nào chạm thì không ghi trượt giá bằng 0", async () => {
    await show(ok());
    expect(summary()).toHaveTextContent("SL khớp lệch— chưa có SL nào chạm");
  });

  it("khớp sổ lãi lỗ thì không nói lệch", async () => {
    await show(ok());
    expect(summary()).not.toHaveTextContent("Lệch");
  });

  it("còn thiếu thì nói thiếu gì", async () => {
    await show(ok({ read_at: null, missing: 3, partial: 2, odd: ["ETHUSDT", "XRPUSDT"] }));
    const s = summary();
    expect(s).toHaveTextContent("Bot đang tải lịch sử từ Binance");
    expect(s).toHaveTextContent("3 lần khớp có trong sổ lãi lỗ nhưng bot chưa lấy được");
    expect(s).toHaveTextContent("2 lệnh thiếu lần khớp nên không tính vào đâu cả");
    expect(s).toHaveTextContent("ETHUSDT, XRPUSDT: khối lượng đang giữ khác");
  });

  it.each([
    [{ missing: 3 }, "3 lần khớp"],
    [{ partial: 2 }, "2 lệnh thiếu"],
    [{ odd: ["ETHUSDT"] }, "ETHUSDT: khối lượng"],
  ])("thiếu một thứ thì chỉ nói thứ đó (%#)", async (over, said) => {
    await show(ok(over));
    const banner = screen.getByText(/Thống kê này còn thiếu/);
    expect(banner).toHaveTextContent(said);
    expect(banner.querySelectorAll("div")).toHaveLength(1);
  });

  it("lãi xanh, lỗ đỏ, hòa thì không màu; tiền thật và tiền thử khác màu", async () => {
    const { answer } = await show(
      ok({ closed: 8, broke: 3, rules: [{ code: "NO_STOP", trades: 2, result: "-21.5" }] }),
    );
    const tones = () => [
      within(summary()).getAllByText(/USDT$/)[0].className,
      document.querySelector(".rule-list strong")!.className,
      document.querySelector(".trade-row__pnl")!.className,
      within(rows()[0]).getByText(/^(Mua|Bán)$/).className,
    ];
    expect(tones()).toEqual(["badge badge--loss", "tone-loss", "trade-row__pnl tone-loss", "badge badge--profit"]);
    expect(document.querySelector(".rule-list")).toHaveTextContent("2 lệnh");
    expect(screen.getByText("Tài khoản thật")).toHaveClass("badge--info");
    answer.now = ok({
      env: "TESTNET",
      result: "3",
      rules: [{ code: "NO_STOP", trades: 2, result: "4" }],
      trades: [trade({ side: "SHORT", result: "5" })],
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(tones()).toEqual(["badge badge--profit", "tone-profit", "trade-row__pnl tone-profit", "badge badge--loss"]);
    expect(screen.getByText("Testnet, tiền thử")).toHaveClass("badge--gold");
    answer.now = ok({ result: "0.001" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(within(summary()).getAllByText(/USDT$/)[0].className).not.toMatch(/profit|loss/);
  });

  it("không có gì để nói thì không ghi thừa", async () => {
    await show(ok({ judged: 0, broke: 0 }));
    expect(summary()).not.toHaveTextContent("funding 0");
    expect(summary()).toHaveTextContent("Vướng luật lúc vào— 1 lệnh không rõ");
    expect(summary()).toHaveTextContent(`Lịch sử đọc lúc ${formatTime("2026-12-24T03:00:00Z")}.`);
  });

  it("đủ dữ liệu thì không có lời báo thiếu", async () => {
    await show(ok());
    expect(screen.queryByText(/còn thiếu/)).toBeNull();
    expect(screen.queryByText(/đang tải lịch sử/)).toBeNull();
  });

  it("luật bị vướng: số lệnh và tổng lãi lỗ", async () => {
    await show(ok({ judged: 9, broke: 3, rules: [{ code: "NO_STOP", trades: 3, result: "-21.5" }] }));
    const card = screen.getByRole("heading", { name: "Luật bị vướng lúc vào" }).closest("section")!;
    expect(card).toHaveTextContent("Sau 1 phút vẫn chưa có SL che hết3 lệnh-21,50 USDT");
    expect(card).toHaveTextContent("trên 9 lệnh");
    expect(card).toHaveTextContent("không có nghĩa là do luật");
  });
});

describe("từng lệnh", () => {
  it("đủ số và không vướng luật", async () => {
    await show(ok());
    const [row] = rows();
    expect(row).toHaveTextContent(`${formatShort(OPENED)} → ${formatShort(CLOSED)}`);
    for (const said of ["ETHUSDT", "-18,90 USDT", "0,364", "1.550,5", "1.500,25", "-0,56 USDT", "Không vướng luật nào"])
      expect(row).toHaveTextContent(said);
    expect(row).not.toHaveTextContent("Funding");
  });

  it("đang mở: chưa có giá ra", async () => {
    await show(ok({ trades: [trade({ closed_at: null, exit: null, funding: "-0.2" })] }));
    const [row] = rows();
    expect(row).toHaveTextContent("Đang mở");
    expect(row).toHaveTextContent("→ nay");
    expect(row).toHaveTextContent("Giá ra—");
    expect(row).toHaveTextContent("Funding-0,20 USDT");
  });

  it("SL khớp lệch: nói xấu hơn hay không", async () => {
    await show(
      ok({
        trades: [
          trade({ stops: [{ trigger: "46818", price: "46821.1", slip: "0.00662" }] }),
          trade({ side: "SHORT", stops: [{ trigger: "46818", price: "46800", slip: "-0.0384" }] }),
          trade({ stops: [{ trigger: "46818", price: "46818", slip: "0" }] }),
        ],
      }),
    );
    const [a, b, c] = rows();
    expect(a).toHaveTextContent("SL đặt 46.818, khớp 46.821,1: xấu hơn 0,007 %.");
    expect(b).toHaveTextContent("SL đặt 46.818, khớp 46.800: tốt hơn 0,038 %.");
    expect(c).toHaveTextContent("SL đặt 46.818, khớp đúng giá đó.");
  });

  it("vướng luật, chưa kiểm được, không thấy, đóng quá nhanh: bốn cách nói khác nhau", async () => {
    const rules = { broken: [], unknown: [], settled: true, share: null };
    await show(
      ok({
        trades: [
          trade({ rules: { ...rules, broken: ["NO_STOP", "CALENDAR_HIGH"], unknown: ["LEDGER"] } }),
          trade({ rules: { ...rules, unknown: ["FED_NEWS_UNKNOWN", "RISK"] } }),
          trade({ rules: null }),
          trade({ rules: { ...rules, settled: false } }),
        ],
      }),
    );
    const [a, b, c, d] = rows();
    expect(a).toHaveTextContent("Sau 1 phút vẫn chưa có SL che hết");
    expect(a).toHaveTextContent("Sát giờ ra tin mạnh");
    expect(a).toHaveTextContent("Lúc đó chưa kiểm được: mức lỗ ngày, tuần.");
    expect(b).toHaveTextContent("Lúc đó chưa kiểm được: tin Fed, lệnh có thể lỗ bao nhiêu.");
    expect(c).toHaveTextContent("Bot không thấy lúc vào lệnh");
    expect(d).toHaveTextContent("Đóng trong phút đầu");
    for (const x of [a, b, c, d]) expect(x).not.toHaveTextContent("Không vướng luật nào");
  });

  it("luật lạ vẫn hiện, kèm mã", async () => {
    await show(ok({ trades: [trade({ rules: { broken: ["NEW_RULE"], unknown: [], settled: true, share: null } })] }));
    expect(rows()[0]).toHaveTextContent("luật khác (NEW_RULE)");
  });

  it("phí bằng đồng khác chưa quy đổi được, và danh sách bị cắt", async () => {
    await show(ok({ more: 12, trades: [trade({ unpriced: true })] }));
    expect(rows()[0]).toHaveTextContent("lãi lỗ này còn thiếu");
    expect(screen.getByText(/Còn 12 lệnh cũ hơn/)).toBeVisible();
  });
});

describe("tải trang", () => {
  it("đổi khoảng thời gian thì hỏi lại đúng khoảng, và không hỏi liên tục", async () => {
    const { urls } = await show(ok());
    expect(urls).toEqual(["/api/account/review?days=30"]);
    fireEvent.click(screen.getByRole("button", { name: "7 ngày" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(urls).toEqual(["/api/account/review?days=30", "/api/account/review?days=7"]);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(urls.slice(2)).toEqual(["/api/account/review?days=7"]);
    expect(screen.getByRole("button", { name: "7 ngày" })).toHaveAttribute("aria-pressed", "true");
  });

  it("đang đổi khoảng thì không giữ số của khoảng cũ trên màn hình", async () => {
    const { answer } = await show(ok());
    answer.now = new TypeError("mất mạng");
    fireEvent.click(screen.getByRole("button", { name: "90 ngày" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(screen.queryByText("Tổng kết")).toBeNull();
    expect(screen.getByText("Không tải được trang này")).toBeVisible();
  });

  it("chưa cài khóa, khóa sai quyền: nói rõ", async () => {
    const { answer } = await show({ status: "OFF", env: null, review: null });
    expect(screen.getByText(/Chưa cài phần xem tài khoản/)).toBeVisible();
    answer.now = { status: "KEY_UNSAFE", env: "MAINNET", review: null };
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Khóa có quyền không được phép");
  });

  it("không tải được: không có số nào", async () => {
    await show(new Response("{}", { status: 503 }));
    expect(screen.getByText("Không tải được trang này")).toBeVisible();
    expect(screen.queryByText("Tổng kết")).toBeNull();
  });

  it("mất kết nối sau đó: giữ số cũ nhưng nói rõ là cũ", async () => {
    const { answer } = await show(ok());
    answer.now = new TypeError("mất mạng");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120_000);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Số dưới đây là của lần đọc trước");
    expect(rows()).toHaveLength(1);
  });
});

it("mã nào máy chủ có thể trả cũng có chữ", () => {
  const reasons = [...gate.matchAll(/^ {4}([A-Z_]+) = "\1"$/gm)].map((m) => m[1]);
  const pick = (name: string) => check.match(new RegExp(`${name} = frozenset\\(\\{([^}]*)\\}`))![1];
  const listed = (text: string) => [...text.matchAll(/BlockReason\.([A-Z_]+)/g)].map((m) => m[1]);
  const [unknown, skipped] = [listed(pick("UNKNOWN")), listed(pick("NOT_FOR_MANUAL"))];
  const own = [...entries.matchAll(/^[A-Z_, ]+ = ("[A-Z_]+"(?:, "[A-Z_]+")+)$/gm)].flatMap((m) =>
    m[1].split(", ").map((x) => x.slice(1, -1)),
  );
  expect(reasons.length).toBeGreaterThan(10);
  expect(own).toHaveLength(9);
  const lacks = ["LEDGER", "RISK"];
  expect(Object.keys(vi_.review.rule).sort()).toEqual(
    [...reasons.filter((r) => !unknown.includes(r) && !skipped.includes(r)), ...own.filter((r) => !lacks.includes(r))].sort(),
  );
  expect(Object.keys(vi_.review.unknown).sort()).toEqual([...unknown, ...lacks].sort());
  expect(openapi).toContain("/api/account/review");
});

describe("bảng lịch lãi lỗ của tài khoản", () => {
  const days = [{ day: new Date().toISOString().slice(0, 10), result: "-1.25", closed: 2, partial: false }];
  const cal = (over: Partial<CalendarView> = {}): CalendarView => ({
    status: "OK",
    env: "MAINNET",
    since: "2026-09-26",
    read_at: CLOSED,
    days,
    ...over,
  });

  it("có số thì hiện, kèm loại tài khoản", async () => {
    calendar.now = cal();
    await show(ok());
    const c = screen.getByRole("heading", { name: "Lãi lỗ theo ngày" }).closest("section")!;
    expect(c).toHaveTextContent("-1,25 USDT");
    expect(c).toHaveTextContent(vi_.account.env.MAINNET);
    expect(within(c).queryByRole("status")).toBeNull();
    expect(c).toHaveTextContent("Bot chỉ có lịch sử từ 26/09");
  });

  it("chưa đọc xong lịch sử thì nói là thiếu", async () => {
    calendar.now = cal({ read_at: null });
    await show(ok());
    expect(screen.getByText(/Lãi lỗ theo ngày/).closest("section")).toHaveTextContent("chưa đủ");
  });

  it("chưa cài khóa hay khóa không an toàn thì không hiện lịch trống", async () => {
    calendar.now = cal({ status: "KEY_UNSAFE", days: [] });
    await show({ status: "KEY_UNSAFE", env: "MAINNET", review: null });
    expect(screen.queryByText("Lãi lỗ theo ngày")).toBeNull();
  });
});
