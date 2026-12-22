import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import { api, type PositioningView } from "../../api/client";
import { formatDateTime, formatNumber, formatPercent, formatShort, formatSignedPercent } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { AnalysisCard } from "./AnalysisCard";

type Features = NonNullable<PositioningView["features"]>;

/** POS-01: open interest, long/short và funding đang khác thường ngày ra sao. */
export function PositionsCard({ symbol }: { symbol: string }) {
  const { t } = useTranslation();
  const moved = (move: Features["oi_move"], pct: number) =>
    t(`positions.move.${move}`, { v: move === "FLAT" ? formatSignedPercent(pct / 100) : formatPercent(Math.abs(pct) / 100) });
  /** Làm tròn xuống: chỉ khi thật sự cao / thấp nhất mới nói vậy. */
  const compared = (rank: number) =>
    rank === 1 || rank === 0
      ? t(rank ? "positions.highest" : "positions.lowest")
      : rank >= 0.5
        ? t("positions.above", { v: Math.floor(rank * 100) })
        : t("positions.below", { v: Math.floor((1 - rank) * 100) });
  const share = (value: number, level: Features["global_long_level"]) => (
    <>
      {formatPercent(value)} {level !== "NORMAL" && <Badge tone="gold">{t(`positions.level.${level}`)}</Badge>}
    </>
  );
  return (
    <AnalysisCard
      id="positions"
      title={t("positions.title", { symbol })}
      description={t("positions.desc")}
      fetcher={useCallback(() => api.positions(symbol), [symbol])}
      source={(_, d) => t("positions.source", { n: d.hours, at: formatDateTime(d.as_of) })}
    >
      {(f, d, cell) => (
        <>
          {cell(
            "oi",
            t("positions.oi"),
            moved(f.oi_move, f.oi_change_24h),
            d.risk_flags.includes("OI_UP_PRICE_DOWN") ? (
              <>
                <Badge tone="gold">{t("positions.risk")}</Badge> {t("positions.riskNote")}
              </>
            ) : (
              t("positions.dayAgo", { v: "3" })
            ),
          )}
          {cell("price", t("positions.price"), moved(f.price_move, f.price_change_24h), t("positions.dayAgo", { v: "1,5" }))}
          {cell("global", t("positions.global"), share(f.global_long, f.global_long_level), compared(f.global_long_rank))}
          {cell("top", t("positions.top"), share(f.top_long, f.top_long_level), compared(f.top_long_rank))}
          {cell(
            "funding",
            t("positions.funding"),
            t(`positions.fundingLevel.${f.funding_level}`),
            t("positions.fundingNote", {
              v: formatNumber(f.funding_rate * 100, 4),
              h: f.funding_interval_hours,
              at: formatShort(f.funding_at),
              who: t(f.funding_rate === 0 ? "positions.nobodyPays" : f.funding_rate > 0 ? "positions.longPays" : "positions.shortPays"),
            }),
          )}
        </>
      )}
    </AnalysisCard>
  );
}
