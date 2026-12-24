import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime, formatNumber } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge, type BadgeTone } from "../ui/Badge";
import { Card } from "../ui/Card";

type Clock = NonNullable<Status["clock"]>;
type Disk = Status["disks"][number];
type Backup = Status["backup"];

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

export function Metric({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Card>
      <div className="metric">
        <span className="header__label">{label}</span>
        <div className="metric__value">{children}</div>
      </div>
    </Card>
  );
}

/** Kiểm quyền khóa của phần tự động (SEC-04). */
export function KeyCard({ status: s }: { status: Status }) {
  const { t } = useTranslation();
  return (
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
    </Metric>
  );
}

/** Phần tự động đang chạy ở chế độ nào, trên sàn nào, giá lấy từ đâu. */
export function ModeCard({ status: s }: { status: Status }) {
  const { t } = useTranslation();
  return (
    <Metric label={t("overview.mode")}>
      <Badge tone={s.mode === "LIVE" ? "loss" : "neutral"}>{t(`mode.${s.mode}`)}</Badge>
      <span className="card__desc">
        {t("overview.env")}: {s.binance_env}
      </span>
      <span className="card__desc">
        {t("overview.marketData")}: {t(`marketData.${s.market_data}`)}
      </span>
    </Metric>
  );
}

/** OPS-07: đồng hồ máy + lệch với server Binance. Không có số đo → nói rõ, không hiện "OK". */
export function ClockCard({ clock }: { clock: Status["clock"] }) {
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
export function DiskCard({ disks }: { disks: Status["disks"] }) {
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
export function CandleCard({ sources }: { sources: Status["candle_sources"] }) {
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
export function BackupCard({ backup }: { backup: Backup }) {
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
