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
| EXE-01 | Package gửi lệnh chỉ biết sàn demo | `[x]` | `binance_orders/`; thiết kế [28](../thiet-ke/28-gui-lenh-demo.md). Đã thử thật 24/12 |
| EXE-02 | Lệnh thử `ct-order thu` | `[x]` | `ops/order_try.py`, `config/demo_trade.py`. Người dùng đã chạy thật 24/12: xong, sổ khớp |
| EXE-03 | Vòng đời lệnh trong DB, đối soát (bước 2) | `[x]` | `execution/`, `storage/execution.py`, bảng `demo_trade_log` (migration 0018); thiết kế [29](../thiet-ke/29-giu-lenh-an-toan.md). Chưa nối vào app, chưa thử với sàn demo thật (cùng bước 3) |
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

## Bảng case (bước 2)

Test: `backend/tests/test_keeper.py`, `backend/tests/test_execution_store.py` (bàn thử: `tests/keeper_rig.py`).

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C16 | Chương trình bị giết ở **từng** điểm: trước và sau mỗi lần gọi sàn, mỗi lần ghi DB (7 kiểu lỗi × 4 cách kết thúc); bị giết tiếp lúc đang mở lại | Lệnh vào gửi nhiều nhất một lần; mở lại thì có SL hoặc đóng; sổ khớp lãi lỗ của sàn |
| 9-C17 | Sập sau khi ghi sổ, trước khi gửi | Không vào nữa |
| 9-C18 | Mất trả lời lúc gửi lệnh vào; mất mạng 5 phút ngay sau khi khớp | Hỏi lại, không gửi lại; có mạng là đặt SL ngay |
| 9-C19 | Kết luận "không khớp" rồi lệnh mới tới | Nhận lại, đóng ngay, tạm dừng |
| 9-C20 | DB hỏng ngay khi khớp, hoặc lúc đang đóng; DB hỏng rồi máy cũng sập | SL và lệnh đóng không chờ DB; ghi lại sau |
| 9-C21 | Không biết `SEND` đã ghi được chưa | Không gửi |
| 9-C22 | Hai bản của bot cùng chạy trên một DB | Chỉ một bản được gửi |
| 9-C23 | Khớp một phần; không khớp gì | SL che đúng phần đã khớp; khép lệnh |
| 9-C24 | SL bị hủy, hết hạn, sai giá, sai chiều, thiếu khối lượng | Đặt lại; mất hẳn thì tạm dừng |
| 9-C25 | SL đóng-hết của người khác đang chiếm chỗ | Đặt SL theo khối lượng, không đụng SL kia |
| 9-C26 | SL đã chạm mà vị thế còn | Quá 5 giây thì tự đóng |
| 9-C27 | Người dùng tự đóng, thêm, bớt, đảo chiều vị thế | Ghi sổ; tạm dừng nếu không khớp phần của bot; chỉ đóng phần của bot |
| 9-C28 | Danh sách vị thế hoặc lịch sử khớp trễ, trả rỗng, sai dạng | Đợi, không kết luận, không đặt gì thêm |
| 9-C29 | Bị thanh lý, bị sàn tự giảm vị thế | Dừng khẩn |
| 9-C30 | Sàn xóa tài khoản demo | Khép lệnh sau 2 phút, không ghi lãi lỗ, tạm dừng |
| 9-C31 | 418, 429, máy ngủ 3 giờ, đồng hồ máy lệch 5 giây lúc đang giữ lệnh | 418 dừng khẩn; còn lại giữ và đóng được lệnh |

## Nhật ký

### 2026-12-24 — EXE-03: giữ một lệnh an toàn; EXE-01, EXE-02 đã thử thật

- Người dùng chạy `ct-order thu` trên máy Windows bằng khóa demo: hai vòng xong, sổ khớp với sàn. Câu trả lời ghi ở thiết kế 28. Hai điều ảnh hưởng lớn nhất: **sàn nhận lệnh trùng mã đã khớp** (vị thế gấp đôi), và **không cho đặt SL trước khi có vị thế**. Sàn giả trong test đã chỉnh theo.
- Giết chương trình ở từng điểm (khoảng 100 điểm mỗi kịch bản, 28 kịch bản) rồi mở lại: lệnh vào không gửi hai lần, không bỏ sót vị thế hay SL, lãi lỗ khớp sàn giả.
- Đột biến trên bản sao: 115 cái. Lượt đầu lọt 17, đã thêm test hoặc bỏ đoạn code thừa; cuối cùng bắt đủ.
- Lỗi thật tìm được khi thử đột biến: Windows chỉnh giờ đúng lúc vừa khớp thì bot coi là sàn từ chối SL và đóng lệnh. Đã sửa: đo lại giờ rồi đặt lại.
- `binance_gateway` thêm tham số thời gian chờ: phần đặt lệnh đọc sàn chờ tối đa 3 giây thay vì 10, vì một lần đọc treo là hết hạn 5 giây của SL.
- **Chưa kiểm:** phần này với sàn demo thật. App chưa dùng; bước 3 nối vào.

### 2026-12-24 — EXE-01, EXE-02: tay gửi lệnh, chưa thử bằng khóa thật của sàn demo

- Người dùng duyệt kế hoạch và DEC-78..84.
- Phân loại kết cục theo tài liệu Binance (General Info, Error Codes, đọc 2026-12-24) và mẫu phản hồi trong thư viện Python chính thức. Mã -4130 không có trong trang Error Codes.
- Đột biến trên bản sao: 85 cái. Lượt đầu lọt 9, đã thêm test; lượt cuối bắt đủ 85.
- Gọi thật tới sàn demo bằng khóa ngẫu nhiên: cả 7 đường tới nơi, bị từ chối -2015, `ct-order thu` dừng trước khi gửi.
- **Chưa kiểm:** mọi thứ cần khóa demo thật (bảng câu hỏi ở thiết kế 28).
