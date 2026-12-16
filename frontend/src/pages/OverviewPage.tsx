import { OctagonX, Pause, Play } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type SafetyCommand, type SafetyView, type Status } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Dialog } from "../components/ui/Dialog";
import { Field } from "../components/ui/Field";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatDateTime } from "../lib/format";

type ControlError = "forbidden" | "conflict" | "unauthorized" | "locked" | "network" | "validation" | "server";

const SAFETY_TONE: Record<Status["safety"], BadgeTone> = { ACTIVE: "profit", PAUSED: "gold", HALTED: "loss" };
const KEY_TONE: Record<Status["api_key_check"], BadgeTone> = {
  OK: "profit",
  FAILED: "loss",
  UNKNOWN: "gold",
  NOT_RUN: "neutral",
  RUNNING: "neutral",
  NOT_APPLICABLE: "neutral",
};

/** Trang Tổng quan (DSH-01, GĐ0): trạng thái + điều khiển an toàn. Không có số liệu giả. */
export function OverviewPage({
  status,
  safety,
  refresh,
}: {
  status: ReturnType<typeof usePolling<Status>>;
  safety: ReturnType<typeof usePolling<SafetyView>>;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const s = status.data;

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("overview.title")}</h1>
          <p className="page__subtitle">{t("overview.subtitle")}</p>
        </div>
      </div>
      {status.stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("banner.stale")}</span>
        </div>
      )}
      {s && (
        <>
          <div className={`banner ${s.binance_env === "MAINNET" ? "banner--error" : "banner--info"}`} role="note">
            <span className="banner__body">{t(s.binance_env === "MAINNET" ? "banner.mainnet" : "banner.testnet")}</span>
          </div>
          {s.market_data === "NONE" && (
            <div className="banner banner--warn" role="note">
              <span className="banner__body">{t("banner.noData")}</span>
            </div>
          )}
        </>
      )}
      {!s && status.loading && <LoadingState label={t("common.loading")} />}
      {!s && !status.loading && (
        <ErrorState title={t("overview.loadError")} retryLabel={t("common.retry")} onRetry={refresh} />
      )}
      {s && (
        <>
          <div className="grid-4">
            <Metric label={t("overview.safety")}>
              <Badge tone={SAFETY_TONE[s.safety]} dot>
                {t(`safetyState.${s.safety}`)}
              </Badge>
              <span className="card__desc">{t(`safetyHint.${s.safety}`)}</span>
            </Metric>
            <Metric label={t("overview.newOrders")}>
              <Badge tone={s.allows_new_orders ? "profit" : "loss"} dot>
                {s.allows_new_orders ? t("overview.allowed") : t("overview.blocked")}
              </Badge>
            </Metric>
            <Metric label={t("overview.mode")}>
              <Badge tone={s.mode === "LIVE" ? "loss" : "neutral"}>{t(`mode.${s.mode}`)}</Badge>
            </Metric>
            <Metric label={t("overview.keyCheck")}>
              <Badge tone={KEY_TONE[s.api_key_check]}>{t(`keyCheck.${s.api_key_check}`)}</Badge>
              {s.api_key_reasons.map((code) => (
                <span key={code} className="card__desc" data-testid="key-reason">
                  {t(`keyReason.${code}`, { defaultValue: code })}
                </span>
              ))}
              {s.api_key_warnings.map((code) => (
                <span key={code} className="card__desc" data-testid="key-warning">
                  {t("overview.keyWarning", { code })}
                </span>
              ))}
              <span className="card__desc">
                {t("overview.marketData")}: {t(`marketData.${s.market_data}`)}
              </span>
            </Metric>
          </div>
          <ControlPanel state={s.safety} onChanged={refresh} />
          <SafetyHistory view={safety.data} />
        </>
      )}
    </div>
  );
}

function Metric({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Card>
      <div className="metric">
        <span className="header__label">{label}</span>
        <div className="metric__value">{children}</div>
      </div>
    </Card>
  );
}

function ControlPanel({ state, onChanged }: { state: Status["safety"]; onChanged: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ControlError | null>(null);
  const [confirmHalt, setConfirmHalt] = useState(false);
  const [resumeOpen, setResumeOpen] = useState(false);
  const [password, setPassword] = useState("");

  async function run(action: SafetyCommand["action"], reauthPassword?: string) {
    setBusy(true);
    setError(null);
    try {
      if (reauthPassword !== undefined) await api.reauth(reauthPassword);
      await api.safetyCommand(action);
      setConfirmHalt(false);
      setResumeOpen(false);
    } catch (err) {
      setError(err instanceof ApiError ? (err.kind as ControlError) : "server");
    } finally {
      setPassword("");
      setBusy(false);
      onChanged();
    }
  }

  function resume() {
    if (state === "HALTED") setResumeOpen(true);
    else void run("RESUME");
  }

  function submitResume(e: FormEvent) {
    e.preventDefault();
    if (password) void run("RESUME", password);
  }

  return (
    <Card title={t("control.title")} description={t("control.desc")}>
      {error && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t(`control.error.${error}`)}</span>
        </div>
      )}
      <div className="control-actions">
        <Button
          variant="danger"
          icon={<OctagonX size={16} aria-hidden="true" />}
          disabled={busy || state === "HALTED"}
          onClick={() => setConfirmHalt(true)}
        >
          {t("control.halt")}
        </Button>
        <Button
          icon={<Pause size={16} aria-hidden="true" />}
          disabled={busy || state !== "ACTIVE"}
          onClick={() => void run("PAUSE")}
        >
          {t("control.pause")}
        </Button>
        <Button
          icon={<Play size={16} aria-hidden="true" />}
          disabled={busy || state === "ACTIVE"}
          onClick={resume}
        >
          {t("control.resume")}
        </Button>
      </div>
      <Dialog
        open={confirmHalt}
        title={t("control.haltTitle")}
        description={t("control.haltDesc")}
        closeLabel={t("common.close")}
        onClose={() => setConfirmHalt(false)}
        actions={
          <>
            <Button data-autofocus onClick={() => setConfirmHalt(false)}>
              {t("common.cancel")}
            </Button>
            <Button variant="danger" disabled={busy} onClick={() => void run("HALT")}>
              {t("control.haltConfirm")}
            </Button>
          </>
        }
      />
      <Dialog
        open={resumeOpen}
        title={t("control.resumeTitle")}
        description={t("control.resumeDesc")}
        closeLabel={t("common.close")}
        onClose={() => {
          setPassword("");
          setResumeOpen(false);
        }}
        actions={
          <>
            <Button data-autofocus onClick={() => setResumeOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" type="submit" form="resume-form" disabled={busy || !password}>
              {t("control.resumeConfirm")}
            </Button>
          </>
        }
      >
        <form id="resume-form" onSubmit={submitResume}>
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

function SafetyHistory({ view }: { view: SafetyView | null }) {
  const { t } = useTranslation();
  const rows = view ? [...view.history].reverse() : [];
  return (
    <Card title={t("history.title")}>
      {rows.length === 0 ? (
        <p className="card__desc">{t("history.empty")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>{t("history.at")}</th>
                <th>{t("history.change")}</th>
                <th>{t("history.reason")}</th>
                <th>{t("history.by")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.transition_id}>
                  <td>{formatDateTime(r.at)}</td>
                  <td>
                    {t(`safetyState.${r.from_state}`)} → {t(`safetyState.${r.to_state}`)}
                  </td>
                  <td>
                    <code>{r.reason_code}</code>
                  </td>
                  <td>{r.actor}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
