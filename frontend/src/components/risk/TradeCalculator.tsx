import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CalcView, type RiskView, type TradeIdea, type TradeMath } from "../../api/client";
import { formatMoney, formatNumber, formatPrice, formatSignedMoney, formatTime, parseAmount } from "../../lib/format";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { Choice } from "../ui/Choice";
import { Field } from "../ui/Field";

const SYMBOLS = ["BTCUSDT", "ETHUSDT"] as const;
const SIDES = ["LONG", "SHORT"] as const;
const WAYS = ["RISK", "MARGIN"] as const;
type Way = (typeof WAYS)[number];
type Key = "entry" | "stop" | "target" | "capital" | "risk" | "margin" | "leverage";

const usdt = (v: number | string) => formatMoney(Number(v), "USDT");
const price = (v: string) => formatPrice(Number(v));
/** Số tiền cần có: làm tròn lên, nhập đúng số này phải đủ thật. */
const ceilUsdt = (v: string) => usdt(Math.ceil(Number(v) * 100 - 1e-6) / 100);
const positive = (text: string, max = Infinity) => {
  const n = parseAmount(text);
  return n !== null && n > 0 && n <= max ? n : null;
};

/** RPF-03: tính thử một lệnh tự nhập. Mọi con số do máy chủ tính, trang này không có công thức nào. */
export function TradeCalculator({ view }: { view: RiskView }) {
  const { t } = useTranslation();
  const p = view.profile;
  const [symbol, setSymbol] = useState<(typeof SYMBOLS)[number]>("BTCUSDT");
  const [side, setSide] = useState<TradeIdea["side"]>("LONG");
  const [way, setWay] = useState<Way>("RISK");
  const [v, setV] = useState<Record<Key, string>>({
    entry: "",
    stop: "",
    target: "",
    capital: p ? String(Number(p.paper_capital)) : "",
    risk: String(Number(p?.risk_percent ?? view.limits.max_risk_percent)),
    margin: "",
    leverage: String(p?.max_leverage ?? view.limits.max_leverage),
  });
  const [live, setLive] = useState<{ value: string; at: string } | "none" | null>(null);
  /** Kết quả luôn đi kèm đúng bộ số đã gửi: đổi một ô là kết quả cũ biến mất, không hiện nhầm. */
  const [got, setGot] = useState<{ key: string; view: CalcView | null } | null>(null);
  const [tries, setTries] = useState(0);

  const set = (key: Key) => (e: { target: { value: string } }) => setV((old) => ({ ...old, [key]: e.target.value }));

  async function fetchPrice(replace: boolean, alive: () => boolean = () => true) {
    let found: { value: string; at: string } | null = null;
    try {
      const x = await api.live(symbol, "1h");
      if (x.mark && x.mark_status === "HEALTHY") {
        found = { value: String(Number(Number(x.mark.mark).toFixed(2))), at: x.mark.at };
      }
    } catch {
      // Không có giá thì để trống cho người dùng tự nhập.
    }
    if (!alive()) return;
    setLive(found ?? "none");
    if (found) setV((old) => (replace || old.entry === "" ? { ...old, entry: found.value } : old));
  }

  useEffect(() => {
    let alive = true;
    void fetchPrice(false, () => alive);
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol]);

  const n = {
    entry: positive(v.entry),
    stop: positive(v.stop),
    target: positive(v.target),
    capital: positive(v.capital),
    risk: positive(v.risk, 100),
    margin: positive(v.margin),
    leverage: /^\d{1,3}$/.test(v.leverage.trim()) && Number(v.leverage) > 0 ? Number(v.leverage) : null,
  };
  const used: Key[] = ["entry", "stop", "target", "capital", "leverage", way === "RISK" ? "risk" : "margin"];
  const wrong = (key: Key) => v[key].trim() !== "" && n[key] === null;
  const required: Key[] = way === "RISK" ? ["entry", "stop", "capital", "risk", "leverage"] : ["entry", "margin", "leverage"];
  const text = (x: number | null) => (x === null ? null : String(x));
  const idea: TradeIdea | null =
    used.some(wrong) || required.some((k) => n[k] === null)
      ? null
      : {
          symbol,
          side,
          entry: String(n.entry),
          leverage: n.leverage!,
          stop: text(n.stop),
          target: text(n.target),
          capital: text(n.capital),
          ...(way === "RISK" ? { risk_percent: String(n.risk) } : { margin: String(n.margin) }),
        };
  const key = idea && JSON.stringify(idea);

  useEffect(() => {
    if (!key) return;
    let alive = true;
    const timer = setTimeout(() => {
      api.calcTrade(JSON.parse(key) as TradeIdea).then(
        (view) => alive && setGot({ key, view }),
        () => alive && setGot({ key, view: null }),
      );
    }, 300);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [key, tries]);

  const now = got !== null && got.key === key ? got : null;
  const error = (k: Key) =>
    wrong(k) ? t(`risk.calc.invalid.${k === "leverage" ? "leverage" : k === "risk" ? "percent" : "number"}`) : null;
  const field = (k: Key, hint: string) => (
    <Field
      label={t(`risk.calc.${k}`)}
      hint={hint}
      error={error(k)}
      inputMode={k === "leverage" ? "numeric" : "decimal"}
      autoComplete="off"
      value={v[k]}
      onChange={set(k)}
      required={required.includes(k)}
    />
  );
  const filled = live !== null && live !== "none" && live.value === v.entry ? live : null;

  return (
    <Card title={t("risk.calc.title")} description={t("risk.calc.desc")}>
      <div className="risk-calc__choices">
        <Choice
          label={t("risk.calc.symbol")}
          value={symbol}
          options={SYMBOLS}
          text={(s) => s}
          onChange={(s) => {
            if (s === symbol) return;
            // Giá của cặp này không có nghĩa với cặp kia.
            setSymbol(s);
            setLive(null);
            setV((old) => ({ ...old, entry: "", stop: "", target: "" }));
          }}
        />
        <Choice
          label={t("risk.calc.side")}
          value={side}
          options={SIDES}
          text={(s) => t(s === "LONG" ? "risk.calc.long" : "risk.calc.short")}
          onChange={setSide}
        />
        <Choice
          label={t("risk.calc.sizeBy")}
          value={way}
          options={WAYS}
          text={(w) => t(`risk.calc.by.${w}`)}
          onChange={setWay}
        />
      </div>
      <div className="risk-form">
        {field(
          "entry",
          filled
            ? t("risk.calc.entryLive", { at: formatTime(filled.at) })
            : t(live === "none" && v.entry === "" ? "risk.calc.noLive" : "risk.calc.entryHint"),
        )}
        {field("stop", way === "RISK" ? "" : t("risk.calc.optional"))}
        {field("target", t("risk.calc.optional"))}
        {way === "MARGIN" && field("margin", t("risk.calc.marginHint"))}
        {field("capital", way === "MARGIN" ? t("risk.calc.capitalHint") : "")}
        {way === "RISK" &&
          field(
            "risk",
            n.capital !== null && n.risk !== null
              ? t("risk.calc.riskHint", { amount: usdt((n.capital * n.risk) / 100) })
              : "",
          )}
        {field("leverage", "")}
        <div className="control-actions">
          <Button onClick={() => void fetchPrice(true)}>{t("risk.calc.useLive")}</Button>
        </div>
      </div>
      <div className="risk-calc__result" aria-live="polite" data-testid="calc-result">
        {!key ? (
          <p className="card__desc">{t(way === "RISK" ? "risk.calc.needRisk" : "risk.calc.needMargin")}</p>
        ) : !now ? (
          <p className="card__desc">{t("risk.calc.working")}</p>
        ) : !now.view ? (
          <div className="banner banner--error" role="alert">
            <span className="banner__body">{t("risk.calc.failed")}</span>
            <Button
              onClick={() => {
                setGot(null);
                setTries(tries + 1);
              }}
            >
              {t("common.retry")}
            </Button>
          </div>
        ) : now.view.result ? (
          <Result r={now.view.result} symbol={symbol} limits={view.limits} />
        ) : (
          <div className="banner banner--warn" role="status">
            <span className="banner__body">
              {now.view.refused ? <Refusal refused={now.view.refused} way={way} /> : t("risk.calc.noRules")}
            </span>
          </div>
        )}
      </div>
    </Card>
  );
}

function Refusal({ refused, way }: { refused: NonNullable<CalcView["refused"]>; way: Way }) {
  const { t } = useTranslation();
  const need = refused.need ?? "0";
  return (
    <>
      {refused.reason === "ORDER_TOO_SMALL"
        ? t(`risk.calc.refusal.ORDER_TOO_SMALL_${way}`, { need: ceilUsdt(need) })
        : t(`risk.calc.refusal.${refused.reason}`, { max: Number(need) })}
    </>
  );
}

function Result({ r, symbol, limits }: { r: TradeMath; symbol: string; limits: RiskView["limits"] }) {
  const { t } = useTranslation();
  const percent = (rate: string) => formatNumber(Number(rate) * 100);
  const first = r.warnings.includes("LIQUIDATED_FIRST");
  const near = first || r.warnings.includes("LIQUIDATION_NEAR");
  const items: [string, string, string?][] = [
    [
      "liquidation",
      r.liquidation === null ? t("risk.calc.never") : price(r.liquidation),
      r.liquidation_distance === null ? undefined : t("risk.calc.away", { percent: percent(r.liquidation_distance) }),
    ],
    ["breakeven", price(r.breakeven)],
    [
      "loss",
      r.loss_at_stop !== null
        ? usdt(r.loss_at_stop)
        : t(first ? "risk.calc.lossNever" : "risk.calc.noStop"),
      r.loss_at_stop !== null && r.loss_percent !== null
        ? t("risk.calc.ofCapital", { percent: formatNumber(Number(r.loss_percent)) })
        : undefined,
    ],
    ...(r.profit_at_target === null
      ? []
      : [["profit", formatSignedMoney(Number(r.profit_at_target), "USDT")] as [string, string]]),
    ...(r.reward_ratio === null ? [] : [["ratio", formatNumber(Number(r.reward_ratio))] as [string, string]]),
    ["qty", `${formatPrice(Number(r.qty))} ${symbol.replace("USDT", "")}`],
    ["notional", usdt(r.notional)],
    ["marginUsed", usdt(r.margin)],
    ["wiped", usdt(r.loss_if_liquidated)],
  ];
  const rate = percent(limits.costs.funding);
  return (
    <>
      <dl className="live-strip">
        {items.map(([k, value, note]) => (
          <div key={k}>
            <dt>{t(`risk.calc.${k}` as "risk.calc.liquidation")}</dt>
            <dd>
              {value} {note && <small>{note}</small>}
            </dd>
          </div>
        ))}
      </dl>
      {r.warnings.length > 0 && (
        <div className={`banner banner--${first ? "error" : "warn"}`} role="status">
          <div className="banner__body">
            {r.warnings.map((w) => (
              <div key={w}>
                {t(`risk.calc.warn.${w}`, {
                  times: formatNumber(Number(limits.liquidation_buffer), 1),
                  percent: formatNumber(Number(r.loss_percent)),
                  max: w === "OVER_LEVERAGE" ? limits.max_leverage : Number(limits.max_risk_percent),
                })}
              </div>
            ))}
            {near && (
              <div>{r.safe_leverage === null ? t("risk.calc.safeNone") : t("risk.calc.safe", { n: r.safe_leverage })}</div>
            )}
          </div>
        </div>
      )}
      <p className="card__desc">
        {r.liquidation_after_funding === null || r.liquidation === null
          ? t("risk.calc.fundingNoteNoLiq", { rate, breakeven: price(r.breakeven_after_funding) })
          : t("risk.calc.fundingNote", {
              rate,
              liquidation: price(r.liquidation_after_funding),
              breakeven: price(r.breakeven_after_funding),
            })}
      </p>
      <p className="card__desc">
        {t("risk.calc.note", { fee: percent(limits.costs.taker_fee), slip: percent(limits.costs.stop_slippage) })}
      </p>
    </>
  );
}
