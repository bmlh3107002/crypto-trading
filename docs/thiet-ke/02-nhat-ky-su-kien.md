# Nhật ký sự kiện (ORC-01)

> Code: `backend/src/crypto_trading/orchestrator/` (`events.py`, `scanner.py`), `storage/event_log.py`. Migration 0008. Ý tưởng từ `gold_trading@72b7dd2` `orchestrator/model.py`, `scanner.py`.
> **Chưa ảnh hưởng tới giao dịch:** nhật ký chưa chạy việc gì (ORC-02) và cổng chặn mở lệnh không đọc từ đây.

## Nguyên tắc

- Sự kiện = "hệ thống vừa **biết** một dữ liệu mới". Suy ra từ các bảng dữ liệu, không móc vào code nạp: cùng dữ liệu → cùng sự kiện, cùng khóa, cùng thứ tự.
- `event_id = sha256(loại | chủ thể | phiên bản)[:40]`, duy nhất. Quét lại, khởi động lại không sinh thêm.
- Thứ tự: `(known_at, event_type, subject, version)`, xếp theo byte.
- Bảng `event_log` chỉ-thêm. `payload` chỉ là tham chiếu về dòng gốc, không chép giá hay nội dung tin.

## Loại sự kiện

| `event_type` | Từ bảng | Xảy ra lúc (`occurred_at`) |
| --- | --- | --- |
| `CANDLE_CLOSED` | `candles` | lúc nến đóng |
| `METRIC_UPDATED` | `market_metrics` | mốc của số |
| `CALENDAR_UPDATED` | `calendar_events` | lúc hệ thống thấy lịch đổi; **không phải** "tới giờ ra tin" (giờ ra tin ở `payload.event_at`) |
| `NEWS_PUBLISHED` | `official_news` (Fed, thông báo Binance; không việc nào chạy theo thông báo Binance) | giờ đăng; trống hoặc ở tương lai → lúc biết |
| `EXCHANGE_STATUS` | `official_news` (trạng thái hệ thống Binance) | lúc biết |
| `RULES_CHANGED` | `symbol_rules` | lúc biết |
| `SOURCE_RECOVERED` | `source_checks` (tin Fed) | lần tải được đầu tiên sau lúc tin Fed "chưa biết": máy vừa bật, quá 1 giờ không tải được, hoặc trang hỏng |

Sàn sửa số → phiên bản mới → sự kiện mới.

## Lúc biết

- `known_at = max(ingested_at, available_at)`.
- **Lịch sử nạp lần đầu (cờ `BACKFILL`) không thành sự kiện**: `available_at` của nó là giả định và đó không phải việc vừa xảy ra. Bot vàng có sinh sự kiện cho phần này rồi phải gộp bỏ hàng chục nghìn việc.
- Dữ liệu lỡ lúc backend tắt, nạp bù sau, **vẫn** thành sự kiện, với `known_at` = lúc nhận thật.

## Quét

- Mỗi 10 giây. Mốc = `known_at` lớn nhất trong nhật ký, lùi 1 ngày để bắt dòng commit chậm. Không lưu mốc riêng.
- Mốc không bao giờ sau giờ hiện tại: giờ máy từng chạy nhanh rồi chỉnh lại thì không bỏ sót.
- Một lần quét ghi trong một transaction: lỗi giữa chừng → không ghi gì, nhịp sau làm lại.

## Giới hạn

- Dòng ghi vào DB mà lúc biết cũ hơn mốc quá 1 ngày sẽ bị bỏ sót.
- Giá sống, biến động 5 phút, chênh lệch mỗi phút không vào nhật ký: hai cái đầu không lưu DB, cái sau quá dày và chưa có việc nào cần.
- Mỗi nhịp đọc lướt cả bảng `candles` và `market_metrics` (không có chỉ mục theo lúc biết). Đo 2026-12-22 với 45.273 nến + 15.870 số: khoảng 9 ms. Bảng tăng khoảng 23.000 nến mỗi năm.
