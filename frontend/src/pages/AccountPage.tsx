import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type AccountPosition, type AccountSnapshot, type AccountView, type BinanceEnv, type ExitOrder, type Status as BotStatus } from "../api/client";
import { LossCard } from "../components/account/LossCard";
import { telegramState } from "../components/overview/TelegramCard";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { formatAnyPrice, formatMoney, formatQty, formatSignedMoney, formatTime, pnlTone } from "../lib/format";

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
          {(v.status === "OK" || v.status === "EMPTY") && <LossCard />}
          {v.setup === "READY" && telegram && <Watching telegram={telegram} />}
          {v.account?.positions.map((p) => <Position key={`${p.symbol}|${p.side}`} position={p} />)}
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

/** MAN-04: có tin Telegram về lệnh đang mở hay không. Chỉ nói "đang canh" khi đã từng gửi được và không có lỗi. */
function Watching({ telegram }: { telegram: BotStatus["telegram"] }) {
  const { t } = useTranslation();
  const state = telegramState(telegram);
  if (state === "OK") return <Banner tone="info">{t("account.watching.on")}</Banner>;
  return (
    <Banner tone="warn">
      {t("account.watching.off")} {t("account.watching.why", { state: t(`telegram.state.${state}`) })}
    </Banner>
  );
}

function Account({ view: v, botEnv }: { view: AccountView; botEnv: BinanceEnv | null }) {
  const { t } = useTranslation();
  const why = v.problem ? t(`account.problem.${v.problem}`) : null;
  const detail = (v.problem === "BAD_DATA" || v.problem === "OTHER") && v.detail;
  return (
    <Card
      className="account-card"
      title={t("account.card")}
      // Nhãn ở đầu trang là môi trường của phần tự động: khác thì phải nói rõ, không để hiểu nhầm.
      description={v.env && botEnv && v.env !== botEnv && t(`account.otherEnv.${v.env}`, { bot: botEnv })}
      actions={v.env && <Badge tone={v.env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${v.env}`)}</Badge>}
    >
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
      {v.account && <Balances account={v.account} />}
      {v.status === "OK" && v.account?.positions.length === 0 && (
        <p className="card__desc">
          {t("account.none")} {t("account.noneNote")}
        </p>
      )}
      {v.key_warnings.includes("ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.canTrade")}</Banner>}
      {v.key_warnings.some((w) => w !== "ENABLEFUTURES_ON") && <Banner tone="warn">{t("account.extraRights")}</Banner>}
    </Card>
  );
}

function Balances({ account: a }: { account: AccountSnapshot }) {
  const { t } = useTranslation();
  const usdt = (v: string) => formatMoney(Number(v), "USDT");
  const others = a.other_assets.map((x) => `${formatQty(x.wallet)} ${x.asset}`).join(", ");
  return (
    <>
      <dl className="live-strip">
        <Item name={t("account.wallet")}>{usdt(a.wallet)}</Item>
        <Item name={t("account.available")}>{usdt(a.available)}</Item>
        <Item name={t("account.unrealized")}>{formatSignedMoney(Number(a.unrealized), "USDT")}</Item>
        <Item name={t("account.readAt")}>{formatTime(a.read_at)}</Item>
      </dl>
      {a.positions.length > 0 && <p className="card__desc">{t("account.unrealizedNote")}</p>}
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

function Position({ position: p }: { position: AccountPosition }) {
  const { t } = useTranslation();
  const mode = t(p.isolated ? "account.position.isolated" : "account.position.cross", { leverage: p.leverage });
  const pnl = Number(p.unrealized);
  const cover = t(`account.stop.${p.protection}`, { covered: formatQty(p.covered), qty: formatQty(p.qty) });
  return (
    <Card
      className="account-card"
      title={`${p.symbol} · ${t(`risk.side.${p.side}`)}`}
      description={mode}
      actions={<Badge tone={pnlTone(pnl)}>{formatSignedMoney(pnl, p.margin_asset)}</Badge>}
    >
      {p.protection === "FULL" ? (
        <p className="account-card__covered">{cover}</p>
      ) : (
        <Banner tone={p.protection === "NONE" ? "error" : "warn"}>{cover}</Banner>
      )}
      <dl className="live-strip">
        <Item name={t("account.position.qty")}>{formatQty(p.qty)}</Item>
        <Item name={t("account.position.entry")}>{formatAnyPrice(p.entry)}</Item>
        <Item name={t("account.position.mark")}>
          {formatAnyPrice(p.mark)} <small>{t("account.position.markNote")}</small>
        </Item>
        <Item name={t("account.position.liquidation")}>
          {p.liquidation ? formatAnyPrice(p.liquidation) : t("account.position.noLiquidation")}
        </Item>
        <Item name={t("account.position.margin")}>
          {p.margin ? formatMoney(Number(p.margin), p.margin_asset) : t("account.position.marginShared")}
        </Item>
      </dl>
      {!p.isolated && <Banner tone="warn">{t("account.position.crossNote")}</Banner>}
      {p.exits.length > 0 && (
        <div>
          <h3 className="card__desc">{t("account.exits")}</h3>
          <ul className="check-list">
            {p.exits.map((x, i) => (
              <li key={i}>
                <Exit order={x} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {p.other_orders > 0 && <p className="card__desc">{t("account.otherOrders", { n: p.other_orders })}</p>}
    </Card>
  );
}

function Exit({ order: x }: { order: ExitOrder }) {
  const { t } = useTranslation();
  const limit = x.limit ? formatAnyPrice(x.limit) : "";
  const size = x.closes_all || !x.qty ? t("account.exit.all") : t("account.exit.part", { qty: formatQty(x.qty) });
  return (
    <>
      {t(`account.exit.${x.kind}`, { trigger: x.trigger ? formatAnyPrice(x.trigger) : "", limit, size })}
      {x.notes.map((n) => (
        <div key={n} className="account-card__note">
          {t(`account.note.${n}`, { limit })}
        </div>
      ))}
    </>
  );
}
