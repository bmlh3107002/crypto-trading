import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import { api, type EconomicEventOut } from "../../api/client";
import { formatDateTime, formatNewYorkDay, formatShort } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { AnalysisCard } from "./AnalysisCard";

/** EVT-01: tin kinh tế Mỹ sắp ra, vừa ra và khoảng không mở lệnh mới. `phase` do server tính. */
export function EventCard() {
  const { t } = useTranslation();
  /** Cùng ngày thì chỉ ghi giờ: ngày đã có ở dòng trên. */
  const span = (e: EconomicEventOut) => {
    const [from, until] = [formatShort(e.block_from), formatShort(e.block_until)];
    const sameDay = from.slice(5) === until.slice(5);
    return t("events.window", sameDay ? { from: from.slice(0, 5), until: until.slice(0, 5) } : { from, until });
  };
  const name = (e: EconomicEventOut) =>
    [
      t(`calendar.event.${e.event}`),
      e.period,
      e.estimate && t(`calendar.estimate.${e.estimate}`, { defaultValue: e.estimate }),
    ]
      .filter(Boolean)
      .join(" · ");
  return (
    <AnalysisCard
      id="events"
      title={t("events.title")}
      description={t("events.desc")}
      fetcher={useCallback(() => api.events(), [])}
      unusableNote={t("events.unknown")}
      source={(f, d) =>
        t("events.source", { at: formatDateTime(d.as_of), until: formatNewYorkDay(f.calendar_until) })
      }
    >
      {(f, _, cell) => (
        <>
          {f.events.every((e) => e.phase === "DONE") &&
            cell("none", t("events.none"), t("events.noneValue"), t("events.noneNote"))}
          {f.events.map((e) =>
            cell(
              `${e.source}-${e.key}`,
              name(e),
              <>
                {e.time_known
                  ? formatShort(e.event_at)
                  : t("events.wholeDay", { day: formatNewYorkDay(e.event_at) })}
                {e.phase !== "AHEAD" && (
                  <Badge tone={e.phase === "BLOCKING" ? "gold" : "neutral"}>{t(`events.phase.${e.phase}`)}</Badge>
                )}
              </>,
              `${t(`events.importance.${e.importance}`)} · ${
                e.phase === "DONE" ? t("events.windowDone") : span(e)
              }`,
            ),
          )}
        </>
      )}
    </AnalysisCard>
  );
}
