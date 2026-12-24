import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { Figures } from "./figures";
import { Summary } from "./Summary";

const show = (over: Partial<Figures> = {}) =>
  render(<Summary figures={{ wallet: 1000, unrealized: 0, today: -1.5, week: 2, partial: false, ...over }} />);
const cells = () => screen.getAllByRole("definition").map((x) => x.textContent!.trim());

it("chưa biết thì ghi gạch ngang, không ghi 0", () => {
  show({ wallet: null, unrealized: null, today: null, week: null });
  expect(cells()).toEqual(["—", "—", "—", "—"]);
});

it("lịch sử còn thiếu: ghi rõ cạnh số ngày và tuần, không ghi cạnh số chưa biết", () => {
  const r = show();
  expect(document.body).not.toHaveTextContent("còn thiếu");
  r.unmount();
  show({ partial: true, today: null });
  const [wallet, floating, today, week] = cells();
  expect(today).toBe("—");
  expect(week).toContain("còn thiếu");
  for (const x of [wallet, floating]) expect(x).not.toContain("còn thiếu");
});
