import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type LiveView, type Status, type Timeframe } from "../api/client";
import { CandleChart } from "../components/chart/CandleChart";
import { toSlots } from "../components/chart/chartData";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorState, LoadingState } from "../components/ui/StateView";
import { EventCard } from "../components/market/EventCard";
import { FedNewsCard } from "../components/market/FedNewsCard";
import { PositioningCard } from "../components/market/PositioningCard";
import { PositionsCard } from "../components/market/PositionsCard";
import { RegimeCard } from "../components/market/RegimeCard";
import { TechnicalCard } from "../components/market/TechnicalCard";
import { RulesCard } from "../components/market/RulesCard";
import { usePolling } from "../hooks/usePolling";
import type { Theme } from "../hooks/useTheme";
import { formatDateTime, formatNumber, formatPrice } from "../lib/format";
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
      <EventCard />
      <FedNewsCard />
      <RegimeCard key={`g-${symbol}`} symbol={symbol} />
      <TechnicalCard key={`t-${symbol}`} symbol={symbol} />
      <PositionsCard key={`o-${symbol}`} symbol={symbol} />
      <PositioningCard key={`p-${symbol}`} symbol={symbol} />
      <RulesCard key={symbol} symbol={symbol} />
    </div>
  );
}

function ChartPanel({ symbol, tf, theme }: { symbol: string; tf: Timeframe; theme: Theme }) {
  const { t } = useTranslation();
  const fetcher = useCallback(() => api.candles(symbol, tf), [symbol, tf]);
  const { data, loading, stale, refresh } = usePolling(fetcher, 15_000, 60_000);
  const slots = useMemo(() => (data ? toSlots(data.candles, tf) : []), [data, tf]);
  const liveFetcher = useCallback(() => api.live(symbol, tf), [symbol, tf]);
  const live = usePolling(liveFetcher, 1_000, 5_000);
  const running = !live.stale && live.data?.bar_status === "HEALTHY" ? live.data.bar : null;
  const gaps = slots.filter((s) => s.candle === null).length;

  return (
    <>
      <LiveStrip live={live.data} stale={live.stale || (!live.data && !live.loading)} />
      {body()}
    </>
  );

  function body() {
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
        <CandleChart slots={slots} running={running} theme={theme} label={t("market.chart", { symbol, tf: t(`market.tf.${tf}`) })} />
      </>
    );
  }
}

/** Giá sống. Phần nào cũ / chưa có thì ghi rõ ngay tại số đó; không bao giờ hiện số cũ như số mới. */
function LiveStrip({ live, stale }: { live: LiveView | null; stale: boolean }) {
  const { t } = useTranslation();
  const cell = (
    key: "price" | "bid" | "ask" | "spread" | "mark" | "funding",
    status: LiveView["quote_status"] | undefined, value: string | null,
  ) => {
    const st = stale && value ? "STALE" : (status ?? "MISSING");
    return (
      <div key={key} data-testid={`live-${key}`} data-status={st}>
        <dt>{t(`market.${key}`)}</dt>
        <dd className={st === "HEALTHY" ? "" : "live-old"}>
          {value ?? "—"}
          {st !== "HEALTHY" && (
            <Badge tone={st === "MISSING" ? "gold" : "loss"}>
              {t(st === "MISSING" ? "market.liveMissing" : "market.liveStale")}
            </Badge>
          )}
        </dd>
      </div>
    );
  };
  const q = live?.quote;
  const m = live?.mark;
  return (
    <>
      {stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("market.liveLoadError")}</span>
        </div>
      )}
      {live && live.errors.length > 0 && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("market.liveError", { codes: live.errors.join(", ") })}</span>
        </div>
      )}
      <dl className="live-strip">
        {cell("price", live?.bar_status, live?.bar ? formatPrice(Number(live.bar.close)) : null)}
        {cell("bid", live?.quote_status, q ? formatPrice(Number(q.bid)) : null)}
        {cell("ask", live?.quote_status, q ? formatPrice(Number(q.ask)) : null)}
        {cell("spread", live?.quote_status, q ? t("market.bps", { v: formatNumber(Number(q.spread_bps), 3) }) : null)}
        {cell("mark", live?.mark_status, m ? formatPrice(Math.round(Number(m.mark) * 100) / 100) : null)}
        {cell(
          "funding",
          live?.mark_status,
          m
            ? t("market.fundingAt", {
                rate: formatNumber(Number(m.funding_rate) * 100, 4),
                at: formatDateTime(m.next_funding_at).slice(0, 5),
              })
            : null,
        )}
      </dl>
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
