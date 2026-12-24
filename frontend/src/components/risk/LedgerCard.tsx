import { useTranslation } from "react-i18next";
import type { LedgerTrade, RiskBudget } from "../../api/client";
import { formatMoney, formatNumber, formatShort, formatSignedMoney, pnlTone } from "../../lib/format";
import { lossLockKey } from "../../lib/lossLock";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

const usdt = (v: number | string) => formatMoney(Number(v), "USDT");

/** LED-01, LED-02: bot còn được lỗ bao nhiêu. Chỉ xem, không sửa được sổ. */
export function LedgerCard({ budget: b, trades, title, desc }: {
  budget: RiskBudget;
  /** Không truyền thì không có bảng lệnh. */
  trades?: LedgerTrade[];
  title?: string;
  desc?: string;
}) {
  const { t } = useTranslation();
  const result = (p: RiskBudget["day"]) => {
    const pnl = Number(p.pnl);
    return pnl === 0 ? t("risk.ledger.even") : t(pnl < 0 ? "risk.ledger.lost" : "risk.ledger.won", { pnl: usdt(Math.abs(pnl)) });
  };
  const until = (p: RiskBudget["day"]) => t("risk.ledger.periodNote", { limit: usdt(p.limit), at: formatShort(p.until) });
  const items = [
    ["equity", usdt(b.equity), Number(b.realized) !== 0 && t("risk.ledger.equityNote", {
      capital: formatNumber(Number(b.capital)), pnl: formatSignedMoney(Number(b.realized), "USDT") })],
    ["next", usdt(b.allowed), t(`risk.ledger.by.${b.lock ? "LOCK" : b.limited_by}`)],
    ["open", usdt(b.held), t("risk.ledger.openNote", { left: usdt(b.open_left) })],
    ["day", result(b.day), until(b.day)],
    ["week", result(b.week), until(b.week)],
  ] as const;
  return (
    <Card title={title ?? t("risk.ledger.title")} description={desc ?? t("risk.ledger.desc")}>
      {b.lock && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">
            {t(`risk.ledger.lock.${lossLockKey(b.lock)}`, { at: formatShort(b.lock.until) })}
          </span>
        </div>
      )}
      <dl className="live-strip">
        {items.map(([key, value, note]) => (
          <div key={key}>
            <dt>{t(`risk.ledger.${key}`)}</dt>
            <dd>
              {value} {note && <small>{note}</small>}
            </dd>
          </div>
        ))}
      </dl>
      {trades && (trades.length === 0 ? (
        <p className="card__desc">{t("risk.ledger.empty")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                {(["symbol", "side", "openedAt", "risk", "endedAt", "result"] as const).map((k) => (
                  <th key={k}>{t(`risk.ledger.col.${k}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {trades.map((x) => (
                <tr key={x.trade_id}>
                  <td>{x.symbol}</td>
                  <td>{t(`risk.side.${x.side}`)}</td>
                  <td>{formatShort(x.opened_at)}</td>
                  <td>{formatNumber(Number(x.risk))}</td>
                  <td>{x.ended_at ? formatShort(x.ended_at) : t("risk.ledger.still")}</td>
                  <td>
                    <Result trade={x} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </Card>
  );
}

function Result({ trade: x }: { trade: LedgerTrade }) {
  const { t } = useTranslation();
  if (!x.ended_at) return <Badge tone="gold">{t("risk.ledger.holding")}</Badge>;
  if (x.pnl === null) return <Badge tone="neutral">{t("risk.ledger.neverFilled")}</Badge>;
  const pnl = Number(x.pnl);
  return (
    <>
      <Badge tone={pnlTone(pnl)}>{formatSignedMoney(pnl, "USDT")}</Badge>
      {-pnl > Number(x.risk) && <span className="table__note"> {t("risk.ledger.over")}</span>}
    </>
  );
}
