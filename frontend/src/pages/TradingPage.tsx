import { useTranslation } from "react-i18next";
import type { SafetyView, Status } from "../api/client";
import { Badge } from "../components/ui/Badge";
import { Choice } from "../components/ui/Choice";
import type { Page } from "../hooks/usePage";
import { AccountPage } from "./AccountPage";
import { BotPage } from "./BotPage";

/** Mỗi loại tiền một địa chỉ, nên tải lại trang vẫn đúng chỗ đang xem. */
const MONEY = ["orders", "bot"] as const satisfies readonly Page[];
export type MoneyPage = (typeof MONEY)[number];
export const isMoney = (p: Page): p is MoneyPage => MONEY.some((m) => m === p);

/**
 * Lệnh & vị thế: một trang, chọn xem **tiền thật** (lệnh người dùng tự đánh, chỉ đọc) hay **tiền giả** (bot
 * tự đánh trên sàn demo). Mỗi lúc chỉ dựng một bên, hai bên không bao giờ cộng vào nhau.
 */
export function TradingPage({
  money,
  status,
  safety,
  onChanged,
}: {
  money: MoneyPage;
  status: { data: Status | null; stale: boolean };
  safety: SafetyView | null;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">
            {t("money.title")} {money === "bot" && <Badge tone="gold">{t("bot.fake")}</Badge>}
          </h1>
          <p className="page__subtitle">{t(`money.subtitle.${money}`)}</p>
        </div>
        <div className="money-choice">
          <Choice
            label={t("money.label")}
            value={money}
            options={MONEY}
            text={(m) => t(`money.pick.${m}`)}
            onChange={(m) => {
              window.location.hash = m;
            }}
          />
        </div>
      </div>
      {money === "bot" ? (
        <BotPage safety={safety} onChanged={onChanged} />
      ) : (
        <AccountPage
          botEnv={status.data?.binance_env ?? null}
          telegram={(!status.stale && status.data?.telegram) || null}
        />
      )}
    </div>
  );
}
