import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Review, ReviewTrade, ReviewView } from "../../api/client";
import openapi from "../../../../contracts/openapi.json?raw";
import entries from "../../../../backend/src/crypto_trading/account/entries.py?raw";
import check from "../../../../backend/src/crypto_trading/risk/check.py?raw";
import gate from "../../../../backend/src/crypto_trading/safety/entry_gate.py?raw";
import vi_ from "../../i18n/vi";
import { formatShort, formatTime } from "../../lib/format";
import { PAGE } from "./ClosedList";
import { ClosedTrades } from "./ClosedTrades";

const OPENED = "2026-12-23T16:29:24Z";
const CLOSED = "2026-12-23T16:31:35Z";
beforeEach(() => void vi.useFakeTimers({ shouldAdvanceTime: true }));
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

async function show(v: ReviewView | Response | Error) {
  const urls: string[] = [];
  const answer = { now: v };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(url);
      if (answer.now instanceof Error) throw answer.now;
      return answer.now instanceof Response ? answer.now.clone() : new Response(JSON.stringify(answer.now));
    }),
  );
  render(<ClosedTrades />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(50);
  });
  return { urls, answer };
}
const ok = (over: Partial<Review> = {}): ReviewView => ({ status: "OK", env: "MAINNET", review: review(over) });
const TITLE = vi_.review.summary;
const summary = () => document.querySelector<HTMLElement>(`section[aria-label="${TITLE}"]`)!;
const rows = () => within(document.querySelector<HTMLElement>(".trade-list")!).getAllByRole("listitem").filter((x) => x.className === "trade-row");

describe("tổng kết", () => {
  it("gập lại sẵn, danh sách lệnh nằm trước", async () => {
    await show(ok());
    const more = summary().closest("details")!;
    expect(more.open).toBe(false);
    expect(rows()[0].compareDocumentPosition(more)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("chưa có lệnh nào: nói vậy, không hiện số 0 như một kết quả", async () => {
    await show(ok({ closed: 0, wins: 0, losses: 0, result: "0", fees: "0", booked: "0", judged: 0, trades: [] }));
    expect(screen.getByText("Không có lệnh nào đóng trong khoảng này.")).toBeVisible();
    expect(summary()).toBeNull();
    expect(document.body.textContent).not.toMatch(/0 lệnh|0,00/);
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
    const s = document.body;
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

  it("lãi xanh, lỗ đỏ, hòa thì không màu", async () => {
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
    answer.now = ok({
      result: "3",
      rules: [{ code: "NO_STOP", trades: 2, result: "4" }],
      trades: [trade({ side: "SHORT", result: "5" })],
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(tones()).toEqual(["badge badge--profit", "tone-profit", "trade-row__pnl tone-profit", "badge badge--loss"]);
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
    const card = document.querySelector<HTMLElement>('section[aria-label="Luật bị vướng lúc vào"]')!;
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

  it("lệnh đang mở không nằm ở đây: khối Vị thế đang mở đã có", async () => {
    await show(ok({ trades: [trade({ symbol: "BTCUSDT", closed_at: null, exit: null }), trade({ funding: "-0.2" })] }));
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toHaveTextContent("Funding-0,20 USDT");
    expect(document.body.textContent).not.toContain("BTCUSDT");
  });

  it.each([
    ["còn lần khớp chưa lấy được chi tiết", { missing: 21 }],
    ["chưa đọc xong lần đầu", { read_at: null }],
  ])("%s: không nói là không có lệnh nào", async (_, over) => {
    await show(ok({ closed: 0, trades: [], ...over }));
    expect(document.body).toHaveTextContent("Chưa có lệnh nào lấy đủ chi tiết");
    expect(document.body).not.toHaveTextContent("Không có lệnh nào đóng");
  });

  it("nhiều lệnh thì hiện từng phần, câu nói về lệnh cũ hơn chỉ hiện khi đã hết", async () => {
    await show(ok({ closed: 25, more: 5, trades: Array.from({ length: PAGE + 3 }, () => trade()) }));
    expect(rows()).toHaveLength(PAGE);
    expect(screen.queryByText(/Còn 5 lệnh cũ hơn/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Hiện thêm 3 lệnh" }));
    expect(rows()).toHaveLength(PAGE + 3);
    expect(screen.queryByRole("button", { name: /Hiện thêm/ })).toBeNull();
    expect(screen.getByText(/Còn 5 lệnh cũ hơn/)).toBeVisible();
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
    expect(summary()).toBeNull();
    expect(document.querySelector(".trade-list")).toBeNull();
    expect(screen.getByText("Không tải được lệnh đã đóng")).toBeVisible();
  });

  it.each([
    ["OFF", "chưa có khóa dùng được"],
    ["BAD_CONFIG", "chưa có khóa dùng được"],
    ["KEY_UNSAFE", "chưa có khóa dùng được"],
    ["UNREADABLE", "Chưa đọc được lịch sử lệnh"],
    ["PENDING", "Chưa đọc được lịch sử lệnh"],
  ] as const)("chưa có lịch sử (%s): nói rõ, không nói là không có lệnh", async (status, said) => {
    await show({ status, env: null, review: null });
    expect(document.body).toHaveTextContent(said);
    expect(document.body).not.toHaveTextContent("Không có lệnh nào");
  });

  it("không tải được: không có số nào", async () => {
    await show(new Response("{}", { status: 503 }));
    expect(screen.getByText("Không tải được lệnh đã đóng")).toBeVisible();
    expect(summary()).toBeNull();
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
