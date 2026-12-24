import { BookOpenText, CandlestickChart, LayoutDashboard, ListOrdered, ShieldAlert, Workflow, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { Page } from "../../hooks/usePage";
import type { ConnectionState } from "../../lib/connection";
import { IconButton } from "../ui/Button";
import { Logo } from "./Logo";

/** ``bot`` nằm trong mục Lệnh & vị thế (chọn Tiền giả), không có mục riêng. */
const PAGES = [
  { key: "overview", icon: LayoutDashboard },
  { key: "market", icon: CandlestickChart },
  { key: "orders", icon: ListOrdered },
  { key: "journal", icon: BookOpenText },
  { key: "risk", icon: ShieldAlert },
  { key: "orchestrator", icon: Workflow },
] as const;

export const connectionTone: Record<ConnectionState, string> = {
  connecting: "neutral",
  live: "profit",
  stale: "gold",
  disconnected: "loss",
};

export function Sidebar({
  page,
  open,
  onClose,
  connection,
}: {
  page: Page;
  open: boolean;
  onClose: () => void;
  connection: ConnectionState;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    ref.current?.querySelector<HTMLElement>("a, button")?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <>
      <div className="drawer-backdrop" data-open={open} onClick={onClose} aria-hidden="true" />
      <aside ref={ref} className="sidebar" data-open={open} aria-label={t("app.name")}>
        <div className="sidebar__brand">
          <Logo />
          {open && (
            <IconButton label={t("nav.closeMenu")} onClick={onClose}>
              <X size={18} aria-hidden="true" />
            </IconButton>
          )}
        </div>
        <nav className="nav" aria-label={t("nav.sectionMain")}>
          <div className="nav__section">{t("nav.sectionMain")}</div>
          {PAGES.map(({ key, icon: Icon }) => (
            <a
              key={key}
              className="nav__item"
              href={`#${key}`}
              aria-current={page === key || (key === "orders" && page === "bot") ? "page" : undefined}
              onClick={onClose}
            >
              <Icon size={17} aria-hidden="true" />
              {t(`nav.${key}`)}
            </a>
          ))}
        </nav>
        <div className="sidebar__footer">
          <span className={`sidebar__status tone-${connectionTone[connection]}`}>
            <span className="dot" aria-hidden="true" />
            {t(`connection.${connection}`)}
          </span>
        </div>
      </aside>
    </>
  );
}
