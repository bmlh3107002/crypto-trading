import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { FedNewsOut, FedNewsView } from "../../api/client";
import { FedNewsCard } from "./FedNewsCard";

afterEach(() => vi.unstubAllGlobals());

const speech: FedNewsOut = {
  key: "s",
  kind: "SPEECH",
  typical_move: "USUAL",
  title: "Bowman, Opening Remarks",
  url: "https://www.federalreserve.gov/newsevents/speech/bowman20261218a.htm",
  published_at: "2026-12-18T16:00:00Z",
  known_at: "2026-12-18T16:04:00Z",
  hold_until: null,
  holding: false,
};
const fomc: FedNewsOut = {
  ...speech,
  key: "f",
  kind: "FOMC_STATEMENT",
  typical_move: "BIG",
  title: "Federal Reserve issues FOMC statement",
};
const base: FedNewsView = {
  version: "news-1",
  status: "HEALTHY",
  as_of: "2026-12-18T17:00:27Z",
  computed_at: "2026-12-18T17:00:27Z",
  expires_at: "2026-12-18T18:02:00Z",
  data_quality: 1,
  drivers: ["POLICY_NEWS"],
  risk_flags: [],
  quality_flags: [],
  features: { items: [speech] },
};
const at = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())} ${p(d.getDate())}/${p(d.getMonth() + 1)}`;
};

function show(items: FedNewsOut[], over: Partial<FedNewsView> = {}) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(
    async () => new Response(JSON.stringify({ ...base, features: { items }, ...over })),
  );
  vi.stubGlobal("fetch", fetch);
  render(<FedNewsCard />);
  return fetch;
}
const cell = (key: string) => screen.findByTestId(`fed-news-${key}`);

it("phát biểu: loại, giờ máy, tiêu đề có liên kết, không ghi chú gì thêm", async () => {
  const fetch = show([speech]);
  expect((await cell("s")).textContent).toBe(`Phát biểu${at(speech.published_at!)}Bowman, Opening Remarks`);
  const link = screen.getByRole("link", { name: "Bowman, Opening Remarks" });
  expect(link).toHaveAttribute("href", speech.url);
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(fetch.mock.calls[0][0]).toBe("/api/analysis/news");
  expect(screen.getByTestId("fed-news-source")).toHaveTextContent(/tin chính thức của Fed.*không có điểm bất thường/);
  expect(screen.queryByTestId("fed-news-none")).not.toBeInTheDocument();
});

it("công bố lãi suất đúng lịch: nói giá thường dao động mạnh, không ghi ngoài lịch", async () => {
  show([fomc]);
  expect((await cell("f")).textContent).toBe(
    `Fed công bố lãi suất (FOMC)${at(fomc.published_at!)}${fomc.title} · giờ ra tin loại này giá thường dao động gấp khoảng 3 lần giờ thường`,
  );
});

it("thông cáo ngoài lịch: đang giữ chặn rồi đã qua", async () => {
  const other = { ...fomc, kind: "POLICY_OTHER", typical_move: "UNKNOWN", hold_until: "2026-12-18T17:30:00Z" } as const;
  show([
    { ...other, key: "h", holding: true },
    { ...other, key: "d", holding: false },
  ]);
  expect((await cell("h")).textContent).toBe(
    `Thông cáo khác của Fed${at(fomc.published_at!)}NGOÀI LỊCH${fomc.title} · chưa đủ số liệu để biết giá thường phản ứng thế nào; không mở lệnh mới tới ${at(other.hold_until)}`,
  );
  expect(await cell("d")).toHaveTextContent(/NGOÀI LỊCH.*; đã qua khoảng không mở lệnh mới$/);
  const badges = screen.getAllByText("NGOÀI LỊCH").map((b) => b.className);
  expect(badges[0]).not.toBe(badges[1]);
});

it("mọi loại tin đều có tên tiếng Việt", async () => {
  const kinds = [
    "FOMC_STATEMENT",
    "FOMC_PROJECTIONS",
    "FOMC_MINUTES",
    "DISCOUNT_MINUTES",
    "POLICY_OTHER",
    "SPEECH",
    "TESTIMONY",
  ] as const;
  show(kinds.map((kind) => ({ ...speech, key: kind, kind })));
  for (const k of kinds) expect((await cell(k)).querySelector("dt")!.textContent).not.toMatch(/fedNews|_/);
});

it("không ghi giờ đăng, không có liên kết hay tiêu đề: nói rõ, không đoán", async () => {
  show([
    { ...speech, published_at: null, url: null },
    { ...speech, key: "x", url: null, title: null },
  ]);
  expect(await cell("s")).toHaveTextContent(`Fed không ghi giờ, bot thấy lúc ${at(speech.known_at)}`);
  expect(await cell("x")).toHaveTextContent("(không có tiêu đề)");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("bảy ngày không có tin: nói rõ là không có", async () => {
  show([], { drivers: ["NO_FED_NEWS"] });
  expect((await cell("none")).textContent).toBe("Tin FedKhông cótrong 7 ngày qua");
});

it("không đọc được nguồn: nói là chưa biết, không hiện danh sách", async () => {
  show([], { status: "STALE", features: null, drivers: ["FED_NEWS_UNKNOWN"], as_of: base.as_of });
  expect(
    await screen.findByText(/không đọc được tin Fed.*Đây là chưa biết, không có nghĩa là Fed không ra tin\./),
  ).toBeInTheDocument();
  expect(screen.queryByTestId("fed-news-none")).not.toBeInTheDocument();
});

it("dữ liệu có điểm cần lưu ý: nêu bằng lời", async () => {
  show([speech], { quality_flags: ["FED_CALENDAR_UNKNOWN", "NEWS_TIME_UNKNOWN", "NEWS_TRUNCATED"] });
  await cell("s");
  expect(screen.getByTestId("fed-news-source")).toHaveTextContent(
    /không đọc được lịch Fed; có tin không ghi giờ đăng; quá nhiều tin, chỉ nêu 30 tin mới nhất/,
  );
});
