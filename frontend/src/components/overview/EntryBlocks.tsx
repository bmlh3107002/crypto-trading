import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime } from "../../lib/format";

/** FAST-01: vì sao đang không được mở lệnh mới (ngoài công tắc Safety). Không có lý do → không hiện. */
export function EntryBlocks({ blocks }: { blocks: Status["entry_blocks"] }) {
  const { t } = useTranslation();
  if (blocks.length === 0) return null;
  // Lịch hỏng thì mỗi loại tin là một dòng cùng lý do: gộp lại cho dễ đọc.
  const groups = new Map<string, Status["entry_blocks"]>();
  for (const b of blocks) {
    const k = `${b.reason}|${b.symbol}|${b.until}`;
    groups.set(k, [...(groups.get(k) ?? []), b]);
  }
  const events = (g: Status["entry_blocks"]) =>
    g.filter((b) => b.event).map((b) => t(`calendar.event.${b.event}`, { defaultValue: b.event! }));
  return (
    <div className="banner banner--warn" role="status" data-testid="entry-blocks">
      <div className="banner__body">
        <div className="banner__title">{t("entryBlock.title")}</div>
        {[...groups].map(([k, g]) => (
          <div key={k} data-testid="entry-block">
            {g[0].symbol ?? t("entryBlock.all")}: {t(`entryBlock.reason.${g[0].reason}`, { defaultValue: g[0].reason })}
            {events(g).length > 0 && ` — ${events(g).join(", ")}`} (
            {g[0].until ? t("entryBlock.until", { at: formatDateTime(g[0].until) }) : t("entryBlock.open")})
          </div>
        ))}
        <div>{t("entryBlock.note")}</div>
      </div>
    </div>
  );
}
