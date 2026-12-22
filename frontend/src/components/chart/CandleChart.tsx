import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type Time,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Theme } from "../../hooks/useTheme";
import { formatDateTime, formatNumber, formatPrice } from "../../lib/format";
import type { Slot } from "./chartData";

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** Nến + khối lượng. Nguồn: gold_trading@72b7dd2 ``PriceChart.tsx`` (bỏ EMA/RSI/S-R — GĐ3). */
export function CandleChart({ slots, label, theme }: { slots: Slot[]; label: string; theme: Theme }) {
  const { t } = useTranslation();
  const el = useRef<HTMLDivElement>(null);
  const ref = useRef<{ chart: IChartApi; bars: ISeriesApi<"Candlestick">; vol: ISeriesApi<"Histogram"> } | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    if (!el.current) return;
    const chart = createChart(el.current, {
      autoSize: true,
      crosshair: { mode: CrosshairMode.Normal },
      localization: { locale: "vi-VN", priceFormatter: (p: number) => formatNumber(p) },
      timeScale: { timeVisible: true, secondsVisible: false },
    });
    const bars = chart.addCandlestickSeries({ borderVisible: false });
    const vol = chart.addHistogramSeries({ priceScaleId: "vol", priceLineVisible: false, lastValueVisible: false });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.06, bottom: 0.22 } });
    chart.subscribeCrosshairMove((p: { time?: Time }) => setHover(p.time == null ? null : (p.time as number)));
    ref.current = { chart, bars, vol };
    return () => {
      ref.current = null;
      chart.remove();
    };
  }, []);

  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const line = css("--chart-axis");
    c.chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: css("--bg-surface") },
        textColor: css("--text-secondary"),
        fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif",
        fontSize: 11,
      },
      grid: { vertLines: { color: css("--chart-grid") }, horzLines: { color: css("--chart-grid") } },
      rightPriceScale: { borderColor: line },
      timeScale: { borderColor: line },
    });
    // ``--chart-up`` là var() lồng nhau: đọc thẳng biến gốc.
    const up = css("--profit");
    const down = css("--loss");
    c.bars.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
    c.bars.setData(
      slots.map(({ time, candle: k }) =>
        k ? { time, open: Number(k.open), high: Number(k.high), low: Number(k.low), close: Number(k.close) } : { time },
      ),
    );
    c.vol.setData(
      slots.map(({ time, candle: k }) =>
        k
          ? { time, value: Number(k.volume), color: css(Number(k.close) >= Number(k.open) ? "--profit-bg" : "--loss-bg") }
          : { time },
      ),
    );
  }, [slots, theme]);

  const shown = (hover != null ? slots.find((s) => (s.time as number) === hover) : slots[slots.length - 1])?.candle;
  const tone = shown && Number(shown.close) >= Number(shown.open) ? "tone-profit" : "tone-loss";
  return (
    <div className="price-chart">
      {shown && (
        <dl className="chart-legend" data-testid="chart-legend">
          <div>
            <dt>{t("market.openTime")}</dt>
            <dd>{formatDateTime(shown.open_time)}</dd>
          </div>
          {(["open", "high", "low", "close"] as const).map((k) => (
            <div key={k}>
              <dt>{t(`market.${k}`)}</dt>
              <dd className={tone}>{formatPrice(Number(shown[k]))}</dd>
            </div>
          ))}
          <div>
            <dt>{t("market.volume")}</dt>
            <dd>{formatNumber(Number(shown.volume))}</dd>
          </div>
        </dl>
      )}
      <div ref={el} className="price-chart__main" role="img" aria-label={label} />
    </div>
  );
}
