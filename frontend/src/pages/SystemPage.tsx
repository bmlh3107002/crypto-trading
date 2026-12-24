import { useTranslation } from "react-i18next";
import type { SafetyView, Status } from "../api/client";
import { BlockHistoryCard } from "../components/system/BlockHistoryCard";
import { BackupCard, CandleCard, ClockCard, DiskCard, KeyCard, ModeCard } from "../components/system/HostCards";
import { OrchestratorCards } from "../components/system/OrchestratorCards";
import { SafetyHistory } from "../components/system/SafetyHistory";
import { SourcesCard } from "../components/system/SourcesCard";
import { StrategyCard } from "../components/system/StrategyCard";
import { TelegramCard } from "../components/system/TelegramCard";
import { Banner } from "../components/money/MoneyFrame";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import type { usePolling } from "../hooks/usePolling";

/** Trang Hệ thống (DEC-86): máy, dữ liệu, sao lưu, Telegram, bộ điều phối và các bản ghi. Chỉ xem. */
export function SystemPage({
  status,
  safety,
  refresh,
}: {
  status: ReturnType<typeof usePolling<Status>>;
  safety: SafetyView | null;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const s = status.data;
  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("system.title")}</h1>
          <p className="page__subtitle">{t("system.subtitle")}</p>
        </div>
      </div>
      {status.stale && <Banner tone="warn">{t("banner.stale")}</Banner>}
      {s ? (
        <div className="grid-3">
          <ClockCard clock={s.clock} />
          <CandleCard sources={s.candle_sources} />
          <SourcesCard sources={s.official_sources} />
          <TelegramCard telegram={s.telegram} />
          <BackupCard backup={s.backup} />
          <DiskCard disks={s.disks} />
          <KeyCard status={s} />
          <ModeCard status={s} />
        </div>
      ) : status.loading ? (
        <LoadingState label={t("common.loading")} />
      ) : (
        <ErrorState title={t("overview.loadError")} retryLabel={t("common.retry")} onRetry={refresh} />
      )}
      <StrategyCard />
      <BlockHistoryCard />
      <SafetyHistory view={safety} />
      <h2 className="page__section">{t("orchestrator.title")}</h2>
      <p className="page__subtitle">{t("orchestrator.subtitle")}</p>
      <OrchestratorCards />
    </div>
  );
}
