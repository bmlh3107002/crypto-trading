import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import { formatDateTime, formatDayMonth, formatNumber } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { AnalysisCard } from "./AnalysisCard";

const short = (at: string) => `${formatDateTime(at).slice(0, 5)} ${formatDayMonth(at)}`;

/** REG-01: thị trường vừa qua có xu hướng, đi ngang hay biến động cao. */
export function RegimeCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  return (
    <AnalysisCard
      id="regime"
      title={t("regime.title", { symbol })}
      description={t("regime.desc")}
      fetcher={useCallback(() => api.regime(symbol), [symbol])}
    >
      {(f, _, cell) => (
        <>
          {cell(
            "state",
            t("regime.state"),
            t(`regime.value.${f.regime}`),
            <>
              {t(`regime.valueNote.${f.regime}`)}{" "}
              {f.near_threshold && <Badge tone="gold">{t("regime.near")}</Badge>}
            </>,
          )}
          {cell(
            "since",
            t("regime.since"),
            f.regime_since ? t("regime.sinceValue", { at: short(f.regime_since) }) : t("regime.sinceLong"),
            f.previous_regime && t("regime.previous", { value: t(`regime.value.${f.previous_regime}`).toLowerCase() }),
          )}
          {cell(
            "direction",
            t("regime.direction"),
            f.direction ? t(`technical.trendValue.${f.direction}`) : t(f.regime === "TREND" ? "regime.noWay" : "regime.noDirection"),
            f.direction
              ? f.direction_since
                ? t("regime.directionSince", { at: short(f.direction_since) })
                : t("regime.directionLong")
              : t(f.regime === "TREND" ? "regime.noWayNote" : "regime.directionOnlyTrend"),
          )}
          {cell(
            "adx",
            t("regime.adx"),
            formatNumber(f.adx14, 1),
            t("regime.adxNote", { up: formatNumber(f.plus_di, 1), down: formatNumber(f.minus_di, 1) }),
          )}
          {cell("vol", t("regime.vol"), t("regime.volValue", { v: formatNumber(f.vol_ratio, 1) }), t("regime.volNote"))}
        </>
      )}
    </AnalysisCard>
  );
}
