import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import { api, type FedNewsOut } from "../../api/client";
import { formatDateTime, formatShort } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { AnalysisCard } from "./AnalysisCard";

/** NWS-01: loại tin Fed 7 ngày qua và thông cáo ngoài lịch. `holding` do server tính. */
export function FedNewsCard() {
  const { t } = useTranslation();
  const title = (n: FedNewsOut) =>
    n.url ? (
      <a href={n.url} target="_blank" rel="noopener noreferrer">
        {n.title}
      </a>
    ) : (
      (n.title ?? t("fedNews.noTitle"))
    );
  const remarks = (n: FedNewsOut) =>
    [
      n.typical_move !== "USUAL" && t(`fedNews.move.${n.typical_move}`),
      n.hold_until &&
        (n.holding ? t("fedNews.hold", { until: formatShort(n.hold_until) }) : t("events.windowDone")),
    ]
      .filter(Boolean)
      .join("; ");
  return (
    <AnalysisCard
      id="fed-news"
      title={t("fedNews.title")}
      description={t("fedNews.desc")}
      fetcher={useCallback(() => api.fedNews(), [])}
      unusableNote={t("fedNews.unknown")}
      source={(_, d) => t("fedNews.source", { at: formatDateTime(d.as_of) })}
    >
      {(f, _, cell) => (
        <>
          {f.items.length === 0 && cell("none", t("fedNews.none"), t("fedNews.noneValue"), t("fedNews.noneNote"))}
          {f.items.map((n) => {
            const more = remarks(n);
            return cell(
              n.key,
              t(`fedNews.kind.${n.kind}`),
              <>
                {n.published_at
                  ? formatShort(n.published_at)
                  : t("fedNews.noTime", { at: formatShort(n.known_at) })}
                {n.hold_until && <Badge tone={n.holding ? "gold" : "neutral"}>{t("fedNews.offCalendar")}</Badge>}
              </>,
              <>
                {title(n)}
                {more && ` · ${more}`}
              </>,
            );
          })}
        </>
      )}
    </AnalysisCard>
  );
}
