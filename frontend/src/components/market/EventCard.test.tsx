import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { EconomicEventOut, EventView } from "../../api/client";
import { EventCard } from "./EventCard";

afterEach(() => vi.unstubAllGlobals());

const pce: EconomicEventOut = {
  source: "BEA_CALENDAR",
  key: "PCE:2026-11",
  event: "PCE",
  period: "2026-11",
  estimate: null,
  importance: "HIGH",
  event_at: "2026-12-23T13:30:00Z",
  time_known: true,
  block_from: "2026-12-23T13:15:00Z",
  block_until: "2026-12-23T13:45:00Z",
  phase: "AHEAD",
};
const gdp: EconomicEventOut = {
  ...pce,
  key: "GDP:2026Q3:THIRD",
  event: "GDP",
  period: "2026Q3",
  estimate: "THIRD",
  importance: "MEDIUM",
  block_from: "2026-12-23T13:25:00Z",
  block_until: "2026-12-23T13:40:00Z",
};
const base: EventView = {
  version: "event-2",
  status: "HEALTHY",
  as_of: "2026-12-22T12:00:27Z",
  computed_at: "2026-12-22T12:00:27Z",
  expires_at: "2026-12-22T13:02:00Z",
  data_quality: 1,
  drivers: ["EVENTS_AHEAD"],
  risk_flags: [],
  quality_flags: [],
  features: { events: [gdp, pce], calendar_until: "2027-11-17T05:00:00Z" },
};
const at = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())} ${p(d.getDate())}/${p(d.getMonth() + 1)}`;
};

const hour = (iso: string) => at(iso).slice(0, 5);

function show(events: EconomicEventOut[], over: Partial<EventView> = {}) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(
    async () => new Response(JSON.stringify({ ...base, features: { ...base.features!, events }, ...over })),
  );
  vi.stubGlobal("fetch", fetch);
  render(<EventCard />);
  return fetch;
}
const cell = (key: string) => screen.findByTestId(`events-${key}`);

it("tin sắp ra: tên, giờ máy, mức và khoảng không mở lệnh", async () => {
  const fetch = show([gdp, pce]);
  expect((await cell("BEA_CALENDAR-PCE:2026-11")).textContent).toBe(
    `Lạm phát PCE · 2026-11${at(pce.event_at)}Tin mạnh · không mở lệnh mới từ ${hour(pce.block_from)} tới ${hour(pce.block_until)}`,
  );
  expect((await cell("BEA_CALENDAR-GDP:2026Q3:THIRD")).textContent).toBe(
    `GDP · 2026Q3 · ước tính lần 3${at(gdp.event_at)}Tin vừa · không mở lệnh mới từ ${hour(gdp.block_from)} tới ${hour(gdp.block_until)}`,
  );
  expect(fetch.mock.calls[0][0]).toBe("/api/analysis/events");
  expect(screen.getByTestId("events-source")).toHaveTextContent(/Fed, BEA và BLS.*tới 17\/11\/2027.*không có điểm bất thường/);
  expect(screen.queryByTestId("events-none")).not.toBeInTheDocument();
  expect(screen.queryByText(/KHOẢNG CHẶN|ĐÃ QUA/)).not.toBeInTheDocument();
});

it("khoảng chặn qua nửa đêm: ghi đủ ngày hai đầu", async () => {
  // Nửa đêm theo giờ máy đang chạy test.
  const midnight = new Date(2026, 11, 24);
  const [from, until] = [-15, 15].map((m) => new Date(midnight.getTime() + m * 60_000).toISOString());
  show([{ ...pce, event_at: midnight.toISOString(), block_from: from, block_until: until }]);
  expect(await cell("BEA_CALENDAR-PCE:2026-11")).toHaveTextContent("từ 23:45 23/12 tới 00:15 24/12");
});

it("đang trong khoảng chặn và đã qua: ghi rõ từng tin", async () => {
  show([{ ...gdp, phase: "DONE" }, { ...pce, phase: "BLOCKING" }]);
  expect(await cell("BEA_CALENDAR-GDP:2026Q3:THIRD")).toHaveTextContent("ĐÃ QUATin vừa · đã qua khoảng không mở lệnh mới");
  expect(await cell("BEA_CALENDAR-PCE:2026-11")).toHaveTextContent("KHOẢNG CHẶNTin mạnh · không mở lệnh mới từ");
  expect(screen.queryByTestId("events-none")).not.toBeInTheDocument();
});

it("không còn tin nào sắp ra: nói rõ, vẫn nêu tin vừa qua", async () => {
  show([{ ...pce, phase: "DONE" }]);
  expect(await cell("none")).toHaveTextContent("Tin sắp raKhông cótrong 7 ngày tới, theo lịch của Fed, BEA và BLS");
  expect(await cell("BEA_CALENDAR-PCE:2026-11")).toBeInTheDocument();
});

it("chưa rõ giờ: ghi ngày New York, không bịa giờ", async () => {
  show(
    [
      {
        ...pce,
        source: "FED_CALENDAR",
        key: "FOMC_STATEMENT:2027-01-27",
        event: "FOMC_STATEMENT",
        period: null,
        event_at: "2027-01-27T05:00:00Z",
        time_known: false,
        block_from: "2027-01-27T05:00:00Z",
        block_until: "2027-01-28T05:00:00Z",
      },
    ],
    { quality_flags: ["EVENT_TIME_UNKNOWN"], data_quality: 0.5 },
  );
  const c = await cell("FED_CALENDAR-FOMC_STATEMENT:2027-01-27");
  expect(c).toHaveTextContent("Fed công bố lãi suất (FOMC)27/01/2027, chưa rõ giờ");
  expect(c).toHaveTextContent(`từ ${at("2027-01-27T05:00:00Z")} tới ${at("2027-01-28T05:00:00Z")}`);
  expect(screen.getByTestId("events-source")).toHaveTextContent("có tin chưa rõ giờ công bố");
});

it("nguồn lịch chết: không bao giờ trông như không có tin", async () => {
  show([], { status: "MISSING", features: null, drivers: ["FED_CALENDAR_UNKNOWN", "BEA_CALENDAR_SHORT"] });
  expect(
    await screen.findByText(
      "Không phân tích được: không đọc được lịch Fed; lịch PCE, GDP chưa đủ 7 ngày tới. Đây là chưa biết, không có nghĩa là không có tin.",
    ),
  ).toBeInTheDocument();
  expect(screen.queryByTestId("events-none")).not.toBeInTheDocument();
});

it("hết hạn: báo CŨ, số mờ, không thêm câu chưa biết", async () => {
  show([pce], { status: "STALE" });
  expect(await screen.findByText("CŨ")).toBeInTheDocument();
  expect((await cell("BEA_CALENDAR-PCE:2026-11")).querySelector("dd")).toHaveClass("live-old");
  expect(screen.getByRole("status")).toHaveTextContent(/hết hạn/);
  expect(screen.queryByText(/không có nghĩa là không có tin/)).not.toBeInTheDocument();
});

it("mọi mã của máy chủ đều có câu tiếng Việt", async () => {
  const codes = ["FED", "BEA", "BLS"].flatMap((s) => [`${s}_CALENDAR_UNKNOWN`, `${s}_CALENDAR_SHORT`]);
  show([], { status: "INVALID", features: null, drivers: codes });
  expect((await screen.findByRole("status")).textContent).not.toMatch(/[A-Z]+_[A-Z]+/);
});
