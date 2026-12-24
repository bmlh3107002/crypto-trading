import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { BotView, LedgerView, LossBook, LossPeriod, RiskBudget, RiskProfile } from "../../api/client";
import { floorUsdt, formatMoney, formatNumber, formatShort, formatSignedMoney, formatTime, pnlTone } from "../../lib/format";
import { lossLockKey } from "../../lib/lossLock";
import { Badge } from "../ui/Badge";
import { incomplete } from "./figures";
import { Banner, Item } from "./MoneyFrame";

/** Như ``NEAR_LOSS_PERCENT`` ở máy chủ: từ mức này Telegram bắt đầu nhắc. */
export const NEAR_PERCENT = 80;
const usdt = (v: number | string) => formatMoney(Number(v), "USDT");
const signed = (v: number | string) => formatSignedMoney(Number(v), "USDT");
const isZero = (v: string) => Math.abs(Number(v)) < 0.005;
/** 5 → "5", 7,5 → "7,50" */
export const percentText = (v: number) => `${formatNumber(v, Math.abs(v - Math.round(v)) < 0.005 ? 0 : 2)} %`;

/** Một kỳ (ngày hoặc tuần), cùng một dạng cho tiền thật và tiền giả. */
interface Limit {
  name: "day" | "week";
  realized: string;
  limit: string;
  base: string;
  left: string;
  until: string;
  /** Phần trăm đang áp dụng cho kỳ này. ``null`` = chưa có vốn để tính. */
  percent: number | null;
  /** Đã dùng bao nhiêu phần trăm của mức. */
  used: number | null;
  /** Số người dùng vừa đặt, có thể lớn hơn số đang áp dụng. */
  typed: number | null;
  /** Phí và funding nằm trong ``realized``. */
  parts?: ReactNode;
  floating?: string;
  /** Đã chạm mức, hoặc sắp chạm. */
  alert?: ReactNode;
  hit: boolean;
  extra?: ReactNode;
}

function Row({ row: p }: { row: Limit }) {
  const { t } = useTranslation();
  const result = isZero(p.realized)
    ? t("limits.even")
    : t(Number(p.realized) < 0 ? "limits.lost" : "limits.won", { amount: usdt(Math.abs(Number(p.realized))) });
  // Kỳ đã có lệnh thì nâng số không nới mức của kỳ đó: phải nói, không thì tưởng chưa lưu được.
  const later = p.typed !== null && p.percent !== null && p.typed > p.percent + 0.005;
  return (
    <section aria-label={t(`limits.${p.name}`)}>
      <h3 className="card__desc">
        {t(`limits.${p.name}`)} <small>{t("limits.until", { at: formatShort(p.until) })}</small>
      </h3>
      {p.alert}
      <dl className="live-strip">
        <Item name={t("limits.realized")} note={p.parts}>
          <Badge tone={isZero(p.realized) ? "neutral" : pnlTone(Number(p.realized))}>{result}</Badge>
        </Item>
        {p.floating && !isZero(p.floating) && (
          <Item name={t("limits.floating")} note={t("limits.floatingNote")}>
            {usdt(-Number(p.floating))}
          </Item>
        )}
        <Item
          name={t("limits.limit")}
          note={p.percent !== null && t("limits.limitNote", { percent: percentText(p.percent), base: usdt(p.base) })}
        >
          {usdt(p.limit)}
        </Item>
        <Item name={t("limits.left")} note={!p.hit && p.used !== null && t("limits.used", { percent: p.used })}>
          {floorUsdt(p.left)}
        </Item>
      </dl>
      {later && <p className="card__desc">{t(`limits.later.${p.name}`, { typed: percentText(p.typed!) })}</p>}
      {p.extra}
    </section>
  );
}

const usedOf = (used: number, limit: number) => (limit > 0 ? Math.floor((used / limit) * 100 + 1e-6) : null);

/** MAN-05: tiền thật. Mọi số do máy chủ tính từ lịch sử của sàn; chưa đọc được thì không hiện số nào. */
export function RealLimits({
  ledger: v,
  stale,
  loading,
  profile,
}: {
  ledger: LedgerView | null;
  stale: boolean;
  loading: boolean;
  profile: RiskProfile | null;
}) {
  const { t } = useTranslation();
  if (!v && loading) return null;
  const b = v && !stale && v.status === "OK" ? (v.book ?? null) : null;
  if (b) return <Book book={b} profile={profile} />;
  if (v && !stale && v.status === "PENDING") return <p className="card__desc">{t("limits.pending")}</p>;
  return (
    <Banner tone="error">
      {t("limits.unknown")}
      {v && !stale && v.problem && <> {t(v.problem === "TOO_MANY" ? "limits.tooMany" : `account.problem.${v.problem}`)}</>}
    </Banner>
  );
}

function Book({ book: b, profile }: { book: LossBook; profile: RiskProfile | null }) {
  const { t } = useTranslation();
  const row = (name: "day" | "week", p: LossPeriod): Limit => {
    const used = usedOf(Number(p.used), Number(p.limit));
    const parts = [
      !isZero(p.fees) && t("limits.fees", { amount: signed(p.fees) }),
      !isZero(p.funding) && t("limits.funding", { amount: signed(p.funding) }),
    ].filter(Boolean);
    return {
      name,
      realized: p.realized,
      limit: p.limit,
      base: p.base,
      left: p.left,
      until: p.until,
      percent: Number(p.percent),
      used,
      typed: profile ? Number(name === "day" ? profile.daily_loss_percent : profile.weekly_loss_percent) : null,
      parts: parts.length > 0 && t("limits.parts", { list: parts.join(", ") }),
      floating: b.floating,
      hit: p.hit,
      alert: p.hit ? (
        <Banner tone="error">
          {t(`limits.hit.${name}`, { limit: usdt(p.limit), at: formatShort(p.until) })}
          {Number(p.realized) - Number(p.worst) >= 0.005 && <> {t("limits.worst", { amount: usdt(-Number(p.worst)) })}</>}
        </Banner>
      ) : (
        used !== null &&
        used >= NEAR_PERCENT && (
          <Banner tone="warn">{t(used >= 100 ? "limits.closing" : "limits.near", { limit: usdt(p.limit) })}</Banner>
        )
      ),
      extra: !isZero(p.moved) && <p className="card__desc">{t("limits.moved", { amount: signed(p.moved) })}</p>,
    };
  };
  return (
    <div className="limits">
      {incomplete(b) && (
        <Banner tone="warn">
          {t("limits.incomplete")}
          {Number(b.unexplained) !== 0 && <div>{t("limits.unexplained", { amount: signed(b.unexplained) })}</div>}
          {b.unpriced.length > 0 && <div>{t("limits.unpriced", { list: b.unpriced.join(", ") })}</div>}
          {b.unknown_kinds.length > 0 && <div>{t("limits.unknownKinds", { list: b.unknown_kinds.join(", ") })}</div>}
        </Banner>
      )}
      <Row row={row("day", b.day)} />
      <Row row={row("week", b.week)} />
      <p className="card__desc">
        {t(b.capital === null ? "limits.noProfile" : "limits.base")} {t("limits.readAt", { at: formatTime(b.history_at) })}
      </p>
    </div>
  );
}

/** LED-01, LED-02: tiền giả. Bot tự ghi và tự dừng theo sổ này; không gồm lệnh tập. */
export function BotLimits({ budget: b, profile }: { budget: RiskBudget; profile: BotView["profile"] }) {
  const { t } = useTranslation();
  const row = (name: "day" | "week", p: RiskBudget["day"]): Limit => {
    const base = Number(p.base);
    const limit = Number(p.limit);
    const hit = b.lock !== null && b.lock.by === (name === "day" ? "DAY" : "WEEK");
    return {
      name,
      realized: p.pnl,
      limit: p.limit,
      base: p.base,
      left: p.left,
      until: p.until,
      percent: base > 0 ? Math.round((limit / base) * 1e4) / 100 : null,
      // ``left`` đã trừ cả phần lệnh đang mở có thể lỗ.
      used: usedOf(Math.max(limit - Number(p.left), 0), limit),
      typed: profile ? Number(name === "day" ? profile.daily_loss_percent : profile.weekly_loss_percent) : null,
      hit,
      alert: hit && b.lock && (
        <Banner tone="error">{t(`limits.lock.${lossLockKey(b.lock)}`, { at: formatShort(b.lock.until) })}</Banner>
      ),
    };
  };
  return (
    <div className="limits">
      <Row row={row("day", b.day)} />
      <Row row={row("week", b.week)} />
      <p className="card__desc">
        {t("limits.next", { equity: usdt(b.equity), allowed: usdt(b.allowed) })}{" "}
        {t(`limits.by.${b.lock ? "LOCK" : b.limited_by}`)} {t("limits.noDrill")}
      </p>
    </div>
  );
}
