import { useTranslation } from "react-i18next";
import { api } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";

/** Mục cần để ý khi đang giữ lệnh. Tên mục là chữ của sàn, có thể đổi: chỉ dùng để tô màu. */
const WATCH = /delist|maintenance/i;

/** ING-11: bảo trì, lịch gỡ cặp, tin Fed, thông báo của Binance. Không hỏi được sàn → "CHƯA BIẾT", không phải "bình thường". */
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
          {!stale && (
            <p
              className={d.binance_feed.status === "DOWN" ? "banner banner--warn" : "card__desc"}
              data-testid="binance-feed"
            >
              {t(`news.feed.${d.binance_feed.status}`, {
                at: formatDateTime(d.binance_feed.since),
                code: d.binance_feed.error ?? "?",
              })}
              {d.binance_feed.unsaved > 0 && ` ${t("news.unsaved", { n: d.binance_feed.unsaved })}`}
              {d.binance_feed.status === "LISTENING" && d.binance.length === 0 && ` ${t("news.binanceNone")}`}
            </p>
          )}
          {d.binance.length > 0 && (
            <table className="table table--wrap">
              <thead>
                <tr>
                  <th>{t("news.at")}</th>
                  <th>{t("news.binance")}</th>
                </tr>
              </thead>
              <tbody>
                {d.binance.map((n) => (
                  <tr key={`${n.title}-${n.available_at}`} data-testid="binance-news">
                    <td>{n.published_at ? formatDateTime(n.published_at) : t("news.noTime")}</td>
                    <td className="news-title">
                      {n.title}{" "}
                      {n.category && <Badge tone={WATCH.test(n.category) ? "gold" : "neutral"}>{n.category}</Badge>}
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
