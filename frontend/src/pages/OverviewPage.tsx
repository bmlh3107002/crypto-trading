import { OctagonX, Pause, Play } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api, type SafetyCommand, type SafetyView, type Status } from "../api/client";
import { BlockHistoryCard } from "../components/overview/BlockHistoryCard";
import { CalendarCard } from "../components/overview/CalendarCard";
import { EntryBlocks } from "../components/overview/EntryBlocks";
import { IpBan } from "../components/overview/IpBan";
import { MarketViewCard } from "../components/overview/MarketViewCard";
import { NewsCard } from "../components/overview/NewsCard";
import { SourcesCard } from "../components/overview/SourcesCard";
import { StrategyCard } from "../components/overview/StrategyCard";
import { TelegramCard } from "../components/overview/TelegramCard";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { Dialog } from "../components/ui/Dialog";
import { Field } from "../components/ui/Field";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatDateTime, formatNumber, formatShort } from "../lib/format";
import { lossLockKey } from "../lib/lossLock";
import { CANDLE_TONE } from "../lib/tones";

type ControlError =
  | "forbidden"
  | "conflict"
  | "unauthorized"
  | "locked"
  | "network"
  | "validation"
  | "unavailable"
  | "server";
type Clock = NonNullable<Status["clock"]>;
type Disk = Status["disks"][number];
type Backup = Status["backup"];

const SAFETY_TONE: Record<Status["safety"], BadgeTone> = { ACTIVE: "profit", PAUSED: "gold", HALTED: "loss" };
const KEY_TONE: Record<Status["api_key_check"], BadgeTone> = {
  OK: "profit",
  FAILED: "loss",
  UNKNOWN: "gold",
  NOT_RUN: "neutral",
  RUNNING: "neutral",
  NOT_APPLICABLE: "neutral",
};
const HOST_TONE: Record<Clock["host_state"], BadgeTone> = { OK: "profit", WARN: "loss", UNKNOWN: "gold" };
const BACKUP_TONE: Record<Backup["state"], BadgeTone> = {
  OK: "profit",
  STALE: "loss",
  FAILED: "loss",
  MISSING: "gold",
  DISABLED: "neutral",
};
const DISK_TONE: Record<Disk["state"], BadgeTone> = { OK: "profit", WARN: "loss", UNKNOWN: "gold" };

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
          <IpBan ban={s.ip_ban} />
          {s.market_data === "NONE" && (
            <div className="banner banner--warn" role="note">
              <span className="banner__body">{t("banner.noData")}</span>
            </div>
          )}
          {s.market_data === "BINANCE" && s.candle_sources.some((c) => c.status !== "HEALTHY") && (
            <div className="banner banner--warn" role="status">
              <span className="banner__body">{t("banner.badData")}</span>
            </div>
          )}
          <EntryBlocks blocks={s.entry_blocks} />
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
              {s.allows_new_orders && (
                <span className="card__desc">{t("overview.allowedSymbols", { symbols: s.allowed_symbols.join(", ") })}</span>
              )}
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
          <div className="grid-3">
            <ClockCard clock={s.clock} />
            <DiskCard disks={s.disks} />
            <BackupCard backup={s.backup} />
            <CandleCard sources={s.candle_sources} />
            <SourcesCard sources={s.official_sources} />
            <TelegramCard telegram={s.telegram} />
          </div>
          <MarketViewCard />
          <StrategyCard />
          <CalendarCard />
          <NewsCard />
          <ControlPanel state={s.safety} lock={safety.data?.loss_lock ?? null} onChanged={refresh} />
          <BlockHistoryCard />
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

/** OPS-07: đồng hồ máy + lệch với server Binance. Không có số đo → nói rõ, không hiện "OK". */
function ClockCard({ clock }: { clock: Status["clock"] }) {
  const { t } = useTranslation();
  if (!clock) {
    return (
      <Metric label={t("overview.clock")}>
        <Badge tone="gold">{t("clock.notMonitored")}</Badge>
      </Metric>
    );
  }
  const binanceTone: BadgeTone =
    clock.binance_state === "OK" ? "profit" : clock.binance_state === "NOT_MEASURED" ? "neutral" : "loss";
  return (
    <Metric label={t("overview.clock")}>
      <span className="card__desc">{t("clock.host")}</span>
      <Badge tone={HOST_TONE[clock.host_state]} dot>
        {t(`hostState.${clock.host_state}`)}
      </Badge>
      <span className="card__desc" data-testid="host-offset">
        {clock.host_offset_s == null
          ? t("clock.hostNone")
          : t("clock.hostOffset", {
              offset: formatNumber(clock.host_offset_s, 1),
              sources: clock.host_sources,
            })}
      </span>
      <span className="card__desc">{t("clock.binance")}</span>
      <Badge tone={binanceTone} dot>
        {t(`binanceClock.${clock.binance_state}`)}
      </Badge>
      <span className="card__desc" data-testid="binance-offset">
        {clock.binance_offset_ms == null
          ? t("clock.binanceNone")
          : t("clock.binanceOffset", {
              offset: clock.binance_offset_ms,
              rtt: clock.binance_rtt_ms,
              max: clock.max_server_skew_ms,
            })}
      </span>
      {clock.binance_measured_at && (
        <span className="card__desc">{t("clock.measuredAt", { at: formatDateTime(clock.binance_measured_at) })}</span>
      )}
      <span className="card__desc" data-testid="signing">
        {t("clock.signing")}: {clock.binance_signing_allowed ? t("clock.signingOk") : t("clock.signingBlocked")}
      </span>
    </Metric>
  );
}

/** OPS-08: ổ đĩa. > 85 % → GẦN ĐẦY; không đọc được → "Không rõ" (không coi là ổn). */
function DiskCard({ disks }: { disks: Status["disks"] }) {
  const { t } = useTranslation();
  return (
    <Metric label={t("overview.disk")}>
      {disks.length === 0 && <span className="card__desc">{t("disk.none")}</span>}
      {disks.map((d) => (
        <div key={d.name} className="metric__value" data-testid="disk">
          <span className="card__desc">{t(`disk.names.${d.name}`, { defaultValue: d.name })}</span>
          <Badge tone={DISK_TONE[d.state]} dot>
            {t(`diskState.${d.state}`)}
          </Badge>
          <span className="card__desc">
            {d.used_pct == null || d.free_gb == null
              ? t("disk.unknownUsage")
              : t("disk.usage", { pct: formatNumber(d.used_pct, 1), free: formatNumber(d.free_gb, 1) })}
          </span>
          {d.state === "WARN" && <span className="card__desc">{t("disk.warnHint")}</span>}
        </div>
      ))}
    </Metric>
  );
}

/** ING-04: trạng thái từng chuỗi nến. Cũ / thiếu tô đỏ, chưa có tô vàng — không bao giờ xanh. */
function CandleCard({ sources }: { sources: Status["candle_sources"] }) {
  const { t } = useTranslation();
  return (
    <Metric label={t("overview.candles")}>
      {sources.length === 0 && <span className="card__desc">{t("candle.none")}</span>}
      {sources.map((c) => (
        <div key={`${c.symbol}-${c.timeframe}`} className="metric__value" data-testid="candle-source">
          <span className="card__desc">
            {c.symbol} · {c.timeframe}
          </span>
          <Badge tone={CANDLE_TONE[c.status]} dot>
            {t(`candle.status.${c.status}`)}
          </Badge>
          {c.status !== "HEALTHY" && c.last_open && (
            <span className="card__desc">{t("candle.lastOpen", { at: formatDateTime(c.last_open) })}</span>
          )}
          {c.missing > 0 && <span className="card__desc">{t("candle.gaps", { count: c.missing })}</span>}
          {c.error && <span className="card__desc">{t("candle.error", { code: c.error })}</span>}
        </div>
      ))}
    </Metric>
  );
}

/** DB-04: tình trạng sao lưu (service backup ghi, backend chỉ đọc). Không có → nói rõ. */
function BackupCard({ backup }: { backup: Backup }) {
  const { t } = useTranslation();
  return (
    <Metric label={t("overview.backup")}>
      <Badge tone={BACKUP_TONE[backup.state]} dot>
        {t(`backupState.${backup.state}`)}
      </Badge>
      <span className="card__desc" data-testid="backup-hint">
        {t(`backupHint.${backup.state}`, { hours: backup.interval_hours ?? 24 })}
      </span>
      {backup.finished_at && (
        <span className="card__desc">{t("backup.finishedAt", { at: formatDateTime(backup.finished_at) })}</span>
      )}
      {backup.file && (
        <span className="card__desc">
          <code>{backup.file}</code>
        </span>
      )}
      {backup.count != null && <span className="card__desc">{t("backup.count", { count: backup.count })}</span>}
    </Metric>
  );
}

function ControlPanel({
  state,
  lock,
  onChanged,
}: {
  state: Status["safety"];
  lock: SafetyView["loss_lock"];
  onChanged: () => void;
}) {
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
      {lock && (
        <div className="banner banner--error" role="status">
          <span className="banner__body">
            {t(`control.lossLock.${lossLockKey(lock)}`, { at: formatShort(lock.until) })}
          </span>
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
          disabled={busy || state === "ACTIVE" || lock !== null}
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
