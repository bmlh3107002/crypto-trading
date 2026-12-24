import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type CheckFinding, type CheckView, type LossBook, type RiskView, type TradeToCheck } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatMoney, formatNumber, formatPrice, formatShort, formatTime, parseAmount } from "../../lib/format";
import { incomplete } from "../account/LossCard";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { Choice } from "../ui/Choice";
import { Field } from "../ui/Field";
import { livePrice } from "./livePrice";

const SYMBOLS = ["BTCUSDT", "ETHUSDT"] as const;
const SIDES = ["LONG", "SHORT"] as const;
const TONE = { BLOCKED: "error", INCOMPLETE: "warn", CLEAR: "info" } as const;
type Key = "entry" | "stop" | "openRisk" | "lostToday" | "lostWeek";

const usdt = (v: string) => formatMoney(Number(v), "USDT");
/** Số tiền cần có: làm tròn lên, để không hiện nhỏ hơn thật. */
const ceilUsdt = (v: string) => formatMoney(Math.ceil(Number(v) * 100 - 1e-6) / 100, "USDT");

/** MAN-02: kiểm một lệnh người dùng sắp tự đặt. Mọi con số và kết luận do máy chủ tính.
 * Kết quả chỉ hiện khi còn hạn và khớp đúng các ô đang nhập. Không dùng màu xanh ở kết luận nào. */
export function TradeCheckCard({ view }: { view: RiskView }) {
  const { t } = useTranslation();
  const [symbol, setSymbol] = useState<(typeof SYMBOLS)[number]>("BTCUSDT");
  const [side, setSide] = useState<TradeToCheck["side"]>("LONG");
  const [v, setV] = useState<Record<Key, string>>({ entry: "", stop: "", openRisk: "", lostToday: "", lostWeek: "" });
  const [noLive, setNoLive] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const [got, setGot] = useState<{ key: string; view: CheckView | null; deadline: number } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  // MAN-05: đọc đủ số từ tài khoản thật thì không bắt khai tay. Máy chủ tự lấy lại số mới nhất lúc kiểm.
  const { data: ledger, stale } = usePolling(api.accountLedger, 10_000, 40_000);
  const book = !stale && ledger?.env === "MAINNET" ? (ledger.book ?? null) : null;
  const auto = book !== null && !incomplete(book) && !book.open_risk_partial;

  // So với giờ máy mỗi giây thay vì hẹn giờ: máy ngủ dậy thì kết quả cũ mất ngay.
  useEffect(() => {
    if (!got) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [got]);

  const price = (text: string) => {
    const n = parseAmount(text);
    return n !== null && n > 0 ? String(n) : null;
  };
  const lost = (text: string) => {
    const n = parseAmount(text);
    return n !== null ? String(n) : null;
  };
  const n = {
    entry: price(v.entry),
    stop: price(v.stop),
    openRisk: lost(v.openRisk),
    lostToday: lost(v.lostToday),
    lostWeek: lost(v.lostWeek),
  };
  // Ô đang ẩn thì không được âm thầm góp số đã gõ trước đó.
  const shown = auto ? (["entry", "stop"] as Key[]) : (Object.keys(v) as Key[]);
  const wrong = (k: Key) => v[k].trim() !== "" && n[k] === null;
  const idea: TradeToCheck | null =
    n.entry === null || n.stop === null || shown.some(wrong)
      ? null
      : {
          symbol,
          side,
          entry: n.entry,
          stop: n.stop,
          open_risk: auto ? null : n.openRisk,
          lost_today: auto ? null : n.lostToday,
          lost_week: auto ? null : n.lostWeek,
        };
  // Hồ sơ đổi thì vốn đổi: kết quả tính theo vốn cũ cũng phải mất.
  const key = idea && `${view.profile?.version ?? 0}|${JSON.stringify(idea)}`;
  const mine = got !== null && got.key === key ? got : null;
  const busy = pending !== null && pending === key;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!idea || !key) return;
    const sent = Date.now();
    setPending(key);
    let answer: CheckView | null = null;
    try {
      answer = await api.checkTrade(idea);
    } catch {
      // Không trả lời được: nói rõ là chưa biết.
    }
    // Hạn tính từ lúc gửi và bằng đồng hồ của máy này, không phụ thuộc giờ hai máy có khớp nhau không.
    const life = answer ? Date.parse(answer.check.expires_at) - Date.parse(answer.check.at) : 0;
    setNow(Date.now());
    setGot({ key, view: answer, deadline: sent + life });
    setPending((p) => (p === key ? null : p));
  }

  const field = (k: Key, label: string, hint: string, required = false) => (
    <Field
      label={label}
      hint={hint}
      error={wrong(k) ? t(required ? "risk.calc.invalid.number" : "risk.check.invalidLost") : null}
      inputMode="decimal"
      autoComplete="off"
      value={v[k]}
      onChange={(e) => {
        if (k === "entry") setNoLive(false);
        setV((old) => ({ ...old, [k]: e.target.value }));
      }}
      required={required}
    />
  );

  return (
    <Card title={t("risk.check.title")} description={t("risk.check.desc")}>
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
            setNoLive(false);
            setV((old) => ({ ...old, entry: "", stop: "" }));
          }}
        />
        <Choice
          label={t("risk.calc.side")}
          value={side}
          options={SIDES}
          text={(s) => t(s === "LONG" ? "risk.calc.long" : "risk.calc.short")}
          onChange={setSide}
        />
      </div>
      <form className="risk-form" onSubmit={(e) => void submit(e)}>
        {field("entry", t("risk.calc.entry"), t(noLive ? "risk.calc.noLive" : "risk.calc.entryHint"), true)}
        {field("stop", t("risk.calc.stop"), "", true)}
        {book && (auto ? <FromAccount book={book} /> : <p className="card__desc risk-form__wide">{t("risk.check.autoPartly")}</p>)}
        {!auto && (
          <>
            {field("openRisk", t("risk.check.openRisk"), t("risk.check.openRiskHint"))}
            {field("lostToday", t("risk.check.lostToday"), t("risk.check.lostTodayHint"))}
            {field("lostWeek", t("risk.check.lostWeek"), t("risk.check.lostWeekHint"))}
          </>
        )}
        <div className="control-actions">
          <Button variant="primary" type="submit" disabled={!key || busy}>
            {t("risk.check.submit")}
          </Button>
          <Button
            onClick={() => {
              const wanted = symbol;
              void livePrice(wanted).then((found) => {
                setNoLive(!found);
                if (found) setV((old) => ({ ...old, entry: found.value }));
              });
            }}
          >
            {t("risk.calc.useLive")}
          </Button>
        </div>
      </form>
      <div className="risk-calc__result" aria-live="polite" data-testid="check-result">
        {!key ? (
          <p className="card__desc">{t("risk.check.need")}</p>
        ) : busy ? (
          <p className="card__desc">{t("risk.check.working")}</p>
        ) : !mine ? (
          <p className="card__desc">{t("risk.check.ready")}</p>
        ) : !mine.view ? (
          <div className="banner banner--error" role="alert">
            <span className="banner__body">{t("risk.check.failed")}</span>
          </div>
        ) : now >= mine.deadline ? (
          <p className="card__desc">{t("risk.check.expired")}</p>
        ) : (
          <Result view={mine.view} />
        )}
      </div>
    </Card>
  );
}

function FromAccount({ book: b }: { book: LossBook }) {
  const { t } = useTranslation();
  const said = (v: string) => {
    const n = Number(v);
    const kind = Math.abs(n) < 0.005 ? "even" : n < 0 ? "lost" : "won";
    return t(`risk.check.autoResult.${kind}`, { amount: usdt(String(Math.abs(n))) });
  };
  return (
    <p className="card__desc risk-form__wide" data-testid="from-account">
      {t("risk.check.auto", { day: said(b.day.realized), week: said(b.week.realized), open: usdt(b.open_risk) })}
      {b.day.hit && <> {t("risk.check.autoHit.day")}</>}
      {b.week.hit && <> {t("risk.check.autoHit.week")}</>}
    </p>
  );
}

function Result({ view: { check: c, market } }: { view: CheckView }) {
  const { t } = useTranslation();
  const o = c.order;
  const event = (code: string) => t(`calendar.event.${code}`, { defaultValue: code });
  return (
    <>
      <div className={`banner banner--${TONE[c.verdict]}`} role={c.verdict === "BLOCKED" ? "alert" : "status"}>
        <div className="banner__body">
          <div className="banner__title">{t(`risk.check.verdict.${c.verdict}`)}</div>
          <Findings rows={c.blocked} />
          {c.verdict === "CLEAR" && <div>{t("risk.check.clearNote")}</div>}
          {c.unchecked.length > 0 && (
            <>
              {c.blocked.length > 0 && <div className="banner__title">{t("risk.check.unchecked")}</div>}
              <Findings rows={c.unchecked} />
            </>
          )}
        </div>
      </div>
      {c.coming.length > 0 && (
        <div className="banner banner--warn" role="status">
          <div className="banner__body">
            <div className="banner__title">{t("risk.check.coming")}</div>
            <ul className="check-list">
              {c.coming.map((x) => (
                <li key={`${x.event}-${x.start}`}>
                  {t("risk.check.comingRow", { event: event(x.event), from: formatShort(x.start), until: formatShort(x.end) })}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {o && (
        <>
          <dl className="live-strip">
            <Cell label={t("risk.check.qty")} note={usdt(o.notional)}>
              {formatPrice(Number(o.qty))} {o.symbol.replace("USDT", "")}
            </Cell>
            <Cell label={t("risk.check.leverage")}>x{o.leverage}</Cell>
            <Cell label={t("risk.check.margin")}>{usdt(o.margin)}</Cell>
            <Cell label={t("risk.check.liquidation")}>
              {o.liquidation === null ? t("risk.calc.never") : formatNumber(Number(o.liquidation))}
            </Cell>
            <Cell label={t("risk.check.loss")} note={t("risk.check.lossNote", { costs: usdt(c.costs_at_stop!) })}>
              {usdt(o.loss_at_stop)}
            </Cell>
          </dl>
          <p className="card__desc">{t("risk.check.leverageNote")}</p>
        </>
      )}
      {c.room !== null && c.capital !== null && (
        <p className="card__desc">
          {t(c.account_at ? "risk.check.roomLive" : "risk.check.room", { room: usdt(c.room), capital: usdt(c.capital) })}
          {c.limited_by && c.limited_by !== "PER_TRADE" && ` ${t(`risk.check.shrunk.${c.limited_by}`)}`}
        </p>
      )}
      {c.account_at && <p className="card__desc">{t("risk.check.usedAccount", { at: formatTime(c.account_at) })}</p>}
      <p className="card__desc">
        {market.state
          ? t("risk.check.market", {
              list: [
                t(`regime.value.${market.state.regime}`),
                ...market.risk_flags.map((f) => t(`marketView.riskFlag.${f}`, { defaultValue: f })),
              ].join("; "),
            })
          : t("risk.check.marketNone")}
      </p>
      <p className="card__desc">{t("risk.check.at", { at: formatTime(c.at), until: formatTime(c.expires_at) })}</p>
    </>
  );
}

function Findings({ rows }: { rows: CheckFinding[] }) {
  const { t } = useTranslation();
  // Lịch hỏng thì mỗi loại tin là một dòng cùng lý do: gộp lại cho dễ đọc.
  const groups = new Map<string, CheckFinding[]>();
  for (const r of rows) {
    const k = `${r.code}|${r.until ?? ""}`;
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  const text = (g: CheckFinding[]) => {
    const f = g[0];
    if (f.code.startsWith("CAP_")) {
      return t(`risk.check.reason.${f.code}${Number(f.left) > 0 ? "" : "_FULL"}`, {
        limit: usdt(f.limit!),
        left: usdt(f.left!),
        need: ceilUsdt(f.need ?? "0"),
        until: formatShort(f.until),
        defaultValue: f.code,
      });
    }
    const events = g.filter((x) => x.event).map((x) => t(`calendar.event.${x.event}`, { defaultValue: x.event! }));
    const why = t([`risk.check.reason.${f.code}`, `entryBlock.reason.${f.code}`, `risk.refusal.${f.code}`], {
      need: ceilUsdt(f.need ?? "0"),
      defaultValue: f.code,
    });
    const until = f.until ? ` (${t("risk.check.until", { at: formatShort(f.until) })})` : "";
    return `${why.charAt(0).toUpperCase()}${why.slice(1)}${events.length ? `: ${events.join(", ")}` : ""}${until}`;
  };
  if (rows.length === 0) return null;
  return (
    <ul className="check-list">
      {[...groups].map(([k, g]) => (
        <li key={k}>{text(g)}</li>
      ))}
    </ul>
  );
}

function Cell({ label, note, children }: { label: string; note?: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        {children} {note && <small>{note}</small>}
      </dd>
    </div>
  );
}
