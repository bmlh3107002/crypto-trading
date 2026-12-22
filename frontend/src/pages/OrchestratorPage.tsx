import { useTranslation } from "react-i18next";
import { api, type OrchestratorJob, type OrchestratorView } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatDateTime } from "../lib/format";
import { CANDLE_TONE } from "../lib/tones";

const JOB_TONE: Record<OrchestratorJob["state"], BadgeTone> = {
  RUNNING: "info",
  SUCCEEDED: "profit",
  FAILED: "gold",
  DEAD: "loss",
};

/** "MAINNET:BTCUSDT:1h" → "BTCUSDT · 1h": dữ liệu phân tích luôn lấy từ sàn thật. */
function useSubjectText() {
  const { t } = useTranslation();
  return (s: string) =>
    s
      .replace(/^MAINNET:/, "")
      .split(":")
      .map((part) => t(`orchestrator.part.${part}`, { defaultValue: part }))
      .join(" · ");
}

/** DSH-03: trạng thái bộ điều phối. Chỉ xem, không có nút điều khiển. */
export function OrchestratorPage() {
  const { t } = useTranslation();
  const { data: d, loading, stale, refresh } = usePolling(api.orchestrator, 10_000, 40_000);

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("orchestrator.title")}</h1>
          <p className="page__subtitle">{t("orchestrator.subtitle")}</p>
        </div>
      </div>
      {!d && loading && <LoadingState label={t("common.loading")} />}
      {!d && !loading && (
        <ErrorState
          title={t("orchestrator.loadError")}
          retryLabel={t("common.retry")}
          onRetry={() => void refresh()}
        />
      )}
      {d && stale && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("orchestrator.stale")}</span>
        </div>
      )}
      {d && (
        <>
          <StateCard d={d} />
          <JobsCard
            title={t("orchestrator.dead")}
            desc={t("orchestrator.deadDesc")}
            empty={t("orchestrator.deadNone")}
            jobs={d.dead}
            testId="dead-job"
          />
          <JobsCard
            title={t("orchestrator.jobs")}
            desc={t("orchestrator.jobsDesc")}
            empty={t("orchestrator.jobsNone")}
            jobs={d.jobs}
            testId="recent-job"
          />
          <EventsCard d={d} />
        </>
      )}
    </div>
  );
}

function StateCard({ d }: { d: OrchestratorView }) {
  const { t } = useTranslation();
  return (
    <Card title={t("orchestrator.state")}>
      <dl className="orchestrator-state">
        <div data-testid="scan">
          <dt className="header__label">{t("orchestrator.scan")}</dt>
          <dd>
            <Badge tone={CANDLE_TONE[d.scan_status]} dot>
              {t(`orchestrator.scanStatus.${d.scan_status}`)}
            </Badge>
          </dd>
          {d.scanned_at && (
            <dd className="card__desc">{t("orchestrator.scannedAt", { at: formatDateTime(d.scanned_at) })}</dd>
          )}
          {d.scan_error && <dd className="card__desc">{t("orchestrator.error", { code: d.scan_error })}</dd>}
        </div>
        <div data-testid="handlers">
          <dt className="header__label">{t("orchestrator.handlers")}</dt>
          {d.handlers.length === 0 && <dd className="card__desc">{t("orchestrator.noHandlers")}</dd>}
          {d.handlers.map((h) => (
            <dd key={h.job_type}>
              {t(`orchestrator.jobType.${h.job_type}`, { defaultValue: h.job_type })}{" "}
              <Badge tone={h.stuck ? "loss" : "profit"} dot>
                {t(h.stuck ? "orchestrator.handlerStuck" : "orchestrator.handlerOk")}
              </Badge>
            </dd>
          ))}
          {d.handlers.some((h) => h.stuck) && <dd className="card__desc">{t("orchestrator.stuckHint")}</dd>}
        </div>
        <div data-testid="waiting">
          <dt className="header__label">{t("orchestrator.waiting")}</dt>
          <dd className="card__desc">
            {d.waiting === 0
              ? t("orchestrator.waitingNone")
              : t("orchestrator.waitingSome", { count: d.waiting, at: formatDateTime(d.waiting_since) })}
          </dd>
        </div>
      </dl>
      {d.jobs_error && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("orchestrator.jobsError", { code: d.jobs_error })}</span>
        </div>
      )}
    </Card>
  );
}

function JobsCard(p: { title: string; desc: string; empty: string; jobs: OrchestratorJob[]; testId: string }) {
  const { t } = useTranslation();
  const subjectText = useSubjectText();
  return (
    <Card title={p.title} description={p.desc}>
      {p.jobs.length === 0 ? (
        <p className="card__desc">{p.empty}</p>
      ) : (
        <div className="table-wrap">
          <table className="table table--wrap">
            <thead>
              <tr>
                <th>{t("orchestrator.job")}</th>
                <th>{t("orchestrator.result")}</th>
              </tr>
            </thead>
            <tbody>
              {p.jobs.map((j) => (
                <tr key={`${j.job_type}-${j.version}-${j.event_type}-${j.subject}-${j.at}`} data-testid={p.testId}>
                  <td>
                    {t(`orchestrator.jobType.${j.job_type}`, { defaultValue: j.job_type })}
                    <div className="card__desc">
                      {j.event_type && t(`orchestrator.eventType.${j.event_type}`, { defaultValue: j.event_type })}
                      {j.subject && ` · ${subjectText(j.subject)}`}
                    </div>
                  </td>
                  <td>
                    <Badge tone={JOB_TONE[j.state]}>{t(`orchestrator.jobState.${j.state}`)}</Badge>
                    <div className="card__desc">
                      {formatDateTime(j.at)} · {t("orchestrator.attempt", { n: j.attempt })}
                      {j.error_code && ` · ${j.error_code}`}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function EventsCard({ d }: { d: OrchestratorView }) {
  const { t } = useTranslation();
  const subjectText = useSubjectText();
  const counts =
    d.events_24h.map((c) => `${t(`orchestrator.eventType.${c.event_type}`)} ${c.count}`).join("; ") ||
    t("orchestrator.noneIn24h");
  return (
    <Card title={t("orchestrator.events")} description={t("orchestrator.eventsDesc", { counts })}>
      {d.events.length === 0 ? (
        <p className="card__desc">{t("orchestrator.eventsNone")}</p>
      ) : (
        <div className="table-wrap">
          <table className="table table--wrap">
            <thead>
              <tr>
                <th>{t("orchestrator.knownAt")}</th>
                <th>{t("orchestrator.event")}</th>
              </tr>
            </thead>
            <tbody>
              {d.events.map((e, i) => (
                <tr key={`${e.known_at}-${e.subject}-${i}`} data-testid="event">
                  <td>{formatDateTime(e.known_at)}</td>
                  <td>
                    {t(`orchestrator.eventType.${e.event_type}`)}
                    <div className="card__desc orchestrator-subject">{subjectText(e.subject)}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
