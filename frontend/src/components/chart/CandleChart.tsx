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
import type { LiveView } from "../../api/client";
import { slotTime, type Slot } from "./chartData";

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

type RunningBar = NonNullable<LiveView["bar"]>;

/** Nến + khối lượng; ``running`` = nến chưa đóng, vẽ thêm ở cuối, luôn ghi rõ "đang chạy". Nguồn: gold_trading@72b7dd2 ``PriceChart.tsx`` (bỏ EMA/RSI/S-R — GĐ3). */
export function CandleChart({
  slots,
  running,
  label,
  theme,
}: {
  slots: Slot[];
  running: RunningBar | null;
  label: string;
  theme: Theme;
}) {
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

  // Nến đang chạy: chỉ vẽ khi nằm SAU nến đã đóng cuối (nến đó vừa đóng thì bản đã lưu được ưu tiên).
  const runTime = running ? slotTime(running.open_time, slots) : null;
  const live = running && runTime != null && runTime > slots[slots.length - 1].time ? running : null;
  useEffect(() => {
    const c = ref.current;
    if (!c || !live || runTime == null) return;
    const [open, high, low, close] = [live.open, live.high, live.low, live.close].map(Number);
    c.bars.update({ time: runTime, open, high, low, close });
    c.vol.update({ time: runTime, value: Number(live.volume), color: css(close >= open ? "--profit-bg" : "--loss-bg") });
  }, [live, runTime, slots, theme]);

  const onLive = live != null && (hover == null || hover === runTime);
  const shown = onLive
    ? live
    : (hover != null ? slots.find((s) => (s.time as number) === hover) : slots[slots.length - 1])?.candle;
  const tone = shown && Number(shown.close) >= Number(shown.open) ? "tone-profit" : "tone-loss";
  return (
    <div className="price-chart">
      {shown && (
        <dl className="chart-legend" data-testid="chart-legend">
          <div>
            <dt>{t("market.openTime")}</dt>
            <dd>
              {formatDateTime(shown.open_time)}
              {onLive && ` (${t("market.running")})`}
            </dd>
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
