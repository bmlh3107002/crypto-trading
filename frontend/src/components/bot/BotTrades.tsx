import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { BotTrade, OpenTrade } from "../../api/client";
import { formatNumber, formatQty, formatShort, formatShortPrice, formatSignedMoney, pnlTone } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Money } from "../account/Money";

const price = (v: string | null | undefined) => (v ? formatShortPrice(v) : "—");
const DRILL = "drill-1";

function Head({ trade: x, children }: { trade: BotTrade; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <header className="trade-row__head">
      <strong>{x.symbol}</strong>
      <Badge tone={x.side === "LONG" ? "profit" : "loss"}>{t(`risk.side.${x.side}`)}</Badge>
      <Badge>x{x.leverage}</Badge>
      {x.source === DRILL && <Badge tone="info">{t("bot.trade.drill")}</Badge>}
      {children}
    </header>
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

/** Lệnh bot đang giữ. Số do sàn demo báo ở lần đọc gần nhất. */
export function HeldTrade({ trade: x }: { trade: OpenTrade }) {
  const { t } = useTranslation();
  const pnl = x.unrealized == null ? null : Number(x.unrealized);
  return (
    <div className="trade-row">
      <Head trade={x}>
        {pnl !== null && (
          <strong className={`trade-row__pnl tone-${pnlTone(pnl)}`}>{formatSignedMoney(pnl, "USDT")}</strong>
        )}
      </Head>
      <dl className="trade-row__facts">
        <Fact name={t("bot.trade.qty")}>{formatQty(x.qty)}</Fact>
        <Fact name={t("review.trade.entry")}>{price(x.entry)}</Fact>
        <Fact name={t("bot.trade.mark")}>{price(x.mark)}</Fact>
        <Fact name={t("bot.trade.stop")}>{price(x.stop)}</Fact>
        <Fact name={t("bot.trade.liquidation")}>{price(x.liquidation)}</Fact>
        <Fact name={t("bot.trade.margin")}>{x.margin ? `${formatNumber(Number(x.margin))} USDT` : "—"}</Fact>
        <Fact name={t("bot.trade.sentAt")}>{formatShort(x.sent_at)}</Fact>
        {x.exit_at && <Fact name={t("bot.trade.exitAt")}>{formatShort(x.exit_at)}</Fact>}
      </dl>
      <p className="trade-row__note">
        {x.closing ? (
          <Badge tone="gold">{t("bot.trade.closing")}</Badge>
        ) : x.protected ? (
          <Badge tone="profit">{t("bot.trade.protected")}</Badge>
        ) : (
          <Badge tone="loss">{t(x.filled ? "bot.trade.naked" : "bot.trade.pending")}</Badge>
        )}
      </p>
    </div>
  );
}

/** Một lệnh đã đóng. */
export function DoneTrade({ trade: x }: { trade: BotTrade }) {
  const { t } = useTranslation();
  const moved = x.stop !== x.first_stop && x.reason === "EXEC_STOP_HIT";
  return (
    <li className="trade-row">
      <Head trade={x}>
        {x.result == null ? (
          <span className="trade-row__pnl">
            <Badge tone="gold">{t("bot.trade.unknown")}</Badge>
          </span>
        ) : (
          <strong className={`trade-row__pnl tone-${pnlTone(Number(x.result))}`}>
            <Money value={x.result} unit="USDT" signed />
          </strong>
        )}
      </Head>
      <dl className="trade-row__facts">
        <Fact name={t("review.trade.time")}>
          {formatShort(x.sent_at)} → {formatShort(x.closed_at)}
        </Fact>
        <Fact name={t("bot.trade.qty")}>{formatQty(x.qty)}</Fact>
        <Fact name={t("review.trade.entry")}>{price(x.entry)}</Fact>
        <Fact name={t("review.trade.exit")}>{price(x.exit)}</Fact>
        {x.fee != null && <Fact name={t("review.trade.fees")}>{formatSignedMoney(-Number(x.fee), "USDT")}</Fact>}
        {x.funding != null && Math.abs(Number(x.funding)) >= 0.005 && (
          <Fact name={t("review.trade.funding")}>{formatSignedMoney(Number(x.funding), "USDT")}</Fact>
        )}
      </dl>
      <p className="trade-row__note">
        {t("bot.trade.why", {
          why: t(moved ? "bot.why.MOVED" : `bot.why.${x.reason}`, { defaultValue: t("bot.why.other", { code: x.reason }) }),
        })}
      </p>
    </li>
  );
}
