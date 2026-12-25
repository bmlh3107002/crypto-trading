# Tin Fed (NWS-01)

> Code: `backend/src/crypto_trading/analysts/news.py`. Phiên bản `news-1`. Migration 0011. Khung chung: [`05-phan-tich-ky-thuat.md`](05-phan-tich-ky-thuat.md). Giữ chặn vì thông cáo ngoài lịch: DEC-26 trong [`01-chan-lenh-theo-tin.md`](01-chan-lenh-theo-tin.md). Ý tưởng: `gold_trading@72b7dd2` `analysts/news.py`, `ingestion/news_tags.py` (chế độ chỉ dùng luật).

Nói trong **7 ngày qua** Fed ra tin gì, thuộc loại nào, có đúng lịch không. Một kết quả chung cho mọi cặp.

**Luật cố định, không dùng mô hình ngôn ngữ** (DEC-29, người dùng chọn 2026-12-23). Chỉ nhận ra *loại* tin; **không** hiểu nội dung, **không** nói cứng rắn hay nới lỏng, **không** đoán chiều giá, **không** phải cổng chặn.

## Luật

Địa chỉ bài quyết định trước: dưới `/newsevents/speech/` là phát biểu, `/newsevents/testimony/` là điều trần, còn lại (kể cả địa chỉ lạ hoặc thiếu) là thông cáo, giống cổng chặn. Thông cáo phân loại theo **trọn tiêu đề**:

| `kind` | Tiêu đề | `typical_move` |
| --- | --- | --- |
| `FOMC_STATEMENT` | đúng "Federal Reserve issues FOMC statement" | `BIG` |
| `FOMC_PROJECTIONS` | "Federal Reserve Board and Federal Open Market Committee release economic projections from …" | `BIG` |
| `FOMC_MINUTES` | "Minutes of the Federal Open Market Committee, …" | `USUAL` |
| `DISCOUNT_MINUTES` | "Minutes of the Board's discount rate meeting(s) …" | `USUAL` |
| `POLICY_OTHER` | mọi thông cáo khác | `UNKNOWN` |
| `SPEECH`, `TESTIMONY` | theo địa chỉ | `USUAL` |

- **Khác một chút thì thành `POLICY_OTHER`, không đoán.** Nhóm này gồm cả việc hành chính (lịch họp năm sau) lẫn các gói khẩn cấp 3/2020 và 3/2023, nên không bao giờ gọi là "ít quan trọng".
- Fed dùng lẫn dấu nháy thẳng và cong (`Board's`, `Board’s`, thật ở bài 14/04/2026) → đổi về một loại trước khi so.
- **Ngoài lịch:** `hold_until` = lúc cổng chặn hết giữ chặn vì bài đó, gọi thẳng hàm `policy_hold` của cổng chặn (DEC-26). Chỉ thông cáo không khớp giờ trên lịch Fed mới có. Test quét từng phút để chắc hai bên trùng nhau. Cờ rủi ro `FED_HOLD` khi còn hiệu lực; API trả thêm `holding` tính lúc hỏi.
- **Không chép tiêu đề vào kết quả.** Tiêu đề là chữ từ bên ngoài; các bước sau (GĐ4) chỉ được nhận nhãn trong danh sách cố định. API lấy tiêu đề từ kho tin, đúng bản mà lần phân tích đã đọc: Fed sửa bài về sau thì nhãn cũ không đứng cạnh tiêu đề mới.

## Khi nào không chắc

| Mã | Khi nào | Hậu quả |
| --- | --- | --- |
| `FED_NEWS_UNKNOWN` | chưa tải được, quá 1 giờ không tải được, trang hỏng | không có danh sách nào |
| `FED_CALENDAR_UNKNOWN` | không đọc được lịch Fed | vẫn dùng được, `data_quality` 0,5: "ngoài lịch" có thể sai |
| `NEWS_TIME_UNKNOWN` | có bài Fed không ghi giờ | xếp theo lúc nhận, 0,5 |
| `NEWS_TRUNCATED` | hơn 30 bài trong 7 ngày (nhiều nhất từ 2016: 12) | chỉ nêu 30 bài mới nhất, 0,5 |

## Nhịp chạy

Chạy khi: có bài mới hoặc bài được sửa (trong khoảng 10 giây sau khi tải về), nến H1 BTCUSDT đóng, hoặc nguồn tin Fed **vừa đọc lại được**.

Cái cuối là sự kiện mới `SOURCE_RECOVERED` ([`02-nhat-ky-su-kien.md`](02-nhat-ky-su-kien.md)). Lý do, đo thật khi dựng Docker: lúc khởi động job chạy trước lần tải đầu tiên 0,3 giây, ra "chưa biết" và sẽ nằm như thế tới giờ sau.

**Lần tải tin Fed cũng ghi vào `source_checks`** (khoảng 144 dòng/ngày), để `ct-replay` biết tại một lúc bất kỳ nguồn có khỏe không. **Lúc biết tin = lúc tải xong**, trước đây là lúc bắt đầu tải (đã sửa cho lịch ở EVT-01). Với bài không ghi giờ đăng, khoảng giữ chặn của DEC-26 vì thế tính muộn hơn vài giây.

## Đo trên dữ liệu thật

**Phân loại.** Chỉ mục bài công khai của Fed, 2016 – 12/2026: 1.315 bài (445 thông cáo chính sách, 870 phát biểu và điều trần). So với cách tính riêng ở 1.315 thời điểm: 0 lệch. Nhận đúng cả 3 thông cáo lãi suất khẩn cấp (03/03, 15/03, 23/03/2020) là `FOMC_STATEMENT` **ngoài lịch**.

**Biên độ giá.** Nến H1 chứa giờ ra tin so với trung vị cùng giờ New York ở các ngày thường trong ±14 ngày; bài ra từ phút 30 thì lấy nến lớn hơn trong hai nến. Nến 01/2025 – 12/2026, trong ngoặc vuông là khoảng tin cậy 95 %. Giờ thường lấy ngẫu nhiên: 1,01 và 1,02.

| Loại | Số lần | BTC | ETH |
| --- | --- | --- | --- |
| Công bố lãi suất | 16 | 2,95 [2,15; 3,70] | 2,89 [2,23; 4,19] |
| Dự báo kinh tế (cùng lúc với công bố) | 8 | 3,14 [2,15; 4,32] | 3,15 [2,23; 4,27] |
| Biên bản họp | 16 | 1,05 [0,89; 1,35] | 1,26 [0,88; 1,89] |
| Biên bản lãi suất chiết khấu | 16 | 1,18 [0,82; 1,64] | 1,06 [0,77; 1,43] |
| Mọi phát biểu | 205 | 1,15 [1,09; 1,26] | 1,16 [1,03; 1,30] |
| — Chủ tịch Fed nói về chính sách, kinh tế | 6 | 1,64 [1,29; 3,24] | 1,76 [1,26; 4,25] |
| Mọi điều trần | 10 | 0,86 [0,70; 1,07] | 0,92 [0,73; 1,09] |
| Thông cáo khác | 4 | không đủ để kết luận | |

- **Không chia phát biểu theo chủ đề trong tiêu đề:** đã thử (chính sách tiền tệ, lạm phát, triển vọng kinh tế…), không tách được: 1,07 so với 1,15 ở BTC, 1,26 so với 1,09 ở ETH.
- **Chủ tịch Fed nói về chính sách** có vẻ làm giá dao động mạnh hơn, nhưng mới 6 lần, và RSS chỉ ghi họ người nói, không ghi chức vụ. Chưa đưa vào luật.

## Để xem lại ở GĐ6

Biên bản lãi suất chiết khấu ra 8 lần mỗi năm, không có trên lịch Fed mà bot đọc, nên mỗi lần cổng chặn giữ chặn 60 phút (DEC-26) dù giá gần như không phản ứng. Chặn thừa khoảng 8 giờ mỗi năm: chấp nhận được, **không đổi** ở đây.

## Giới hạn

- Chỉ có tin của Fed. Chưa có tin về crypto (sàn bị tấn công, quy định), thông báo của Binance chỉ lưu và hiện trên trang, không vào phần nhận định này (ING-11, DEC-18).
- Fed đổi cách đặt tiêu đề → bài rơi vào `POLICY_OTHER`, không mất bài và không giảm mức chặn.
- Biết tin muộn nhất khoảng 10 phút sau khi Fed đăng (nhịp tải).
