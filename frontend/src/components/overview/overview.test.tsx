import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CalendarEventOut, CalendarOut } from "../../api/client";
import { CalendarCard } from "./CalendarCard";
import { SourcesCard } from "./SourcesCard";

afterEach(() => vi.unstubAllGlobals());

function event(over: Partial<CalendarEventOut> = {}): CalendarEventOut {
  return {
    source: "BLS_CALENDAR",
    event: "CPI",
    event_at: "2027-01-13T13:30:00Z",
    all_day: false,
    removed: false,
    tentative: false,
    period: "2026-12",
    estimate: null,
    flags: [],
    ...over,
  };
}

function show(body: Partial<CalendarOut> | null) {
  const full = { as_of: "2026-12-22T00:00:00Z", complete: true, unknown_events: [], events: [], ...body };
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(full), { status: body ? 200 : 500 })),
  );
  render(<CalendarCard />);
}

describe("CalendarCard", () => {
  it("sự kiện có giờ, sự kiện chưa rõ giờ và sự kiện bị gỡ", async () => {
    show({
      events: [
        event(),
        // 0:00 New York ngày 27 = 05:00 UTC: phải hiện ngày 27 dù máy ở múi giờ nào.
        event({ source: "FED_CALENDAR", event: "FOMC_STATEMENT", event_at: "2027-01-27T05:00:00Z", all_day: true, tentative: true, period: null, flags: ["TIME_NOT_POSTED"] }),
        event({ source: "BEA_CALENDAR", event: "GDP", removed: true, period: "2026Q4", estimate: "ADVANCE" }),
      ],
    });
    const rows = await screen.findAllByTestId("calendar-event");
    expect(rows[0]).toHaveTextContent("Lạm phát CPI");
    expect(rows[0]).not.toHaveTextContent("chưa rõ giờ");
    expect(rows[1]).toHaveTextContent(/27\/0?1\/2027 \(ngày New York, chưa rõ giờ\)/);
    expect(rows[1]).toHaveTextContent("ngày dự kiến · Fed chưa đăng giờ");
    expect(rows[2]).toHaveTextContent("Đã gỡ khỏi lịch");
    expect(rows[2]).toHaveTextContent("ước tính lần 1");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("nguồn chết, không có sự kiện → CHƯA BIẾT, không nói là không có tin", async () => {
    show({ complete: false, unknown_events: ["CPI", "NFP"] });
    expect(await screen.findByTestId("calendar-unknown")).toHaveTextContent("CHƯA BIẾT lịch của: Lạm phát CPI, Việc làm");
    expect(screen.queryByText(/Không có lần công bố nào/)).not.toBeInTheDocument();
  });

  it("đủ nguồn và thật sự không có sự kiện", async () => {
    show({});
    expect(await screen.findByText(/Không có lần công bố nào/)).toBeInTheDocument();
  });

  it("API lỗi → coi như chưa biết", async () => {
    show(null);
    expect(await screen.findByRole("alert")).toHaveTextContent("coi như CHƯA BIẾT");
  });
});

describe("SourcesCard", () => {
  it("trạng thái và lỗi dễ hiểu; mã lạ vẫn hiện", () => {
    render(
      <SourcesCard
        sources={[
          { source: "FED_CALENDAR", status: "HEALTHY", last_ok_at: "2026-12-22T00:00:00Z", error: null },
          { source: "BLS_CALENDAR", status: "INVALID", last_ok_at: null, error: "BLS_TABLE_EXPIRING" },
          { source: "BEA_CALENDAR", status: "STALE", last_ok_at: null, error: "HTTP_503" },
        ]}
      />,
    );
    const rows = screen.getAllByTestId("official-source");
    expect(rows[0].querySelector(".badge")).toHaveClass("badge--profit");
    expect(rows[1]).toHaveTextContent("cần chép bảng năm mới");
    expect(rows[1].querySelector(".badge")).toHaveClass("badge--loss");
    expect(rows[2]).toHaveTextContent("Lỗi lần gần nhất: HTTP_503");
  });

  it("không có nguồn nào → coi như chưa biết", () => {
    render(<SourcesCard sources={[]} />);
    expect(screen.getByText(/coi như chưa biết/)).toBeInTheDocument();
  });
});
