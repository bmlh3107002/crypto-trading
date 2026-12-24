import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type LossBook, type LossPeriod } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatMoney, formatShort, formatSignedMoney, formatTime, pnlTone } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** Như ``NEAR_LOSS_PERCENT`` ở máy chủ: từ mức này Telegram bắt đầu nhắc. */
export const NEAR_PERCENT = 80;
const usdt = (v: number | string) => formatMoney(Number(v), "USDT");
const signed = (v: string) => formatSignedMoney(Number(v), "USDT");
/** Chỗ còn lại: làm tròn xuống, để không hiện nhiều hơn thật. */
const floorUsdt = (v: string) => usdt(Math.floor(Number(v) * 100 + 1e-6) / 100);
const isZero = (v: string) => Math.abs(Number(v)) < 0.005;

/** Lịch sử có thể còn thiếu: không được coi là số chốt. */
export const incomplete = (b: LossBook) =>
  Number(b.unexplained) !== 0 || b.unpriced.length > 0 || b.unknown_kinds.length > 0;

/** MAN-05: hôm nay, tuần này đã lãi lỗ bao nhiêu và còn cách mức bao xa. Mọi số do máy chủ tính từ lịch sử của sàn. */
export function LossCard() {
  const { t } = useTranslation();
  const { data: v, loading, stale } = usePolling(api.accountLedger, 5_000, 20_000);
  if (!v && loading) return null;
  const b = v && !stale && v.status === "OK" ? v.book : null;
  return (
    <Card className="account-card" title={t("account.loss.title")} description={t("account.loss.desc")}>
      {b ? (
        <Book book={b} />
      ) : v && !stale && v.status === "PENDING" ? (
        <p className="card__desc">{t("account.loss.pending")}</p>
      ) : (
        <Banner tone="error">
          {t("account.loss.unknown")}
          {v && !stale && v.problem && <> {t(v.problem === "TOO_MANY" ? "account.loss.tooMany" : `account.problem.${v.problem}`)}</>}
        </Banner>
      )}
    </Card>
  );
}

function Book({ book: b }: { book: LossBook }) {
  const { t } = useTranslation();
  return (
    <>
      {incomplete(b) && (
        <Banner tone="warn">
          {t("account.loss.incomplete")}
          {Number(b.unexplained) !== 0 && <div>{t("account.loss.unexplained", { amount: signed(b.unexplained) })}</div>}
          {b.unpriced.length > 0 && <div>{t("account.loss.unpriced", { list: b.unpriced.join(", ") })}</div>}
          {b.unknown_kinds.length > 0 && <div>{t("account.loss.unknownKinds", { list: b.unknown_kinds.join(", ") })}</div>}
        </Banner>
      )}
      <Period name="day" period={b.day} floating={b.floating} />
      <Period name="week" period={b.week} floating={b.floating} />
      <p className="card__desc">
        {t(b.capital === null ? "account.loss.noProfile" : "account.loss.base")}{" "}
        {t("account.loss.readAt", { at: formatTime(b.history_at) })}
      </p>
    </>
  );
}

function Period({ name, period: p, floating }: { name: "day" | "week"; period: LossPeriod; floating: string }) {
  const { t } = useTranslation();
  const limit = Number(p.limit);
  const percent = limit > 0 ? Math.floor((Number(p.used) / limit) * 100 + 1e-6) : null;
  const until = formatShort(p.until);
  const result = isZero(p.realized)
    ? t("account.loss.even")
    : t(Number(p.realized) < 0 ? "account.loss.lost" : "account.loss.won", { amount: usdt(Math.abs(Number(p.realized))) });
  const parts = [
    !isZero(p.fees) && t("account.loss.fees", { amount: signed(p.fees) }),
    !isZero(p.funding) && t("account.loss.funding", { amount: signed(p.funding) }),
  ].filter(Boolean);
  return (
    <section aria-label={t(`account.loss.${name}`)}>
      <h3 className="card__desc">
        {t(`account.loss.${name}`)} <small>{t("account.loss.until", { at: until })}</small>
      </h3>
      {p.hit ? (
        <Banner tone="error">
          {t(`account.loss.hit.${name}`, { limit: usdt(p.limit), at: until })}
          {Number(p.realized) - Number(p.worst) >= 0.005 && <> {t("account.loss.worst", { amount: usdt(-Number(p.worst)) })}</>}
        </Banner>
      ) : (
        percent !== null &&
        percent >= NEAR_PERCENT && (
          <Banner tone="warn">{t(percent >= 100 ? "account.loss.closing" : "account.loss.near", { limit: usdt(p.limit) })}</Banner>
        )
      )}
      <dl className="live-strip">
        <Item name={t("account.loss.realized")} note={parts.length > 0 && t("account.loss.parts", { list: parts.join(", ") })}>
          <Badge tone={isZero(p.realized) ? "neutral" : pnlTone(Number(p.realized))}>{result}</Badge>
        </Item>
        {!isZero(floating) && (
          <Item name={t("account.loss.floating")} note={t("account.loss.floatingNote")}>
            {usdt(-Number(floating))}
          </Item>
        )}
        <Item name={t("account.loss.limit")} note={t(`account.loss.limitNote.${name}`, { base: usdt(p.base) })}>
          {usdt(p.limit)}
        </Item>
        <Item name={t("account.loss.left")} note={!p.hit && percent !== null && t("account.loss.used", { percent })}>
          {floorUsdt(p.left)}
        </Item>
      </dl>
      {!isZero(p.moved) && <p className="card__desc">{t("account.loss.moved", { amount: signed(p.moved) })}</p>}
    </section>
  );
}

function Banner({ tone, children }: { tone: "warn" | "error"; children: ReactNode }) {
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
