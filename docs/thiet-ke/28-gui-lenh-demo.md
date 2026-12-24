# 28. Gửi lệnh lên sàn demo (EXE-01, EXE-02)

> 2026-12-24. Bước 1 của [kế hoạch GĐ9](../ke-hoach/GD9-ke-hoach.md). App đang chạy **chưa** dùng phần này: chỉ câu lệnh `ct-order thu` gọi được (có test quét).

## Vì sao không ra được lệnh tiền thật

- `binance_orders` ghi cứng `demo-fapi.binance.com`. Không tham số, không biến môi trường, không đọc `CT_BINANCE_ENV`.
- Ngay trước khi gửi so lại địa chỉ thật của request; khác thì không gửi. Không đi theo chuyển hướng.
- Chỉ 7 cặp phương thức + đường dẫn được phép. Test quét mã nguồn tìm mọi địa chỉ sàn khác.
- Khóa ở biến riêng `CT_DEMO_TRADE_API_KEY`, `CT_DEMO_TRADE_API_SECRET`. Trùng khóa sàn thật thì từ chối.
- `binance_gateway` vẫn chỉ đọc. Sửa duy nhất ở đó: `RateGuard.before_request(urgent=True)` cho việc bảo vệ vị thế dùng phần weight để dành (từ 80 % tới 100 % giới hạn). Lệnh cấm 418 và thời gian lùi 429 vẫn áp dụng cho mọi việc.

## Ba kết cục khi không thành công

| Kết cục | Khi nào | Phải làm |
| --- | --- | --- |
| Sàn từ chối | 4xx có mã lỗi; 503 "Service Unavailable."; -1008 | Chắc chắn không có lệnh |
| Chưa gửi | Không nối được tới sàn | Chắc chắn không có lệnh |
| **Không biết** | Hết giờ chờ, đứt giữa chừng, 5xx khác, 408, mã -1000, -1001, -1006, -1007, trả lời không đọc được | Hỏi lại theo mã lệnh, **không gửi lại** |

Tài liệu Binance (General Info, đọc 2026-12-24): 503 "Unknown error..." là *"execution status UNKNOWN and could have been a success"*. Sàn chỉ nhận lệnh khi `serverTime - timestamp <= recvWindow`. Bot gửi `recvWindow` 3 giây, nên chỉ kết luận "không có lệnh" khi sàn nói không có ở một lần hỏi bắt đầu sau 3 giây + 2 giây bù. Phần bù 2 giây chọn tay, chưa có số đo.

## SL

`STOP_MARKET`, `workingType=MARK_PRICE`, `priceProtect=false`, `closePosition=true` (DEC-82). Chỉ trạng thái `NEW` được coi là đang có SL; trạng thái khác, kể cả lạ, đều là không có.

## `ct-order thu`

Người dùng tự chạy trên máy Mac, gõ `CO` mới gửi. Hai vòng (mua, bán) với khối lượng nhỏ nhất, x10, SL cách 2 %. Từ lệnh vào đầu tiên, mọi đường ra đều qua bước đóng và dọn: xong, lỗi, lỗi code, Ctrl+C, màn hình bị đóng. Không đóng được thì in 🚨 và thoát mã 3.

- Sàn báo "không có vị thế" phải ba lần liền nhau, và không tính trong 6 giây sau lần gửi lệnh vào gần nhất.
- Khối lượng làm tròn **lên** vì là mức nhỏ nhất đủ điều kiện. Khối lượng theo rủi ro (bước 3) vẫn làm tròn xuống.
- Cuối cùng tính lại lãi lỗ từ từng lần khớp, so với số sàn ghi và số dư ví (lệch dưới 0,01 USDT).

## Câu hỏi tài liệu không trả lời (chờ kết quả thử)

| Câu hỏi | Kết quả | Ảnh hưởng tới |
| --- | --- | --- |
| Đặt SL trước khi có vị thế được không? | | Khoảng hở lúc vào lệnh (bước 2) |
| Từ lúc khớp tới lúc có SL mất bao lâu? | | Hạn 5 giây (DEC-82) |
| Đặt SL mới khi SL cũ còn đó được không? | | Cách dời SL (bước 4) |
| Gửi lại lệnh đã khớp cùng mã thì sao? | | Chống trùng bằng DB (bước 2) |
| Đóng vị thế rồi SL có tự mất không? | | Dọn SL thừa (bước 2) |
| Hỏi SL không có thì sàn trả mã nào? | | `stop_state` chỉ hiểu -2013 |

## Giới hạn

- Chưa có gì giữ trạng thái qua lần sập máy: máy tắt giữa lúc thử thì phải tự vào trang demo xem. Bước 2 làm phần này.
- Bị cấm IP (418) lúc đang giữ lệnh thì bot không đóng được; chỉ còn SL trên sàn.
