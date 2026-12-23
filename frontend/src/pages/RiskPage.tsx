import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type ApiErrorKind, type RiskExample, type RiskProfile, type RiskView } from "../api/client";
import { LedgerCard } from "../components/risk/LedgerCard";
import { TradeCalculator } from "../components/risk/TradeCalculator";
import { TradeCheckCard } from "../components/risk/TradeCheckCard";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Dialog } from "../components/ui/Dialog";
import { Field } from "../components/ui/Field";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatDateTime, formatMoney, formatNumber, formatPrice, parseAmount } from "../lib/format";

const usdt = (v: number | string) => formatMoney(Number(v), "USDT");
const percent = (v: number | string) => `${formatNumber(Number(v))} %`;

/** RPF-02: hồ sơ rủi ro. Mỗi lần lưu là một phiên bản mới và phải nhập lại mật khẩu. */
export function RiskPage() {
  const { t } = useTranslation();
  const { data: d, loading, stale, refresh } = usePolling(api.risk, 15_000, 60_000);

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("risk.title")}</h1>
          <p className="page__subtitle">{t("risk.subtitle")}</p>
        </div>
      </div>
      {!d && loading && <LoadingState label={t("common.loading")} />}
      {!d && !loading && (
        <ErrorState title={t("risk.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
      )}
      {d && stale && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("risk.stale")}</span>
        </div>
      )}
      {d && (
        <>
          {!d.profile && (
            <div className="banner banner--warn" role="status">
              <span className="banner__body">{t("risk.none")}</span>
            </div>
          )}
          <TradeCheckCard view={d} />
          <ProfileForm view={d} refresh={refresh} />
          {d.budget && <LedgerCard budget={d.budget} trades={d.trades} />}
          <TradeCalculator view={d} />
          {d.profile && <Examples view={d} profile={d.profile} />}
          <Limits limits={d.limits} />
          <History rows={d.history} />
        </>
      )}
    </div>
  );
}

interface Draft {
  capital: string;
  risk: string;
  leverage: string;
  /** Phiên bản đang hiện lúc bắt đầu sửa: có bản khác chen vào thì máy chủ từ chối, không ghi đè. */
  after: number;
}

function fromView({ profile: p, limits }: RiskView): Draft {
  return p
    ? {
        capital: String(Number(p.paper_capital)),
        risk: String(Number(p.risk_percent)),
        leverage: String(p.max_leverage),
        after: p.version,
      }
    : { capital: "", risk: String(Number(limits.max_risk_percent)), leverage: String(limits.max_leverage), after: 0 };
}

const MAX_CAPITAL = 10_000_000;

function ProfileForm({ view, refresh }: { view: RiskView; refresh: () => Promise<void> }) {
  const { t } = useTranslation();
  const { profile, limits } = view;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Exclude<ApiErrorKind, "conflict"> | null>(null);
  const [notice, setNotice] = useState<"saved" | "conflict" | null>(null);

  const v = draft ?? fromView(view);
  const maxRisk = Number(limits.max_risk_percent);
  const within = (n: number | null, max: number) => (n !== null && n > 0 && n <= max ? n : null);
  const capital = within(parseAmount(v.capital), MAX_CAPITAL);
  const risk = within(parseAmount(v.risk), maxRisk);
  const leverage = /^\d{1,3}$/.test(v.leverage.trim()) ? within(Number(v.leverage), limits.max_leverage) : null;
  const ready = capital !== null && risk !== null && leverage !== null;
  const changed =
    !profile ||
    capital !== Number(profile.paper_capital) ||
    risk !== Number(profile.risk_percent) ||
    leverage !== profile.max_leverage;

  const edit = (key: "capital" | "risk" | "leverage") => (e: { target: { value: string } }) => {
    setNotice(null);
    setDraft({ ...v, [key]: e.target.value });
  };

  function close() {
    setOpen(false);
    setPassword("");
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!ready || !password) return;
    setBusy(true);
    setError(null);
    try {
      await api.reauth(password);
      await api.saveRisk({
        after: v.after,
        paper_capital: String(capital),
        risk_percent: String(risk),
        max_leverage: leverage,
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

  const invalid = (text: string, value: number | null, key: "capital" | "risk" | "leverage", max: number) =>
    text !== "" && value === null ? t(`risk.invalid.${key}`, { max: formatNumber(max, 0) }) : null;

  return (
    <Card title={t("risk.formTitle")} description={t("risk.formDesc")}>
      {notice && (
        <div className={`banner banner--${notice === "saved" ? "info" : "warn"}`} role="status">
          <span className="banner__body">{t(`risk.${notice}`, { version: profile?.version })}</span>
        </div>
      )}
      <form
        className="risk-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && changed) setOpen(true);
        }}
      >
        <Field
          label={t("risk.capital")}
          hint={t("risk.capitalHint")}
          error={invalid(v.capital, capital, "capital", MAX_CAPITAL)}
          inputMode="decimal"
          autoComplete="off"
          value={v.capital}
          onChange={edit("capital")}
          required
        />
        <Field
          label={t("risk.perTrade")}
          hint={
            capital !== null && risk !== null
              ? t("risk.budget", { amount: usdt((capital * risk) / 100) })
              : t("risk.perTradeHint", { max: formatNumber(maxRisk, 0) })
          }
          error={invalid(v.risk, risk, "risk", maxRisk)}
          inputMode="decimal"
          autoComplete="off"
          value={v.risk}
          onChange={edit("risk")}
          required
        />
        <Field
          label={t("risk.leverage")}
          hint={t("risk.leverageHint", { max: limits.max_leverage })}
          error={invalid(v.leverage, leverage, "leverage", limits.max_leverage)}
          inputMode="numeric"
          autoComplete="off"
          value={v.leverage}
          onChange={edit("leverage")}
          required
        />
        <div className="control-actions">
          <Button variant="primary" type="submit" disabled={!ready || !changed}>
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
        title={t("risk.confirmTitle")}
        description={t("risk.confirmDesc")}
        closeLabel={t("common.close")}
        onClose={close}
        actions={
          <>
            <Button data-autofocus onClick={close}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" type="submit" form="risk-form" disabled={busy || !password}>
              {t("risk.confirm")}
            </Button>
          </>
        }
      >
        <form id="risk-form" onSubmit={(e) => void submit(e)}>
          {ready && (
            <dl className="live-strip">
              <Change label={t("risk.capital")} from={profile && usdt(profile.paper_capital)} to={usdt(capital)} />
              <Change label={t("risk.perTrade")} from={profile && percent(profile.risk_percent)} to={percent(risk)} />
              <Change label={t("risk.leverage")} from={profile && `x${profile.max_leverage}`} to={`x${leverage}`} />
              <Change label={t("risk.maxLoss")} from={null} to={usdt((capital * risk) / 100)} />
            </dl>
          )}
          {error && (
            <div className="banner banner--error" role="alert">
              <span className="banner__body">{t(`risk.error.${error}`)}</span>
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

function Change({ label, from, to }: { label: string; from: string | null; to: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{from !== null && from !== to ? `${from} → ${to}` : to}</dd>
    </div>
  );
}

const COLUMNS = [
  "symbol",
  "side",
  "entry",
  "stop",
  "qty",
  "notional",
  "leverage",
  "margin",
  "liquidation",
  "loss",
] as const;

/** Lệnh giả định ở giá hiện tại: để thấy vốn có đủ cho lệnh nhỏ nhất của sàn không. */
function Examples({ view, profile }: { view: RiskView; profile: RiskProfile }) {
  const { t } = useTranslation();
  return (
    <Card title={t("risk.exampleTitle")} description={t("risk.exampleDesc", { atr: view.example_stop_atr })}>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              {COLUMNS.map((k) => (
                <th key={k}>{t(`risk.col.${k}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.examples.map((e) => (
              <ExampleRow key={`${e.symbol}-${e.side}`} e={e} risk={Number(profile.risk_percent)} />
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ExampleRow({ e, risk }: { e: RiskExample; risk: number }) {
  const { t } = useTranslation();
  const o = e.order;
  const need = Number(e.refused?.need ?? 0);
  return (
    <tr>
      <td>{e.symbol}</td>
      <td>{t(`risk.side.${e.side}`)}</td>
      {o ? (
        <>
          <td>{formatPrice(Number(o.entry))}</td>
          <td>{formatPrice(Number(o.stop))}</td>
          <td>{formatPrice(Number(o.qty))}</td>
          <td>{formatNumber(Number(o.notional))}</td>
          <td>x{o.leverage}</td>
          <td>{formatNumber(Number(o.margin))}</td>
          <td>{o.liquidation === null ? t("risk.noLiquidation") : formatNumber(Number(o.liquidation))}</td>
          <td>{formatNumber(Number(o.loss_at_stop))}</td>
        </>
      ) : (
        <td colSpan={8}>
          <Badge tone="gold">{t(e.refused ? "risk.refused" : "risk.noExample")}</Badge>{" "}
          <span className="table__note">
            {e.missing && t(`risk.missing.${e.missing}`)}
            {e.refused &&
              t(`risk.refusal.${e.refused.reason}`, {
                need: usdt(need),
                // Làm tròn lên: vốn đúng bằng số này phải đủ thật.
                capital: formatNumber(Math.ceil((need * 100) / risk), 0),
              })}
          </span>
        </td>
      )}
    </tr>
  );
}

function Limits({ limits: l }: { limits: RiskView["limits"] }) {
  const { t } = useTranslation();
  const rate = (v: string) => percent(Number(v) * 100);
  const items = [
    ["openRisk", percent(l.max_open_risk_percent)],
    ["daily", percent(l.daily_loss_percent)],
    ["weekly", percent(l.weekly_loss_percent)],
    ["buffer", t("risk.times", { n: formatNumber(Number(l.liquidation_buffer), 1) })],
    ["fee", rate(l.costs.taker_fee)],
    ["entrySlip", rate(l.costs.entry_slippage)],
    ["stopSlip", rate(l.costs.stop_slippage)],
    ["funding", rate(l.costs.funding)],
  ] as const;
  return (
    <Card title={t("risk.limitsTitle")} description={t("risk.limitsDesc")}>
      <dl className="live-strip">
        {items.map(([key, value]) => (
          <div key={key}>
            <dt>{t(`risk.limit.${key}`)}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="card__desc">{t("risk.limitsNote")}</p>
    </Card>
  );
}

function History({ rows }: { rows: RiskProfile[] }) {
  const { t } = useTranslation();
  return (
    <Card title={t("risk.historyTitle")}>
      {rows.length === 0 ? (
        <p className="card__desc">{t("risk.historyEmpty")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("risk.version")}</th>
                <th>{t("history.at")}</th>
                <th>{t("risk.capital")}</th>
                <th>{t("risk.perTrade")}</th>
                <th>{t("risk.leverage")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.version}>
                  <td>
                    {r.version} {i === 0 && <Badge tone="profit">{t("risk.current")}</Badge>}
                  </td>
                  <td>{formatDateTime(r.at)}</td>
                  <td>{usdt(r.paper_capital)}</td>
                  <td>{percent(r.risk_percent)}</td>
                  <td>x{r.max_leverage}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
