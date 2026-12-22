import { useCallback, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type TechnicalLevel } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime, formatNumber, formatPrice } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";
import { ErrorState, LoadingState } from "../ui/StateView";

/** Chỉ báo là số tính ra, không phải giá của sàn: 2 số lẻ là đủ. */
const price2 = (v: number) => formatNumber(v);

/** ANA-02: kết quả phân tích kỹ thuật H1 mới nhất. Chỉ mô tả; không dùng màu xanh / đỏ cho chiều
 * giá để không bị đọc thành lời khuyên mua / bán. */
export function TechnicalCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  const { data: d, loading, stale, refresh } = usePolling(
    useCallback(() => api.technical(symbol), [symbol]),
    30_000,
    120_000,
  );
  const status = d && stale && d.status === "HEALTHY" ? "STALE" : d?.status;
  const f = d?.features;
  const code = (key: string) => t(`technical.code.${key}`, { defaultValue: key });

  const cell = (key: string, label: string, value: ReactNode, note?: ReactNode) => (
    <div key={key} data-testid={`tech-${key}`}>
      <dt>{label}</dt>
      <dd className={status === "HEALTHY" ? "" : "live-old"}>{value}</dd>
      {note && <div className="card__desc">{note}</div>}
    </div>
  );
  const level = (key: "support" | "resistance", v: TechnicalLevel | null, close: number) =>
    cell(
      key,
      t(`technical.${key}`),
      v ? `${formatPrice(v.low)} – ${formatPrice(v.high)}` : t("technical.noLevel"),
      v &&
        t(`technical.${key}Note`, {
          pct: formatNumber((Math.abs(close - (key === "support" ? v.high : v.low)) / close) * 100),
          count: v.touches,
        }),
    );

  return (
    <Card
      title={
        <span className="market-title">
          {t("technical.title", { symbol })}
          {status && (
            <Badge tone={CANDLE_TONE[status]} dot>
              {t(`technical.status.${status}`)}
            </Badge>
          )}
        </span>
      }
      description={t("technical.desc")}
    >
      {!d && loading && <LoadingState label={t("common.loading")} />}
      {!d && !loading && (
        <ErrorState title={t("technical.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
      )}
      {d && stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("technical.stale")}</span>
        </div>
      )}
      {d && !stale && status !== "HEALTHY" && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">
            {t(f ? "technical.expired" : status === "MISSING" && !d.as_of ? "technical.none" : "technical.unusable", {
              reasons: d.drivers.map(code).join("; "),
            })}
          </span>
        </div>
      )}
      {f && (
        <dl className="live-strip" data-status={status}>
          {cell(
            "trend",
            t("technical.trend"),
            t(`technical.trendValue.${f.trend}`),
            t("technical.trendNote", { fast: price2(f.ema20), slow: price2(f.ema50) }),
          )}
          {cell(
            "structure",
            t("technical.structure"),
            t(`technical.structureValue.${f.structure}`),
            t(`technical.structureNote.${f.structure}`),
          )}
          {cell(
            "higher",
            t("technical.higher"),
            f.higher.map((h) => (
              <div key={h.timeframe}>
                {t(`market.tf.${h.timeframe}`)}: {t(h.trend ? `technical.trendValue.${h.trend}` : "technical.unknown")}
              </div>
            )),
            <>
              {t(`technical.alignment.${f.alignment}`)}
              {f.higher
                .filter((h) => !h.trend)
                .map((h) => (
                  <div key={h.timeframe}>
                    {t(`market.tf.${h.timeframe}`)}: {h.reasons.map(code).join("; ")}
                  </div>
                ))}
            </>,
          )}
          {level("support", f.support, f.close)}
          {level("resistance", f.resistance, f.close)}
          {cell(
            "rsi",
            t("technical.rsi"),
            formatNumber(f.rsi14, 1),
            d.drivers.filter((x) => x.startsWith("RSI_")).map(code).join("; ") || t("technical.rsiNormal"),
          )}
          {cell(
            "atr",
            t("technical.atr"),
            `${formatNumber(f.atr_pct)} %`,
            <>
              {t("technical.atrNote", { usdt: price2(f.atr14), v: formatNumber(f.vol_ratio, 1) })}{" "}
              {d.risk_flags.map((x) => (
                <Badge key={x} tone="gold">
                  {code(x)}
                </Badge>
              ))}
            </>,
          )}
        </dl>
      )}
      {f && d.as_of && (
        <p className="card__desc" data-testid="tech-source">
          {t("technical.source", { n: d.bars, at: formatDateTime(d.as_of), close: formatPrice(f.close) })}{" "}
          {d.quality_flags.length > 0
            ? t("technical.qualityLow", { reasons: d.quality_flags.map(code).join("; ") })
            : t("technical.qualityOk")}
        </p>
      )}
    </Card>
  );
}
