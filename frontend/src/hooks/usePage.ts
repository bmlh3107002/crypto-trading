import { useEffect, useState } from "react";

/** ``bot`` là phần Tiền giả của trang Lệnh & vị thế. */
const PAGES = ["overview", "orders", "bot", "market", "system"] as const;
export type Page = (typeof PAGES)[number];

/** Trang đã gộp (DEC-86): địa chỉ cũ người dùng lưu lại vẫn mở đúng chỗ. */
const MOVED: Record<string, Page> = { journal: "orders", risk: "orders", orchestrator: "system" };

function read(): Page {
  const key = window.location.hash.slice(1);
  return PAGES.find((p) => p === key) ?? (Object.hasOwn(MOVED, key) ? MOVED[key] : "overview");
}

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
