import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type BotView, type SafetyView } from "../api/client";
import { DoneTrade, HeldTrade } from "../components/bot/BotTrades";
import { NumbersForm } from "../components/bot/NumbersForm";
import { ControlPanel } from "../components/overview/ControlPanel";
import { PnlCalendar } from "../components/pnl/PnlCalendar";
import { LedgerCard } from "../components/risk/LedgerCard";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatMoney, formatTime } from "../lib/format";

const TONE: Record<BotView["safety"], BadgeTone> = { ACTIVE: "profit", PAUSED: "gold", HALTED: "loss" };

/** EXE-06: bot tự đánh bằng tiền giả trên sàn demo. Chữ TIỀN GIẢ luôn hiện. */
export function BotPage({ safety, onChanged }: { safety: SafetyView | null; onChanged: () => void }) {
  const { t } = useTranslation();
  const { data: v, loading, stale, refresh } = usePolling(api.bot, 5_000, 20_000);
  const changed = () => {
    onChanged();
    void refresh();
  };
  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">
            {t("bot.title")} <Badge tone="gold">{t("bot.fake")}</Badge>
          </h1>
          <p className="page__subtitle">{t("bot.subtitle")}</p>
        </div>
      </div>
      {!v && loading && <LoadingState label={t("common.loading")} />}
      {!v && !loading && (
        <ErrorState title={t("bot.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
      )}
      {v && v.setup !== "READY" && (
        <Banner tone={v.setup === "NO_KEY" ? "info" : "error"}>{t(`bot.setup.${v.setup}`)}</Banner>
      )}
      {v && v.setup === "READY" && (
        <>
          {stale && <Banner tone="error">{t("bot.stale")}</Banner>}
          <Now view={v} />
          <ControlPanel state={v.safety} lock={safety?.loss_lock ?? null} onChanged={changed} />
          <PnlCalendar title={t("pnl.title")} desc={t("pnl.botDesc")} days={v.days} since={null} badge={<Fake />} />
          <NumbersForm view={v} refresh={refresh} />
          {v.budget && <LedgerCard budget={v.budget} title={t("bot.ledger")} desc={t("bot.ledgerDesc")} />}
          <Card title={t("bot.history")} description={t("bot.historyDesc")} actions={<Fake />}>
            {v.history.length === 0 ? (
              <p className="card__desc">{t("bot.none")}</p>
            ) : (
              <ul className="trade-list">
                {v.history.map((x) => (
                  <DoneTrade key={x.trade_id} trade={x} />
                ))}
              </ul>
            )}
            {v.more > 0 && <p className="card__desc">{t("bot.more", { n: v.more })}</p>}
          </Card>
        </>
      )}
    </div>
  );
}

function Fake() {
  const { t } = useTranslation();
  return <Badge tone="gold">{t("bot.fake")}</Badge>;
}

/** Bot đang làm gì, và nếu chưa vào lệnh thì vì sao. */
function Now({ view: v }: { view: BotView }) {
  const { t } = useTranslation();
  const drilling = v.drills < v.drills_needed;
  const why =
    v.waiting == null
      ? t("bot.wait.STARTING")
      : t(`bot.wait.${v.waiting}`, { defaultValue: t("bot.wait.other", { code: v.waiting }) });
  return (
    <Card className="account-card" title={t("bot.now")} actions={<Fake />}>
      {v.problem != null && <Banner tone="warn">{t("bot.problem", { code: v.problem })}</Banner>}
      <dl className="live-strip">
        <Item name={t("bot.power")}>
          <Badge tone={TONE[v.safety]} dot>
            {t(`bot.state.${v.safety}`)}
          </Badge>
        </Item>
        <Item name={t("bot.stage")}>{drilling ? t("bot.drills", { n: v.drills, all: v.drills_needed }) : t("bot.breakout")}</Item>
        <Item name={t("bot.balance")}>{v.balance == null ? "—" : formatMoney(Number(v.balance), "USDT")}</Item>
        <Item name={t("bot.readAt")}>{formatTime(v.read_at)}</Item>
      </dl>
      <p className="card__desc">{t(drilling ? "bot.drillNote" : "bot.breakoutNote")}</p>
      {!drilling && !v.profile && <Banner tone="warn">{t("bot.needNumbers")}</Banner>}
      {v.trade ? <HeldTrade trade={v.trade} /> : <p>{why}</p>}
    </Card>
  );
}

function Banner({ tone, children }: { tone: "info" | "warn" | "error"; children: ReactNode }) {
  return (
    <div className={`banner banner--${tone}`} role={tone === "error" ? "alert" : "status"}>
      <div className="banner__body">{children}</div>
    </div>
  );
}

function Item({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
