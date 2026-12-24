import { useCallback, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type Review, type ReviewView } from "../api/client";
import { TradeRow } from "../components/account/TradeRow";
import { PnlCalendar } from "../components/pnl/PnlCalendar";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { Choice } from "../components/ui/Choice";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatMoney, formatNumber, formatSignedMoney, formatTime, pnlTone } from "../lib/format";

const PERIODS = ["7", "30", "90"] as const;
type Days = (typeof PERIODS)[number];
const signed = (v: number | string) => formatSignedMoney(Number(v), "USDT");
const isZero = (v: number | string) => Math.abs(Number(v)) < 0.005;
/** Ba số lẻ: trượt giá thường chỉ vài phần nghìn phần trăm. */
const percent = (v: string) => `${formatNumber(Number(v), 3)} %`;

/** MAN-06: các lệnh tự đánh đã kết thúc ra sao. Chỉ kể chuyện đã xảy ra, không dự báo gì. */
export function ReviewPage() {
  const { t } = useTranslation();
  const [days, setDays] = useState<Days>("30");
  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("review.title")}</h1>
          <p className="page__subtitle">{t("review.subtitle")}</p>
        </div>
        <Choice
          label={t("review.period")}
          value={days}
          options={PERIODS}
          text={(n) => t("review.days", { n })}
          onChange={setDays}
        />
      </div>
      <Calendar />
      <Period key={days} days={Number(days)} />
    </div>
  );
}

/** Lỗi hay chưa cài khóa thì phần bên dưới đã nói; ở đây chỉ hiện khi có số. */
function Calendar() {
  const { t } = useTranslation();
  const { data: v, stale } = usePolling(api.accountCalendar, 30_000, 90_000);
  if (!v || v.status !== "OK") return null;
  return (
    <PnlCalendar
      title={t("pnl.title")}
      desc={t("pnl.realDesc")}
      days={v.days}
      since={v.since ?? null}
      badge={v.env && <Badge tone={v.env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${v.env}`)}</Badge>}
      warning={stale ? t("review.stale") : !v.read_at ? t("review.reading") : null}
    />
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
  return (
    <>
      {stale && <Banner tone="error">{t("review.stale")}</Banner>}
      <Summary review={r} />
      {r.rules.length > 0 && <Rules review={r} />}
      <Card title={t("review.list")} description={t("review.listDesc")}>
        {r.trades.length > 0 ? (
          <ul className="trade-list">
            {r.trades.map((x, i) => (
              <TradeRow key={`${x.symbol}|${x.side}|${x.opened_at}|${i}`} trade={x} />
            ))}
          </ul>
        ) : (
          <p className="card__desc">{t("review.none")}</p>
        )}
        {r.more > 0 && <p className="card__desc">{t("review.more", { n: r.more })}</p>}
      </Card>
    </>
  );
}

function Off({ view: v }: { view: ReviewView }) {
  const { t } = useTranslation();
  const status = v.status === "OFF" || v.status === "BAD_CONFIG" || v.status === "KEY_UNSAFE" ? v.status : "UNREADABLE";
  return <Banner tone={status === "OFF" ? "info" : "error"}>{t(`account.status.${status}`)}</Banner>;
}

function Summary({ review: r }: { review: Review }) {
  const { t } = useTranslation();
  const rest = Number(r.booked) - Number(r.result);
  const unseen = r.closed - r.judged;
  const lacks = r.missing > 0 || r.partial > 0 || r.odd.length > 0;
  return (
    <Card
      className="account-card"
      title={t("review.summary")}
      actions={<Badge tone={r.env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${r.env}`)}</Badge>}
    >
      {!r.read_at && <Banner tone="warn">{t("review.reading")}</Banner>}
      {lacks && (
        <Banner tone="warn">
          {t("review.lacks")}
          {r.missing > 0 && <div>{t("review.missing", { n: r.missing })}</div>}
          {r.partial > 0 && <div>{t("review.partial", { n: r.partial })}</div>}
          {r.odd.length > 0 && <div>{t("review.odd", { list: r.odd.join(", ") })}</div>}
        </Banner>
      )}
      {r.closed > 0 && !r.enough && <Banner tone="info">{t("review.notEnough", { n: r.closed, need: r.need })}</Banner>}
      <dl className="live-strip">
        <Item name={t("review.closed")} note={r.closed > 0 && t("review.winLoss", { wins: r.wins, losses: r.losses })}>
          {t("review.trades", { n: r.closed })}
        </Item>
        {r.closed > 0 && (
          <>
            <Item name={t("review.result")} note={t("review.afterCosts")}>
              <Badge tone={isZero(r.result) ? "neutral" : pnlTone(Number(r.result))}>{signed(r.result)}</Badge>
            </Item>
            <Item
              name={t("review.fees")}
              note={!isZero(r.funding) && t("account.loss.funding", { amount: signed(r.funding) })}
            >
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
          </>
        )}
      </dl>
      <p className="card__desc">
        {t("review.booked", { amount: signed(r.booked) })}
        {!isZero(rest) && <> {t("review.bookedRest", { amount: formatMoney(Math.abs(rest), "USDT") })}</>}
        {r.read_at && <> {t("review.readAt", { at: formatTime(r.read_at) })}</>}
      </p>
    </Card>
  );
}

function Rules({ review: r }: { review: Review }) {
  const { t } = useTranslation();
  return (
    <Card title={t("review.rules.title")} description={t("review.rules.desc", { n: r.judged })}>
      <ul className="rule-list">
        {r.rules.map((x) => (
          <li key={x.code}>
            <span>{t(`review.rule.${x.code}`, { defaultValue: t("review.otherCode", { code: x.code }) })}</span>
            <span>{t("review.trades", { n: x.trades })}</span>
            <strong className={`tone-${pnlTone(Number(x.result))}`}>{signed(x.result)}</strong>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Banner({ tone, children }: { tone: "info" | "warn" | "error"; children: ReactNode }) {
  return (
    <div className={`banner banner--${tone}`} role={tone === "error" ? "alert" : "status"}>
      <div className="banner__body">{children}</div>
    </div>
  );
}

function Item({ name, note, children }: { name: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>
        {children} {note && <small>{note}</small>}
      </dd>
    </div>
  );
}
