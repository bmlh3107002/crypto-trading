import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type CheckFinding, type CheckView, type LossBook, type RiskProfile, type TradeToCheck } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { ceilUsdt, floorUsdt, formatMoney, formatNumber, formatPrice, formatShort, formatTime, parseAmount } from "../../lib/format";
import { incomplete } from "../money/figures";
import { Button } from "../ui/Button";
import { Choice } from "../ui/Choice";
import { Field } from "../ui/Field";
import { livePrice } from "./livePrice";

const SYMBOLS = ["BTCUSDT", "ETHUSDT"] as const;
const SIDES = ["LONG", "SHORT"] as const;
const TONE = { BLOCKED: "error", INCOMPLETE: "warn", WARNED: "warn", CLEAR: "info" } as const;
type Key = "entry" | "stop" | "openRisk" | "lostToday" | "lostWeek";

const usdt = (v: string) => formatMoney(Number(v), "USDT");

/** MAN-02: tính một lệnh người dùng sắp tự đặt, theo năm số của họ. Mọi con số và kết luận do máy chủ tính.
 * Kết quả chỉ hiện khi còn hạn và khớp đúng các ô đang nhập. Không dùng màu xanh ở kết luận nào. */
export function TradeCheck({ profile }: { profile: RiskProfile | null }) {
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
  // Năm số đổi thì kết quả tính theo số cũ cũng phải mất.
  const key = idea && `${profile?.version ?? 0}|${JSON.stringify(idea)}`;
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
      error={wrong(k) ? t(required ? "check.invalidPrice" : "check.invalidLost") : null}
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
    <section className="trade-check" aria-label={t("check.title")}>
      <p className="card__desc">{t("check.desc")}</p>
      <div className="risk-calc__choices">
        <Choice
          label={t("check.symbol")}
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
          label={t("check.side")}
          value={side}
          options={SIDES}
          text={(s) => t(s === "LONG" ? "check.long" : "check.short")}
          onChange={setSide}
        />
      </div>
      <form className="risk-form" onSubmit={(e) => void submit(e)}>
        {field("entry", t("check.entry"), t(noLive ? "check.noLive" : "check.entryHint"), true)}
        {field("stop", t("check.stop"), "", true)}
        {book && (auto ? <FromAccount book={book} /> : <p className="card__desc risk-form__wide">{t("check.autoPartly")}</p>)}
        {!auto && (
          <>
            {field("openRisk", t("check.openRisk"), t("check.openRiskHint"))}
            {field("lostToday", t("check.lostToday"), t("check.lostTodayHint"))}
            {field("lostWeek", t("check.lostWeek"), t("check.lostWeekHint"))}
          </>
        )}
        <div className="control-actions">
          <Button variant="primary" type="submit" disabled={!key || busy}>
            {t("check.submit")}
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
            {t("check.useLive")}
          </Button>
        </div>
      </form>
      <div className="risk-calc__result" aria-live="polite" data-testid="check-result">
        {!key ? (
          <p className="card__desc">{t("check.need")}</p>
        ) : busy ? (
          <p className="card__desc">{t("check.working")}</p>
        ) : !mine ? (
          <p className="card__desc">{t("check.ready")}</p>
        ) : !mine.view ? (
          <div className="banner banner--error" role="alert">
            <span className="banner__body">{t("check.failed")}</span>
          </div>
        ) : now >= mine.deadline ? (
          <p className="card__desc">{t("check.expired")}</p>
        ) : (
          <Result view={mine.view} />
        )}
      </div>
    </section>
  );
}

function FromAccount({ book: b }: { book: LossBook }) {
  const { t } = useTranslation();
  const said = (v: string) => {
    const n = Number(v);
    const kind = Math.abs(n) < 0.005 ? "even" : n < 0 ? "lost" : "won";
    return t(`check.autoResult.${kind}`, { amount: usdt(String(Math.abs(n))) });
  };
  return (
    <p className="card__desc risk-form__wide" data-testid="from-account">
      {t("check.auto", { day: said(b.day.realized), week: said(b.week.realized), open: usdt(b.open_risk) })}
      {b.day.hit && <> {t("check.autoHit.day")}</>}
      {b.week.hit && <> {t("check.autoHit.week")}</>}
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
          <div className="banner__title">{t(`check.verdict.${c.verdict}`)}</div>
          <Findings rows={c.blocked} />
          {c.verdict === "CLEAR" && <div>{t("check.clearNote")}</div>}
          {c.unchecked.length > 0 && (
            <>
              {c.blocked.length > 0 && <div className="banner__title">{t("check.unchecked")}</div>}
              <Findings rows={c.unchecked} />
            </>
          )}
          {c.warned.length > 0 && (
            <>
              {c.verdict !== "WARNED" && <div className="banner__title">{t("check.warned")}</div>}
              <Findings rows={c.warned} warned />
            </>
          )}
        </div>
      </div>
      {c.coming.length > 0 && (
        <div className="banner banner--warn" role="status">
          <div className="banner__body">
            <div className="banner__title">{t("check.coming")}</div>
            <ul className="check-list">
              {c.coming.map((x) => (
                <li key={`${x.event}-${x.start}`}>
                  {t("check.comingRow", { event: event(x.event), from: formatShort(x.start), until: formatShort(x.end) })}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {o && (
        <>
          <dl className="live-strip">
            <Cell label={t("check.qty")} note={usdt(o.notional)}>
              {formatPrice(Number(o.qty))} {o.symbol.replace("USDT", "")}
            </Cell>
            <Cell label={t("check.leverage")}>x{o.leverage}</Cell>
            <Cell label={t("check.margin")}>{usdt(o.margin)}</Cell>
            <Cell label={t("check.liquidation")}>
              {o.liquidation === null ? t("check.never") : formatNumber(Number(o.liquidation))}
            </Cell>
            <Cell label={t("check.loss")} note={t("check.lossNote", { costs: usdt(c.costs_at_stop!) })}>
              {usdt(o.loss_at_stop)}
            </Cell>
          </dl>
          <p className="card__desc">
            {c.max_leverage !== null && o.leverage < c.max_leverage && (
              <>{t("check.leverageLower", { max: c.max_leverage, used: o.leverage })} </>
            )}
            {t("check.leverageNote")}
          </p>
        </>
      )}
      {c.room !== null && c.capital !== null && (
        <p className="card__desc">
          {t(c.account_at ? "check.roomLive" : "check.room", { room: usdt(c.room), capital: usdt(c.capital) })}
        </p>
      )}
      {c.account_at && <p className="card__desc">{t("check.usedAccount", { at: formatTime(c.account_at) })}</p>}
      <p className="card__desc">
        {market.state
          ? t("check.market", {
              list: [
                t(`regime.value.${market.state.regime}`),
                ...market.risk_flags.map((f) => t(`marketView.riskFlag.${f}`, { defaultValue: f })),
              ].join("; "),
            })
          : t("check.marketNone")}
      </p>
      <p className="card__desc">{t("check.at", { at: formatTime(c.at), until: formatTime(c.expires_at) })}</p>
    </>
  );
}

/** ``warned``: thua lệnh này là vượt một mức; khác với ``CAP_`` ở phần vướng là không đủ cho lệnh nhỏ nhất. */
function Findings({ rows, warned }: { rows: CheckFinding[]; warned?: boolean }) {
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
      return t(`check.${warned ? "over" : "reason"}.${f.code}${Number(f.left) > 0 ? "" : "_FULL"}`, {
        limit: usdt(f.limit!),
        left: floorUsdt(f.left!),
        need: ceilUsdt(f.need ?? "0"),
        until: formatShort(f.until),
        defaultValue: f.code,
      });
    }
    const events = g.filter((x) => x.event).map((x) => t(`calendar.event.${x.event}`, { defaultValue: x.event! }));
    const why = t([`check.reason.${f.code}`, `entryBlock.reason.${f.code}`, `check.refusal.${f.code}`], {
      need: ceilUsdt(f.need ?? "0"),
      defaultValue: f.code,
    });
    const until = f.until ? ` (${t("check.until", { at: formatShort(f.until) })})` : "";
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
