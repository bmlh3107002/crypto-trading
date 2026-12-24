import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime } from "../../lib/format";
import { Badge, type BadgeTone } from "../ui/Badge";
import { Card } from "../ui/Card";

type Telegram = Status["telegram"];
type State = "OFF" | "UNFINISHED" | "NOT_WATCHING" | "BROKEN" | "RETRYING" | "NO_QUEUE" | "NEVER_SENT" | "OK";

/** Lỗi phải có người sửa; các lỗi khác bot tự thử lại. */
const BROKEN = ["AUTH_FAILED", "FORBIDDEN", "CHAT_NOT_FOUND"];
const TONE: Record<State, BadgeTone> = {
  OFF: "neutral",
  UNFINISHED: "gold",
  NOT_WATCHING: "loss",
  BROKEN: "loss",
  RETRYING: "gold",
  NO_QUEUE: "gold",
  NEVER_SENT: "gold",
  OK: "profit",
};

export function telegramState(g: Telegram): State {
  if (g.setup === "OFF") return "OFF";
  if (g.setup !== "READY") return "UNFINISHED";
  if (!g.watching) return "NOT_WATCHING";
  if (g.error) return BROKEN.includes(g.error) ? "BROKEN" : "RETRYING";
  if (g.waiting == null) return "NO_QUEUE";
  return g.last_sent_at ? "OK" : "NEVER_SENT";
}

/** NTF-06: đã cài chưa, lần gửi cuối, lỗi cuối. Chỉ xanh khi đã từng gửi được và không có lỗi. */
export function TelegramCard({ telegram: g }: { telegram: Telegram }) {
  const { t } = useTranslation();
  const state = telegramState(g);
  const error = (code: string) => t(`telegram.error.${code}`, { defaultValue: t("telegram.errorCode", { code }) });
  return (
    <Card>
      <div className="metric" data-testid="telegram">
        <span className="header__label">{t("telegram.title")}</span>
        <div className="metric__value">
          <Badge tone={TONE[state]} dot>
            {t(`telegram.state.${state}`)}
          </Badge>
          <span className="card__desc">
            {state === "UNFINISHED"
              ? t(`telegram.setup.${g.setup}`, { defaultValue: g.setup })
              : state === "BROKEN" || state === "RETRYING"
                ? error(g.error!)
                : t(`telegram.hint.${state}`)}
          </span>
          {g.setup === "READY" && (
            <>
              <span className="card__desc">
                {t("telegram.lastSent", { at: g.last_sent_at ? formatDateTime(g.last_sent_at) : t("telegram.never") })}
              </span>
              <span className="card__desc">
                {g.last_error
                  ? t("telegram.lastError", { at: formatDateTime(g.error_at), code: g.last_error })
                  : t("telegram.noError")}
              </span>
              {!!g.waiting && <span className="card__desc">{t("telegram.waiting", { count: g.waiting })}</span>}
              <span className="card__desc">
                {g.order_strategies.length
                  ? t("telegram.ordersOn", { list: g.order_strategies.join(", ") })
                  : t("telegram.ordersOff")}
              </span>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}
