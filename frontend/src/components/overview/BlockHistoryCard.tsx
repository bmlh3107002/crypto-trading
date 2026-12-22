import { useTranslation } from "react-i18next";
import { api, type BlockSpan } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime } from "../../lib/format";
import { Card } from "../ui/Card";

/** FAST-07: các lần chặn mở lệnh mới đã ghi. Backend dừng giữa chừng → nói rõ là không biết hết lúc nào. */
export function BlockHistoryCard() {
  const { t } = useTranslation();
  const { data: d, stale, loading } = usePolling(api.blockHistory, 15_000, 60_000);

  const end = (s: BlockSpan) => {
    if (s.ended_at) return formatDateTime(s.ended_at);
    return t(s.interrupted ? "blockHistory.interrupted" : "blockHistory.now");
  };

  return (
    <Card title={t("blockHistory.title")} description={t("blockHistory.desc")}>
      {(stale || (!d && !loading)) && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("blockHistory.loadError")}</span>
        </div>
      )}
      {d && d.spans.length === 0 && <p className="card__desc">{t("blockHistory.empty")}</p>}
      {d && d.spans.length > 0 && (
        <div className="table-wrap">
          <table className="table table--wrap">
            <thead>
              <tr>
                <th>{t("blockHistory.when")}</th>
                <th>{t("blockHistory.why")}</th>
              </tr>
            </thead>
            <tbody>
              {d.spans.map((s) => (
                <tr key={`${s.started_at}-${s.reason}-${s.symbol}-${s.event}`} data-testid="block-span">
                  <td>
                    {formatDateTime(s.started_at)} → {end(s)}
                  </td>
                  <td>
                    {s.symbol ?? t("entryBlock.all")}: {t(`entryBlock.reason.${s.reason}`, { defaultValue: s.reason })}
                    {s.event && ` — ${t(`calendar.event.${s.event}`, { defaultValue: s.event })}`}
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
