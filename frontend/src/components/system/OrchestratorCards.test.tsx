import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { OrchestratorJob, OrchestratorView } from "../../api/client";
import { OrchestratorCards } from "./OrchestratorCards";

afterEach(() => vi.unstubAllGlobals());

const job: OrchestratorJob = {
  job_type: "TECHNICAL",
  version: "1",
  state: "SUCCEEDED",
  attempt: 1,
  at: "2026-12-22T05:01:00Z",
  error_code: null,
  event_type: "CANDLE_CLOSED",
  subject: "MAINNET:BTCUSDT:1h",
};
const base: OrchestratorView = {
  as_of: "2026-12-22T05:00:00Z",
  scan_status: "HEALTHY",
  scanned_at: "2026-12-22T05:00:00Z",
  scan_error: null,
  jobs_error: null,
  handlers: [],
  waiting: 0,
  waiting_since: null,
  events_24h: [],
  events: [],
  dead: [],
  jobs: [],
};

function show(over: Partial<OrchestratorView> = {}, status = 200) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ ...base, ...over }), { status })));
  render(<OrchestratorCards />);
}

it("chưa có loại việc nào và chưa có sự kiện thì nói rõ", async () => {
  show();
  expect(await screen.findByTestId("scan")).toHaveTextContent("Đang chạy");
  expect(screen.getByTestId("handlers")).toHaveTextContent("Chưa có loại việc nào");
  expect(screen.getByText("Không có việc nào bị bỏ.")).toBeInTheDocument();
  expect(screen.getByText("Chưa có việc nào chạy.")).toBeInTheDocument();
  expect(screen.getByText("Chưa ghi sự kiện nào.")).toBeInTheDocument();
  expect(screen.getByTestId("waiting")).toHaveTextContent("Không có");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("bộ quét đứng hoặc chưa chạy không được hiện màu tốt", async () => {
  show({ scan_status: "STALE", scan_error: "OperationalError" });
  const scan = await screen.findByTestId("scan");
  expect(scan).toHaveTextContent("ĐANG ĐỨNG");
  expect(scan).toHaveTextContent("OperationalError");
  expect(scan.querySelector(".badge--loss")).not.toBeNull();
  show({ scan_status: "MISSING", scanned_at: null });
  expect(await screen.findByText("Chưa chạy lần nào")).toBeInTheDocument();
});

it("loại việc bị treo, việc đang chờ và lỗi cả vòng", async () => {
  show({
    handlers: [
      { job_type: "TECHNICAL", version: "1", stuck: true },
      { job_type: "REGIME", version: "1", stuck: false },
    ],
    waiting: 3,
    waiting_since: "2026-12-22T04:00:00Z",
    jobs_error: "ProgrammingError",
  });
  const h = await screen.findByTestId("handlers");
  expect(within(h).getByText("BỊ TREO")).toBeInTheDocument();
  expect(within(h).getByText("Bình thường")).toBeInTheDocument();
  expect(h).toHaveTextContent("khởi động lại backend");
  expect(screen.getByTestId("waiting")).toHaveTextContent("3 việc");
  expect(screen.getByRole("alert")).toHaveTextContent("ProgrammingError");
});

it("việc bị bỏ và việc gần đây", async () => {
  const dead: OrchestratorJob = { ...job, state: "DEAD", attempt: 3, error_code: "DEADLINE_EXCEEDED" };
  show({ dead: [dead], jobs: [dead, { ...job, event_type: "LOAI_LA", subject: null }] });
  const d = await screen.findByTestId("dead-job");
  expect(d).toHaveTextContent("Nến đóng · BTCUSDT · 1h");
  expect(d).toHaveTextContent("Bỏ hẳn");
  expect(d).toHaveTextContent("lần 3 · DEADLINE_EXCEEDED");
  const recent = screen.getAllByTestId("recent-job");
  expect(recent).toHaveLength(2);
  expect(recent[1]).toHaveTextContent("LOAI_LA");
  expect(recent[1]).toHaveTextContent("Xong");
});

it("sự kiện và số đếm 24 giờ", async () => {
  show({
    events_24h: [
      { event_type: "CANDLE_CLOSED", count: 5 },
      { event_type: "NEWS_PUBLISHED", count: 2 },
    ],
    events: [
      {
        event_type: "METRIC_UPDATED",
        subject: "MAINNET:ETHUSDT:OPEN_INTEREST",
        occurred_at: "2026-12-22T05:00:00Z",
        known_at: "2026-12-22T05:01:05Z",
      },
    ],
  });
  expect(await screen.findByTestId("event")).toHaveTextContent("ETHUSDT · OI (số coin)");
  expect(screen.getByText(/Nến đóng 5; Tin Fed, thông báo Binance 2/)).toBeInTheDocument();
});

it("không tải được thì báo lỗi, không hiện như bình thường", async () => {
  show({}, 503);
  expect(await screen.findByText("Không tải được trạng thái bộ điều phối.")).toBeInTheDocument();
  expect(screen.queryByTestId("scan")).not.toBeInTheDocument();
});
