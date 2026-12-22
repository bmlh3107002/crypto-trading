import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { EventView, FedNewsView, PositioningView, RegimeView, TechnicalView } from "../../api/client";
import { usePolling } from "../../hooks/usePolling";
import { formatDateTime, formatPrice } from "../../lib/format";
import { CANDLE_TONE } from "../../lib/tones";
import { Badge } from "../ui/Badge";
import { Card } from "../ui/Card";
import { ErrorState, LoadingState } from "../ui/StateView";

type View = TechnicalView | RegimeView | EventView | PositioningView | FedNewsView;
export type Cell = (key: string, label: string, value: ReactNode, note?: ReactNode) => ReactNode;

/** Dòng nguồn của kết quả tính từ nến. */
export function useCandleSource() {
  const { t } = useTranslation();
  return (f: { close: number }, d: { bars: number; as_of?: string | null }) =>
    t("analysis.source", { n: d.bars, at: formatDateTime(d.as_of), close: formatPrice(f.close) });
}

/** Khung chung cho thẻ kết quả phân tích: tải, báo cũ / hết hạn / không dùng được, dòng nguồn dữ
 * liệu. Kết quả chỉ mô tả; thẻ con không dùng màu xanh / đỏ cho chiều giá để không bị đọc thành
 * lời khuyên mua / bán. */
export function AnalysisCard<V extends View>({
  id,
  title,
  description,
  fetcher,
  source,
  unusableNote,
  children,
}: {
  /** Tiền tố `data-testid`. */
  id: string;
  title: string;
  description: string;
  /** Phải giữ nguyên giữa các lần vẽ (`useCallback`). */
  fetcher: () => Promise<V>;
  /** Kết quả tính từ dữ liệu nào, tới lúc nào. */
  source: (features: NonNullable<V["features"]>, view: V) => string;
  /** Thêm vào câu báo không phân tích được. */
  unusableNote?: string;
  children: (features: NonNullable<V["features"]>, view: V, cell: Cell) => ReactNode;
}) {
  const { t } = useTranslation();
  const { data: d, loading, stale, refresh } = usePolling(fetcher, 30_000, 120_000);
  const status = d && stale && d.status === "HEALTHY" ? "STALE" : d?.status;
  const f = d?.features as NonNullable<V["features"]> | null | undefined;
  const code = (key: string) => t(`analysis.code.${key}`, { defaultValue: key });

  const cell: Cell = (key, label, value, note) => (
    <div key={key} data-testid={`${id}-${key}`}>
      <dt>{label}</dt>
      <dd className={status === "HEALTHY" ? "" : "live-old"}>{value}</dd>
      {note && <div className="card__desc">{note}</div>}
    </div>
  );

  return (
    <Card
      title={
        <span className="market-title">
          {title}
          {status && (
            <Badge tone={CANDLE_TONE[status]} dot>
              {t(`analysis.status.${status}`)}
            </Badge>
          )}
        </span>
      }
      description={description}
    >
      {!d && loading && <LoadingState label={t("common.loading")} />}
      {!d && !loading && (
        <ErrorState title={t("analysis.loadError")} retryLabel={t("common.retry")} onRetry={() => void refresh()} />
      )}
      {d && stale && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{t("analysis.stale")}</span>
        </div>
      )}
      {d && !stale && status !== "HEALTHY" && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">
            {t(f ? "analysis.expired" : status === "MISSING" && !d.as_of ? "analysis.none" : "analysis.unusable", {
              reasons: d.drivers.map(code).join("; "),
            })}
            {!f && unusableNote && ` ${unusableNote}`}
          </span>
        </div>
      )}
      {d && f && (
        <dl className="live-strip" data-status={status}>
          {children(f, d, cell)}
        </dl>
      )}
      {f && d?.as_of && (
        <p className="card__desc" data-testid={`${id}-source`}>
          {source(f, d)}{" "}
          {d.quality_flags.length > 0
            ? t("analysis.qualityLow", { reasons: d.quality_flags.map(code).join("; ") })
            : t("analysis.qualityOk")}
        </p>
      )}
    </Card>
  );
}
