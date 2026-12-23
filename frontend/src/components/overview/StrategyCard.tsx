import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, type StrategyView } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatNumber, formatShort } from "../../lib/format";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";
import { LoadingState } from "../ui/StateView";

type Pair = StrategyView["pairs"][number];
const price = (v: string | null | undefined) => formatNumber(v == null ? null : Number(v));

/** STR-02: kết quả xét nến H4 của chiến lược v1. Mất kết nối → không giữ tín hiệu cũ trên màn hình.
 * Không tô xanh đỏ theo chiều: tín hiệu chưa kiểm chứng, chưa qua bước duyệt nào. */
export function StrategyCard() {
  const { t } = useTranslation();
  const { data, stale, loading } = usePolling(api.strategy, 30_000, 120_000);
  const lost = stale || (!data && !loading);

  return (
    <Card title={t("strategy.title")} description={t("strategy.desc")}>
      {!data && loading && <LoadingState label={t("common.loading")} />}
      {lost && (
        <div className="banner banner--error" role="alert">
          <span className="banner__body">{t("strategy.loadError")}</span>
        </div>
      )}
      {!lost && data && (
        <>
          {data.pairs.map((p) => (
            <PairResult key={p.symbol} pair={p} />
          ))}
          <History view={data} />
        </>
      )}
    </Card>
  );
}

function PairResult({ pair: p }: { pair: Pair }) {
  const { t } = useTranslation();
  const codes = (list: readonly string[]) => list.map((c) => t(`analysis.code.${c}`, { defaultValue: c })).join("; ");
  const r = p.status === "HEALTHY" ? p.result : null;
  const offer = p.open ? r?.proposal : null;
  const label = !r
    ? t("strategy.unknown")
    : r.signal
      ? t(`strategy.${offer ? "signal" : "signalOver"}.${r.signal}`)
      : t("strategy.none");

  return (
    <section className="pair-block" data-testid={`strategy-${p.symbol}`}>
      <h3 className="market-title">
        {p.symbol}
        <Badge tone={!r ? "loss" : offer ? "gold" : "neutral"} dot>
          {label}
        </Badge>
      </h3>
      {!r && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">
            {p.status === "MISSING" && !p.result
              ? t("strategy.reason.MISSING")
              : p.result?.reasons?.length
                ? t("strategy.reason.bad", { list: codes(p.result.reasons) })
                : t("strategy.reason.STALE")}
          </span>
        </div>
      )}
      {r && (
        <>
          <dl className="live-strip">
            <Cell label={t("strategy.close")} value={price(r.close)}>
              {t("strategy.closeAt", { at: formatShort(r.as_of) })}
            </Cell>
            <Cell label={t("strategy.high")} value={price(r.channel_high)}>
              {t("strategy.highNote")}
            </Cell>
            <Cell label={t("strategy.low")} value={price(r.channel_low)}>
              {t("strategy.lowNote")}
            </Cell>
            {offer && (
              <>
                <Cell label={t("strategy.stop")} value={price(offer.stop)} />
                <Cell label={t("strategy.until")} value={formatShort(offer.expires_at)}>
                  {t("strategy.untilNote", { drift: price(offer.max_drift) })}
                </Cell>
              </>
            )}
          </dl>
          {r.signal && !r.proposal && <p className="card__desc">{t("strategy.late")}</p>}
          {!!r.quality_flags?.length && (
            <p className="card__desc">{t("strategy.odd", { list: codes(r.quality_flags) })}</p>
          )}
        </>
      )}
    </section>
  );
}

function History({ view }: { view: StrategyView }) {
  const { t } = useTranslation();
  return (
    <section className="pair-block" data-testid="strategy-history">
      <h3 className="market-title">{t("strategy.historyTitle", { days: view.history_days })}</h3>
      {view.history.length === 0 ? (
        <p className="card__desc">{t("strategy.historyEmpty")}</p>
      ) : (
        <>
          <p className="card__desc">{t("strategy.historyNote")}</p>
          <div className="table-wrap">
            <table className="table signal-table">
              <thead>
                <tr>
                  {(["at", "symbol", "side", "close", "stop", "decision"] as const).map((c) => (
                    <th key={c}>{t(`strategy.col.${c}`)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {view.history.map((h) => (
                  <tr key={h.proposal_id}>
                    <td>{formatShort(h.bar_close)}</td>
                    <td>{h.symbol}</td>
                    <td>{t(`risk.side.${h.side}`)}</td>
                    <td>{price(h.close)}</td>
                    <td>{price(h.stop)}</td>
                    <td>
                      <Verdict decision={view.decisions[h.proposal_id]} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

/** RSK-04: quyết định mới nhất của cổng duyệt, nêu đủ mọi lý do. */
function Verdict({ decision: d }: { decision?: StrategyView["decisions"][string] }) {
  const { t } = useTranslation();
  if (!d) return <Badge tone="neutral">{t("decision.none")}</Badge>;
  // Mã dạng ``PRICE:TOO_FAR``; lý do của cổng chặn dùng chung câu với trang Tổng quan.
  const why = d.reasons.map((code) => {
    const [head, detail] = code.split(":");
    const key = head === "BLOCKED" ? `entryBlock.reason.${detail}` : `decision.reason.${code.replace(":", ".")}`;
    return t(key, { defaultValue: code });
  });
  return (
    <>
      <Badge tone={d.outcome === "APPROVED" ? "gold" : "neutral"}>{t(`decision.${d.outcome}`)}</Badge>{" "}
      {t("decision.at", { at: formatShort(d.at) })}
      {why.length > 0 && <small className="table__note">{why.join("; ")}</small>}
    </>
  );
}

function Cell({ label, value, children }: { label: string; value: ReactNode; children?: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
      {children && <div className="card__desc">{children}</div>}
    </div>
  );
}
