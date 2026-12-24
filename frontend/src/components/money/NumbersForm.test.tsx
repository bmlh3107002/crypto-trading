import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RiskProfile } from "../../api/client";
import openapi from "../../../../contracts/openapi.json?raw";
import vi_ from "../../i18n/vi";
import { MAX, NumbersForm, type Kind } from "./NumbersForm";

afterEach(() => vi.unstubAllGlobals());

const profile = {
  paper_capital: "100.00",
  risk_percent: "15",
  max_leverage: 50,
  daily_loss_percent: "30",
  weekly_loss_percent: "70",
  version: 3,
} as RiskProfile;
const show = (kind: Kind, over: Partial<Parameters<typeof NumbersForm>[0]> = {}) => {
  const refresh = vi.fn(async () => {});
  render(<NumbersForm kind={kind} profile={null} wallet={null} refresh={refresh} {...over} />);
  return refresh;
};
const fill = (...n: string[]) =>
  [/^Vốn/, /^Lỗ mỗi lệnh/, /^Đòn bẩy tối đa/, /^Lỗ tối đa một ngày/, /^Lỗ tối đa một tuần/].forEach((label, i) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value: n[i] } }),
  );
const form = () => screen.getByRole("form", { name: "Năm số của bạn" });

it.each([
  ["SaveDemo", "bot"],
  ["SaveRisk", "real"],
])("giới hạn trên màn hình đúng bằng của máy chủ: %s", (schema) => {
  const p = JSON.parse(openapi).components.schemas[schema].properties as Record<string, { maximum?: number; anyOf?: { maximum?: number }[] }>;
  const max = (k: string) => p[k]!.maximum ?? p[k]!.anyOf?.find((x) => x.maximum !== undefined)?.maximum;
  expect([max("paper_capital"), max("risk_percent"), max("max_leverage"), max("daily_loss_percent"), max("weekly_loss_percent")]).toEqual([
    MAX.capital, MAX.risk, MAX.leverage, MAX.day, MAX.week,
  ]);
});

it("đã có số thì chỉ hiện số; bấm Sửa mới ra ô nhập, bỏ thay đổi thì về số cũ", () => {
  show("real", { profile });
  expect(screen.queryByRole("textbox")).toBeNull();
  for (const x of ["100,00 USDT", "15 %", "x50", "30 %", "70 %"]) expect(screen.getByText(x)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
  expect(screen.getByLabelText(/^Lỗ mỗi lệnh/)).toHaveValue("15");
  expect(screen.getByRole("button", { name: "Lưu" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/^Lỗ mỗi lệnh/), { target: { value: "2" } });
  expect(screen.getByRole("button", { name: "Lưu" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Bỏ thay đổi" }));
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByText("15 %")).toBeInTheDocument();
});

describe("tiền thật: bot chỉ nhắc, không hứa dừng hay thu nhỏ (DEC-87)", () => {
  it("vượt 2 % và x30 vẫn lưu được", () => {
    show("real");
    fill("100", "15", "125", "30", "70");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Lưu" })).toBeEnabled();
    expect(form()).toHaveTextContent("Thua 3 lệnh liên tiếp trong ngày là chạm mức ngày. Bot chỉ nhắc");
    expect(form()).toHaveTextContent("Đây là tiền thật. Nếu thua 5 lệnh liên tiếp ở mức này thì vốn còn khoảng 44,37 USDT");
  });

  it("mức ngày nhỏ hơn mức mỗi lệnh: lệnh không bị thu nhỏ, thua là mất đủ 15 %", () => {
    show("real");
    fill("100", "15", "50", "5", "20");
    expect(form()).toHaveTextContent("thua 1 lệnh là đã vượt mức ngày. Bot chỉ nhắc, không thu nhỏ lệnh");
    expect(form()).toHaveTextContent("vốn còn khoảng 44,37 USDT"); // tính theo 15 %, không phải 5 %
    expect(form()).toHaveTextContent("Thua 1 lệnh trong ngày là chạm mức ngày");
  });

  it("ví ít hơn vốn: nói bot tính theo ví", () => {
    show("real", { wallet: 98.6 });
    fill("100", "2", "30", "5", "10");
    expect(form()).toHaveTextContent("Ví Futures chỉ có 98,60 USDT, ít hơn vốn bạn nhập. Bot sẽ tính lệnh theo số dư ví.");
  });

  it("không câu nào của tiền thật nói bot sẽ dừng hoặc tự vào lệnh", () => {
    const lines: string[] = [];
    const walk = (x: unknown) => (typeof x === "string" ? lines.push(x) : Object.values(x as object).forEach(walk));
    walk(vi_.numbers.real);
    expect(lines.length).toBeGreaterThan(18);
    for (const x of lines) expect(x).not.toMatch(/bot dừng|Mở lại|tiền giả bạn|ví demo|(?<!bot chưa )tự vào/i);
  });

  it("lưu vào hồ sơ tiền thật, không đụng tiền giả; hỏi mật khẩu trước", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, body: JSON.parse(String(init!.body)) });
        return new Response("{}");
      }),
    );
    const refresh = show("real", { profile });
    fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
    fireEvent.change(screen.getByLabelText(/^Đòn bẩy tối đa/), { target: { value: "75" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    expect(box).toHaveTextContent("Lưu năm số cho tiền thật?");
    expect(box).toHaveTextContent("x50 → x75");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "bi-mat" } });
    await act(async () => fireEvent.click(within(box).getByRole("button", { name: "Lưu" })));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/reauth", "/api/risk"]);
    expect(calls[1]!.body).toEqual({
      after: 3,
      paper_capital: "100",
      risk_percent: "15",
      max_leverage: 75,
      daily_loss_percent: "30",
      weekly_loss_percent: "70",
    });
    expect(refresh).toHaveBeenCalled();
  });
});

it("lời nhắc đổi đúng ở ngưỡng: từ 10 % mỗi lệnh; ví vừa bằng vốn thì không nhắc", () => {
  show("real", { wallet: 100 });
  fill("100", "10", "50", "20", "40");
  expect(form()).toHaveTextContent("Nếu thua 5 lệnh liên tiếp");
  expect(form()).not.toHaveTextContent("Ví Futures chỉ có");
  fill("100", "9.99", "50", "20", "40");
  expect(form()).not.toHaveTextContent("Nếu thua 5 lệnh liên tiếp");
});

it("mức ngày và tuần cùng nhỏ hơn mức mỗi lệnh: nói theo mức ngày", () => {
  show("real");
  fill("100", "15", "50", "5", "5");
  expect(form()).toHaveTextContent("thua 1 lệnh là đã vượt mức ngày");
  expect(form()).not.toHaveTextContent("đã vượt mức tuần");
});

describe("lưu không trót lọt", () => {
  const save = async (reply: (url: string) => Response, view: () => void = () => {}) => {
    const sent: Record<string, unknown>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (!url.endsWith("/reauth")) sent.push(JSON.parse(String(init!.body)));
        return reply(url);
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
    fireEvent.change(screen.getByLabelText(/^Lỗ mỗi lệnh/), { target: { value: "20" } });
    view();
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    const box = screen.getByRole("dialog");
    fireEvent.change(within(box).getByLabelText(/Mật khẩu/), { target: { value: "bi-mat" } });
    await act(async () => fireEvent.click(within(box).getByRole("button", { name: "Lưu" })));
    return sent;
  };

  it("nơi khác vừa lưu bản mới trong lúc đang sửa: gửi phiên bản lúc bắt đầu sửa để máy chủ từ chối", async () => {
    const refresh = vi.fn(async () => {});
    const ui = (p: RiskProfile) => <NumbersForm kind="real" profile={p} wallet={null} refresh={refresh} />;
    const { rerender } = render(ui(profile));
    const sent = await save(
      (url) => new Response("{}", { status: url.endsWith("/reauth") ? 200 : 409 }),
      () => rerender(ui({ ...profile, risk_percent: "2", version: 4 })),
    );
    expect(sent[0]!.after).toBe(3);
    // Bỏ bản đang sửa, hiện số mới nhất.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("2 %")).toBeInTheDocument();
  });

  it("sai mật khẩu: giữ số đang sửa, xóa mật khẩu đã gõ, chưa gửi số nào", async () => {
    show("real", { profile });
    const sent = await save(() => new Response("{}", { status: 401 }));
    const box = screen.getByRole("dialog");
    expect(box).toHaveTextContent("Sai mật khẩu");
    expect(box).toHaveTextContent("15 % → 20 %");
    expect(within(box).getByLabelText(/Mật khẩu/)).toHaveValue("");
    expect(sent).toEqual([]);
  });
});
