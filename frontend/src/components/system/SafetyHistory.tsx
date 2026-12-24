import { useTranslation } from "react-i18next";
import type { SafetyView } from "../../api/client";
import { formatDateTime } from "../../lib/format";
import { Card } from "../ui/Card";

export function SafetyHistory({ view }: { view: SafetyView | null }) {
  const { t } = useTranslation();
  const rows = view ? [...view.history].reverse() : [];
  return (
    <Card title={t("history.title")}>
      {rows.length === 0 ? (
        <p className="card__desc">{t("history.empty")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("history.at")}</th>
                <th>{t("history.change")}</th>
                <th>{t("history.reason")}</th>
                <th>{t("history.by")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.transition_id}>
                  <td>{formatDateTime(r.at)}</td>
                  <td>
                    {t(`safetyState.${r.from_state}`)} → {t(`safetyState.${r.to_state}`)}
                  </td>
                  <td>
                    <code>{r.reason_code}</code>
                  </td>
                  <td>{r.actor}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
