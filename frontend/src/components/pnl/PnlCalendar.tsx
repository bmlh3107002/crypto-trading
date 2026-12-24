import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { PnlDay } from "../../api/client";
import { formatSignedMoney, pnlTone } from "../../lib/format";
import { IconButton } from "../ui/Button";
import { Card } from "../ui/Card";
import { addMonths, cellText, dayKey, lastDays, monthKey, shortDay, sign, total, weeksOf, type Total } from "./calendar";

const PERIODS = [7, 30, 90] as const;
const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const money = (v: number) => formatSignedMoney(sign(v) === 0 ? 0 : v, "USDT");
/** Còn ngày chưa rõ số lệnh thì chỉ nói được là "ít nhất". */
const count = (s: Total) => (!s.unsure ? String(s.closed) : s.closed > 0 ? `≥ ${s.closed}` : "?");
const tone = (v: number) => pnlTone(sign(v) === 0 ? 0 : v);

/** Lãi lỗ theo ngày, xếp như tờ lịch. Màu luôn đi kèm dấu + hoặc -. */
export function PnlCalendar({
  title,
  desc,
  days,
  since,
  badge,
  warning,
}: {
  title: string;
  desc: string;
  days: PnlDay[];
  /** Trước ngày này là **không biết**; ``null`` = biết hết. */
  since: string | null;
  badge?: ReactNode;
  warning?: string | null;
}) {
  const { t } = useTranslation();
  const now = new Date();
  const today = dayKey(now);
  const [month, setMonth] = useState<string | null>(null); // null = tháng này, tự sang tháng mới
  const [picked, setPicked] = useState<string | null>(null);
  const shown = month ?? monthKey(today);
  const first = monthKey(since ?? days[0]?.day ?? today);
  const byDay = new Map(days.map((d) => [d.day, d]));
  const inMonth = days.filter((d) => monthKey(d.day) === shown);
  const detail = (picked && monthKey(picked) === shown && byDay.get(picked)) || inMonth.at(-1);
  const sum = total(inMonth);
  const name = t("pnl.month", { m: Number(shown.slice(5)), y: shown.slice(0, 4) });
  const go = (n: number) => {
    const to = addMonths(shown, n);
    setMonth(to === monthKey(today) ? null : to);
    setPicked(null);
  };
  const say = (d: PnlDay) =>
    [
      t("pnl.detail", { day: shortDay(d.day), amount: money(Number(d.result)) }),
      d.closed === null ? t("pnl.unsure") : d.closed === 0 ? t("pnl.noClose") : t("pnl.closed", { n: d.closed }),
      ...(d.partial ? [t("pnl.partial")] : []),
    ].join(" ");

  return (
    <Card title={title} description={desc} actions={badge} className="pnl-cal">
      {warning && (
        <div className="banner banner--warn" role="status">
          <span className="banner__body">{warning}</span>
        </div>
      )}
      <dl className="live-strip">
        {PERIODS.map((n) => (
          <Sum key={n} name={t("pnl.days", { n })} total={total(lastDays(days, n, now))} />
        ))}
      </dl>
      <div className="pnl-cal__bar">
        <IconButton label={t("pnl.prev")} disabled={shown <= first} onClick={() => go(-1)}>
          <ChevronLeft size={18} aria-hidden="true" />
        </IconButton>
        <div className="pnl-cal__month" aria-live="polite">
          <strong>{name}</strong>
          <span>
            <strong className={`tone-${tone(sum.result)}`}>{money(sum.result)}</strong>{" "}
            {t("pnl.monthNote", { n: count(sum), won: sum.won, lost: sum.lost })}
          </span>
        </div>
        <IconButton label={t("pnl.next")} disabled={shown >= monthKey(today)} onClick={() => go(1)}>
          <ChevronRight size={18} aria-hidden="true" />
        </IconButton>
      </div>
      <table className="pnl-cal__grid" aria-label={name}>
        <thead>
          <tr>
            {WEEKDAYS.map((d) => (
              <th key={d} scope="col">
                {t(`pnl.weekday.${d}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeksOf(shown).map((week, i) => (
            <tr key={i}>
              {week.map((key, j) => {
                if (!key) return <td key={j} />;
                const d = byDay.get(key);
                const date = Number(key.slice(8));
                const unknown = since !== null && key < since;
                return (
                  <td key={j} aria-current={key === today ? "date" : undefined}>
                    {d ? (
                      <button
                        type="button"
                        className={`pnl-cal__day pnl-cal__day--${tone(Number(d.result))}`}
                        aria-label={say(d)}
                        aria-pressed={detail === d}
                        data-partial={d.partial || undefined}
                        onClick={() => setPicked(key)}
                        onFocus={() => setPicked(key)}
                        onMouseEnter={() => setPicked(key)}
                      >
                        <span className="pnl-cal__date">{date}</span>
                        <strong>{cellText(Number(d.result))}</strong>
                        <small>{d.closed === null ? t("pnl.unsureShort") : d.closed > 0 && t("review.trades", { n: d.closed })}</small>
                      </button>
                    ) : (
                      <span
                        className={`pnl-cal__day pnl-cal__day--${unknown || key > today ? "off" : "empty"}`}
                        title={unknown ? t("pnl.unknown") : undefined}
                      >
                        <span className="pnl-cal__date">{date}</span>
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="pnl-cal__detail">{detail ? say(detail) : t("pnl.none")}</p>
      <p className="card__desc">{since ? t("pnl.since", { day: shortDay(since) }) : t("pnl.turn")}</p>
    </Card>
  );
}

function Sum({ name, total: s }: { name: string; total: Total }) {
  const { t } = useTranslation();
  return (
    <div>
      <dt>{name}</dt>
      <dd>
        <span className={`tone-${tone(s.result)}`}>{money(s.result)}</span>
        <small>
          {t("review.trades", { n: count(s) })}
          {s.partial && ` · ${t("pnl.partialShort")}`}
        </small>
      </dd>
    </div>
  );
}
