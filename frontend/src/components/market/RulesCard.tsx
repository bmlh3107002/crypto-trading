import { useCallback, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type RulesOut } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime, formatNumber } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** Bỏ số 0 thừa của sàn ("0.10" → "0,1") mà không đổi giá trị. */
const plain = (v: string) => Number(v).toLocaleString("vi-VN", { maximumFractionDigits: 8 });
const percent = (v: string) => formatNumber(Math.abs(Number(v) - 1) * 100, 1);

/** ING-06 + ING-13: luật đặt lệnh của từng sàn và chênh lệch đã ghi. */
export function RulesCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  const rules = usePolling(
    useCallback(() => api.rules(symbol), [symbol]),
    30_000,
    120_000,
  );
  const spread = usePolling(
    useCallback(() => api.spread(symbol), [symbol]),
    30_000,
    120_000,
  );
  const list = rules.data ?? [];
  const s = spread.data;
  const row = (key: "tick" | "step" | "minQty" | "marketMax" | "minNotional" | "band", f: (r: Rules) => ReactNode) => (
    <tr key={key} data-testid={`rule-${key}`}>
      <th scope="row">{t(`rules.${key}`)}</th>
      {list.map((v) => (
        <td key={v.env}>{v.rules ? f(v.rules) : "—"}</td>
      ))}
    </tr>
  );
  return (
    <Card title={t("rules.title")} description={t("rules.desc")}>
      {rules.stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("rules.loadError")}</span>
        </div>
      )}
      {list.length === 0 ? (
        <p className="card__desc">{t("rules.none")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table rules-table">
            <thead>
              <tr>
                <th>{t("rules.row")}</th>
                {list.map((v) => (
                  <th key={v.env}>{t(`rules.env.${v.env}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr data-testid="rule-state">
                <th scope="row">{t("rules.state")}</th>
                {list.map((v) => (
                  <td key={v.env}>
                    <Badge tone={CANDLE_TONE[v.status]} dot>
                      {t(`rules.status.${v.status}`)}
                    </Badge>
                    {v.error && <div className="card__desc">{v.error}</div>}
                  </td>
                ))}
              </tr>
              {row("tick", (r) => plain(r.tick_size))}
              {row("step", (r) => plain(r.step_size))}
              {row("minQty", (r) => plain(r.min_qty))}
              {row("marketMax", (r) => plain(r.market_max_qty))}
              {row("minNotional", (r) => t("rules.usdt", { v: plain(r.min_notional) }))}
              {row("band", (r) => t("rules.bandValue", { down: percent(r.percent_down), up: percent(r.percent_up) }))}
              <tr>
                <th scope="row">{t("rules.since")}</th>
                {list.map((v) => (
                  <td key={v.env}>{formatDateTime(v.known_since)}</td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {s && (
        <p className="card__desc rules-spread" data-testid="spread-summary">
          {s.minutes > 0
            ? t("rules.spread", {
                avg: formatNumber(Number(s.avg_bps), 3),
                max: formatNumber(Number(s.max_bps), 3),
                n: s.minutes,
              })
            : t("rules.spreadNone")}
        </p>
      )}
    </Card>
  );
}

type Rules = NonNullable<RulesOut["rules"]>;
