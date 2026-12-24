import { useTranslation } from "react-i18next";
import { api, type BotView, type SafetyView } from "../api/client";
import { ClosedList } from "../components/money/ClosedList";
import { botFigures } from "../components/money/figures";
import { BotLimits } from "../components/money/LossLimits";
import { Banner, MoneyFrame } from "../components/money/MoneyFrame";
import { NumbersForm } from "../components/money/NumbersForm";
import { fromBot, PositionTile } from "../components/money/PositionTile";
import { SafetyButtons } from "../components/money/SafetyButtons";
import { Summary } from "../components/money/Summary";
import { BotRow, DRILL } from "../components/money/TradeRow";
import { PnlCalendar } from "../components/pnl/PnlCalendar";
import { Badge } from "../components/ui/Badge";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatTime } from "../lib/format";
import { SAFETY_TONE } from "../lib/tones";

/** EXE-06, phần Tiền giả của trang Lệnh & vị thế: bot tự đánh trên sàn demo. Khối nào cũng có chữ TIỀN GIẢ. */
export function BotPage({ safety, onChanged }: { safety: SafetyView | null; onChanged: () => void }) {
  const { t } = useTranslation();
  const { data: v, loading, stale, refresh } = usePolling(api.bot, 5_000, 20_000);
  if (!v) {
    return loading ? (
      <LoadingState label={t("common.loading")} />
    ) : (
      <ErrorState title={t("bot.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
    );
  }
  if (v.setup !== "READY") {
    return <Banner tone={v.setup === "NO_KEY" ? "info" : "error"}>{t(`bot.setup.${v.setup}`)}</Banner>;
  }
  const changed = () => {
    onChanged();
    void refresh();
  };
  const x = v.trade;
  return (
    <>
      {stale && <Banner tone="error">{t("bot.stale")}</Banner>}
      <MoneyFrame
        badge={<Badge tone="gold">{t("bot.fake")}</Badge>}
        blocks={{
          account: {
            body: (
              <>
                {v.problem != null && <Banner tone="warn">{t("bot.problem", { code: v.problem })}</Banner>}
                <Summary figures={botFigures(v)} />
                <p className="card__desc">{t("bot.readAt", { at: formatTime(v.read_at) })}</p>
              </>
            ),
          },
          bot: {
            actions: (
              <Badge tone={SAFETY_TONE[v.safety]} dot>
                {t(`bot.state.${v.safety}`)}
              </Badge>
            ),
            body: (
              <>
                <Doing view={v} />
                <SafetyButtons state={v.safety} lock={safety?.loss_lock ?? null} onChanged={changed} />
              </>
            ),
          },
          positions: {
            body: x ? (
              <div className="position-grid">
                <PositionTile
                  position={fromBot(x)}
                  tag={t(x.source === DRILL ? "bot.trade.drill" : "bot.trade.byBot")}
                />
              </div>
            ) : (
              <p className="card__desc">{t(v.read_at ? "money.noPosition" : "bot.notRead")}</p>
            ),
          },
          pnl: {
            desc: t("pnl.botDesc"),
            body: (
              <>
                <PnlCalendar days={v.days} since={null} />
                {v.budget ? (
                  <BotLimits budget={v.budget} profile={v.profile} />
                ) : (
                  <p className="card__desc">{t("limits.needNumbers")}</p>
                )}
              </>
            ),
          },
          closed: {
            desc: t("bot.historyDesc"),
            body: (
              <ClosedList
                empty={t("bot.none")}
                rows={v.history.map((h) => (
                  <BotRow key={h.trade_id} trade={h} />
                ))}
                note={v.more > 0 && t("bot.more", { n: v.more })}
              />
            ),
          },
          numbers: {
            desc: t("numbers.bot.desc"),
            body: (
              <NumbersForm
                kind="bot"
                profile={v.profile ?? null}
                wallet={v.balance == null ? null : Number(v.balance)}
                refresh={refresh}
              />
            ),
          },
        }}
      />
    </>
  );
}

/** Bot đang ở giai đoạn nào, và nếu chưa vào lệnh thì vì sao. */
function Doing({ view: v }: { view: BotView }) {
  const { t } = useTranslation();
  const drilling = v.drills < v.drills_needed;
  const why =
    v.waiting == null
      ? t("bot.wait.STARTING")
      : t(`bot.wait.${v.waiting}`, { defaultValue: t("bot.wait.other", { code: v.waiting }) });
  return (
    <>
      <p>
        <strong>{drilling ? t("bot.drills", { n: v.drills, all: v.drills_needed }) : t("bot.breakout")}</strong>
        {!v.trade && <> {why}</>}
      </p>
      <p className="card__desc">{t(drilling ? "bot.drillNote" : "bot.breakoutNote")}</p>
      {!drilling && !v.profile && <Banner tone="warn">{t("bot.needNumbers")}</Banner>}
    </>
  );
}
