import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import policy from "../../../../backend/src/crypto_trading/risk/policy.py?raw";
import openapi from "../../../../contracts/openapi.json?raw";
import type { LedgerView } from "../../api/client";
import vi_ from "../../i18n/vi";
import { formatShort, formatTime } from "../../lib/format";
import { lossPeriod, lossView } from "../../test/lossBook";
import { LossCard, NEAR_PERCENT } from "./LossCard";

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

let answer: LedgerView | null;
async function show(v: LedgerView | null) {
  answer = v;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      expect(url).toBe("/api/account/ledger");
      if (!answer) throw new TypeError("mạng");
      return new Response(JSON.stringify(answer));
    }),
  );
  const r = render(<LossCard />);
  await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
  return r;
}
const part = (name: "Hôm nay" | "Tuần này") => within(screen.getByRole("region", { name }));
const cell = (name: "Hôm nay" | "Tuần này", label: string) =>
  part(name).getByText(label, { selector: "dt" }).nextElementSibling;
const text = () => document.body.textContent!;

it("hiện đủ số của ngày và tuần", async () => {
  await show(
    lossView({
      floating: "-3.64",
      day: lossPeriod({ realized: "-12.5", fees: "-1.2", funding: "0.3", used: "16.14", left: "33.866" }),
      week: lossPeriod({ realized: "20", limit: "99", base: "990", left: "99", until: "2026-12-28T00:00:00Z", moved: "-150" }),
    }),
  );
  expect(cell("Hôm nay", "Đã chốt")).toHaveTextContent("Lỗ 12,50 USDT gồm phí -1,20 USDT, funding +0,30 USDT");
  expect(cell("Hôm nay", "Đang treo lỗ")).toHaveTextContent(/^3,64 USDT/);
  expect(cell("Hôm nay", "Mức lỗ")).toHaveTextContent("50,00 USDT 5% của 1.000,00 USDT");
  // Chỗ còn lại làm tròn xuống: 33,866 không được hiện thành 33,87.
  expect(cell("Hôm nay", "Còn được lỗ")).toHaveTextContent("33,86 USDT đã dùng 32% mức");
  expect(cell("Tuần này", "Đã chốt")).toHaveTextContent(/^Lãi 20,00 USDT\s*$/);
  expect(cell("Tuần này", "Mức lỗ")).toHaveTextContent("99,00 USDT 10% của 990,00 USDT");
  expect(part("Tuần này").getByText(/Tiền vào ra trong kỳ: -150,00 USDT\. Không tính là lãi lỗ/)).toBeInTheDocument();
  expect(part("Hôm nay").queryByText(/Tiền vào ra/)).toBeNull();
  expect(part("Tuần này").getByText(`tính lại lúc ${formatShort("2026-12-28T00:00:00Z")}`)).toBeInTheDocument();
  expect(text()).toContain(`Lịch sử đọc lúc ${formatTime("2026-12-23T15:58:05Z")}`);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
});

it("chưa có gì: không bịa ra lãi lỗ", async () => {
  await show(lossView());
  expect(cell("Hôm nay", "Đã chốt")).toHaveTextContent("Chưa lãi, chưa lỗ");
  expect(screen.queryByText("Đang treo lỗ")).toBeNull();
  expect(text()).not.toMatch(/-0|NaN|undefined|account\.loss/);
});

it("gần chạm, treo lỗ quá mức, đã chạm", async () => {
  const near = (over: object) => lossView({ day: lossPeriod(over) });
  let r = await show(near({ realized: "-39.99" }));
  expect(screen.queryByRole("status")).toBeNull();
  expect(text()).toMatch(/đã dùng 79% mức/);
  r.unmount();
  r = await show(near({ realized: "-40" }));
  expect(part("Hôm nay").getByRole("status")).toHaveTextContent("Sắp chạm mức lỗ 50,00 USDT.");
  r.unmount();
  r = await show(near({ realized: "-20", used: "55", left: "0" }));
  expect(part("Hôm nay").getByRole("status")).toHaveTextContent("mà đóng ở giá này là chạm mức 50,00 USDT");
  r.unmount();
  r = await show(near({ realized: "-52.2", hit: true }));
  const alert = part("Hôm nay").getByRole("alert");
  expect(alert).toHaveTextContent(`Đã chạm mức lỗ ngày 50,00 USDT. Theo luật bạn đặt ra thì không vào lệnh mới trước ${formatShort("2026-12-24T00:00:00Z")}`);
  expect(alert).not.toHaveTextContent("Lúc lỗ nhiều nhất");
  expect(cell("Hôm nay", "Còn được lỗ")).toHaveTextContent(/^0,00 USDT\s*$/);
  r.unmount();
  // Gỡ lại một phần, còn lỗ: vẫn nêu lúc sâu nhất.
  r = await show(near({ realized: "-30", worst: "-60", hit: true }));
  expect(part("Hôm nay").getByRole("alert")).toHaveTextContent("Lúc lỗ nhiều nhất là 60,00 USDT.");
  r.unmount();
  // Gỡ lại rồi vẫn là đã chạm.
  await show(near({ realized: "20", worst: "-60", hit: true, used: "0" }));
  expect(part("Hôm nay").getByRole("alert")).toHaveTextContent("Lúc lỗ nhiều nhất là 60,00 USDT.");
  expect(cell("Hôm nay", "Đã chốt")).toHaveTextContent("Lãi 20,00 USDT");
});

it("ngưỡng nhắc giống máy chủ", () => {
  expect(policy).toContain(`NEAR_LOSS_PERCENT = Decimal(${NEAR_PERCENT})`);
  expect(policy).toContain("DAILY_LOSS_PERCENT = Decimal(5)");
  expect(policy).toContain("WEEKLY_LOSS_PERCENT = Decimal(10)");
});

it("lịch sử còn thiếu: nói rõ thiếu gì, ngay trên các con số", async () => {
  await show(lossView({ unexplained: "-3.2", unpriced: ["BNB", "FDUSD"], unknown_kinds: ["LOAI_LA"] }));
  const note = screen.getByRole("status");
  expect(note).toHaveTextContent("Số dưới đây có thể còn thiếu");
  expect(note).toHaveTextContent("Số dư đổi thêm -3,20 USDT");
  expect(note).toHaveTextContent("tính bằng BNB, FDUSD chưa quy ra USDT");
  expect(note).toHaveTextContent("LOAI_LA");
  expect(note.compareDocumentPosition(screen.getByRole("region", { name: "Hôm nay" }))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("chưa có hồ sơ; ví trống", async () => {
  const empty = lossPeriod({ base: "0", limit: "0", left: "0" });
  await show(lossView({ capital: null, equity: "0", day: empty, week: empty }));
  expect(text()).toContain("Chưa có Hồ sơ rủi ro nên mức lỗ tính trên số dư đầu kỳ");
  expect(text()).not.toMatch(/đã dùng|NaN|∞/);
});

it("chưa đọc được thì không hiện số nào", async () => {
  let r = await show({ status: "PENDING", env: "MAINNET", problem: null, book: null });
  expect(text()).toContain("Đang đọc lịch sử lãi lỗ");
  expect(screen.queryByRole("alert")).toBeNull();
  r.unmount();
  r = await show({ status: "UNREADABLE", env: "MAINNET", problem: "TOO_MANY", book: null });
  expect(screen.getByRole("alert")).toHaveTextContent("bot không biết bạn đã lỗ bao nhiêu");
  expect(screen.getByRole("alert")).toHaveTextContent("hơn 5.000 dòng lãi lỗ");
  expect(screen.getByRole("alert")).not.toHaveTextContent("30 cặp");
  r.unmount();
  r = await show({ ...lossView(), status: "UNREADABLE", problem: "NETWORK" }); // có lẫn số cũ cũng không hiện
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Không kết nối được tới Binance");
  r.unmount();
  await show(null);
  expect(screen.getByRole("alert")).toHaveTextContent("Chưa đọc được lịch sử lãi lỗ");
  expect(screen.queryByRole("region")).toBeNull();
});

it("mất kết nối thì số cũ biến mất", async () => {
  await show(lossView());
  expect(screen.getByRole("region", { name: "Hôm nay" })).toBeInTheDocument();
  answer = null;
  await act(async () => void (await vi.advanceTimersByTimeAsync(30_000)));
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.getByRole("alert")).toBeInTheDocument();
});

it("mọi lý do đọc hỏng đều có chữ tiếng Việt", () => {
  const codes = JSON.parse(openapi).components.schemas.ReadProblem.enum as string[];
  expect(Object.keys(vi_.account.problem)).toEqual(expect.arrayContaining(codes));
});

it("không câu nào giống lời khuyên hay lời bảo đảm", () => {
  const all: string[] = [];
  const walk = (x: unknown) => (typeof x === "string" ? all.push(x) : Object.values(x as object).forEach(walk));
  walk(vi_.account.loss);
  for (const line of all) expect(line).not.toMatch(/nên (vào|mua|bán|đặt|giữ|đóng)|an toàn|yên tâm|gỡ lại|chắc chắn|\bAPI\b|income/i);
});
