import { useCallback, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type PositioningOut } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime, formatNumber, formatPercent, formatSignedPercent } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

type GroupKey = PositioningOut["groups"][number]["group"];

/** ING-08/09: funding, open interest, long/short. Mỗi số kèm trạng thái + mốc giờ của nó. */
export function PositioningCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  const { data: d, stale } = usePolling(
    useCallback(() => api.positioning(symbol), [symbol]),
    30_000,
    120_000,
  );

  const cell = (key: string, label: string, group: GroupKey, value: string | null, note?: ReactNode) => {
    const g = d?.groups.find((x) => x.group === group);
    const status = g?.status ?? "MISSING";
    return (
      <div key={key} data-testid={`pos-${key}`} data-status={status}>
        <dt>{label}</dt>
        <dd className={status === "HEALTHY" ? "" : "live-old"}>
          {value ?? "—"}
          {status !== "HEALTHY" && <Badge tone={CANDLE_TONE[status]}>{t(`candle.status.${status}`)}</Badge>}
        </dd>
        {note && value && <div className="card__desc">{note}</div>}
        {g?.last_at && <div className="card__desc">{t("positioning.at", { at: formatDateTime(g.last_at) })}</div>}
        {g?.error && <div className="card__desc">{g.error}</div>}
      </div>
    );
  };
  const rate = d?.funding_rate != null ? Number(d.funding_rate) : null;
  const long = (v: string | null | undefined) => (v != null ? formatPercent(Number(v)) : null);

  return (
    <Card title={t("positioning.title")} description={t("positioning.desc")}>
      {stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("positioning.loadError")}</span>
        </div>
      )}
      <dl className="live-strip">
        {cell(
          "funding",
          t("positioning.funding"),
          "FUNDING",
          rate != null
            ? d?.funding_interval_hours
              ? t("positioning.fundingValue", { v: formatNumber(rate * 100, 4), h: d.funding_interval_hours })
              : t("positioning.fundingNoStep", { v: formatNumber(rate * 100, 4) })
            : null,
          <>
            {rate !== 0 && t(rate != null && rate > 0 ? "positioning.longPays" : "positioning.shortPays")}{" "}
            {d?.funding_unusual && <Badge tone="gold">{t("positioning.unusual")}</Badge>}
          </>,
        )}
        {cell(
          "oi",
          t("positioning.oi"),
          "OPEN_INTEREST",
          d?.open_interest != null && d.open_interest_value != null
            ? t("positioning.oiValue", {
                coin: formatNumber(Number(d.open_interest), 0),
                unit: symbol.replace("USDT", ""),
                usd: formatNumber(Number(d.open_interest_value) / 1e9, 2),
              })
            : null,
          d?.oi_change_24h != null &&
            t("positioning.oiChange", { v: formatSignedPercent(Number(d.oi_change_24h)) }),
        )}
        {cell("global", t("positioning.global"), "GLOBAL_ACCOUNT", long(d?.global_long))}
        {cell("topAccount", t("positioning.topAccount"), "TOP_ACCOUNT", long(d?.top_account_long))}
        {cell("topPosition", t("positioning.topPosition"), "TOP_POSITION", long(d?.top_position_long))}
      </dl>
    </Card>
  );
}
