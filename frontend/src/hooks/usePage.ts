import { useEffect, useState } from "react";

export type Page = "overview" | "market";

const read = (): Page => (window.location.hash === "#market" ? "market" : "overview");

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
