import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type Review, type ReviewView } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatMoney, formatNumber, formatSignedMoney, formatTime, pnlTone } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Choice } from "../ui/Choice";
import { ErrorState, LoadingState } from "../ui/StateView";
import { ClosedList } from "./ClosedList";
import { Banner, Item } from "./MoneyFrame";
import { RealRow } from "./TradeRow";

const PERIODS = ["7", "30", "90"] as const;
type Days = (typeof PERIODS)[number];
const signed = (v: number | string) => formatSignedMoney(Number(v), "USDT");
const isZero = (v: number | string) => Math.abs(Number(v)) < 0.005;
/** Ba số lẻ: trượt giá thường chỉ vài phần nghìn phần trăm. */
const percent = (v: string) => `${formatNumber(Number(v), 3)} %`;

/** MAN-06: các lệnh tự đánh đã kết thúc ra sao. Chỉ kể chuyện đã xảy ra, không dự báo gì. */
export function ClosedTrades() {
  const { t } = useTranslation();
  const [days, setDays] = useState<Days>("30");
  return (
    <>
      <Choice
        label={t("review.period")}
        value={days}
        options={PERIODS}
        text={(n) => t("review.days", { n })}
        onChange={setDays}
      />
      <Period key={days} days={Number(days)} />
    </>
  );
}

function Period({ days }: { days: number }) {
  const { t } = useTranslation();
  const load = useCallback(() => api.accountReview(days), [days]);
  const { data: v, loading, stale, refresh } = usePolling(load, 30_000, 90_000);
  if (!v) {
    return loading ? (
      <LoadingState label={t("common.loading")} />
    ) : (
      <ErrorState title={t("review.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
    );
  }
  if (!v.review) return <Off view={v} />;
  const r = v.review;
  // Lệnh đang mở đã nằm ở khối Vị thế đang mở.
  const done = r.trades.filter((x) => x.closed_at !== null);
  const lacks = r.missing > 0 || r.partial > 0 || r.odd.length > 0;
  return (
    <>
      {stale && <Banner tone="error">{t("review.stale")}</Banner>}
      {!r.read_at && <Banner tone="warn">{t("review.reading")}</Banner>}
      {lacks && (
        <Banner tone="warn">
          {t("review.lacks")}
          {r.missing > 0 && <div>{t("review.missing", { n: r.missing })}</div>}
          {r.partial > 0 && <div>{t("review.partial", { n: r.partial })}</div>}
          {r.odd.length > 0 && <div>{t("review.odd", { list: r.odd.join(", ") })}</div>}
        </Banner>
      )}
      <ClosedList
        empty={t(lacks || !r.read_at ? "review.noneYet" : "review.none")}
        rows={done.map((x, i) => (
          <RealRow key={`${x.symbol}|${x.side}|${x.opened_at}|${i}`} trade={x} />
        ))}
        note={r.more > 0 && t("review.more", { n: r.more })}
      />
      {r.closed > 0 && (
        <details className="closed-more">
          <summary>{t("review.summary")}</summary>
          <Totals review={r} />
          {r.rules.length > 0 && <Rules review={r} />}
        </details>
      )}
    </>
  );
}

function Off({ view: v }: { view: ReviewView }) {
  const { t } = useTranslation();
  const status = v.status === "OFF" || v.status === "BAD_CONFIG" || v.status === "KEY_UNSAFE" ? v.status : "UNREADABLE";
  return (
    <p className="card__desc" role={status === "UNREADABLE" ? "status" : undefined}>
      {t(status === "UNREADABLE" ? "review.unread" : "money.needKey")}
    </p>
  );
}

function Totals({ review: r }: { review: Review }) {
  const { t } = useTranslation();
  const rest = Number(r.booked) - Number(r.result);
  const unseen = r.closed - r.judged;
  return (
    <section aria-label={t("review.summary")}>
      {!r.enough && <Banner tone="info">{t("review.notEnough", { n: r.closed, need: r.need })}</Banner>}
      <dl className="live-strip">
        <Item name={t("review.closed")} note={t("review.winLoss", { wins: r.wins, losses: r.losses })}>
          {t("review.trades", { n: r.closed })}
        </Item>
        <Item name={t("review.result")} note={t("review.afterCosts")}>
          <Badge tone={isZero(r.result) ? "neutral" : pnlTone(Number(r.result))}>{signed(r.result)}</Badge>
        </Item>
        <Item name={t("review.fees")} note={!isZero(r.funding) && t("limits.funding", { amount: signed(r.funding) })}>
          {signed(r.fees)}
        </Item>
        <Item
          name={t("review.slip")}
          note={
            r.slips
              ? t("review.slipNote", {
                  n: r.slips.count,
                  worst: percent(r.slips.worst),
                  assumed: percent(r.assumed_slip),
                  over: r.slips.over,
                })
              : t("review.noSlip")
          }
        >
          {r.slips ? percent(r.slips.mean) : "—"}
        </Item>
        <Item name={t("review.broke")} note={unseen > 0 && t("review.unseen", { n: unseen })}>
          {r.judged > 0 ? t("review.brokeOf", { n: r.broke, all: r.judged }) : "—"}
        </Item>
      </dl>
      <p className="card__desc">
        {t("review.booked", { amount: signed(r.booked) })}
        {!isZero(rest) && <> {t("review.bookedRest", { amount: formatMoney(Math.abs(rest), "USDT") })}</>}
        {r.read_at && <> {t("review.readAt", { at: formatTime(r.read_at) })}</>}
      </p>
    </section>
  );
}

function Rules({ review: r }: { review: Review }) {
  const { t } = useTranslation();
  return (
    <section aria-label={t("review.rules.title")}>
      <h3 className="trade-row__head">{t("review.rules.title")}</h3>
      <p className="card__desc">{t("review.rules.desc", { n: r.judged })}</p>
      <ul className="rule-list">
        {r.rules.map((x) => (
          <li key={x.code}>
            <span>{t(`review.rule.${x.code}`, { defaultValue: t("review.otherCode", { code: x.code }) })}</span>
            <span>{t("review.trades", { n: x.trades })}</span>
            <strong className={`tone-${pnlTone(Number(x.result))}`}>{signed(x.result)}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}
