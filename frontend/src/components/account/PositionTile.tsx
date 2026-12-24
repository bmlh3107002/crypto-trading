import { ShieldAlert, ShieldCheck, ShieldX, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { AccountPosition, ExitOrder } from "../../api/client";
import { formatAnyPrice, formatQty, formatShortPrice, pnlTone } from "../../lib/format";
import { countedStops, priceRuler } from "../../lib/priceRuler";
import { Badge } from "../ui/Badge";
import { Money } from "./Money";

const SHIELD = { FULL: ShieldCheck, PARTIAL: ShieldAlert, NONE: ShieldX };
/** Thiếu SL phải được đọc to như lời báo; đủ SL thì không. */
const ROLE = { FULL: undefined, PARTIAL: "status", NONE: "alert" };

/** MAN-03: một vị thế một ô. Chỉ xem. */
export function PositionTile({ position: p }: { position: AccountPosition }) {
  const { t } = useTranslation();
  const Shield = SHIELD[p.protection];
  const stops = countedStops(p);
  // Một SL thì giá đã nằm ở ô số, ghi chú nằm ở dải dưới: không kể lại lần nữa.
  const only = stops.length === 1 ? stops[0] : null;
  const listed = p.exits.filter((x) => x !== only);
  return (
    <article className="card position-tile">
      <header className="position-tile__head">
        <h2 className="card__title">
          {p.symbol} <Badge tone={p.side === "LONG" ? "profit" : "loss"}>{t(`risk.side.${p.side}`)}</Badge>
        </h2>
        <Badge>{t(p.isolated ? "account.position.isolated" : "account.position.cross", { leverage: p.leverage })}</Badge>
        <strong className={`position-tile__pnl tone-${pnlTone(Number(p.unrealized))}`}>
          <Money value={p.unrealized} unit={p.margin_asset} signed />
        </strong>
      </header>

      <Ruler position={p} />
      <dl className="position-tile__prices">
        <Price dot="mark" name={t("account.position.mark")}>
          {formatShortPrice(p.mark)}
        </Price>
        <Price dot="entry" name={t("account.position.entry")}>
          {formatShortPrice(p.entry)}
        </Price>
        <Price dot="stop" name={t("account.position.stop")}>
          {only ? (
            formatAnyPrice(only.trigger!)
          ) : stops.length > 0 ? (
            t("account.position.stops", { n: stops.length })
          ) : (
            <span className="tone-loss">{t("account.position.noStop")}</span>
          )}
        </Price>
        <Price dot="liquidation" name={t("account.position.liquidation")}>
          {p.liquidation ? formatShortPrice(p.liquidation) : t("account.position.noLiquidation")}
        </Price>
      </dl>
      <dl className="position-tile__size">
        <div>
          <dt>{t("account.position.qty")}</dt>
          <dd>{formatQty(p.qty)}</dd>
        </div>
        <div>
          <dt>{t("account.position.margin")}</dt>
          <dd>{p.margin ? <Money value={p.margin} unit={p.margin_asset} /> : t("account.position.marginShared")}</dd>
        </div>
      </dl>
      {(listed.length > 0 || p.other_orders > 0) && (
        <div className="position-tile__orders">
          {listed.length > 0 && (
            <ul className="check-list" aria-label={t("account.exits")}>
              {listed.map((x, i) => (
                <li key={i}>
                  <Exit order={x} />
                </li>
              ))}
            </ul>
          )}
          {p.other_orders > 0 && <p>{t("account.otherOrders", { n: p.other_orders })}</p>}
        </div>
      )}

      <div className="position-tile__foot">
        {!p.isolated && (
          <div className="position-tile__strip" data-protection="PARTIAL" role="status">
            <TriangleAlert size={16} aria-hidden="true" />
            <div>{t("account.position.crossNote")}</div>
          </div>
        )}
        <div className="position-tile__strip" data-protection={p.protection} role={ROLE[p.protection]}>
          <Shield size={16} aria-hidden="true" />
          <div>
            {t(`account.stop.${p.protection}`, { covered: formatQty(p.covered), qty: formatQty(p.qty) })}
            {only && <Notes order={only} />}
          </div>
        </div>
      </div>
    </article>
  );
}

/** Giá đang ở đâu so với giá vào, SL và thanh lý. Các số nằm ngay bên dưới nên trình đọc màn hình bỏ qua thanh này. */
function Ruler({ position }: { position: AccountPosition }) {
  const r = priceRuler(position);
  const bar = (span: [number, number] | null, name: string) =>
    span && <i className={`ruler__bar ruler__bar--${name}`} style={{ left: `${span[0]}%`, width: `${span[1] - span[0]}%` }} />;
  const dot = (at: number, name: string, key?: number) => (
    <i key={key} className={`ruler__dot ruler__dot--${name}`} style={{ left: `${at}%` }} />
  );
  return (
    <div className="ruler" aria-hidden="true" data-testid="ruler">
      {bar(r.covered, "covered")}
      {bar(r.open, "open")}
      {r.liquidation !== null && dot(r.liquidation, "liquidation")}
      {r.stops.map((at, i) => dot(at, "stop", i))}
      {dot(r.entry, "entry")}
      {dot(r.mark, "mark")}
    </div>
  );
}

function Price({ dot, name, children }: { dot: string; name: string; children: ReactNode }) {
  return (
    <div>
      <dt>
        <i className={`ruler__dot ruler__dot--${dot}`} aria-hidden="true" />
        {name}
      </dt>
      <dd>{children}</dd>
    </div>
  );
}

function Exit({ order: x }: { order: ExitOrder }) {
  const { t } = useTranslation();
  const limit = x.limit ? formatAnyPrice(x.limit) : "";
  const size = x.closes_all || !x.qty ? t("account.exit.all") : t("account.exit.part", { qty: formatQty(x.qty) });
  return (
    <>
      {t(`account.exit.${x.kind}`, { trigger: x.trigger ? formatAnyPrice(x.trigger) : "", limit, size })}
      <Notes order={x} />
    </>
  );
}

function Notes({ order: x }: { order: ExitOrder }) {
  const { t } = useTranslation();
  return x.notes.map((n) => (
    <div key={n} className="position-tile__note">
      {t(`account.note.${n}`, { limit: x.limit ? formatAnyPrice(x.limit) : "" })}
    </div>
  ));
}
