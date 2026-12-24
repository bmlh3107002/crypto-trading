import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "../ui/Button";

export const PAGE = 10;

/** Danh sách lệnh đã đóng: hiện ít trước cho gọn, bấm thì hiện thêm. */
export function ClosedList({ rows, empty, note }: { rows: ReactNode[]; empty: string; note?: ReactNode }) {
  const { t } = useTranslation();
  const [shown, setShown] = useState(PAGE);
  if (rows.length === 0) return <p className="card__desc">{empty}</p>;
  const left = rows.length - shown;
  return (
    <>
      <ul className="trade-list">{rows.slice(0, shown)}</ul>
      {left > 0 && (
        <div className="control-actions">
          <Button onClick={() => setShown(shown + PAGE)}>{t("money.showMore", { n: Math.min(left, PAGE) })}</Button>
        </div>
      )}
      {left <= 0 && note && <p className="card__desc">{note}</p>}
    </>
  );
}
