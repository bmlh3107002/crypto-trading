import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** ING-11: bảo trì, lịch gỡ cặp, tin Fed. Không hỏi được sàn → "CHƯA BIẾT", không phải "bình thường". */
export function NewsCard() {
  const { t } = useTranslation();
  const { data: d, stale, loading } = usePolling(api.news, 30_000, 120_000);
  // Dữ liệu trên màn hình đã cũ → không còn biết sàn có bảo trì hay không.
  const maintenance = stale ? null : d?.maintenance;

  return (
    <Card title={t("news.title")} description={t("news.desc")}>
      {(stale || (!d && !loading)) && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("news.loadError")}</span>
        </div>
      )}
      {d && (
        <>
          <dl className="live-strip">
            <div data-testid="maintenance">
              <dt>{t("news.system")}</dt>
              <dd>
                <Badge tone={maintenance == null ? "gold" : maintenance ? "loss" : "profit"} dot>
                  {t(maintenance == null ? "news.unknown" : maintenance ? "news.maintenance" : "news.normal")}
                </Badge>
              </dd>
            </div>
            {d.pairs.map((p) => (
              <div key={`${p.env}-${p.symbol}`} data-testid="pair-notice">
                <dt>
                  {p.symbol} · {t(`rules.env.${p.env}`)}
                </dt>
                <dd>
                  {p.delist_at ? (
                    <Badge tone="loss" dot>
                      {t("news.delist", { at: formatDateTime(p.delist_at) })}
                    </Badge>
                  ) : p.status === "HEALTHY" ? (
                    <Badge tone="profit" dot>
                      {t("news.noDelist")}
                    </Badge>
                  ) : (
                    <Badge tone={CANDLE_TONE[p.status]} dot>
                      {p.error ?? t("news.unknown")}
                    </Badge>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          {d.fed_status !== "HEALTHY" && (
            <div className="banner banner--warn" role="status">
              <span className="banner__body">{t("news.fedOld")}</span>
            </div>
          )}
          {d.fed.length > 0 && (
            <table className="table table--wrap">
              <thead>
                <tr>
                  <th>{t("news.at")}</th>
                  <th>{t("news.fed")}</th>
                </tr>
              </thead>
              <tbody>
                {d.fed.map((n) => (
                  <tr key={`${n.url}-${n.title}-${n.available_at}`} data-testid="fed-news">
                    <td>{n.published_at ? formatDateTime(n.published_at) : t("news.noTime")}</td>
                    <td>
                      {n.url ? (
                        <a href={n.url} target="_blank" rel="noopener noreferrer">
                          {n.title}
                        </a>
                      ) : (
                        n.title
                      )}{" "}
                      {n.edited && <Badge tone="neutral">{t("news.edited")}</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="card__desc">{t("news.limit")}</p>
        </>
      )}
    </Card>
  );
}
