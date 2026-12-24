import { useEffect, useState } from "react";

const PAGES = ["overview", "market", "bot", "orders", "journal", "risk", "orchestrator"] as const;
export type Page = (typeof PAGES)[number];

const read = (): Page => PAGES.find((p) => window.location.hash === `#${p}`) ?? "overview";

/** Trang hiện tại theo ``#…`` trên địa chỉ (không cần router); giá trị lạ → Tổng quan. */
export function usePage(): Page {
  const [page, setPage] = useState<Page>(read);
  useEffect(() => {
    const on = () => setPage(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return page;
}
