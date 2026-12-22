import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime } from "../../lib/format";

/** FAST-01: vì sao đang không được mở lệnh mới (ngoài công tắc Safety). Không có lý do → không hiện. */
export function EntryBlocks({ blocks }: { blocks: Status["entry_blocks"] }) {
  const { t } = useTranslation();
  if (blocks.length === 0) return null;
  return (
    <div className="banner banner--warn" role="status" data-testid="entry-blocks">
      <div className="banner__body">
        <div className="banner__title">{t("entryBlock.title")}</div>
        {blocks.map((b) => (
          <div key={`${b.reason}-${b.symbol}-${b.event}-${b.until}`} data-testid="entry-block">
            {b.symbol ?? t("entryBlock.all")}: {t(`entryBlock.reason.${b.reason}`, { defaultValue: b.reason })}
            {b.event && ` — ${t(`calendar.event.${b.event}`, { defaultValue: b.event })}`} (
            {b.until ? t("entryBlock.until", { at: formatDateTime(b.until) }) : t("entryBlock.open")})
          </div>
        ))}
        <div>{t("entryBlock.note")}</div>
      </div>
    </div>
  );
}
