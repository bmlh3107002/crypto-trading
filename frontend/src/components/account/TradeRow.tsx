import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { ReviewTrade } from "../../api/client";
import { formatNumber, formatQty, formatShort, formatShortPrice, pnlTone } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Money } from "./Money";

const DASH = "—";
const isZero = (v: string) => Math.abs(Number(v)) < 0.005;

/** MAN-06: một lệnh đã xong (hoặc đang mở), đúng như các lần khớp trên sàn. */
export function TradeRow({ trade: x }: { trade: ReviewTrade }) {
  const { t } = useTranslation();
  const open = x.closed_at === null;
  const rule = (kind: "rule" | "unknown", code: string) =>
    t(`review.${kind}.${code}`, { defaultValue: t("review.otherCode", { code }) });
  return (
    <li className="trade-row">
      <header className="trade-row__head">
        <strong>{x.symbol}</strong>
        <Badge tone={x.side === "LONG" ? "profit" : "loss"}>{t(`risk.side.${x.side}`)}</Badge>
        {open && <Badge tone="info">{t("review.trade.open")}</Badge>}
        <strong className={`trade-row__pnl tone-${pnlTone(Number(x.result))}`}>
          <Money value={x.result} unit="USDT" signed />
        </strong>
      </header>
      <dl className="trade-row__facts">
        <Fact name={t("review.trade.time")}>
          {formatShort(x.opened_at)} → {open ? t("review.trade.now") : formatShort(x.closed_at)}
        </Fact>
        <Fact name={t("review.trade.qty")}>{formatQty(x.qty)}</Fact>
        <Fact name={t("review.trade.entry")}>{x.entry ? formatShortPrice(x.entry) : DASH}</Fact>
        <Fact name={t("review.trade.exit")}>{x.exit ? formatShortPrice(x.exit) : DASH}</Fact>
        <Fact name={t("review.trade.fees")}>
          <Money value={x.fees} unit="USDT" signed />
        </Fact>
        {!isZero(x.funding) && (
          <Fact name={t("review.trade.funding")}>
            <Money value={x.funding} unit="USDT" signed />
          </Fact>
        )}
      </dl>
      {(x.stops ?? []).map((s, i) => (
        <p key={i} className="trade-row__note">
          {t(Number(s.slip) > 0 ? "review.trade.slipWorse" : Number(s.slip) < 0 ? "review.trade.slipBetter" : "review.trade.slipNone", {
            trigger: formatShortPrice(s.trigger),
            price: formatShortPrice(s.price),
            percent: formatNumber(Math.abs(Number(s.slip)), 3),
          })}
        </p>
      ))}
      {x.unpriced && <p className="trade-row__note tone-gold">{t("review.trade.unpriced")}</p>}
      {!x.rules ? (
        <p className="trade-row__note">{t("review.trade.notSeen")}</p>
      ) : (
        <>
          {x.rules.broken.length > 0 ? (
            <ul className="trade-row__rules" aria-label={t("review.rules.title")}>
              {x.rules.broken.map((code) => (
                <li key={code}>
                  <Badge tone="gold">{rule("rule", code)}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="trade-row__note">
              {t(x.rules.unknown.length > 0 || !x.rules.settled ? "review.trade.cleanSoFar" : "review.trade.clean")}
            </p>
          )}
          {x.rules.unknown.length > 0 && (
            <p className="trade-row__note">
              {t("review.trade.unknown", { list: x.rules.unknown.map((c) => rule("unknown", c)).join(", ") })}
            </p>
          )}
          {!x.rules.settled && <p className="trade-row__note">{t("review.trade.tooShort")}</p>}
        </>
      )}
    </li>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
