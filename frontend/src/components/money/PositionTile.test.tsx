import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ExitOrder, OpenTrade } from "../../api/client";
import { fromBot, PositionTile, type Position } from "./PositionTile";

const stop = (over: Partial<ExitOrder> = {}): ExitOrder => ({
  kind: "STOP",
  trigger: "2050",
  limit: null,
  qty: "0.5",
  closes_all: false,
  counted: true,
  notes: [],
  ...over,
});
/** Số bịa, chọn cho dễ tính. */
const show = (over: Partial<Position> = {}, tag?: string) =>
  render(
    <PositionTile
      tag={tag}
      position={{
        symbol: "SOLUSDT",
        side: "SHORT",
        qty: "0.5",
        entry: "2008.25",
        mark: "1959.5203",
        liquidation: "2190.5059",
        leverage: 10,
        isolated: true,
        margin: "100.41",
        margin_asset: "USDT",
        unrealized: "24.36",
        protection: "FULL",
        covered: "0.5",
        exits: [stop({ notes: ["PRICE_PROTECT"] })],
        other_orders: 0,
        ...over,
      }}
    />,
  );
const cell = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling;
const bars = () => [...screen.getByTestId("ruler").querySelectorAll(".ruler__bar")].map((x) => x.className.split("--")[1]);

describe("ô vị thế (MAN-03)", () => {
  it("đủ số, giá dài làm tròn cho gọn, ghi chú của SL nằm cạnh tình trạng SL", () => {
    show();
    expect(screen.getByRole("heading", { name: "SOLUSDT Bán" })).toBeInTheDocument();
    expect(screen.getByText("x10 riêng")).toBeInTheDocument();
    expect(cell("Đang chạy")).toHaveTextContent(/^1\.959,52$/);
    expect(cell("Giá vào")).toHaveTextContent(/^2\.008,25$/);
    expect(cell("SL")).toHaveTextContent(/^2\.050$/);
    expect(cell("Thanh lý")).toHaveTextContent(/^2\.190,51$/);
    expect(cell("Khối lượng")).toHaveTextContent(/^0,5$/);
    expect(cell("Ký quỹ")).toHaveTextContent(/^100,41 USDT$/);
    expect(screen.getByText(/\+24,36/)).toHaveClass("tone-profit");
    expect(screen.getByText(/che hết khối lượng/)).toHaveTextContent(/bảo vệ giá/);
    expect(bars()).toEqual(["covered"]);
    for (const role of ["alert", "status", "list"]) expect(screen.queryByRole(role)).toBeNull();
  });

  it("không có SL: ô SL ghi rõ, dải dưới là lời báo, thước tô đỏ", () => {
    show({ protection: "NONE", covered: "0", exits: [] });
    expect(cell("SL")).toHaveTextContent("Không có");
    expect(screen.getByRole("alert")).toHaveTextContent(/Không có SL trên sàn/);
    expect(bars()).toEqual(["open"]);
  });

  it("SL không có tác dụng: vẫn là không có SL, và nói vì sao", () => {
    show({
      protection: "NONE",
      covered: "0",
      exits: [stop({ trigger: "2250", counted: false, notes: ["AFTER_LIQUIDATION"] })],
    });
    expect(cell("SL")).toHaveTextContent("Không có");
    expect(screen.getByRole("listitem")).toHaveTextContent(/giá chạm 2\.250 .*giá thanh lý tới trước/);
    expect(bars()).toEqual(["open"]);
  });

  it("nhiều SL: ô SL ghi số mức, từng mức kể bên dưới", () => {
    show({ exits: [stop({ qty: "0.2" }), stop({ trigger: "2060.125", qty: "0.3" })] });
    expect(cell("SL")).toHaveTextContent("2 mức");
    expect(screen.getAllByRole("listitem").map((x) => x.textContent)).toEqual([
      "SL: giá chạm 2.050 thì đóng 0,2",
      "SL: giá chạm 2.060,125 thì đóng 0,3",
    ]);
  });

  it("có thêm lệnh chốt lời: chỉ kể lệnh chốt lời, không kể lại SL", () => {
    show({ exits: [stop(), stop({ kind: "TAKE_PROFIT", trigger: "1800", counted: false })] });
    expect(cell("SL")).toHaveTextContent("2.050");
    expect(screen.getAllByRole("listitem").map((x) => x.textContent)).toEqual([
      "Chốt lời: giá chạm 1.800 thì đóng 0,5",
    ]);
  });

  it("ký quỹ chung và thiếu SL: đủ cả hai lời báo", () => {
    show({ isolated: false, margin: null, liquidation: null, protection: "NONE", covered: "0", exits: [] });
    expect(screen.getByText("x10 chung")).toBeInTheDocument();
    expect(cell("Ký quỹ")).toHaveTextContent("Chung cả ví");
    expect(cell("Thanh lý")).toHaveTextContent("Sàn không nêu");
    expect(screen.getByRole("status")).toHaveTextContent(/mất cả số dư ví/);
    expect(screen.getByRole("alert")).toHaveTextContent(/Không có SL trên sàn/);
  });

  it("nhãn ai đánh, và giờ vào chỉ có ở lệnh của bot", () => {
    show({}, "Bạn tự đánh");
    expect(screen.getByText("Bạn tự đánh")).toHaveClass("badge--info");
    for (const label of ["Vào lúc", "Tự đóng lúc"]) expect(screen.queryByText(label)).toBeNull();
  });
});

describe("lệnh của bot vẽ cùng một ô (DEC-86)", () => {
  const bot = (over: Partial<OpenTrade> = {}) =>
    render(
      <PositionTile
        position={fromBot({
          trade_id: "a".repeat(40),
          source: "drill-1",
          symbol: "ETHUSDT",
          side: "LONG",
          qty: "0.015",
          leverage: 10,
          sent_at: "2026-12-24T09:00:00Z",
          first_stop: "1540",
          stop: "1542.2",
          exit_at: "2026-12-24T09:30:00Z",
          closed_at: null,
          entry: "1550.1",
          exit: null,
          result: null,
          fee: null,
          funding: null,
          reason: null,
          filled: true,
          protected: true,
          closing: null,
          mark: "1551.25",
          liquidation: "1402.5",
          margin: "2.33",
          unrealized: "0.42",
          ...over,
        })}
      />,
    );

  it("đủ số, SL đang có chứ không phải SL lúc vào", () => {
    bot();
    expect(screen.getByRole("heading", { name: "ETHUSDT Mua" })).toBeInTheDocument();
    expect(cell("SL")).toHaveTextContent(/^1\.542,2$/);
    expect(cell("Thanh lý")).toHaveTextContent(/^1\.402,5$/);
    expect(cell("Vào lúc")).not.toHaveTextContent("—");
    expect(cell("Tự đóng lúc")).not.toHaveTextContent("—");
    expect(screen.getByText(/che hết khối lượng/)).toBeInTheDocument();
    expect(bars()).toEqual(["covered"]);
    for (const role of ["alert", "status"]) expect(screen.queryByRole(role)).toBeNull();
  });

  it("chưa thấy SL trên sàn: báo đỏ, không vẽ SL dự định như đã có", () => {
    bot({ protected: false });
    expect(screen.getByRole("alert")).toHaveTextContent("Chưa thấy SL trên sàn, bot đang đặt.");
    expect(cell("SL")).toHaveTextContent("Không có");
    expect(bars()).toEqual(["open"]);
    const x = { qty: "0.015", stop: "1542.2", protected: false, filled: true } as OpenTrade;
    expect(fromBot(x)).toMatchObject({ protection: "NONE", covered: "0", exits: [], phase: "PLACING" });
    expect(fromBot({ ...x, protected: true })).toMatchObject({ protection: "FULL", covered: "0.015", phase: undefined });
  });

  it("đang đợi khớp: chưa có vị thế nên không báo thiếu SL", () => {
    bot({ filled: false, protected: false, entry: null, mark: null, liquidation: null, margin: null, unrealized: null });
    expect(screen.getByRole("status")).toHaveTextContent("Lệnh vào đang đợi sàn khớp.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("ruler")).toBeNull();
    for (const label of ["Đang chạy", "Giá vào", "SL", "Ký quỹ"]) expect(cell(label)).toHaveTextContent(/^—$/);
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|0,00/);
  });

  it("đang đóng: nói đang đóng; SL còn trên sàn thì vẫn nói còn", () => {
    const r = bot({ closing: "EXEC_HALT" });
    expect(screen.getByRole("status")).toHaveTextContent("Đang đóng lệnh.");
    expect(screen.getByText(/che hết khối lượng/)).toBeInTheDocument();
    r.unmount();
    bot({ closing: "EXEC_NO_STOP", protected: false });
    expect(screen.getByRole("status")).toHaveTextContent("Đang đóng lệnh.");
    expect(screen.getByRole("alert")).toHaveTextContent("Không có SL trên sàn");
  });
});
