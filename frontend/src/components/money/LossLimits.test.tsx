import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import policy from "../../../../backend/src/crypto_trading/risk/policy.py?raw";
import openapi from "../../../../contracts/openapi.json?raw";
import type { BotView, LedgerView, RiskBudget, RiskProfile } from "../../api/client";
import vi_ from "../../i18n/vi";
import { formatShort, formatTime } from "../../lib/format";
import { lossPeriod, lossView } from "../../test/lossBook";
import { budget } from "../../test/riskBudget";
import { BotLimits, NEAR_PERCENT, RealLimits } from "./LossLimits";

const profile = (day: string, week: string) => ({ daily_loss_percent: day, weekly_loss_percent: week }) as RiskProfile;
const show = (v: LedgerView | null, over: Partial<Parameters<typeof RealLimits>[0]> = {}) =>
  render(<RealLimits ledger={v} stale={false} loading={false} profile={null} {...over} />);
type Name = "Mức lỗ hôm nay" | "Mức lỗ tuần này";
const DAY = "Mức lỗ hôm nay";
const WEEK = "Mức lỗ tuần này";
const part = (name: Name) => within(screen.getByRole("region", { name }));
const cell = (name: Name, label: string) =>
  part(name).getByText(label, { selector: "dt" }).nextElementSibling;
const text = () => document.body.textContent!;

it("hiện đủ số của ngày và tuần", () => {
  show(
    lossView({
      floating: "-3.64",
      day: lossPeriod({ realized: "-12.5", fees: "-1.2", funding: "0.3", used: "16.14", left: "33.866" }),
      week: lossPeriod({ realized: "20", limit: "99", base: "990", left: "99", until: "2026-12-28T00:00:00Z", moved: "-150" }),
    }),
  );
  expect(cell(DAY, "Đã chốt")).toHaveTextContent("Lỗ 12,50 USDT gồm phí -1,20 USDT, funding +0,30 USDT");
  expect(cell(DAY, "Đang treo lỗ")).toHaveTextContent(/^3,64 USDT/);
  expect(cell(DAY, "Mức lỗ")).toHaveTextContent("50,00 USDT 5 % của 1.000,00 USDT");
  // Chỗ còn lại làm tròn xuống: 33,866 không được hiện thành 33,87.
  expect(cell(DAY, "Còn được lỗ")).toHaveTextContent("33,86 USDT đã dùng 32 % mức");
  expect(cell(WEEK, "Đã chốt")).toHaveTextContent(/^Lãi 20,00 USDT\s*$/);
  expect(cell(WEEK, "Mức lỗ")).toHaveTextContent("99,00 USDT 10 % của 990,00 USDT");
  expect(part(WEEK).getByText(/Tiền vào ra trong kỳ: -150,00 USDT\. Không tính là lãi lỗ/)).toBeInTheDocument();
  expect(part(DAY).queryByText(/Tiền vào ra/)).toBeNull();
  expect(part(WEEK).getByText(`tính lại lúc ${formatShort("2026-12-28T00:00:00Z")}`)).toBeInTheDocument();
  expect(text()).toContain(`Lịch sử đọc lúc ${formatTime("2026-12-23T15:58:05Z")}`);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
});

it("chưa có gì: không bịa ra lãi lỗ", () => {
  show(lossView());
  expect(cell(DAY, "Đã chốt")).toHaveTextContent("Chưa lãi, chưa lỗ");
  expect(screen.queryByText("Đang treo lỗ")).toBeNull();
  expect(text()).not.toMatch(/-0|NaN|undefined|limits\./);
});

it("gần chạm, treo lỗ quá mức, đã chạm", () => {
  const near = (over: object) => lossView({ day: lossPeriod(over) });
  let r = show(near({ realized: "-39.99" }));
  expect(screen.queryByRole("status")).toBeNull();
  expect(text()).toMatch(/đã dùng 79 % mức/);
  r.unmount();
  r = show(near({ realized: "-40" }));
  expect(part(DAY).getByRole("status")).toHaveTextContent("Sắp chạm mức lỗ 50,00 USDT.");
  r.unmount();
  r = show(near({ realized: "-20", used: "55", left: "0" }));
  expect(part(DAY).getByRole("status")).toHaveTextContent("mà đóng ở giá này là chạm mức 50,00 USDT");
  r.unmount();
  // Vừa đúng bằng mức cũng là chạm; máy chủ tính "đã chạm" từ chính con số này.
  r = show(near({ realized: "-20", used: "50", left: "0" }));
  expect(part(DAY).getByRole("status")).toHaveTextContent("mà đóng ở giá này là chạm mức 50,00 USDT");
  r.unmount();
  r = show(near({ realized: "-52.2", hit: true }));
  const alert = part(DAY).getByRole("alert");
  expect(alert).toHaveTextContent(`Đã chạm mức lỗ ngày 50,00 USDT bạn đặt. Theo luật của bạn thì không vào lệnh mới trước ${formatShort("2026-12-24T00:00:00Z")}`);
  expect(alert).not.toHaveTextContent("Lúc lỗ nhiều nhất");
  expect(cell(DAY, "Còn được lỗ")).toHaveTextContent(/^0,00 USDT\s*$/);
  r.unmount();
  // Gỡ lại một phần, còn lỗ: vẫn nêu lúc sâu nhất.
  r = show(near({ realized: "-30", worst: "-60", hit: true }));
  expect(part(DAY).getByRole("alert")).toHaveTextContent("Lúc lỗ nhiều nhất là 60,00 USDT.");
  r.unmount();
  // Gỡ lại rồi vẫn là đã chạm.
  show(near({ realized: "20", worst: "-60", hit: true, used: "0" }));
  expect(part(DAY).getByRole("alert")).toHaveTextContent("Lúc lỗ nhiều nhất là 60,00 USDT.");
  expect(cell(DAY, "Đã chốt")).toHaveTextContent("Lãi 20,00 USDT");
});

it("ngưỡng nhắc giống máy chủ", () => {
  expect(policy).toContain(`NEAR_LOSS_PERCENT = Decimal(${NEAR_PERCENT})`);
  // Câu "tạm tính ngày 5 %, tuần 10 %" khi chưa có năm số.
  expect(policy).toContain("DAILY_LOSS_PERCENT = Decimal(5)");
  expect(policy).toContain("WEEKLY_LOSS_PERCENT = Decimal(10)");
});

it("lịch sử còn thiếu: nói rõ thiếu gì, ngay trên các con số", () => {
  show(lossView({ unexplained: "-3.2", unpriced: ["BNB", "FDUSD"], unknown_kinds: ["LOAI_LA"] }));
  const note = screen.getByRole("status");
  expect(note).toHaveTextContent("Số dưới đây có thể còn thiếu");
  expect(note).toHaveTextContent("Số dư đổi thêm -3,20 USDT");
  expect(note).toHaveTextContent("tính bằng BNB, FDUSD chưa quy ra USDT");
  expect(note).toHaveTextContent("LOAI_LA");
  expect(note.compareDocumentPosition(screen.getByRole("region", { name: DAY }))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("chưa có hồ sơ; ví trống", () => {
  const empty = lossPeriod({ base: "0", limit: "0", left: "0" });
  show(lossView({ capital: null, equity: "0", day: empty, week: empty }));
  expect(text()).toContain("Chưa có năm số nên tạm tính ngày 5 %, tuần 10 % của số dư đầu kỳ");
  expect(text()).not.toMatch(/đã dùng|NaN|∞/);
});

it("chưa đọc được thì không hiện số nào", () => {
  let r = show({ status: "PENDING", env: "MAINNET", problem: null, book: null });
  expect(text()).toContain("Đang đọc lịch sử lãi lỗ");
  expect(screen.queryByRole("alert")).toBeNull();
  r.unmount();
  r = show({ status: "UNREADABLE", env: "MAINNET", problem: "TOO_MANY", book: null });
  expect(screen.getByRole("alert")).toHaveTextContent("bot không biết bạn đã lỗ bao nhiêu");
  expect(screen.getByRole("alert")).toHaveTextContent("hơn 5.000 dòng lãi lỗ");
  expect(screen.getByRole("alert")).not.toHaveTextContent("30 cặp");
  r.unmount();
  r = show({ ...lossView(), status: "UNREADABLE", problem: "NETWORK" }); // có lẫn số cũ cũng không hiện
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Không kết nối được tới Binance");
  r.unmount();
  show(null);
  expect(screen.getByRole("alert")).toHaveTextContent("Chưa đọc được lịch sử lãi lỗ");
  expect(screen.queryByRole("region")).toBeNull();
});

it("số đã cũ thì không hiện; đang tải lần đầu thì chưa nói gì", () => {
  let r = show(lossView(), { stale: true });
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Chưa đọc được lịch sử lãi lỗ");
  r.unmount();
  r = show({ ...lossView(), status: "PENDING", book: null }, { stale: true });
  expect(screen.getByRole("alert")).toHaveTextContent("Chưa đọc được lịch sử lãi lỗ");
  r.unmount();
  r = show(null, { loading: true });
  expect(document.body.textContent).toBe("");
});

it("mức lỗ theo số người dùng đặt; nâng số thì nói rõ áp dụng từ kỳ sau", () => {
  const b = lossView({
    day: lossPeriod({ limit: "150", percent: "15", realized: "-30" }),
    week: lossPeriod({ limit: "150", percent: "15" }),
  });
  const r = show(b, { profile: profile("30", "15") });
  expect(cell(DAY, "Mức lỗ")).toHaveTextContent("150,00 USDT 15 % của 1.000,00 USDT");
  expect(part(DAY).getByText("Hôm nay đã có lệnh nên vẫn tính theo số cũ. Mức 30 % áp dụng từ ngày mai.")).toBeInTheDocument();
  expect(part(WEEK).queryByText(/tính theo số cũ/)).toBeNull();
  r.unmount();
  // Hạ số thì siết ngay, không có gì phải nói thêm.
  show(b, { profile: profile("10", "70") });
  expect(part(DAY).queryByText(/tính theo số cũ/)).toBeNull();
  expect(part(WEEK).getByText(/Mức 70 % áp dụng từ tuần sau/)).toBeInTheDocument();
});

describe("tiền giả (LED-01)", () => {
  const bot = (over: Partial<RiskBudget> = {}, p: BotView["profile"] = null) =>
    render(<BotLimits budget={budget(over)} profile={p} />);
  const period = (over: object) => ({ ...budget().day, ...over });

  it("cùng bốn số như tiền thật, kèm lệnh tới được lỗ bao nhiêu", () => {
    bot({
      equity: "970",
      allowed: "19.4",
      day: period({ pnl: "-30", left: "0.6", limit: "50" }),
      week: { ...budget().week, pnl: "12", left: "100" },
    });
    expect(cell(DAY, "Đã chốt")).toHaveTextContent(/^Lỗ 30,00 USDT\s*$/);
    expect(cell(DAY, "Mức lỗ")).toHaveTextContent("50,00 USDT 5 % của 1.000,00 USDT");
    // Còn 0,60: phần lệnh đang mở có thể lỗ (19,40) cũng đã trừ.
    expect(cell(DAY, "Còn được lỗ")).toHaveTextContent("0,60 USDT đã dùng 98 % mức");
    expect(cell(WEEK, "Đã chốt")).toHaveTextContent("Lãi 12,00 USDT");
    expect(cell(WEEK, "Còn được lỗ")).toHaveTextContent("100,00 USDT đã dùng 0 % mức");
    expect(text()).toContain("Vốn hiện tại 970,00 USDT, lệnh tới được lỗ tối đa 19,40 USDT.");
    expect(text()).toContain("Không gồm lệnh tập.");
  });

  it("phần còn lại không bao giờ hiện nhiều hơn mức vì đang lãi", () => {
    bot({ day: period({ pnl: "40", left: "90" }) });
    expect(cell(DAY, "Còn được lỗ")).toHaveTextContent("đã dùng 0 % mức");
  });

  it.each([
    ["DAY", false, DAY, "Đã lỗ tới mức tối đa trong ngày. Bot không vào lệnh mới tới"],
    ["WEEK", false, WEEK, "Đã lỗ tới mức tối đa trong tuần"],
    ["DAY", true, DAY, "Hôm nay đã lỗ gần tới mức tối đa"],
    ["WEEK", true, WEEK, "Tuần này đã lỗ gần tới mức tối đa"],
  ] as const)("khóa %s (no_room %s): báo đúng kỳ, nói tới lúc nào", (by, no_room, name, said) => {
    const until = "2026-12-28T00:00:00Z";
    bot({ allowed: "0", lock: { by, until, no_room } });
    expect(part(name).getByRole("alert")).toHaveTextContent(said);
    expect(part(name).getByRole("alert")).toHaveTextContent(formatShort(until));
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(text()).toContain("Đang khóa, không vào lệnh mới.");
    expect(text()).not.toMatch(/limits\.|\{\{/);
  });

  it("vốn đã hết: không chia cho 0", () => {
    bot({ equity: "0", allowed: "0", day: period({ base: "0", limit: "0", left: "0" }), week: period({ base: "0", limit: "0", left: "0" }) });
    expect(text()).not.toMatch(/NaN|∞|Infinity|đã dùng/);
  });

  it("nâng mức giữa kỳ thì nói rõ", () => {
    bot({}, { daily_loss_percent: "30", weekly_loss_percent: "10" } as BotView["profile"]);
    expect(part(DAY).getByText(/Mức 30 % áp dụng từ ngày mai/)).toBeInTheDocument();
    expect(part(WEEK).queryByText(/tính theo số cũ/)).toBeNull();
  });
});

it("mọi lý do đọc hỏng đều có chữ tiếng Việt", () => {
  const codes = JSON.parse(openapi).components.schemas.ReadProblem.enum as string[];
  expect(Object.keys(vi_.account.problem)).toEqual(expect.arrayContaining(codes));
});

it("không câu nào giống lời khuyên hay lời bảo đảm", () => {
  const all: string[] = [];
  const walk = (x: unknown) => (typeof x === "string" ? all.push(x) : Object.values(x as object).forEach(walk));
  walk(vi_.limits);
  for (const line of all) expect(line).not.toMatch(/nên (vào|mua|bán|đặt|giữ|đóng)|an toàn|yên tâm|gỡ lại|chắc chắn|\bAPI\b|income/i);
});
