import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type AccountSnapshot, type AccountView, type BinanceEnv, type Status as BotStatus } from "../api/client";
import { LossCard } from "../components/account/LossCard";
import { Money } from "../components/account/Money";
import { PositionTile } from "../components/account/PositionTile";
import { telegramState } from "../components/overview/TelegramCard";
import { Badge } from "../components/ui/Badge";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatQty, formatTime, pnlTone } from "../lib/format";

type Status = AccountView["status"];
const STATUS_TONE: Record<Exclude<Status, "OK">, "info" | "warn" | "error"> = {
  OFF: "info",
  PENDING: "info",
  BAD_CONFIG: "warn",
  EMPTY: "warn",
  KEY_UNSAFE: "error",
  UNREADABLE: "error",
};

/** MAN-03: số dư, vị thế và SL đang có trên sàn. Chỉ xem. Không bao giờ hiện số đã cũ. */
export function AccountPage({ botEnv, telegram }: { botEnv: BinanceEnv | null; telegram: BotStatus["telegram"] | null }) {
  const { t } = useTranslation();
  const { data: v, loading, stale, refresh } = usePolling(api.account, 5_000, 20_000);
  /** MAN-04: có tin Telegram về lệnh đang mở hay không. Chỉ nói "đang canh" khi đã từng gửi được và không có lỗi. */
  const watching = v?.setup === "READY" && telegram ? telegramState(telegram) : null;
  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("account.title")}</h1>
          <p className="page__subtitle">{t("account.subtitle")}</p>
        </div>
      </div>
      {!v && loading && <LoadingState label={t("common.loading")} />}
      {!v && !loading && (
        <ErrorState title={t("account.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
      )}
      {v && stale && <Banner tone="error">{t("account.lost")}</Banner>}
      {v && !stale && (
        <>
          <Account view={v} botEnv={botEnv} />
          {watching && watching !== "OK" && (
            <Banner tone="warn">
              {t("account.watching.off")} {t("account.watching.why", { state: t(`telegram.state.${watching}`) })}
            </Banner>
          )}
          {v.account && v.account.positions.length > 0 && (
            <>
              <div className="position-grid">
                {v.account.positions.map((p) => (
                  <PositionTile key={`${p.symbol}|${p.side}`} position={p} />
                ))}
              </div>
              <p className="card__desc">{t("account.unrealizedNote")}</p>
            </>
          )}
          {watching === "OK" && <p className="card__desc">{t("account.watching.on")}</p>}
          {(v.status === "OK" || v.status === "EMPTY") && <LossCard />}
        </>
      )}
    </div>
  );
}

function Banner({ tone, children }: { tone: "info" | "warn" | "error"; children: ReactNode }) {
  return (
    <div className={`banner banner--${tone}`} role={tone === "error" ? "alert" : "status"}>
      <span className="banner__body">{children}</span>
    </div>
  );
}

function Account({ view: v, botEnv }: { view: AccountView; botEnv: BinanceEnv | null }) {
  const { t } = useTranslation();
  const why = v.problem ? t(`account.problem.${v.problem}`) : null;
  const detail = (v.problem === "BAD_DATA" || v.problem === "OTHER") && v.detail;
  return (
    <section className="card account-card account-bar" aria-labelledby="account-title">
      <h2 className="sr-only" id="account-title">
        {t("account.card")}
      </h2>
      {(v.account || v.env) && (
        <div className="account-bar__row">
          {v.account && <Balances account={v.account} />}
          {v.env && <Badge tone={v.env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${v.env}`)}</Badge>}
        </div>
      )}
      {/* Nhãn ở đầu trang là môi trường của phần tự động: khác thì phải nói rõ, không để hiểu nhầm. */}
      {v.env && botEnv && v.env !== botEnv && (
        <p className="card__desc">{t(`account.otherEnv.${v.env}`, { bot: botEnv })}</p>
      )}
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
      {v.account && <AccountNotes account={v.account} />}
      {v.status === "OK" && v.account?.positions.length === 0 && (
        <p className="card__desc">
          {t("account.none")} {t("account.noneNote")}
        </p>
      )}
      {v.key_warnings.includes("ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.canTrade")}</Banner>}
      {v.key_warnings.some((w) => w !== "ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.extraRights")}</Banner>}
    </section>
  );
}

function Balances({ account: a }: { account: AccountSnapshot }) {
  const { t } = useTranslation();
  return (
    <dl className="live-strip">
      <Item name={t("account.wallet")}>
        <Money value={a.wallet} unit="USDT" />
      </Item>
      <Item name={t("account.available")}>
        <Money value={a.available} unit="USDT" />
      </Item>
      <Item name={t("account.unrealized")}>
        <span className={`tone-${pnlTone(Number(a.unrealized))}`}>
          <Money value={a.unrealized} unit="USDT" signed />
        </span>
      </Item>
      <Item name={t("account.readAt")}>{formatTime(a.read_at)}</Item>
    </dl>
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

function Item({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
