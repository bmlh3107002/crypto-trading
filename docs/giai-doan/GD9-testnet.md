# GĐ9 — Bot tự đặt lệnh trên Binance Futures Testnet

> Bot tự vào lệnh, tự đặt SL, tự dời SL, tự thoát bằng **tiền giả**. Không có đường gửi lệnh tiền thật.
> Kế hoạch 6 bước (người dùng duyệt 2026-12-24: *"Duyệt, làm bước 1"*): [`../ke-hoach/GD9-ke-hoach.md`](../ke-hoach/GD9-ke-hoach.md).

## Quyết định

Lý do từng dòng ở kế hoạch. Tất cả đã chốt 2026-12-24.

| Mã | Nội dung |
| --- | --- |
| DEC-78 | Mở sớm phần Testnet của GĐ9 khi các Gate GĐ0–GĐ8 còn mở; các Gate đó **không** coi là đạt. Không làm phần tự mô phỏng khớp lệnh của GĐ8 |
| DEC-79 | Phần gửi lệnh ở package riêng `binance_orders`, địa chỉ sàn demo ghi cứng trong code. `binance_gateway` vẫn chỉ đọc. Tiền thật cần sửa code và quyết định mới |
| DEC-80 | `breakout-1` và `drill-1` được ra lệnh **chỉ trên Testnet** bằng danh sách riêng. `PASSED` vẫn rỗng |
| DEC-81 | Hồ sơ riêng cho bot tiền giả: vốn, lỗ mỗi lệnh, trần đòn bẩy, lỗ ngày, lỗ tuần do người dùng nhập, không chặn ở 2 % / x30 / 5 % / 10 %. Tiền thật giữ DEC-05, DEC-36, DEC-39 |
| DEC-82 | SL kích hoạt theo giá đánh dấu, không bật bảo vệ giá. Quá 5 giây không có SL trên sàn thì đóng vị thế |
| DEC-83 | **Tạm dừng**: không vào lệnh mới, vẫn canh lệnh đang giữ. **Dừng khẩn**: hủy lệnh chờ, đóng vị thế ngay |
| DEC-84 | Tài khoản demo chỉ để bot dùng. Thấy vị thế hoặc lệnh lạ thì không đụng vào, không vào lệnh mới, báo Telegram |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| EXE-01 | Package gửi lệnh chỉ biết sàn demo | `[~]` | Code xong: `binance_orders/`; thiết kế [28](../thiet-ke/28-gui-lenh-demo.md). **Còn:** thử bằng khóa demo thật |
| EXE-02 | Lệnh thử `ct-order thu` | `[~]` | Code xong: `ops/order_try.py`, `config/demo_trade.py`. **Còn:** người dùng tạo khóa demo và chạy; ghi kết quả vào thiết kế 28 |
| EXE-03 | Vòng đời lệnh trong DB, đối soát (bước 2) | `[ ]` | |
| EXE-04 | Hồ sơ năm ô, sổ riêng, nối cổng duyệt, hai nguồn tín hiệu (bước 3) | `[ ]` | |
| EXE-05 | Dời SL, thoát, tạm dừng, dừng khẩn (bước 4) | `[ ]` | |
| EXE-06 | Trang "Bot tự đánh" và Telegram (bước 5) | `[ ]` | |
| EXE-07 | Chạy trên máy Windows (bước 6), không trước 13:13 ngày 29/12/2026 | `[ ]` | |

## Bảng case (bước 1)

Test: `binance_orders/tests/test_orders.py`, `backend/tests/test_order_try.py` (sàn giả có trạng thái: `tests/demo_exchange.py`).

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C01 | Có ai sửa địa chỉ, thêm đường dẫn, sàn trả chuyển hướng | Không gửi |
| 9-C02 | Khóa thiếu, sai dạng, trùng khóa sàn thật; khóa bị sàn từ chối | Không gửi, nói rõ sai gì, không nhắc lại khóa |
| 9-C03 | Hết giờ chờ, đứt mạng, 5xx, 408, trả lời hỏng | "Không biết": hỏi lại theo mã, không gửi lại |
| 9-C04 | Lệnh tới sàn trễ; sàn chưa thấy lệnh | Chỉ kết luận "không có" sau khi lệnh hết hạn |
| 9-C05 | Sàn trả lời về lệnh khác, thiếu trường, số lạ | Coi như không biết |
| 9-C06 | Khối lượng, giá, đòn bẩy, mã lệnh sai dạng | Không gửi |
| 9-C07 | Đồng hồ lệch; máy vừa ngủ dậy lúc đang giữ lệnh | Không ký; đo lại giờ rồi đóng |
| 9-C08 | 429, gần hết weight | Lệnh vào dừng trước; SL và lệnh đóng dùng phần để dành |
| 9-C09 | 418 lúc đang giữ lệnh | Dừng gọi, báo 🚨 |
| 9-C10 | SL bị từ chối, mất, quá 5 giây không thấy trên sàn | Đóng vị thế ngay |
| 9-C11 | Đóng bị từ chối, mất trả lời, vướng SL | Thử lại, không đảo chiều |
| 9-C12 | Sàn báo vị thế trễ, hoặc trả rỗng một lần | Không tin là đã đóng |
| 9-C13 | Ctrl+C, lỗi code, màn hình bị đóng ở bất kỳ lần gọi nào | Vẫn đóng hết, hoặc báo 🚨 |
| 9-C14 | Tài khoản đang có vị thế, lệnh chờ, hai chiều, nhiều loại ký quỹ, thiếu tiền | Không bắt đầu |
| 9-C15 | Có lệnh không phải của bot xuất hiện giữa chừng | Không hủy lệnh đó |

## Nhật ký

### 2026-12-24 — EXE-01, EXE-02: tay gửi lệnh, chưa thử bằng khóa thật của sàn demo

- Người dùng duyệt kế hoạch và DEC-78..84.
- Phân loại kết cục theo tài liệu Binance (General Info, Error Codes, đọc 2026-12-24) và mẫu phản hồi trong thư viện Python chính thức. Mã -4130 không có trong trang Error Codes.
- Đột biến trên bản sao: 85 cái. Lượt đầu lọt 9, đã thêm test; lượt cuối bắt đủ 85.
- Gọi thật tới sàn demo bằng khóa ngẫu nhiên: cả 7 đường tới nơi, bị từ chối -2015, `ct-order thu` dừng trước khi gửi.
- **Chưa kiểm:** mọi thứ cần khóa demo thật (bảng câu hỏi ở thiết kế 28).
