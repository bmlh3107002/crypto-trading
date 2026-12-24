import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type ApiErrorKind, type BotView, type DemoProfile } from "../../api/client";
import { formatMoney, formatNumber, parseAmount } from "../../lib/format";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";

const KEYS = ["capital", "risk", "leverage", "day", "week"] as const;
type Key = (typeof KEYS)[number];
type Numbers = Record<Key, number>;
/** Trùng giới hạn của máy chủ (``DemoSettings``). */
export const MAX: Numbers = { capital: 10_000_000, risk: 100, leverage: 125, day: 100, week: 100 };
const usdt = (v: number) => formatMoney(v, "USDT");

const saved = (p: DemoProfile): Numbers => ({
  capital: Number(p.paper_capital),
  risk: Number(p.risk_percent),
  leverage: p.max_leverage,
  day: Number(p.daily_loss_percent),
  week: Number(p.weekly_loss_percent),
});

const show = (key: Key, v: number) =>
  key === "capital" ? usdt(v) : key === "leverage" ? `x${v}` : `${formatNumber(v, v % 1 ? 2 : 0)} %`;

function read(key: Key, text: string): number | null {
  const n = key === "leverage" ? (/^\d{1,3}$/.test(text.trim()) ? Number(text) : null) : parseAmount(text);
  return n !== null && n > 0 && n <= MAX[key] ? n : null;
}

type Warning = "daySmall" | "weekSmall" | "dayStop" | "weekStop" | "neverStop" | "fiveLosses" | "wallet";
/** Hệ quả của năm số, nói trước khi lưu (DEC-81). */
function warnings(n: Numbers, balance: number | null): [Warning, Record<string, unknown>][] {
  const room = Math.min(n.risk, n.day, n.week);
  const out: [Warning, Record<string, unknown>][] = [];
  if (room < n.risk) {
    out.push([n.week < n.day ? "weekSmall" : "daySmall", { amount: usdt((n.capital * room) / 100), percent: show("risk", room) }]);
  }
  // Bao nhiêu lệnh thua liên tiếp thì hết phần của ngày / tuần. Mỗi lệnh tính trên vốn **còn lại** nên
  // lệnh sau mất ít hơn lệnh trước; mức 100 % thì không bao giờ mất tới (log của 0 → vô cực).
  const count = (limit: number) =>
    room >= limit ? 1 : Math.ceil(Math.log1p(-limit / 100) / Math.log1p(-room / 100) - 1e-9);
  const losses = (k: number) => ({ n: k, context: k === 1 ? "one" : undefined });
  if (Math.min(count(n.day), count(n.week)) === Infinity) out.push(["neverStop", {}]);
  else if (count(n.week) <= count(n.day)) out.push(["weekStop", losses(count(n.week))]);
  else out.push(["dayStop", losses(count(n.day))]);
  if (n.risk >= 10) out.push(["fiveLosses", { left: usdt(n.capital * (1 - room / 100) ** 5) }]);
  if (balance !== null && balance < n.capital) out.push(["wallet", { balance: usdt(balance) }]);
  return out;
}

/** Năm số người dùng tự nhập cho bot tiền giả. Mỗi lần lưu là một phiên bản và phải nhập mật khẩu. */
export function NumbersForm({ view, refresh }: { view: BotView; refresh: () => Promise<void> }) {
  const { t } = useTranslation();
  const p = view.profile;
  const [draft, setDraft] = useState<(Record<Key, string> & { after: number }) | null>(null);
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Exclude<ApiErrorKind, "conflict"> | null>(null);
  const [notice, setNotice] = useState<"saved" | "conflict" | null>(null);

  const old = p ? saved(p) : null;
  const text = draft ?? {
    ...(Object.fromEntries(KEYS.map((k) => [k, old ? String(old[k]) : ""])) as Record<Key, string>),
    after: p?.version ?? 0,
  };
  const values = KEYS.map((k) => read(k, text[k]));
  const now = values.every((v) => v !== null) ? (Object.fromEntries(KEYS.map((k, i) => [k, values[i]])) as Numbers) : null;
  const changed = now !== null && (!old || KEYS.some((k) => now[k] !== old[k]));

  function close() {
    setOpen(false);
    setPassword("");
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!now || !password || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.reauth(password);
      await api.saveBot({
        after: text.after,
        paper_capital: String(now.capital),
        risk_percent: String(now.risk),
        max_leverage: now.leverage,
        daily_loss_percent: String(now.day),
        weekly_loss_percent: String(now.week),
      });
      await refresh();
      setDraft(null);
      setNotice("saved");
      close();
    } catch (err) {
      const kind = err instanceof ApiError ? err.kind : "server";
      await refresh();
      setPassword("");
      if (kind === "conflict") {
        setDraft(null);
        setNotice("conflict");
        close();
      } else setError(kind);
    } finally {
      setBusy(false);
    }
  }

  const hint = (k: Key) => {
    const v = read(k, text[k]);
    const capital = read("capital", text.capital);
    if (k !== "capital" && k !== "leverage" && v !== null && capital !== null) {
      return t(`bot.form.${k}Amount`, { amount: usdt((capital * v) / 100) });
    }
    return t(`bot.form.${k}Hint`);
  };

  return (
    <Card title={t("bot.form.title")} description={t("bot.form.desc")}>
      {notice && (
        <div className={`banner banner--${notice === "saved" ? "info" : "warn"}`} role="status">
          <span className="banner__body">{t(`risk.${notice}`, { version: p?.version })}</span>
        </div>
      )}
      <form
        className="risk-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (changed) setOpen(true);
        }}
      >
        {KEYS.map((k) => (
          <Field
            key={k}
            label={t(`bot.form.${k}`)}
            hint={hint(k)}
            error={
              text[k] !== "" && read(k, text[k]) === null
                ? t(`risk.invalid.${k === "capital" || k === "leverage" ? k : "risk"}`, { max: formatNumber(MAX[k], 0) })
                : null
            }
            inputMode={k === "leverage" ? "numeric" : "decimal"}
            autoComplete="off"
            value={text[k]}
            onChange={(e) => {
              setNotice(null);
              setDraft({ ...text, [k]: e.target.value });
            }}
            required
          />
        ))}
        {now && <Warnings now={now} balance={view.balance == null ? null : Number(view.balance)} />}
        <div className="control-actions">
          <Button variant="primary" type="submit" disabled={!changed}>
            {t("risk.save")}
          </Button>
          {draft && (
            <Button
              onClick={() => {
                setDraft(null);
                setNotice(null);
              }}
            >
              {t("risk.undo")}
            </Button>
          )}
        </div>
      </form>
      <Dialog
        open={open}
        title={t("bot.form.confirmTitle")}
        description={t("risk.confirmDesc")}
        closeLabel={t("common.close")}
        onClose={close}
        actions={
          <>
            <Button data-autofocus onClick={close}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" type="submit" form="bot-form" disabled={busy || !password}>
              {t("bot.form.confirm")}
            </Button>
          </>
        }
      >
        <form id="bot-form" onSubmit={(e) => void submit(e)}>
          {now && (
            <dl className="live-strip">
              {KEYS.map((k) => (
                <div key={k}>
                  <dt>{t(`bot.form.${k}`)}</dt>
                  <dd>{old && old[k] !== now[k] ? `${show(k, old[k])} → ${show(k, now[k])}` : show(k, now[k])}</dd>
                </div>
              ))}
            </dl>
          )}
          {error && (
            <div className="banner banner--error" role="alert">
              <span className="banner__body">{t(`bot.form.error.${error}`)}</span>
            </div>
          )}
          <Field
            label={t("auth.password")}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </form>
      </Dialog>
    </Card>
  );
}

function Warnings({ now, balance }: { now: Numbers; balance: number | null }) {
  const { t } = useTranslation();
  return (
    <div className="banner banner--warn risk-form__wide" role="status">
      <ul className="check-list banner__body">
        {warnings(now, balance).map(([key, args]) => (
          <li key={key}>{t(`bot.form.warn.${key}`, args)}</li>
        ))}
      </ul>
    </div>
  );
}
