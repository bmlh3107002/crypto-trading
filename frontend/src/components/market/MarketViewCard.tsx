import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type MarketView } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatShort } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";
import { LoadingState } from "../ui/StateView";

/** MKV-02: nhận định chung của từng cặp. Mất kết nối → không giữ nhận định cũ trên màn hình. Không
 * dùng màu xanh ở đâu cả, không tô chiều giá: để không bị đọc thành "vào lệnh được". */
export function MarketViewCard() {
  const { t } = useTranslation();
  const { data, stale, loading } = usePolling(api.marketViews, 30_000, 120_000);
  const lost = stale || (!data && !loading);

  return (
    <Card title={t("marketView.title")} description={t("marketView.desc")}>
      {!data && loading && <LoadingState label={t("common.loading")} />}
      {lost && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("marketView.loadError")}</span>
        </div>
      )}
      {!lost && data?.map((v) => <PairView key={v.symbol} view={v} />)}
    </Card>
  );
}

function PairView({ view: v }: { view: MarketView }) {
  const { t } = useTranslation();
  const name = (analyst: string) => t(`orchestrator.jobType.${analyst}`, { defaultValue: analyst });
  const problem = (code: string) => {
    const [analyst, what] = code.split(":");
    return what === "MISSING" || what === "STALE" || what === "INVALID"
      ? t(`marketView.input.${what}`, { name: name(analyst) })
      : `${name(analyst)}: ${t(`analysis.code.${what}`, { defaultValue: what })}`;
  };
  const s = v.state;

  return (
    <section className="pair-block" data-testid={`market-view-${v.symbol}`}>
      <h3 className="market-title">
        {v.symbol}
        <Badge tone={v.usable ? "info" : "loss"} dot>
          {t(v.usable ? "marketView.usable" : "marketView.unusable")}
        </Badge>
      </h3>
      {!s && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">
            {v.reasons.includes("BARS_DIFFER")
              ? t("marketView.barsDiffer")
              : t("marketView.missing", { list: v.reasons.map(problem).join("; ") })}
          </span>
        </div>
      )}
      {s && (
        <>
          <dl className="live-strip">
            <Cell label={t("marketView.recent")} value={t(`regime.value.${s.regime}`)}>
              {[
                s.regime === "TREND" && t(`marketView.recentWay.${s.recent_direction ?? "unknown"}`),
                s.near_threshold && t("marketView.near"),
              ]
                .filter(Boolean)
                .join(" · ")}
            </Cell>
            <Cell label={t("marketView.h1")} value={t(`technical.trendValue.${s.h1_trend}`)}>
              {t(`technical.alignment.${s.higher_timeframes}`)}
            </Cell>
            <Cell
              label={t("marketView.risk")}
              value={
                v.risk_flags.length > 0
                  ? v.risk_flags.map((f) => (
                      <Badge key={f} tone="gold">
                        {t(`marketView.riskFlag.${f}`, { defaultValue: f })}
                      </Badge>
                    ))
                  : t("marketView.riskNone")
              }
            >
              {v.risk_flags.length === 0 && t("marketView.riskNoneNote")}
              {v.risk_flags.includes("OI_UP_PRICE_DOWN") && t("marketView.oiNote")}
            </Cell>
            <Cell
              label={t("marketView.quality")}
              value={t(v.quality_flags.length > 0 ? "marketView.qualityLow" : "marketView.qualityOk")}
            >
              {v.quality_flags.map(problem).join("; ")}
            </Cell>
          </dl>
          <p className="card__desc">
            {t("marketView.source", { bar: formatShort(s.bar_close), until: formatShort(v.expires_at!) })}
          </p>
        </>
      )}
    </section>
  );
}

function Cell({ label, value, children }: { label: string; value: ReactNode; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
      {children && <div className="card__desc">{children}</div>}
    </div>
  );
}
