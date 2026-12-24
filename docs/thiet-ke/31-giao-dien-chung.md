# 31. Giao diện chung cho tiền thật và tiền giả (DEC-86)

> 2026-12-24. Người dùng: *"t muốn thiết kế cho 2 phần tiền giả và tiền thật dùng chung giao diện được không ví dụ phần vị thế thiết kế giống bên tiền thật và lãi lỗ theo ngày thì giống tiền giả, có nghĩa là sẽ đồng bộ"*. Đã duyệt bản mẫu: *"Duyệt, làm cả hai"*.

## Menu

| Mục | Có gì |
| --- | --- |
| Tổng quan | Bot có đang bật không, lý do đang chặn lệnh, dừng khẩn / tạm dừng / mở lại, hai thẻ tiền, một dòng "Cần xem lại" nếu phần máy móc có gì lạ |
| Lệnh & vị thế | Ô chọn Tiền thật / Tiền giả (bot), mỗi bên sáu khối giống nhau |
| Thị trường | Biểu đồ, nhận định, lịch tin, tin Fed, luật của sàn |
| Hệ thống | Đồng hồ, dữ liệu nến, nguồn tin, Telegram, sao lưu, ổ đĩa, khóa, bộ điều phối, lịch sử chặn lệnh, tín hiệu của chiến lược đã bỏ. Chỉ xem |

Ba trang bỏ: Rủi ro, Nhật ký lệnh, Bộ điều phối. Địa chỉ cũ (`#risk`, `#journal`, `#orchestrator`) mở đúng chỗ mới.

## Sáu khối

`MoneyFrame` buộc hai bên có đủ sáu khối, cùng tên, cùng thứ tự; thiếu một khối thì không biên dịch được.

| Khối | Tiền thật | Tiền giả |
| --- | --- | --- |
| Tài khoản | Số dư, đang lãi lỗ, hôm nay, tuần này, từ sàn thật | Như bên trái, từ sàn demo |
| Bot tự đánh | "Chưa bật", nút Tính lệnh trước khi vào | Đang ở lệnh thứ mấy, vì sao chưa vào, ba nút điều khiển |
| Vị thế đang mở | Cùng một ô có thước giá, nhãn "Bạn tự đánh" | Cùng ô đó, nhãn "Lệnh tập" hoặc "Bot đánh", giờ vào, giờ tự đóng |
| Lãi lỗ theo ngày | Bảng lịch, rồi mức lỗ ngày và tuần | Cùng dạng |
| Lệnh đã đóng | Cùng một kiểu dòng; thêm luật bị vướng, SL khớp lệch | Cùng kiểu dòng; thêm lý do đóng |
| Năm số của bạn | Bộ số riêng, bot chỉ nhắc | Bộ số riêng, bot tự dừng theo |

## Quy tắc để không nhầm tiền

- Mỗi lúc chỉ dựng **một** bên. Hai loại tiền không bao giờ cộng vào nhau.
- **Khối nào** cũng có nhãn loại tiền, để cuộn tới đâu cũng biết.
- Năm số không tự chép qua nhau. Câu chữ bên tiền thật không hứa bot sẽ dừng hay thu nhỏ lệnh, vì bot không khóa được tài khoản.
- Chưa biết thì ghi "—" hoặc nói rõ, không ghi 0. "Không có vị thế nào" chỉ hiện khi đã đọc được sàn.
- SL chưa thấy trên sàn thì ô vị thế báo đỏ và ghi "Không có", không vẽ SL bot **định** đặt như đã có.
- "Hôm nay", "Tuần này" của tiền giả cộng từ bảng lịch nên **gồm cả lệnh tập**; mức lỗ bên dưới lấy từ sổ rủi ro, **không gồm lệnh tập**, và trang có ghi.

## Phần "Cần xem lại" ở Tổng quan

`lib/health.ts`: đồng hồ, ổ đĩa, sao lưu, nến, nguồn tin, Telegram, khóa. Không rõ hoặc chưa có thông tin cũng tính là cần xem. Cố ý chưa cài (Telegram tắt, sao lưu tắt) thì không nhắc.

## Khi bot được đánh tiền thật

Khung có sẵn chỗ ở khối Bot tự đánh, bên tiền thật. Nhưng **thay khóa là chưa đủ**: phần gửi lệnh chỉ biết sàn demo và từ chối khóa thật (DEC-79). Cần một cách vào lệnh qua được bài kiểm, phần gửi lệnh thật, và mức rủi ro riêng cho bot do người dùng duyệt.
