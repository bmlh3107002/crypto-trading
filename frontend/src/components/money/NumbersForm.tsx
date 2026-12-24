import { Pencil } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type ApiErrorKind, type DemoProfile, type RiskProfile, type SaveDemo } from "../../api/client";
import { formatMoney, formatNumber, parseAmount } from "../../lib/format";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { percentText } from "./LossLimits";
import { Banner, Item } from "./MoneyFrame";

const KEYS = ["capital", "risk", "leverage", "day", "week"] as const;
type Key = (typeof KEYS)[number];
type Numbers = Record<Key, number>;
/** ``bot``: tiền giả, bot tự dừng theo các số này. ``real``: lệnh người dùng tự đánh, bot chỉ tính và nhắc. */
export type Kind = "bot" | "real";
/** Trùng giới hạn của máy chủ (``FiveNumbers``). */
export const MAX: Numbers = { capital: 10_000_000, risk: 100, leverage: 125, day: 100, week: 100 };
const usdt = (v: number) => formatMoney(v, "USDT");

const saved = (p: DemoProfile | RiskProfile): Numbers => ({
  capital: Number(p.paper_capital),
  risk: Number(p.risk_percent),
  leverage: p.max_leverage,
  day: Number(p.daily_loss_percent),
  week: Number(p.weekly_loss_percent),
});

const show = (key: Key, v: number) => (key === "capital" ? usdt(v) : key === "leverage" ? `x${v}` : percentText(v));

function read(key: Key, text: string): number | null {
  const n = key === "leverage" ? (/^\d{1,3}$/.test(text.trim()) ? Number(text) : null) : parseAmount(text);
  return n !== null && n > 0 && n <= MAX[key] ? n : null;
}

type Warning = "daySmall" | "weekSmall" | "dayStop" | "weekStop" | "neverStop" | "fiveLosses" | "wallet";
/** Hệ quả của năm số, nói trước khi lưu (DEC-81, DEC-87). */
function warnings(kind: Kind, n: Numbers, wallet: number | null): [Warning, Record<string, unknown>][] {
  // Bot tự thu nhỏ lệnh theo mức ngày, tuần. Lệnh tự đánh thì không: thua là mất đủ mức mỗi lệnh.
  const each = kind === "bot" ? Math.min(n.risk, n.day, n.week) : n.risk;
  const out: [Warning, Record<string, unknown>][] = [];
  if (Math.min(n.day, n.week) < n.risk) {
    out.push([n.week < n.day ? "weekSmall" : "daySmall", { amount: usdt((n.capital * each) / 100), percent: percentText(each) }]);
  }
  // Bao nhiêu lệnh thua liên tiếp thì hết phần của ngày / tuần. Mỗi lệnh tính trên vốn **còn lại** nên
  // lệnh sau mất ít hơn lệnh trước; mức 100 % thì không bao giờ mất tới (log của 0 → vô cực).
  const count = (limit: number) =>
    each >= limit ? 1 : Math.ceil(Math.log1p(-limit / 100) / Math.log1p(-each / 100) - 1e-9);
  const losses = (k: number) => ({ n: k, context: k === 1 ? "one" : undefined });
  if (Math.min(count(n.day), count(n.week)) === Infinity) out.push(["neverStop", {}]);
  else if (count(n.week) <= count(n.day)) out.push(["weekStop", losses(count(n.week))]);
  else out.push(["dayStop", losses(count(n.day))]);
  if (n.risk >= 10) out.push(["fiveLosses", { left: usdt(n.capital * (1 - each / 100) ** 5) }]);
  if (wallet !== null && wallet < n.capital) out.push(["wallet", { balance: usdt(wallet) }]);
  return out;
}

/** Năm số người dùng tự nhập. Tiền thật và tiền giả cùng một kiểu ô nhưng **hai bộ số riêng**, không tự chép
 * qua nhau. Mỗi lần lưu là một phiên bản và phải nhập mật khẩu. */
export function NumbersForm({
  kind,
  profile: p,
  wallet,
  refresh,
}: {
  kind: Kind;
  profile: DemoProfile | RiskProfile | null;
  /** ``null`` = chưa biết. */
  wallet: number | null;
  refresh: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<(Record<Key, string> & { after: number }) | null>(null);
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Exclude<ApiErrorKind, "conflict"> | null>(null);
  const [notice, setNotice] = useState<"saved" | "conflict" | null>(null);

  const old = p ? saved(p) : null;
  const start = {
    ...(Object.fromEntries(KEYS.map((k) => [k, old ? String(old[k]) : ""])) as Record<Key, string>),
    after: p?.version ?? 0,
  };
  const text = draft ?? start;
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
    const body: SaveDemo = {
      after: text.after,
      paper_capital: String(now.capital),
      risk_percent: String(now.risk),
      max_leverage: now.leverage,
      daily_loss_percent: String(now.day),
      weekly_loss_percent: String(now.week),
    };
    try {
      await api.reauth(password);
      await (kind === "bot" ? api.saveBot(body) : api.saveRisk(body));
      await refresh();
      setDraft(null);
      setNotice("saved");
      close();
    } catch (err) {
      const why = err instanceof ApiError ? err.kind : "server";
      await refresh();
      setPassword("");
      if (why === "conflict") {
        setDraft(null);
        setNotice("conflict");
        close();
      } else setError(why);
    } finally {
      setBusy(false);
    }
  }

  const hint = (k: Key) => {
    const v = read(k, text[k]);
    const capital = read("capital", text.capital);
    if (k !== "capital" && k !== "leverage" && v !== null && capital !== null) {
      return t(`numbers.${kind}.${k}Amount`, { amount: usdt((capital * v) / 100) });
    }
    return t(`numbers.${kind}.${k}Hint`);
  };

  return (
    <>
      {notice && <Banner tone={notice === "saved" ? "info" : "warn"}>{t(`numbers.${notice}`, { version: p?.version })}</Banner>}
      {old && !draft ? (
        <>
          <dl className="live-strip">
            {KEYS.map((k) => (
              <Item key={k} name={t(`numbers.label.${k}`)}>
                {show(k, old[k])}
              </Item>
            ))}
          </dl>
          <div className="control-actions">
            <Button
              icon={<Pencil size={16} aria-hidden="true" />}
              onClick={() => {
                setNotice(null);
                setDraft(start);
              }}
            >
              {t("numbers.edit")}
            </Button>
          </div>
        </>
      ) : (
        <form
          className="risk-form"
          aria-label={t("money.section.numbers")}
          onSubmit={(e) => {
            e.preventDefault();
            if (changed) setOpen(true);
          }}
        >
          {KEYS.map((k) => (
            <Field
              key={k}
              label={t(`numbers.label.${k}`)}
              hint={hint(k)}
              error={
                text[k] !== "" && read(k, text[k]) === null
                  ? t(`numbers.invalid.${k === "capital" || k === "leverage" ? k : "percent"}`, { max: formatNumber(MAX[k], 0) })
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
          {now && (
            <div className="banner banner--warn risk-form__wide" role="status">
              <ul className="check-list banner__body">
                {warnings(kind, now, wallet).map(([key, args]) => (
                  <li key={key}>{t(`numbers.${kind}.warn.${key}`, args)}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="control-actions">
            <Button variant="primary" type="submit" disabled={!changed}>
              {t("numbers.save")}
            </Button>
            {draft && (
              <Button
                onClick={() => {
                  setDraft(null);
                  setNotice(null);
                }}
              >
                {t("numbers.undo")}
              </Button>
            )}
          </div>
        </form>
      )}
      <Dialog
        open={open}
        title={t(`numbers.${kind}.confirmTitle`)}
        description={t("numbers.confirmDesc")}
        closeLabel={t("common.close")}
        onClose={close}
        actions={
          <>
            <Button data-autofocus onClick={close}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" type="submit" form="numbers-form" disabled={busy || !password}>
              {t("numbers.save")}
            </Button>
          </>
        }
      >
        <form id="numbers-form" onSubmit={(e) => void submit(e)}>
          {now && (
            <dl className="live-strip">
              {KEYS.map((k) => (
                <Item key={k} name={t(`numbers.label.${k}`)}>
                  {old && old[k] !== now[k] ? `${show(k, old[k])} → ${show(k, now[k])}` : show(k, now[k])}
                </Item>
              ))}
            </dl>
          )}
          {error && <Banner tone="error">{t(`numbers.error.${error}`)}</Banner>}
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
    </>
  );
}
