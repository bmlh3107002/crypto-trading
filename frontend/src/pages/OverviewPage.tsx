import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type SafetyView, type Status } from "../api/client";
import { botFigures, realFigures } from "../components/money/figures";
import { Banner } from "../components/money/MoneyFrame";
import { SafetyButtons } from "../components/money/SafetyButtons";
import { Summary } from "../components/money/Summary";
import { EntryBlocks } from "../components/overview/EntryBlocks";
import { IpBan } from "../components/overview/IpBan";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { ErrorState, LoadingState } from "../components/ui/StateView";
import { usePolling } from "../hooks/usePolling";
import { needsLook } from "../lib/health";
import { SAFETY_TONE } from "../lib/tones";

/** Trang Tổng quan (DSH-01, DEC-86): bot có đang bật không, tiền ra sao, có gì cần xem. Chi tiết ở trang khác. */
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
  const look = s ? needsLook(s) : [];
  /** Một câu duy nhất: bật hay tắt, và nếu bật thì có đang vào lệnh mới được không. */
  const botLine = (x: Status) => {
    if (x.safety !== "ACTIVE") return t(`safetyHint.${x.safety}`);
    if (x.allows_new_orders) return t("overview.allowed", { symbols: x.allowed_symbols.join(", ") });
    return t(x.entry_blocks.length > 0 ? "overview.blockedWhy" : "overview.blocked");
  };

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">{t("overview.title")}</h1>
          <p className="page__subtitle">{t("overview.subtitle")}</p>
        </div>
      </div>
      {status.stale && <Banner tone="warn">{t("banner.stale")}</Banner>}
      {!s &&
        (status.loading ? (
          <LoadingState label={t("common.loading")} />
        ) : (
          <ErrorState title={t("overview.loadError")} retryLabel={t("common.retry")} onRetry={refresh} />
        ))}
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
          {look.length > 0 && (
            <Banner tone="warn">
              {t("overview.look", { list: look.map((k) => t(`overview.health.${k}`)).join(", ") })}{" "}
              <a href="#system">{t("overview.toSystem")}</a>
            </Banner>
          )}
          <Card
            className="money-block"
            title={t("overview.bot")}
            actions={
              <Badge tone={SAFETY_TONE[s.safety]} dot>
                {t(`safetyState.${s.safety}`)}
              </Badge>
            }
          >
            <p>{botLine(s)}</p>
            <SafetyButtons state={s.safety} lock={safety.data?.loss_lock ?? null} onChanged={refresh} />
          </Card>
          <EntryBlocks blocks={s.entry_blocks} />
        </>
      )}
      <div className="grid-2">
        <RealMoney />
        <FakeMoney />
      </div>
    </div>
  );
}

function MoneyCard({ money, badge, children }: { money: "orders" | "bot"; badge: ReactNode; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <Card title={t(`money.pick.${money}`)} actions={badge} className="money-block">
      {children}
      <a href={`#${money}`}>{t("overview.toOrders")}</a>
    </Card>
  );
}

/** Tiền thật. Số cũ hoặc chưa đọc được thì không hiện số, không hiện 0. */
function RealMoney() {
  const { t } = useTranslation();
  const account = usePolling(api.account, 10_000, 30_000);
  const ledger = usePolling(api.accountLedger, 10_000, 30_000);
  const v = account.stale ? null : account.data;
  const open = v?.status === "OK" ? v.account?.positions : undefined;
  const bare = open?.filter((p) => p.protection !== "FULL").length ?? 0;
  return (
    <MoneyCard
      money="orders"
      badge={v?.env && <Badge tone={v.env === "MAINNET" ? "info" : "gold"}>{t(`account.env.${v.env}`)}</Badge>}
    >
      {!account.data && account.loading ? (
        <LoadingState label={t("common.loading")} />
      ) : v?.status === "OFF" ? (
        <p className="card__desc">{t("overview.realOff")}</p>
      ) : !open ? (
        <Banner tone="warn">{t("overview.realUnknown")}</Banner>
      ) : (
        <>
          <Summary figures={realFigures(v, ledger.stale ? null : ledger.data)} />
          <p>{open.length > 0 ? t("overview.open", { n: open.length }) : t("money.noPosition")}</p>
          {bare > 0 && <Banner tone="error">{t("overview.bare", { n: bare })}</Banner>}
        </>
      )}
    </MoneyCard>
  );
}

function FakeMoney() {
  const { t } = useTranslation();
  const bot = usePolling(api.bot, 10_000, 30_000);
  const v = bot.stale ? null : bot.data;
  return (
    <MoneyCard money="bot" badge={<Badge tone="gold">{t("bot.fake")}</Badge>}>
      {!bot.data && bot.loading ? (
        <LoadingState label={t("common.loading")} />
      ) : !v ? (
        <Banner tone="warn">{t("overview.fakeUnknown")}</Banner>
      ) : v.setup !== "READY" ? (
        <p className="card__desc">{t("overview.fakeOff")}</p>
      ) : (
        <>
          <Summary figures={botFigures(v)} />
          <p>
            {v.trade ? t("overview.open", { n: 1 }) : t(v.read_at ? "money.noPosition" : "bot.notRead")}
            {v.drills < v.drills_needed ? (
              <> {t("bot.drills", { n: v.drills, all: v.drills_needed })}.</>
            ) : (
              v.turn && <> {t("bot.turn", { rule: t(`bot.rule.${v.turn.strategy}`, { defaultValue: v.turn.strategy }) })}.</>
            )}
          </p>
          {v.problem != null && <Banner tone="warn">{t("bot.problem", { code: v.problem })}</Banner>}
        </>
      )}
    </MoneyCard>
  );
}
