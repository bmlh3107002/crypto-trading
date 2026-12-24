import { api } from "../../api/client";

/** Giá mark đang chạy, 2 số lẻ. `null` = không có, đã cũ, hoặc mất kết nối: người dùng tự nhập. */
export async function livePrice(symbol: string): Promise<{ value: string; at: string } | null> {
  try {
    const x = await api.live(symbol, "1h");
    if (!x.mark || x.mark_status !== "HEALTHY") return null;
    return { value: String(Number(Number(x.mark.mark).toFixed(2))), at: x.mark.at };
  } catch {
    return null;
  }
}
