import { useTranslation } from "react-i18next";
import type { Status } from "../../api/client";
import { formatDateTime } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** ING-12: trạng thái các nguồn chính thức (lịch, tin). Không có nguồn nào chạy → nói rõ. */
export function SourcesCard({ sources }: { sources: Status["official_sources"] }) {
  const { t } = useTranslation();
  return (
    <Card>
      <div className="metric">
        <span className="header__label">{t("official.title")}</span>
        <div className="metric__value">
          {sources.length === 0 && <span className="card__desc">{t("official.none")}</span>}
          {sources.map((s) => (
            <div key={s.source} className="metric__value" data-testid="official-source">
              <span className="card__desc">{t(`official.source.${s.source}`)}</span>
              <Badge tone={CANDLE_TONE[s.status]} dot>
                {t(`official.status.${s.status}`)}
              </Badge>
              {s.last_ok_at && (
                <span className="card__desc">{t("official.lastOk", { at: formatDateTime(s.last_ok_at) })}</span>
              )}
              {s.error && (
                <span className="card__desc">
                  {t(`official.error.${s.error}`, { defaultValue: t("official.errorCode", { code: s.error }) })}
                </span>
              )}
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}
