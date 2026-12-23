# GĐ8 — Chạy giả lập, Safety tự động, cảnh báo

> **Mới mở phần cảnh báo Telegram**, làm sớm theo yêu cầu người dùng (DEC-46). Các phần còn lại (giả lập bằng giá sống, Safety tự động, quản lý vị thế, hiệu suất) chưa bắt đầu và cần GĐ5, GĐ6 xong trước.
> Thiết kế: [`../thiet-ke/14-thong-bao-telegram.md`](../thiet-ke/14-thong-bao-telegram.md).

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-46 | Làm sớm cảnh báo Telegram; một chiều, không nhận lệnh từ Telegram | Đã chốt |
| DEC-47 | Thông báo vào lệnh: làm sẵn, tắt tới khi có chiến lược qua bài kiểm; `breakout-1` bị chặn riêng | Đã chốt |
| DEC-48 | 23:00–07:00 giờ VN: tin nặng có chuông, tin khác gửi ngay không chuông | Đã chốt |
| DEC-49 | Tóm tắt 07:00 giờ VN; nhắc 30 phút trước tin mạnh | Đã chốt |
| DEC-50 | Chưa dùng dịch vụ theo dõi bên ngoài; xét lại trước GĐ9 | Đã chốt |

DEC-46..50: người dùng chọn 2026-12-23, khi được hỏi trước lúc viết code.

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| NTF-01 | Phần gửi: hàng đợi trong DB, chống trùng, thử lại, che token | `[x]` | `notify/telegram.py`, `notify/sender.py`, `storage/notices.py`, `config/telegram.py`; bảng `notices`, `notice_log` (migration 0013) |
| NTF-02 | Cảnh báo hệ thống: mở / hết sự cố, chống dội | `[ ]` | |
| NTF-03 | `ct-telegram`: lấy chat ID, gửi thử; hướng dẫn trong `deploy/README.md` | `[ ]` | |
| NTF-04 | Tin tóm tắt mỗi ngày, nhắc tin sắp ra | `[ ]` | |
| NTF-05 | Thông báo vào lệnh, để tắt | `[ ]` | |
| NTF-06 | Trạng thái Telegram trên Dashboard | `[ ]` | |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 8-C01 | Thiếu token hoặc chat ID, sai định dạng, ID của nhóm | Hệ thống vẫn chạy; Dashboard nói rõ; không gửi gì | `[~]` `tests/test_telegram.py`. Dashboard: NTF-06 |
| 8-C02 | Token lọt vào log, DB, thông báo lỗi, stderr của luồng chết | Không bao giờ | `[x]` như trên |
| 8-C03 | Telegram chết, chậm, treo | Safety, dữ liệu, cổng chặn không chậm đi; tin được gửi sau | `[x]` như trên |
| 8-C04 | Telegram trả 429 | Chờ đúng `retry_after` | `[x]` như trên |
| 8-C05 | Timeout sau khi đã gửi | Gửi lại, ghi "có thể trùng" | `[x]` như trên |
| 8-C06 | Backend tắt giữa lúc gửi, hoặc khởi động lại | Tin đã gửi không gửi lại; tin dở dang gửi lại có ghi chú | `[x]` như trên |
| 8-C07 | Sai token, bot bị chặn, sai chat ID | Ngừng gửi, báo trên Dashboard, giữ hàng đợi | `[~]` như trên. Dashboard: NTF-06 |
| 8-C08 | Telegram chê nội dung một tin | Bỏ đúng tin đó, tin sau vẫn đi | `[x]` như trên |
| 8-C09 | 100 lỗi trong một phút | Gộp; tin nặng vẫn đi | `[x]` như trên |
| 8-C10 | Tin cũ quá hạn | Không gửi, hoặc ghi rõ gửi trễ | `[x]` như trên |
| 8-C11 | Đang HALTED mà Binance trả 418 hoặc khóa sai quyền | Vẫn báo, dù Safety không có dòng mới | `[ ]` |
| 8-C12 | Dữ liệu giá đứt vài giây, chập chờn nhiều lần | Không dội tin; một tin mở, một tin hết | `[ ]` |
| 8-C13 | Máy ngủ rồi thức | Báo "máy vừa ngủ", không báo nhầm mất giá hàng chục phút | `[ ]` |
| 8-C14 | DB hỏng | Vẫn báo được | `[ ]` |
| 8-C15 | Lần đầu bật, DB đã có lịch sử cũ | Không gửi lại chuyện cũ | `[ ]` |
| 8-C16 | Tín hiệu `breakout-1`, đề xuất hết hạn, thiếu hồ sơ rủi ro | Không gửi; không gửi; ghi rõ thiếu gì | `[ ]` |

## Nhật ký

### 2026-12-23 — NTF-01: phần gửi

- Chưa nối vào backend; chờ NTF-02 có tin để gửi.
- Token: thêm mẫu che trong `ops/logging.py`; lỗi thoát khỏi luồng nền nay đi qua bộ che (áp dụng cho **mọi** luồng, không riêng Telegram).
- Test dùng máy chủ giả (`tests/telegram_server.py`): treo sau khi đã nhận tin, đứt kết nối, trả lời nhỏ giọt, 429, 401, 403, 400, 502, HTML lạ. 45 đột biến đều bị bắt (4 cái lọt lần đầu, đã bổ sung test).

### 2026-12-23 — Mở sớm phần cảnh báo

- Đọc code tìm nguồn của từng cảnh báo. Hai chỗ dễ sót: đang HALTED sẵn thì 418 và khóa sai quyền **không** sinh dòng Safety mới; giới hạn 429 chưa có chỗ nào đọc ra được.
- Thử với token giả: bộ che log chưa nhận ra token Telegram; lỗi thoát khỏi luồng nền được Python in thẳng ra stderr, không qua bộ che.
- Nhật ký thật 20 giờ trên máy Mac: 1.128 dòng chặn / hết chặn do thiếu dữ liệu, gộp lại còn 5 sự cố, ít nhất 4 trùng lúc máy ngủ (đối chiếu `pmset -g log`).
