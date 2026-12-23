import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime } from "../../lib/format";

/** 0-C20: Binance cấm IP (418) và cấm tới khi nào. Không biết thì nói không biết, không đoán. */
export function IpBan({ ban }: { ban: Status["ip_ban"] }) {
  const { t } = useTranslation();
  if (!ban) return null;
  const state = ban.until == null ? "unknown" : Date.parse(ban.until) <= Date.now() ? "over" : "until";
  return (
    <div className="banner banner--error" role="alert" data-testid="ip-ban">
      <div className="banner__body">
        <div className="banner__title">{t(state === "over" ? "ipBan.titleOver" : "ipBan.title")}</div>
        <div>{t(`ipBan.${state}`, { at: formatDateTime(ban.until) })}</div>
        <div>{t(state === "over" ? "ipBan.nextOver" : "ipBan.next")}</div>
      </div>
    </div>
  );
}
