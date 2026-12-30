# Chặn lệnh theo tin và thông báo sàn (cho GĐ2)

> **Trạng thái (2026-12-23):** DEC-16, 17, 20..23, 25..27 đang chạy trong code (`safety/entry_gate.py`, FAST-01, 03, 05, 06). **DEC-24 đã bỏ** (DEC-53). DEC-18: code xong 2026-12-25, thông báo của Binance **chỉ để đọc trên trang, không chặn lệnh**. Đã đo lại DEC-16, 26 trên giá thật, giữ nguyên; riêng họp báo Fed chặn tới 60 phút (**DEC-93**), xem mục "Đo lại trên giá thật".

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
| DEC-93 | **Họp báo Fed:** chặn mở lệnh mới từ 15 phút trước tới **60 phút** sau khi họp báo bắt đầu, thay cho 15 phút sau (người dùng 2026-12-25: *"Duyệt 60 phút"*). Các tin khác giữ DEC-16 | Đo 53 lần họp từ 2020: 15 phút sau khi bắt đầu, giá vẫn rộng 2–3 lần bình thường, tới khoảng một tiếng mới dịu. Thêm khoảng 6 giờ một năm. Chưa chứng minh là lời hơn |

Tất cả chỉ nói về **mở lệnh mới**, không tự đóng hay sửa vị thế đang có.

## Đo lại trên giá thật (BTE-05, 2026-12-25)

**Hỏi gì:** quanh giờ ra tin, giá chạy rộng hơn bình thường bao nhiêu và trong bao lâu. Chỉ đo độ rộng giá (cao nhất / thấp nhất), **không tính lãi lỗ của chiến lược nào**, nên không tính là lượt thử thứ năm (DEC-70). Nến 1 phút từ 02/2020 tới 11/2026.

**Cách so:** mỗi lần ra tin so với cùng giờ New York, cùng thứ, trong 6 tuần trước và 6 tuần sau, bỏ các ngày có tin. Số trong bảng là trung vị của BTC (ETH gần như vậy): giá chạy rộng gấp mấy lần bình thường, và tỷ lệ lần rộng từ 3 lần trở lên.

| Tin (số lần) | 15–5 phút trước | 5 phút trước | 0–5 phút sau | 5–10 | 10–15 | 15–20 | 20–30 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CPI (80) | 1,2 · 1 % | 1,5 · 19 % | **4,5 · 66 %** | 2,2 · 36 % | 1,8 · 25 % | 1,8 · 12 % | 1,6 · 15 % |
| NFP (80) | 1,1 · 2 % | 1,3 · 8 % | **4,1 · 61 %** | 2,1 · 28 % | 1,6 · 24 % | 1,7 · 10 % | 1,6 · 9 % |
| Fed công bố lãi suất (53) | 1,2 · 9 % | 1,9 · 26 % | **5,0 · 66 %** | 2,7 · 45 % | 2,3 · 30 % | 2,2 · 23 % | 1,6 · 11 % |
| PCE (81) | 1,1 · 2 % | 1,2 · 6 % | 1,9 · 34 % | 1,4 · 11 % | 1,4 · 6 % | 1,2 · 5 % | 1,4 · 9 % |
| GDP lần 1 (27) | 0,9 · 0 % | 1,0 · 0 % | 1,4 · 11 % | 1,5 · 7 % | 1,0 · 0 % | 1,2 · 4 % | 0,9 · 4 % |
| GDP lần 2, 3 (54) | 0,9 · 6 % | 1,1 · 8 % | 1,3 · 9 % | 1,2 · 9 % | 1,1 · 6 % | 1,0 · 13 % | 1,0 · 6 % |
| Biên bản họp Fed (55) | 0,9 · 2 % | 1,1 · 9 % | 1,5 · 17 % | 1,4 · 11 % | 1,2 · 9 % | 1,1 · 7 % | 1,2 · 11 % |

**Họp báo Fed (53 lần, bắt đầu 14:30 New York):**

| Phút sau khi họp báo bắt đầu | 0–10 | 10–20 | 20–30 | 30–40 | 40–50 | 50–60 | 60–70 | 70–80 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BTC | 2,8 · 43 % | 3,1 · 51 % | 2,2 · 36 % | 2,2 · 21 % | 2,1 · 23 % | 2,3 · 34 % | 1,8 · 21 % | 1,5 · 11 % |
| ETH | 2,6 · 40 % | 2,5 · 42 % | 2,1 · 28 % | 1,9 · 23 % | 2,2 · 23 % | 1,9 · 32 % | 1,7 · 17 % | 1,4 · 13 % |

Tách nửa đầu và nửa sau của các lần họp thì cả hai nửa đều cho hình dạng này.

**Đọc ra được gì**

- **DEC-16, tin mạnh 15 / 15 phút: hợp lý với CPI và NFP.** Phần giật mạnh nhất nằm trong 10 phút đầu. Sau 15 phút giá vẫn rộng khoảng 1,6–1,8 lần, nhưng số lần giật mạnh còn cỡ một phần mười.
- **DEC-16, tin vừa 5 / 10 phút: đủ.** Biên bản họp Fed và GDP lần 2, 3 hầu như không làm giá giật.
- **DEC-20:** PCE và GDP lần 1 yếu hơn CPI, NFP nhiều. Vẫn để loại mạnh, vì chặn thừa chỉ mất nửa giờ mỗi tháng.
- **Họp báo Fed: 15 phút là ngắn.** Lúc bot mở lại (14:45 New York) giá vẫn rộng 2–3 lần bình thường và kéo dài tới khoảng một tiếng sau khi họp báo bắt đầu.
- **DEC-26, thông cáo ngoài lịch (123 lần):** đa số không làm giá giật (trung vị 1,1 lần). Bốn lần lớn (hạ lãi suất khẩn 03/03 và 15/03/2020, gói 23/03/2020, vụ SVB 12/03/2023) thì giật suốt hai tiếng. Bốn lần này **chọn tay** nên chỉ cho thấy trường hợp xấu. Không có lý do để rút ngắn 60 phút.
- **DEC-27:** xem lại ngày 30/12 bằng số đo sống, giữ nguyên ngưỡng. Mục dưới.

**Đã duyệt (DEC-93, 2026-12-25):** chặn tới **60 phút** sau khi họp báo Fed bắt đầu, thay cho 15 phút. Mỗi năm 8 lần, thêm 45 phút mỗi lần, tức khoảng 6 giờ một năm. Các số khác giữ nguyên. Ngày Fed họp, bot nghỉ liền từ 13:45 tới 15:30 giờ New York (mùa đông 1:45–3:30 sáng Việt Nam, mùa hè 0:45–2:30).

**Giới hạn:** độ rộng giá không phải lãi lỗ; bảng này không chứng minh chặn lâu hơn thì lời hơn. Thông cáo của Fed lấy theo giờ ghi trên trang, có thể lệch vài phút với lúc đăng thật.

**Chạy lại:** `docs/ket-qua/tin/do_tin.py` (nguồn ngày giờ ghi ở đầu file), kết quả đầy đủ `BTCUSDT.txt`, `ETHUSDT.txt` cùng thư mục.

## DEC-27 trên số đo sống (2026-12-30)

Máy Windows, sàn thật, 22:23 ngày 24/12 tới 09:05 ngày 30/12, 7.843 phút mỗi cặp (`spread_minutes`). Đơn vị: phần vạn giá; ngưỡng chặn là 1.

| | BTC | ETH |
| --- | --- | --- |
| Trung vị của một phút, thường ngày | 0,020 | 0,064 |
| Trung vị của một phút, cao nhất | 0,021 | 0,066 |
| Mẫu rộng nhất (20:01 ngày 25/12) | 9,4 | 66,4 |
| Số phút có ít nhất một mẫu từ 1 trở lên | 67 (0,9 %) | 55 (0,7 %) |
| Số lần cổng chặn | 0 | 0 |

- **Giữ ngưỡng 0,01 %:** cao gấp khoảng 50 lần (BTC) và 15 lần (ETH) mức thường ngày, hơn 5 ngày không chặn nhầm lần nào. Nhưng cũng chưa chặn lần nào, nên **chưa có bằng chứng sống là nó chặn đúng lúc**.
- **20:01 ngày 25/12 là cú sập thật:** nến 1 phút của sàn thật giảm 1,2 % (BTC, 50.156 xuống 49.533) và 1,3 % (ETH, 1.604 xuống 1.583), khối lượng gấp nhiều lần phút trước. Chênh lệch chỉ giãn từng nhịp ngắn, trung vị 10 giây không tới ngưỡng, nên cổng không chặn. Đúng như thiết kế: cổng chỉ bắt cú giãn kéo dài.
- **Còn thiếu:** nhật ký GĐ2 đã dặn lúc gửi lệnh (GĐ9) phải xét thêm chênh lệch **tức thời**. Kiểm code ngày 30/12: `execution/` **chưa có** bước này. Lệnh vào là lệnh thị trường; trước khi gửi chỉ có cổng chặn và kiểm giá đã chạy quá xa tín hiệu (`TOO_FAR`). Vào đúng nhịp giãn 66 phần vạn thì khớp có thể xấu hơn nhiều mức trượt dự phòng 0,02 % lúc vào. Hiện chỉ ảnh hưởng tiền giả; phải có trước GĐ10.
- **Giới hạn:** DB chỉ giữ số tổng hợp mỗi phút nên không biết mỗi nhịp giãn dài bao lâu; mới hơn 5 ngày, và chưa đối chiếu từng phút giãn với lịch tin.

## Bỏ DEC-24 thì mất gì, còn gì

- **Mất:** bot được vào lệnh ngay giữa lúc giá giật. Theo số đã đo, trong 1 giờ sau đó giá chạy thêm từ 1 % ở 62 % (BTC) và 79 % (ETH) số lần, bình thường là 10,5 % và 23,2 %. SL dễ bị chạm hơn, và khớp xấu hơn mức trượt dự phòng 0,10 % (DEC-38) nên **một lệnh có thể lỗ quá 2 %**.
- **Còn:** chặn khi chênh lệch mua / bán giãn (DEC-27), giá sống đứng quá 10 giây, quanh giờ ra tin, thông cáo Fed ngoài lịch, funding cao, bảo trì. Mức lỗ mỗi lệnh, đòn bẩy và khoảng cách tới giá thanh lý không đổi.
- DEC-24 chọn trên chính dữ liệu đã đo và **chưa từng chứng minh** là giúp lời hơn, nên bỏ nó không trái với kết quả kiểm nào.
- Bài kiểm chiến lược v1 chạy khi luật này còn hiệu lực; code giữ ở `backtest/volatility.py` để chạy lại ra đúng số đã công bố. Chiến lược mới phải kiểm theo cổng chặn hiện tại.
- Trước khi dùng tiền thật (GĐ10): xem lại bằng số trượt giá thật từ Testnet.

## Chưa chốt

- **Vị thế đang mở** khi cặp có lịch gỡ, hoặc sàn hẹn giờ bảo trì: đóng trước bao lâu, hay chỉ cảnh báo. Hỏi người dùng trước khi làm quản lý vị thế (GĐ8).
