# Chặn lệnh theo tin và thông báo sàn (cho GĐ2)

> **Trạng thái (2026-12-23):** DEC-16, 17, 20..23, 25..27 đang chạy trong code (`safety/entry_gate.py`, FAST-01, 03, 05, 06). **DEC-24 đã bỏ** (DEC-53). DEC-18 chờ khóa API.

## Đã chốt (người dùng, 2026-12-22)

| Mã | Quyết định | Lý do |
| --- | --- | --- |
| DEC-16 | Chặn mở lệnh mới quanh giờ ra tin. **Tin mạnh:** 15 phút trước → 15 phút sau. **Tin vừa:** 5 phút trước → 10 phút sau | Tránh vào lệnh lúc giá giật và chênh lệch giãn. Lấy theo bot vàng. Là **giá trị khởi đầu, chưa hiệu chỉnh** trên giá crypto; xem lại khi có dữ liệu giá quanh các lần công bố (GĐ6) |
| DEC-17 | Cặp có lịch gỡ khỏi sàn (`SymbolRules.delist_at` có giá trị) → **chặn mở lệnh mới** cho cặp đó, ngay khi thấy lịch | Cặp sắp gỡ dễ cạn thanh khoản và bị sàn tự đóng vị thế |
| DEC-18 | Khi có khóa API: thêm **kênh thông báo chính thức của Binance** (WebSocket có ký, `com_announcement_en`) | Biết trước giờ bảo trì; phần còn thiếu của ING-11 (DEC-15). Khóa chỉ trong `.env` |
| DEC-20 | **Xếp loại tin** (theo `gold_trading@72b7dd2`, `ingestion/event_importance.py`). Mạnh: quyết định lãi suất và họp báo FOMC, CPI, NFP, PCE, GDP lần 1, mọi loại chưa rõ. Vừa: biên bản họp FOMC, GDP lần 2 và 3 | Loại lạ coi là mạnh: hướng an toàn |
| DEC-21 | Tin **chưa có giờ hoặc hai nguồn lệch giờ** → chặn trọn ngày đó theo giờ New York | Không đoán giờ |
| DEC-22 | **Nguồn lịch chết** (quá 26 giờ không tải được, hoặc chưa tải được từ lúc khởi động) → chặn mọi lệnh mới tới khi tải được | Không biết ≠ không có tin |
| DEC-23 | **Quá 5 phút không hỏi được** sàn có bảo trì không → chặn mọi lệnh mới | Tránh gửi lệnh lúc sàn trục trặc |
| DEC-24 | **(Đã bỏ 2026-12-23, xem DEC-53.)** **Giá chạy mạnh:** biên độ 15 phút (cao nhất / thấp nhất) từ **1,5 % (BTC)**, **2 % (ETH)** → chặn cặp đó tới khi **30 phút** liền không còn vượt | Đo 2 năm: sau mốc này, khả năng giá chạy thêm ≥ 1 % trong 1 giờ là 62 % / 79 % (bình thường 10,5 % / 23,2 %); chỉ chặn khoảng 2–3 % thời gian. Chọn trên chính dữ liệu đã đo, **chưa chứng minh có lời hơn**; xem lại ở GĐ6 |
| DEC-25 | **Funding dự kiến từ 0,03 % mỗi kỳ**, dương hoặc âm → chặn cặp đó | Với x30 là 0,9 % ký quỹ mỗi kỳ. 2 năm qua: BTC 0 kỳ, ETH 1 kỳ. Cổng chưa biết chiều lệnh nên chặn cả hai dấu |
| DEC-26 | **Fed ra thông cáo chính sách tiền tệ ngoài lịch** → chặn mọi lệnh mới **60 phút** kể từ giờ đăng | Hiếm, khó đoán, và bot có thể biết muộn 10 phút. Là phán đoán, chưa có số đo; xem lại ở GĐ6 |
| DEC-27 | **Chênh lệch mua/bán giãn:** trung vị 10 giây từ **0,01 %** giá trở lên (BTC và ETH) → chặn cặp đó tới khi **60 giây** liền không còn vượt | Với x30 tốn thêm khoảng 0,3 % ký quỹ mỗi lượt vào + ra. Đo 6 ngày lịch sử 2023–2024 (sập, CPI, Fed): mức 0,02 % không chặn thêm gì so với các cổng khác. Đối chiếu lại với số đo sống quanh lần ra tin 23/12/2026 và ở GĐ6 |
| DEC-53 | **Bỏ DEC-24:** giá chạy mạnh không còn chặn mở lệnh mới; bot cũng thôi đọc nến 5 phút cho việc này (người dùng 2026-12-23: *"phần giá chạy mạnh bỏ đi cũng được, t chấp nhận rủi ro"*) | Người dùng chấp nhận rủi ro. Xem mục dưới |

Tất cả chỉ nói về **mở lệnh mới**, không tự đóng hay sửa vị thế đang có.

## Bỏ DEC-24 thì mất gì, còn gì

- **Mất:** bot được vào lệnh ngay giữa lúc giá giật. Theo số đã đo, trong 1 giờ sau đó giá chạy thêm từ 1 % ở 62 % (BTC) và 79 % (ETH) số lần, bình thường là 10,5 % và 23,2 %. SL dễ bị chạm hơn, và khớp xấu hơn mức trượt dự phòng 0,10 % (DEC-38) nên **một lệnh có thể lỗ quá 2 %**.
- **Còn:** chặn khi chênh lệch mua / bán giãn (DEC-27), giá sống đứng quá 10 giây, quanh giờ ra tin, thông cáo Fed ngoài lịch, funding cao, bảo trì. Mức lỗ mỗi lệnh, đòn bẩy và khoảng cách tới giá thanh lý không đổi.
- DEC-24 chọn trên chính dữ liệu đã đo và **chưa từng chứng minh** là giúp lời hơn, nên bỏ nó không trái với kết quả kiểm nào.
- Bài kiểm chiến lược v1 chạy khi luật này còn hiệu lực; code giữ ở `backtest/volatility.py` để chạy lại ra đúng số đã công bố. Chiến lược mới phải kiểm theo cổng chặn hiện tại.
- Trước khi dùng tiền thật (GĐ10): xem lại bằng số trượt giá thật từ Testnet.

## Chưa chốt

- **Vị thế đang mở** khi cặp có lịch gỡ, hoặc sàn hẹn giờ bảo trì: đóng trước bao lâu, hay chỉ cảnh báo. Hỏi người dùng trước khi làm quản lý vị thế (GĐ8).
