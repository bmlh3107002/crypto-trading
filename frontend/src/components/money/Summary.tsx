import { useTranslation } from "react-i18next";
import { formatMoney, formatSignedMoney, pnlTone } from "../../lib/format";
import { sign } from "../pnl/calendar";
import type { Figures } from "./figures";
import { Item } from "./MoneyFrame";

const DASH = "—";

/** Số dư ví, đang lãi lỗ, hôm nay, tuần này: một kiểu cho cả hai loại tiền. */
export function Summary({ figures: f }: { figures: Figures }) {
  const { t } = useTranslation();
  const pnl = (v: number | null) =>
    v === null ? DASH : <span className={`tone-${pnlTone(sign(v))}`}>{formatSignedMoney(sign(v) === 0 ? 0 : v, "USDT")}</span>;
  const note = f.partial && t("money.partial");
  return (
    <dl className="live-strip money-summary">
      <Item name={t("money.wallet")}>{formatMoney(f.wallet, "USDT")}</Item>
      <Item name={t("money.unrealized")}>{pnl(f.unrealized)}</Item>
      <Item name={t("money.today")} note={f.today !== null && note}>
        {pnl(f.today)}
      </Item>
      <Item name={t("money.week")} note={f.week !== null && note}>
        {pnl(f.week)}
      </Item>
    </dl>
  );
}
