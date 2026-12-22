import { useTranslation } from "react-i18next";
import { api, type CalendarEventOut } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** Ngày của sự kiện chưa rõ giờ, tính theo New York (đổi sang giờ máy sẽ dễ hiểu nhầm là có giờ). */
const newYorkDay = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "America/New_York",
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
});

/** ING-10: lịch kinh tế Mỹ. Nguồn hỏng → "CHƯA BIẾT", không bao giờ hiện như không có tin. */
export function CalendarCard() {
  const { t } = useTranslation();
  const { data: d, stale, loading } = usePolling(api.calendar, 60_000, 180_000);
  const unknown = d?.unknown_events ?? [];

  const note = (e: CalendarEventOut) =>
    [
      e.period,
      e.estimate && t(`calendar.estimate.${e.estimate}`, { defaultValue: e.estimate }),
      e.tentative && t("calendar.tentative"),
      ...e.flags.map((f) => t(`calendar.flag.${f}`, { defaultValue: f })),
    ]
      .filter(Boolean)
      .join(" · ");

  return (
    <Card title={t("calendar.title")} description={t("calendar.desc")}>
      {(stale || (!d && !loading)) && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("calendar.loadError")}</span>
        </div>
      )}
      {unknown.length > 0 && (
        <div className="banner banner--error" role="alert" data-testid="calendar-unknown">
          <span className="banner__body">
            {t("calendar.unknown", { events: unknown.map((e) => t(`calendar.event.${e}`)).join(", ") })}
          </span>
        </div>
      )}
      {d && d.events.length === 0 && d.complete && <p className="card__desc">{t("calendar.empty")}</p>}
      {d && d.events.length > 0 && (
        <div className="table-wrap">
          <table className="table table--wrap">
            <thead>
              <tr>
                <th>{t("calendar.at")}</th>
                <th>{t("calendar.what")}</th>
              </tr>
            </thead>
            <tbody>
              {d.events.map((e) => (
                <tr key={`${e.source}-${e.event}-${e.event_at}-${e.period}`} data-testid="calendar-event">
                  <td>
                    {e.all_day ? t("calendar.allDay", { day: newYorkDay.format(new Date(e.event_at)) }) : formatDateTime(e.event_at)}
                  </td>
                  <td>
                    {t(`calendar.event.${e.event}`)}{" "}
                    {e.removed && <Badge tone="gold">{t("calendar.removed")}</Badge>}
                    {note(e) && <div className="card__desc">{note(e)}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
