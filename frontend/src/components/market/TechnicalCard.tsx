import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import { api, type TechnicalLevel } from "../../api/client";
import { formatNumber, formatPrice } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { AnalysisCard, useCandleSource, type Cell } from "./AnalysisCard";

/** Chỉ báo là số tính ra, không phải giá của sàn: 2 số lẻ là đủ. */
const price2 = (v: number) => formatNumber(v);

/** ANA-02: kết quả phân tích kỹ thuật H1 mới nhất. */
export function TechnicalCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  const source = useCandleSource();
  const code = (key: string) => t(`analysis.code.${key}`, { defaultValue: key });
  const level = (cell: Cell, key: "support" | "resistance", v: TechnicalLevel | null, close: number) =>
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
    <AnalysisCard
      id="tech"
      title={t("technical.title", { symbol })}
      description={t("technical.desc")}
      fetcher={useCallback(() => api.technical(symbol), [symbol])}
      source={source}
    >
      {(f, d, cell) => (
        <>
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
          {level(cell, "support", f.support, f.close)}
          {level(cell, "resistance", f.resistance, f.close)}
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
        </>
      )}
    </AnalysisCard>
  );
}
