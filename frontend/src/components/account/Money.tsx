import { formatNumber } from "../../lib/format";

/** Số tiền, đơn vị chữ nhỏ để ô hẹp dễ đọc. */
export function Money({ value, unit, signed }: { value: string; unit: string; signed?: boolean }) {
  const v = Number(value);
  return (
    <>
      {signed && v > 0 && "+"}
      {formatNumber(v)} <small>{unit}</small>
    </>
  );
}
