import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CalendarEventOut, CalendarOut, NewsView } from "../../api/client";
import { BlockHistoryCard } from "../system/BlockHistoryCard";
import { CalendarCard } from "../market/CalendarCard";
import { EntryBlocks } from "./EntryBlocks";
import { NewsCard } from "../market/NewsCard";
import { SourcesCard } from "../system/SourcesCard";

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

describe("NewsCard", () => {
  function news(over: Partial<NewsView>, status = 200) {
    const body: NewsView = {
      as_of: "2026-12-22T00:00:00Z",
      fed_status: "HEALTHY",
      fed: [],
      maintenance: false,
      maintenance_since: null,
      pairs: [],
      binance_feed: { status: "OFF", since: null, error: null, unsaved: 0 },
      binance: [],
      ...over,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(body), { status })),
    );
    render(<NewsCard />);
  }

  it.each([
    [false, "Bình thường", "badge--profit"],
    [true, "ĐANG BẢO TRÌ", "badge--loss"],
    [null, "CHƯA BIẾT", "badge--gold"],
  ])("bảo trì = %s → %s", async (maintenance, text, cls) => {
    news({ maintenance });
    const cell = await screen.findByTestId("maintenance");
    expect(cell).toHaveTextContent(text);
    expect(cell.querySelector(".badge")).toHaveClass(cls);
  });

  it("cặp sắp bị gỡ, cặp bình thường, cặp chưa đọc được", async () => {
    const pair = { env: "MAINNET" as const, symbol: "BTCUSDT", status: "HEALTHY" as const, error: null, delist_at: null };
    news({
      pairs: [
        { ...pair, delist_at: "2026-12-30T09:00:00Z" },
        { ...pair, symbol: "ETHUSDT" },
        { ...pair, symbol: "XUSDT", status: "MISSING" },
      ],
    });
    const rows = await screen.findAllByTestId("pair-notice");
    expect(rows[0]).toHaveTextContent("SẼ BỊ GỠ lúc");
    expect(rows[0].querySelector(".badge")).toHaveClass("badge--loss");
    expect(rows[1]).toHaveTextContent("Chưa có lịch gỡ");
    expect(rows[2]).toHaveTextContent("CHƯA BIẾT");
    expect(rows[2].querySelector(".badge")).not.toHaveClass("badge--profit");
  });

  it("tin hiện như văn bản thuần; nguồn hỏng → cảnh báo", async () => {
    const n = { summary: "", published_at: null, available_at: "2026-12-22T00:00:00Z", edited: false };
    news({
      fed_status: "STALE",
      fed: [
        { ...n, title: "<img src=x onerror=alert(1)>", url: null },
        { ...n, title: "FOMC", url: "https://www.federalreserve.gov/a.htm", edited: true },
      ],
    });
    const rows = await screen.findAllByTestId("fed-news");
    expect(rows[0]).toHaveTextContent("<img src=x onerror=alert(1)>");
    expect(rows[0].querySelector("img, a")).toBeNull();
    expect(rows[0]).toHaveTextContent("không ghi giờ");
    expect(rows[1].querySelector("a")).toHaveAttribute("rel", "noopener noreferrer");
    expect(rows[1]).toHaveTextContent("đã sửa");
    expect(screen.getByText(/có thể thiếu tin/)).toBeInTheDocument();
  });

  const LISTENING = { status: "LISTENING" as const, since: "2026-12-25T03:00:00Z", error: null, unsaved: 0 };

  it("thông báo của Binance: chữ gốc, mục cần để ý tô vàng, không có địa chỉ bịa", async () => {
    const n = { published_at: "2026-12-25T02:51:00Z", available_at: "2026-12-25T03:00:00Z" };
    news({
      binance_feed: LISTENING,
      binance: [
        { ...n, title: "Notice of Futures Maintenance", category: "Maintenance Updates" },
        { ...n, title: "Binance Will Delist X", category: "Delisting" },
        { ...n, title: "<b>Win</b> prizes", category: "Latest Activities", published_at: null },
        { ...n, title: "Không mục", category: null },
      ],
    });
    const rows = await screen.findAllByTestId("binance-news");
    expect(rows).toHaveLength(4);
    expect(rows.map((r) => r.querySelector(".badge")?.className.trim() ?? null)).toEqual([
      "badge badge--gold",
      "badge badge--gold",
      "badge",
      null,
    ]);
    expect(rows[2]).toHaveTextContent("<b>Win</b> prizes");
    expect(rows[2]).toHaveTextContent("không ghi giờ");
    for (const r of rows) expect(r.querySelector("a, b")).toBeNull();
    expect(screen.getByTestId("binance-feed")).not.toHaveTextContent("Chưa nhận được thông báo nào");
    expect(screen.getByText(/không chặn lệnh theo thông báo của Binance/)).toBeInTheDocument();
  });

  it.each([
    [{ ...LISTENING, status: "OFF" as const }, /Chưa cài khóa/],
    [{ ...LISTENING, status: "WAITING_KEY" as const }, /đang đợi kiểm quyền/],
    [{ ...LISTENING, status: "CONNECTING" as const }, /Đang nối/],
    [LISTENING, /Đang nghe thông báo của Binance từ .*25\/12.*Chưa nhận được thông báo nào\./],
    [{ ...LISTENING, status: "DOWN" as const, error: "NO_PONG", unsaved: 2 }, /KHÔNG nghe được.*\(NO_PONG\).*thiếu.*Đã nhận 2 thông báo nhưng chưa lưu/],
  ])("nói rõ có đang nghe hay không: %o", async (binance_feed, text) => {
    news({ binance_feed });
    const line = await screen.findByTestId("binance-feed");
    expect(line).toHaveTextContent(text);
    // "Chưa có thông báo nào" chỉ được nói khi thật sự đang nghe.
    if (binance_feed.status !== "LISTENING") expect(line).not.toHaveTextContent("Chưa nhận được");
    expect(line.classList.contains("banner--warn")).toBe(binance_feed.status === "DOWN");
  });

  it("API lỗi → coi như chưa biết", async () => {
    news({}, 500);
    expect(await screen.findByRole("alert")).toHaveTextContent("CHƯA BIẾT");
  });
});

describe("EntryBlocks", () => {
  it("nêu rõ cặp, lý do, tới khi nào", () => {
    render(
      <EntryBlocks
        blocks={[
          { reason: "CALENDAR_HIGH", symbol: null, event: "PCE", until: "2026-12-23T13:45:00Z" },
          { reason: "CALENDAR_UNKNOWN", symbol: null, event: "CPI", until: null },
          { reason: "DELIST", symbol: "BTCUSDT", event: null, until: null },
        ]}
      />,
    );
    const rows = screen.getAllByTestId("entry-block");
    expect(rows[0]).toHaveTextContent(/Mọi cặp: sắp hoặc vừa ra tin mạnh — Lạm phát PCE \(tới .*2026\)/);
    expect(rows[1]).toHaveTextContent("chưa biết lịch tin — Lạm phát CPI (tới khi hết nguyên nhân)");
    expect(rows[2]).toHaveTextContent("BTCUSDT: cặp sắp bị sàn gỡ (tới khi hết nguyên nhân)");
  });

  it("nhiều loại tin cùng một lý do thì gộp một dòng; khác giờ hoặc khác cặp thì tách", () => {
    const unknown = { reason: "CALENDAR_UNKNOWN", symbol: null, until: null } as const;
    const at = (until: string, event: "CPI" | "PCE") => ({ reason: "CALENDAR_HIGH", symbol: null, event, until }) as const;
    render(
      <EntryBlocks
        blocks={[
          { ...unknown, event: "CPI" },
          { ...unknown, event: "PCE" },
          at("2026-12-23T13:45:00Z", "PCE"),
          at("2026-12-23T19:15:00Z", "CPI"),
          { reason: "PRICE_STALE", symbol: "BTCUSDT", event: null, until: null },
          { reason: "PRICE_STALE", symbol: "ETHUSDT", event: null, until: null },
        ]}
      />,
    );
    const rows = screen.getAllByTestId("entry-block").map((x) => x.textContent!);
    expect(rows).toHaveLength(5);
    expect(rows[0]).toContain("chưa biết lịch tin — Lạm phát CPI, Lạm phát PCE");
    expect(rows[3]).toMatch(/^BTCUSDT: /);
    expect(rows[4]).toMatch(/^ETHUSDT: /);
  });

  it("không có lý do chặn → không hiện gì", () => {
    render(<EntryBlocks blocks={[]} />);
    expect(screen.queryByTestId("entry-blocks")).not.toBeInTheDocument();
  });
});

describe("BlockHistoryCard", () => {
  function history(spans: unknown[], status = 200) {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ as_of: "2026-12-22T00:00:00Z", spans }), { status })),
    );
    render(<BlockHistoryCard />);
  }
  const span = { reason: "PRICE_STALE", symbol: "BTCUSDT", event: null, until: null, started_at: "2026-12-22T00:00:00Z", ended_at: null, interrupted: false };

  it("đã hết, đang chặn, và không rõ hết lúc nào", async () => {
    history([
      span,
      { ...span, started_at: "2026-12-21T00:00:00Z", interrupted: true },
      { ...span, symbol: null, reason: "MA_LA", event: "CPI", ended_at: "2026-12-20T00:15:00Z" },
    ]);
    const rows = await screen.findAllByTestId("block-span");
    expect(rows[0]).toHaveTextContent("đang chặn");
    expect(rows[0]).toHaveTextContent("BTCUSDT: giá sống đứng hoặc mất");
    expect(rows[1]).toHaveTextContent("không rõ (backend đã dừng)");
    expect(rows[2]).toHaveTextContent("Mọi cặp: MA_LA — Lạm phát CPI");
    expect(rows[2]).not.toHaveTextContent(/đang chặn|không rõ/);
  });

  it("rỗng và lỗi là hai chuyện khác nhau", async () => {
    history([]);
    expect(await screen.findByText("Chưa ghi lần chặn nào.")).toBeInTheDocument();
    history([], 500);
    expect(await screen.findByRole("alert")).toHaveTextContent("Không tải được");
  });
});
