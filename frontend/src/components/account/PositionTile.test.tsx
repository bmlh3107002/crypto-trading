import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AccountPosition, ExitOrder } from "../../api/client";
import { PositionTile } from "./PositionTile";

const stop = (over: Partial<ExitOrder> = {}): ExitOrder => ({
  kind: "STOP",
  trigger: "3750",
  limit: null,
  qty: "0.003",
  closes_all: false,
  counted: true,
  notes: [],
  ...over,
});
/** Lệnh thật của người dùng ngày 24/12/2026. */
const show = (over: Partial<AccountPosition> = {}) =>
  render(
    <PositionTile
      position={{
        symbol: "XAUUSDT",
        side: "SHORT",
        qty: "0.003",
        entry: "3708.39",
        mark: "3639.5203",
        liquidation: "4061.5059",
        leverage: 10,
        isolated: true,
        margin: "1.12",
        margin_asset: "USDT",
        notional: "10.92",
        unrealized: "0.21",
        protection: "FULL",
        covered: "0.003",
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
    expect(screen.getByRole("heading", { name: "XAUUSDT Bán" })).toBeInTheDocument();
    expect(screen.getByText("x10 riêng")).toBeInTheDocument();
    expect(cell("Đang chạy")).toHaveTextContent(/^3\.639,52$/);
    expect(cell("Giá vào")).toHaveTextContent(/^3\.708,39$/);
    expect(cell("SL")).toHaveTextContent(/^3\.750$/);
    expect(cell("Thanh lý")).toHaveTextContent(/^4\.061,51$/);
    expect(cell("Khối lượng")).toHaveTextContent(/^0,003$/);
    expect(cell("Ký quỹ")).toHaveTextContent(/^1,12 USDT$/);
    expect(screen.getByText(/\+0,21/)).toHaveClass("tone-profit");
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
      exits: [stop({ trigger: "4100", counted: false, notes: ["AFTER_LIQUIDATION"] })],
    });
    expect(cell("SL")).toHaveTextContent("Không có");
    expect(screen.getByRole("listitem")).toHaveTextContent(/giá chạm 4\.100 .*giá thanh lý tới trước/);
    expect(bars()).toEqual(["open"]);
  });

  it("nhiều SL: ô SL ghi số mức, từng mức kể bên dưới", () => {
    show({ exits: [stop({ qty: "0.001" }), stop({ trigger: "3760.125", qty: "0.002" })] });
    expect(cell("SL")).toHaveTextContent("2 mức");
    expect(screen.getAllByRole("listitem").map((x) => x.textContent)).toEqual([
      "SL: giá chạm 3.750 thì đóng 0,001",
      "SL: giá chạm 3.760,125 thì đóng 0,002",
    ]);
  });

  it("có thêm lệnh chốt lời: chỉ kể lệnh chốt lời, không kể lại SL", () => {
    show({ exits: [stop(), stop({ kind: "TAKE_PROFIT", trigger: "3500", counted: false })] });
    expect(cell("SL")).toHaveTextContent("3.750");
    expect(screen.getAllByRole("listitem").map((x) => x.textContent)).toEqual([
      "Chốt lời: giá chạm 3.500 thì đóng 0,003",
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
});
