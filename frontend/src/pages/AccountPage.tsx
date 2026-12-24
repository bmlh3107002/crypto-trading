import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  api,
  type AccountSnapshot,
  type AccountView,
  type BinanceEnv,
  type RiskProfile,
  type Status as BotStatus,
} from "../api/client";
import { ClosedTrades } from "../components/money/ClosedTrades";
import { realFigures } from "../components/money/figures";
import { RealLimits } from "../components/money/LossLimits";
import { Banner, MoneyFrame, type BannerTone, type Block } from "../components/money/MoneyFrame";
import { NumbersForm } from "../components/money/NumbersForm";
import { PositionTile } from "../components/money/PositionTile";
import { Summary } from "../components/money/Summary";
import { TradeCheck } from "../components/money/TradeCheck";
import { telegramState } from "../components/system/TelegramCard";
import { PnlCalendar } from "../components/pnl/PnlCalendar";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatMoney, formatQty, formatTime } from "../lib/format";

type Status = AccountView["status"];
const STATUS_TONE: Record<Exclude<Status, "OK">, BannerTone> = {
  OFF: "info",
  PENDING: "info",
  BAD_CONFIG: "warn",
  EMPTY: "warn",
  KEY_UNSAFE: "error",
  UNREADABLE: "error",
};
/** Chưa có khóa dùng được: không có lịch sử nào để hỏi. */
const NO_KEY: Status[] = ["OFF", "BAD_CONFIG", "KEY_UNSAFE"];

/** MAN-03..06, phần Tiền thật của trang Lệnh & vị thế: lệnh người dùng tự đánh, đọc từ sàn. Chỉ xem.
 * Số dư và vị thế không bao giờ hiện số đã cũ. */
export function AccountPage({ botEnv, telegram }: { botEnv: BinanceEnv | null; telegram: BotStatus["telegram"] | null }) {
  const { t } = useTranslation();
  const account = usePolling(api.account, 5_000, 20_000);
  const ledger = usePolling(api.accountLedger, 5_000, 20_000);
  const risk = usePolling(api.risk, 15_000, 60_000);
  /** ``null`` = chưa đọc được, hoặc số đã cũ. */
  const v = account.stale ? null : account.data;
  const env = v?.env ?? null;
  const profile = risk.data?.profile ?? null;
  const noKey = v !== null && NO_KEY.includes(v.status);
  const book = ledger.stale ? null : ledger.data;
  const history = noKey ? <p className="card__desc">{t("money.needKey")}</p> : null;

  return (
    <MoneyFrame
      badge={env ? <Badge tone={env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${env}`)}</Badge> : null}
      blocks={{
        account: {
          body: !account.data ? (
            account.loading ? (
              <LoadingState label={t("common.loading")} />
            ) : (
              <ErrorState
                title={t("account.loadError")}
                retryLabel={t("common.retry")}
                onRetry={() => void account.refresh()}
              />
            )
          ) : !v ? (
            <Banner tone="error">{t("account.lost")}</Banner>
          ) : (
            <Account view={v} botEnv={botEnv} ledger={book} />
          ),
        },
        bot: {
          actions: <Badge>{t("money.realBotOff")}</Badge>,
          body: <Calculator profile={profile} />,
        },
        positions: { body: <Positions view={v} telegram={telegram} /> },
        pnl: {
          desc: t("pnl.realDesc"),
          body: history ?? (
            <>
              <Calendar />
              <RealLimits ledger={ledger.data} stale={ledger.stale} loading={ledger.loading} profile={profile} />
            </>
          ),
        },
        closed: history ? { body: history } : closedBlock(t("review.listDesc")),
        numbers: {
          desc: t("numbers.real.desc"),
          body: risk.data ? (
            <>
              {risk.stale && <Banner tone="error">{t("numbers.stale")}</Banner>}
              {!profile && <Banner tone="warn">{t("numbers.real.none")}</Banner>}
              <NumbersForm
                kind="real"
                profile={profile}
                wallet={v?.account && v.status === "OK" ? Number(v.account.wallet) : null}
                refresh={risk.refresh}
              />
            </>
          ) : risk.loading ? (
            <LoadingState label={t("common.loading")} />
          ) : (
            <ErrorState
              title={t("numbers.loadError")}
              retryLabel={t("common.retry")}
              onRetry={() => void risk.refresh()}
            />
          ),
        },
      }}
    />
  );
}

const closedBlock = (desc: string): Block => ({ desc, body: <ClosedTrades /> });

/** Bot chưa đánh tiền thật: khối này chỉ có phần tính lệnh cho người dùng tự đặt. */
function Calculator({ profile }: { profile: RiskProfile | null }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <>
      <p>{t("money.realBot")}</p>
      <div className="control-actions">
        <Button variant={open ? "secondary" : "primary"} aria-expanded={open} onClick={() => setOpen(!open)}>
          {t(open ? "check.close" : "check.open")}
        </Button>
      </div>
      {open && <TradeCheck profile={profile} />}
    </>
  );
}

function Positions({ view: v, telegram }: { view: AccountView | null; telegram: BotStatus["telegram"] | null }) {
  const { t } = useTranslation();
  /** MAN-04: có tin Telegram về lệnh đang mở hay không. Chỉ nói "đang canh" khi đã từng gửi được và không có lỗi. */
  const watching = v?.setup === "READY" && telegram ? telegramState(telegram) : null;
  const list = v?.account?.positions ?? [];
  return (
    <>
      {watching && watching !== "OK" && (
        <Banner tone="warn">
          {t("account.watching.off")} {t("account.watching.why", { state: t(`telegram.state.${watching}`) })}
        </Banner>
      )}
      {list.length > 0 ? (
        <>
          <div className="position-grid">
            {list.map((p) => (
              <PositionTile key={`${p.symbol}|${p.side}`} position={p} tag={t("account.byYou")} />
            ))}
          </div>
          <p className="card__desc">{t("account.unrealizedNote")}</p>
        </>
      ) : (
        <p className="card__desc">
          {v?.status === "OK" ? (
            <>
              {t("money.noPosition")} {t("account.noneNote")}
            </>
          ) : (
            t("account.noneUnknown")
          )}
        </p>
      )}
      {watching === "OK" && <p className="card__desc">{t("account.watching.on")}</p>}
    </>
  );
}

function Account({ view: v, botEnv, ledger }: {
  view: AccountView;
  botEnv: BinanceEnv | null;
  ledger: Parameters<typeof realFigures>[1];
}) {
  const { t } = useTranslation();
  const why = v.problem ? t(`account.problem.${v.problem}`) : null;
  const detail = (v.problem === "BAD_DATA" || v.problem === "OTHER") && v.detail;
  return (
    <>
      {v.status !== "OK" && (
        <Banner tone={STATUS_TONE[v.status]}>
          {t(`account.status.${v.status}`)}
          {v.setup !== "OFF" && v.setup !== "READY" && <> {t(`account.setup.${v.setup}`)}</>}
          {v.status === "UNREADABLE" && why && <> {why}</>}
          {v.status === "UNREADABLE" && detail && <> {t("account.detail", { detail })}</>}
          {v.status === "UNREADABLE" && v.last_read_at && (
            <> {t("account.lastRead", { at: formatTime(v.last_read_at) })}</>
          )}
          {v.key_reasons.map((code) => (
            <div key={code}>
              {t(`account.keyReason.${code}`, { defaultValue: t("account.keyReasonOther", { code }) })}
            </div>
          ))}
        </Banner>
      )}
      {v.account && why && (
        <Banner tone="warn">{t("account.lastFailed", { why, at: formatTime(v.account.read_at) })}</Banner>
      )}
      {v.account && (
        <>
          <Summary figures={realFigures(v, ledger)} />
          <p className="card__desc">
            {t("account.read", {
              available: formatMoney(Number(v.account.available), "USDT"),
              at: formatTime(v.account.read_at),
            })}
          </p>
          <AccountNotes account={v.account} />
        </>
      )}
      {/* Nhãn ở đầu trang là môi trường của phần tự động: khác thì phải nói rõ, không để hiểu nhầm. */}
      {v.env && botEnv && v.env !== botEnv && (
        <p className="card__desc">{t(`account.otherEnv.${v.env}`, { bot: t(`botEnv.${botEnv}`) })}</p>
      )}
      {v.key_warnings.includes("ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.canTrade")}</Banner>}
      {v.key_warnings.some((w) => w !== "ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.extraRights")}</Banner>}
    </>
  );
}

function AccountNotes({ account: a }: { account: AccountSnapshot }) {
  const { t } = useTranslation();
  const others = a.other_assets.map((x) => `${formatQty(x.wallet)} ${x.asset}`).join(", ");
  return (
    <>
      {others && <p className="card__desc">{t("account.others", { list: others })}</p>}
      {a.hedge_mode && <Banner tone="warn">{t("account.hedge")}</Banner>}
      {a.multi_assets && <Banner tone="warn">{t("account.multi")}</Banner>}
    </>
  );
}

/** Lỗi hay chưa có khóa thì khối Tài khoản đã nói; ở đây chỉ hiện khi có số. */
function Calendar() {
  const { t } = useTranslation();
  const { data: v, stale } = usePolling(api.accountCalendar, 30_000, 90_000);
  if (!v || v.status !== "OK") return null;
  return (
    <PnlCalendar
      days={v.days}
      since={v.since ?? null}
      warning={stale ? t("review.stale") : !v.read_at ? t("review.reading") : null}
    />
  );
}
