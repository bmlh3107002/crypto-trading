import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Status, type Timeframe } from "../api/client";
import { CandleChart } from "../components/chart/CandleChart";
import { toSlots } from "../components/chart/chartData";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import type { Theme } from "../hooks/useTheme";
import { formatDateTime } from "../lib/format";
import { CANDLE_TONE } from "../lib/tones";

const SYMBOLS = ["BTCUSDT", "ETHUSDT"] as const;
const TIMEFRAMES = ["1h", "4h", "1d"] as const satisfies readonly Timeframe[];

/** Trang Thị trường (DSH-02): nến đã đóng của BTC / ETH + trạng thái dữ liệu. */
export function MarketPage({ status, theme }: { status: Status | null; theme: Theme }) {
  const { t } = useTranslation();
  const [symbol, setSymbol] = useState<string>(SYMBOLS[0]);
  const [tf, setTf] = useState<Timeframe>("1h");
  const source = status?.candle_sources.find((c) => c.symbol === symbol && c.timeframe === tf);

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("market.title")}</h1>
          <p className="page__subtitle">{t("market.subtitle")}</p>
        </div>
      </div>
      <Card
        title={
          <span className="market-title">
            {symbol} · {t(`market.tf.${tf}`)}
            {source && (
              <Badge tone={CANDLE_TONE[source.status]} dot>
                {t(`candle.status.${source.status}`)}
              </Badge>
            )}
          </span>
        }
        actions={
          <div className="market-actions">
            <Choice label={t("market.symbol")} value={symbol} options={SYMBOLS} text={(s) => s} onChange={setSymbol} />
            <Choice
              label={t("market.timeframe")}
              value={tf}
              options={TIMEFRAMES}
              text={(x) => t(`market.tf.${x}`)}
              onChange={setTf}
            />
          </div>
        }
      >
        {source && source.status !== "HEALTHY" && (
          <div className="banner banner--warn" role="status">
            <span className="banner__body">
              {t(`candle.status.${source.status}`)}
              {source.last_open && ` · ${t("candle.lastOpen", { at: formatDateTime(source.last_open) })}`}
              {source.error && ` · ${t("candle.error", { code: source.error })}`}
            </span>
          </div>
        )}
        {/* key: đổi cặp / khung → dựng lại hoàn toàn, phản hồi cũ về trễ không thể hiện dưới tên mới */}
        <ChartPanel key={`${symbol}-${tf}`} symbol={symbol} tf={tf} theme={theme} />
      </Card>
    </div>
  );
}

function ChartPanel({ symbol, tf, theme }: { symbol: string; tf: Timeframe; theme: Theme }) {
  const { t } = useTranslation();
  const fetcher = useCallback(() => api.candles(symbol, tf), [symbol, tf]);
  const { data, loading, stale, refresh } = usePolling(fetcher, 15_000, 60_000);
  const slots = useMemo(() => (data ? toSlots(data.candles, tf) : []), [data, tf]);
  const gaps = slots.filter((s) => s.candle === null).length;

  if (!data) {
    return loading ? (
      <LoadingState label={t("common.loading")} />
    ) : (
      <ErrorState title={t("market.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
    );
  }
  if (slots.length === 0) return <EmptyState title={t("market.empty")} description={t("market.emptyDesc")} />;
  return (
    <>
      {stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("market.stale")}</span>
        </div>
      )}
      {gaps > 0 && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("market.gaps", { count: gaps })}</span>
        </div>
      )}
      <CandleChart slots={slots} theme={theme} label={t("market.chart", { symbol, tf: t(`market.tf.${tf}`) })} />
    </>
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  text,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly T[];
  text: (v: T) => string;
  onChange: (v: T) => void;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o} type="button" className="segmented__item" aria-pressed={o === value} onClick={() => onChange(o)}>
          {text(o)}
        </button>
      ))}
    </div>
  );
}
