import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { BotTrade, ReviewTrade } from "../../api/client";
import { formatNumber, formatQty, formatShort, formatShortPrice, pnlTone } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Money } from "./Money";

const DASH = "—";
const isZero = (v: string) => Math.abs(Number(v)) < 0.005;
const price = (v: string | null | undefined) => (v ? formatShortPrice(v) : DASH);

interface Line {
  symbol: string;
  side: BotTrade["side"];
  leverage?: number;
  tag?: string;
  opened_at: string;
  closed_at: string | null | undefined;
  qty: string;
  entry: string | null | undefined;
  exit: string | null | undefined;
  /** Số âm là tiền đã trả. */
  fees: string | null;
  funding: string | null;
  /** ``null`` = chưa rõ, không ghi 0. */
  result: string | null;
}

/** Một lệnh đã đóng: tiền thật và tiền giả cùng một kiểu dòng, chỉ khác phần ghi chú bên dưới. */
function Row({ line: x, children }: { line: Line; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <li className="trade-row">
      <header className="trade-row__head">
        <strong>{x.symbol}</strong>
        <Badge tone={x.side === "LONG" ? "profit" : "loss"}>{t(`side.${x.side}`)}</Badge>
        {x.leverage !== undefined && <Badge>x{x.leverage}</Badge>}
        {x.tag && <Badge tone="info">{x.tag}</Badge>}
        {x.result === null ? (
          <span className="trade-row__pnl">
            <Badge tone="gold">{t("bot.trade.unknown")}</Badge>
          </span>
        ) : (
          <strong className={`trade-row__pnl tone-${pnlTone(Number(x.result))}`}>
            <Money value={x.result} unit="USDT" signed />
          </strong>
        )}
      </header>
      <dl className="trade-row__facts">
        <Fact name={t("review.trade.time")}>
          {formatShort(x.opened_at)} → {formatShort(x.closed_at)}
        </Fact>
        <Fact name={t("review.trade.qty")}>{formatQty(x.qty)}</Fact>
        <Fact name={t("review.trade.entry")}>{price(x.entry)}</Fact>
        <Fact name={t("review.trade.exit")}>{price(x.exit)}</Fact>
        {x.fees !== null && (
          <Fact name={t("review.trade.fees")}>
            <Money value={x.fees} unit="USDT" signed />
          </Fact>
        )}
        {x.funding !== null && !isZero(x.funding) && (
          <Fact name={t("review.trade.funding")}>
            <Money value={x.funding} unit="USDT" signed />
          </Fact>
        )}
      </dl>
      {children}
    </li>
  );
}

/** Lệnh của bot tiền giả. */
export function BotRow({ trade: x }: { trade: BotTrade }) {
  const { t } = useTranslation();
  const why = t(x.stop !== x.first_stop && x.reason === "EXEC_STOP_HIT" ? "bot.why.MOVED" : `bot.why.${x.reason}`, {
    defaultValue: t("bot.why.other", { code: x.reason }),
  });
  return (
    <Row
      line={{
        ...x,
        tag: t(`bot.rule.${x.source}`, { defaultValue: x.source }),
        opened_at: x.sent_at,
        closed_at: x.closed_at,
        entry: x.entry,
        exit: x.exit,
        fees: x.fee == null ? null : String(-Number(x.fee)),
        funding: x.funding ?? null,
        result: x.result ?? null,
      }}
    >
      <p className="trade-row__note">
        {t("bot.trade.why", {
          // Hết giờ giữ: mỗi luật một giờ khác nhau.
          why: x.reason === "EXEC_TIME_UP" ? t(`bot.timeUp.${x.source}`, { defaultValue: why }) : why,
        })}
      </p>
    </Row>
  );
}

/** MAN-06: lệnh người dùng tự đánh, đúng như các lần khớp trên sàn. */
export function RealRow({ trade: x }: { trade: ReviewTrade }) {
  const { t } = useTranslation();
  const rule = (kind: "rule" | "unknown", code: string) =>
    t(`review.${kind}.${code}`, { defaultValue: t("review.otherCode", { code }) });
  return (
    <Row line={{ ...x, fees: x.fees, funding: x.funding, result: x.result }}>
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
    </Row>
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
