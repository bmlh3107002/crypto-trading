# GĐ3 — Các bản phân tích (bản luật)

> Làm song song khi Gate GĐ0, GĐ1, GĐ2 còn chờ máy Windows (DEC-28). **Ba Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD3-ke-hoach.md`](../ke-hoach/GD3-ke-hoach.md).
> Mọi bản phân tích **chỉ mô tả dữ liệu đã biết**: không ra tín hiệu mua/bán, không đụng cổng chặn mở lệnh.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-28 | Bắt đầu GĐ3 khi GĐ0–GĐ2 còn chờ chạy trên máy Windows (người dùng 2026-12-22: *"đi tiếp phần sau, GĐ3"*). Gate GĐ3 chỉ đóng sau khi ba Gate trước đóng | Đã chốt |
| DEC-29 | NWS-01 dùng **luật cố định**, không dùng mô hình ngôn ngữ (người dùng 2026-12-23: *"Dùng luật cố định"*). Lý do: nguồn tin mới chỉ có Fed, không tốn phí, tính lại được y hệt. Có thêm nguồn thì xét lại | Đã chốt |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| ANA-01 | Khung chung: hết hạn, trạng thái nguồn, phiên bản, lưu chỉ-thêm, tính lại được | `[x]` | `contracts/analyst.py::AnalystOutput`, lưu qua `job_log`. [`05-phan-tich-ky-thuat.md`](../thiet-ke/05-phan-tich-ky-thuat.md) |
| ANA-02 | Thẻ giao diện cho kết quả phân tích | `[x]` | Kỹ thuật H1: `api/analysis.py` (`GET /api/analysis/technical`), `TechnicalCard.tsx` ở trang Thị trường. Các bản phân tích sau tự thêm thẻ của mình |
| TEC-01 | EMA, RSI, ATR | `[x]` | `analysts/indicators.py`; tính tay + pandas |
| TEC-02 | Cổng chất lượng nến trước khi phân tích | `[x]` | `analysts/technical.py::problems` |
| TEC-03 | Xu hướng, cấu trúc, đỉnh/đáy, hỗ trợ/kháng cự trên H1 | `[x]` | `analysts/technical.py::analyze`, job `TECHNICAL` |
| TEC-04 | Bối cảnh khung lớn H4, D1 | `[x]` | `analysts/technical.py::higher_context`, `alignment`; ô "Xu hướng khung lớn" trong thẻ |
| REG-01 | Regime: xu hướng / đi ngang / biến động cao | `[x]` | `analysts/regime.py`, job `REGIME`, `GET /api/analysis/regime`, `RegimeCard.tsx`. [`06-trang-thai-thi-truong.md`](../thiet-ke/06-trang-thai-thi-truong.md) |
| EVT-01 | Sự kiện: tin sắp ra, vừa ra, mức quan trọng | `[x]` | `analysts/event.py`, job `EVENT`, bảng `source_checks`, `GET /api/analysis/events`, `EventCard.tsx`. Dùng chung hàm với cổng chặn (DEC-16, 20, 21). [`07-su-kien.md`](../thiet-ke/07-su-kien.md) |
| POS-01 | Vị thế: funding, open interest, long/short | `[x]` | `analysts/positioning.py`, job `POSITIONING`, `GET /api/analysis/positioning`, `PositionsCard.tsx`. Đo trên 2 năm. [`08-vi-the.md`](../thiet-ke/08-vi-the.md) |
| NWS-01 | Tin tức: loại tin Fed, thông cáo ngoài lịch | `[x]` | `analysts/news.py`, job `NEWS`, sự kiện `SOURCE_RECOVERED`, `GET /api/analysis/news`, `FedNewsCard.tsx`. Luật cố định (DEC-29). [`09-tin-tuc.md`](../thiet-ke/09-tin-tuc.md) |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 3-C01 | Thiếu nến, không có nến, chưa đủ 500 nến | Không có đặc trưng nào, nêu lý do | `[x]` `tests/test_technical.py` |
| 3-C02 | Nến cũ quá 2 phút sau giờ phải có | `STALE`, không có đặc trưng | `[x]` như trên |
| 3-C03 | Giá đứng (4 nến giống hệt) | `INVALID` | `[x]` như trên |
| 3-C04 | Nến cực đoan, nến khối lượng 0 | Gắn cờ, hạ `data_quality`, không gọi là xác suất | `[x]` như trên |
| 3-C05 | Có dữ liệu mới hoặc sàn sửa nến sau đó | Tính lại tại giờ cũ ra đúng kết quả cũ | `[x]` như trên |
| 3-C06 | Đỉnh/đáy chưa đủ 3 nến đóng bên phải | Chưa coi là đỉnh/đáy | `[x]` như trên |
| 3-C07 | Không có vùng giá nào | `null`, không đoán | `[x]` như trên |
| 3-C08 | Đổi công thức hoặc ngưỡng | Test số tham chiếu đỏ, buộc tăng phiên bản | `[x]` như trên |
| 3-C09 | Kết quả đã hết hạn | `usable_at` trả sai | `[x]` như trên |
| 3-C10 | NaN / vô cực trong đặc trưng | Contract từ chối, không lặng lẽ thành `null` | `[x]` như trên |
| 3-C11 | Kết quả tốt nhưng đã hết hạn; trang mất kết nối | Hiện "CŨ", số mờ, không bao giờ trông như còn mới | `[x]` `tests/test_analysis_api.py`, `TechnicalCard.test.tsx` |
| 3-C12 | Lần phân tích mới nhất không dùng được, trước đó có kết quả tốt | Nêu lý do, không quay về số cũ | `[x]` như trên |
| 3-C13 | Chưa có kết quả; lỗi tải; kết quả của phiên bản khác | Nói rõ từng trường hợp; không dùng kết quả phiên bản khác | `[x]` như trên |
| 3-C14 | Nến H4 / D1 vừa đóng chưa về, thiếu, hoặc chưa đủ lịch sử | Khung đó "chưa biết", không dùng nến trước, không bao giờ nói H1 thuận khung lớn; phần H1 vẫn dùng được | `[x]` `tests/test_technical.py` |
| 3-C15 | Nến H4 về trước hoặc sau nến H1 cùng giờ | Không nhìn trước; tự chạy lại để kết quả cuối đủ cả ba khung | `[x]` như trên |
| 3-C16 | ADX hoặc biến động dao động quanh ngưỡng | Có vùng đệm, nhãn không nhảy qua lại; báo sát ngưỡng | `[x]` `tests/test_regime.py` |
| 3-C17 | Giá vừa quay đầu, nhãn vẫn là xu hướng, +DI và −DI gần bằng nhau | Ghi "chưa rõ hướng", không chọn bừa | `[x]` như trên, `RegimeCard.test.tsx` |
| 3-C18 | Trạng thái có từ hơn 7 ngày trước | Không ghi mốc bắt đầu, không đoán | `[x]` như trên |
| 3-C19 | Một nguồn lịch chết, trang hỏng, chưa tải lần nào, hoặc lịch không đủ 7 ngày tới | Không có danh sách nào, nêu nguồn; không bao giờ trông như "không có tin" | `[x]` `tests/test_event.py`, `EventCard.test.tsx` |
| 3-C20 | Tin chưa rõ giờ, kể cả ngày New York dài 25 giờ | Ghi theo ngày, chặn trọn ngày, hạ `data_quality`; hết ngày mới coi là đã ra | `[x]` như trên |
| 3-C21 | Khoảng chặn ghi trong kết quả so với cổng chặn thật | Trùng nhau từng phút | `[x]` `tests/test_event.py` |
| 3-C22 | Lịch dời, nguồn hỏng sau khi đã phân tích; job chạy lúc đang tải dở lịch | Tính lại tại giờ cũ ra đúng kết quả cũ | `[x]` như trên |
| 3-C23 | Tin đi qua khoảng chặn trong lúc kết quả còn hạn | Trạng thái từng tin tính lúc hỏi, không theo lúc phân tích | `[x]` `tests/test_analysis_api.py` |
| 3-C24 | OI, long/short, funding về lệch nhau (đo thật: 3 giây và 64 giây) | Tính ở giờ mới nhất mọi nhóm đều có; nhóm cuối về thì chạy lại; mỗi cặp không chạy thừa | `[x]` `tests/test_positioning_analyst.py`, `tests/test_jobs.py` |
| 3-C25 | Thiếu OI 24 giờ trước, sót kỳ funding, chưa đủ 28 ngày, số quá 30 phút chưa về | Không có số nào, nêu lý do | `[x]` như trên, `PositionsCard.test.tsx` |
| 3-C26 | Thiếu vài giờ trong 28 ngày | Vẫn dùng được, gắn cờ, hạ `data_quality`; dưới 95 % thì không dùng | `[x]` như trên |
| 3-C27 | Job chạy đúng lúc số của nhóm khác đang ghi dở; sàn sửa số về sau | Tính lại tại giờ cũ ra đúng kết quả cũ | `[x]` như trên |
| 3-C28 | Đa số tài khoản luôn nghiêng một phía | So với 28 ngày của chính nó, không gọi là khác thường | `[x]` như trên |
| 3-C29 | Tiêu đề lạ, gần giống loại quen, dấu nháy cong, địa chỉ lạ hoặc thiếu | Thành "thông cáo khác", không đoán, không gọi là ít quan trọng | `[x]` `tests/test_news_analyst.py`, `FedNewsCard.test.tsx` |
| 3-C30 | Thông cáo lãi suất khẩn cấp, tiêu đề như thường lệ (như 3/2020) | Nhận đúng loại, ghi "ngoài lịch"; lúc hết giữ chặn trùng cổng chặn từng phút | `[x]` như trên |
| 3-C31 | Tin Fed chết, trang hỏng, chưa tải lần nào; lịch Fed chết | Tin chết: không có danh sách, không trông như "không có tin". Lịch chết: vẫn nêu tin, hạ `data_quality` | `[x]` như trên |
| 3-C32 | Job chạy ngay trước lần tải đầu tiên sau khi bật máy | Tự chạy lại khi vừa đọc được nguồn, không nằm ở "chưa biết" tới giờ sau | `[x]` như trên, `tests/test_event_log.py` |
| 3-C33 | Tiêu đề chứa câu lệnh hoặc chữ lạ | Kết quả phân tích không chứa chữ nào từ bên ngoài | `[x]` `tests/test_news_analyst.py` |
| 3-C34 | Fed sửa bài, lịch đổi, nguồn hỏng sau khi đã phân tích | Tính lại tại giờ cũ ra đúng kết quả cũ; nhãn cũ không đứng cạnh tiêu đề mới | `[x]` như trên, `tests/test_analysis_api.py` |

## Gate GĐ3

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật: các bản phân tích chạy ≥ 3 ngày, không có job `DEAD` chưa giải thích, `ct-replay` báo ĐẠT với số job tính lại > 0.
3. Gate GĐ0, GĐ1, GĐ2 đã đóng; người dùng xác nhận.

## Nhật ký

### 2026-12-23 — Kiểm POS-01 và NWS-01 tự chạy theo giờ

- Lượt 01:00 giờ VN (18:00 UTC) trên Docker dev: 6 job kỹ thuật, trạng thái, sự kiện, tin Fed xong sau 23 giây; 2 job vị thế xong sau 83 giây (chờ Binance chốt số). Cả 8 đều `HEALTHY`. `ct-replay` ĐẠT: 288 sự kiện, tính lại 54 job.

### 2026-12-23 — Bước 7: NWS-01, tin Fed

- **Cách làm:** luật cố định (DEC-29). Ý tưởng từ `gold_trading@72b7dd2` `analysts/news.py`, `ingestion/news_tags.py`; không chép code. Khác và lý do: [`09-tin-tuc.md`](../thiet-ke/09-tin-tuc.md).
- **Đo:** thông cáo sau họp lãi suất làm giá dao động gấp khoảng 3 lần giờ thường; biên bản họp, biên bản lãi suất chiết khấu, điều trần gần như giờ thường; phát biểu chỉ hơn khoảng 15 %. Chia phát biểu theo chủ đề không tách được gì nên không đưa vào.
- **Cổng chặn:** tách phần tính của DEC-26 thành hàm `policy_hold` để dùng chung; quy tắc không đổi. Lúc biết tin Fed nay ghi theo lúc tải **xong**.
- **DB:** migration 0011, bảng `source_checks` nhận thêm tin Fed.
- **Lỗi tìm thấy khi dựng Docker thật:** job chạy trước lần tải tin đầu tiên 0,3 giây, ra "chưa biết" và sẽ nằm như thế tới giờ sau. Thêm sự kiện `SOURCE_RECOVERED`; dựng lại thì tự thành `HEALTHY`.
- **Kiểm:** 1.315 bài thật từ 2016 khớp hoàn toàn cách tính độc lập. Đột biến backend 83/84 (cái còn lại không thể làm khác kết quả; lần đầu lọt 3, đã thêm test), giao diện 25/25. Xem trên bản chạy thử với tin thật và 5 bài dựng thêm: thẻ khớp cổng chặn đang chạy, khổ 375 px không tràn ngang.
- **Soát lại số đột biến:** DB test từng sập khi chạy 6–8 tiến trình cùng lúc, và lỗi kết nối bị tính nhầm là "bắt được". Chạy lại NWS-01, POS-01, EVT-01 với ít tiến trình hơn và tách riêng lỗi kết nối: 83/84, 76/76, 76/77, đúng như số đã ghi.

### 2026-12-23 — Bước 6: POS-01, vị thế thị trường

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `analysts/positioning.py`. Khác và lý do: [`08-vi-the.md`](../thiet-ke/08-vi-the.md).
- **Tải số liệu công khai của Binance để đo** (người dùng cho phép): 1.460 file ngày, chỉ ở thư mục tạm, không vào repo hay DB. Trùng số trong DB.
- **Đo:** không số nào báo trước được hướng giá ở cả hai cặp. Riêng "OI tăng trong khi giá giảm" thì 24 giờ sau dao động mạnh hơn mức đoán khoảng 20 % → cờ rủi ro `OI_UP_PRICE_DOWN`, chỉ hiển thị.
- **Bộ điều phối:** thêm `Handler.group` để nhiều loại số liệu nuôi một kết quả chỉ chạy một lần. Các bộ xử lý cũ không đổi hành vi.
- **Kiểm:** 6.728 thời điểm thật khớp hoàn toàn cách tính độc lập. Đột biến backend 76/76 (lần đầu lọt 8, đã thêm test), giao diện 26/26 (lần đầu lọt 2). Xem trên bản chạy thử với số thật và 3 cảnh dựng thêm (cảnh báo, thiếu số liệu, hết hạn), khổ 375 px không tràn ngang.
- **Docker dev:** hai job đầu (BTC, ETH, giờ 17:00 UTC) `HEALTHY`, đủ 672 giờ.

### 2026-12-23 — Kiểm EVT-01 trên Docker dev

- Nến 17:00 UTC: job `EVENT` tự chạy lúc 17:00:26, `HEALTHY`, có PCE và GDP lần 3 lúc 13:30 UTC 23/12. `ct-replay`: 42 job tính lại, ĐẠT. CI của `9675b73` xanh cả 4 job.

### 2026-12-22 — Bước 5: EVT-01, sự kiện kinh tế Mỹ

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `analysts/event.py`. Khác và lý do: [`07-su-kien.md`](../thiet-ke/07-su-kien.md).
- **Thêm bảng `source_checks`** (migration 0010): trạng thái nguồn lịch trước đây chỉ nằm trong bộ nhớ nên không tính lại được.
- **Lỗi có sẵn, tự tìm ra:** lịch ghi lúc biết theo lúc *bắt đầu* tải → giờ theo lúc tải xong. Không ảnh hưởng cổng chặn.
- **Đo trên ngày công bố thật:** giờ ra quyết định FOMC biên độ gấp 2,8 lần giờ thường (17 lần), PCE không trùng GDP 1,5–1,7 lần (11 lần), biên bản họp Fed gần như giờ thường. CPI, NFP mới có 2 lần, chưa kết luận được. Không đổi DEC-16, DEC-20.
- **Kiểm:** đột biến backend 76/77 (kiểu còn lại tương đương), giao diện 21/21. Xem trên bản chạy thử với lịch thật và 4 cảnh dựng thêm (đang trong khoảng chặn, nguồn chết, không có tin, hết hạn), khổ 375 px không tràn ngang.

### 2026-12-22 — Kiểm nến H4 đầu tiên với `technical-2`

- Nến 4 giờ đóng 12:00 UTC: kết quả cuối của BTC và ETH đều `HEALTHY`, H4 `as_of` 12:00 UTC, không có cờ `HIGHER_TF_UNKNOWN`.
- **Không chạy đúng giờ:** máy Mac gập nắp, ngủ từ 11:57 tới 12:08 UTC. Mở máy xong 46 giây thì nến được nạp bù và job chạy. Máy Windows chạy thật phải tắt chế độ ngủ (đã thêm vào `deploy/README.md` mục 1).

### 2026-12-22 — Bước 4: REG-01, trạng thái thị trường

- **Nguồn:** `gold_trading@72b7dd2` `analysts/regime.py`, hàm `adx` trong `analysts/indicators.py`. Khác và lý do: [`06-trang-thai-thi-truong.md`](../thiet-ke/06-trang-thai-thi-truong.md).
- **Đo trước khi đặt ngưỡng:** ADX ≥ 25 chiếm 50 % thời gian cả trên nến thật lẫn nến xáo trộn, và 24 giờ sau giá đi tiếp chỉ 50,0 % (BTC) / 47,2 % (ETH). Nhãn "có xu hướng" vì vậy chỉ tả quá khứ; thẻ ghi rõ điều này. Riêng biến động cao thì thường còn kéo dài.
- **Lỗi tự tìm ra trên kết quả thật đầu tiên:** `regime-1` ghi BTC "đi lên" khi +DI và −DI gần bằng nhau → `regime-2` chỉ nói hướng khi đủ rõ. Hai kết quả `regime-1` trong DB dev giữ nguyên, `ct-replay` bỏ qua.
- **Kiểm:** 10.850 cửa sổ thật khớp 100 % cách tính độc lập bằng pandas (nhãn, hướng, thời gian kéo dài, trạng thái trước). Đột biến backend 87/88 (kiểu còn lại tương đương), giao diện 25/25. Xem trên bản chạy thử 4 tình huống, khổ 375 px không tràn ngang.
- Tách khung thẻ chung `AnalysisCard.tsx` cho các bản phân tích sau.

### 2026-12-22 — Kiểm lại TEC-04 trên Docker dev

- Nến 10:00 UTC: job `TECHNICAL` tự chạy lúc 10:00:27, BTC và ETH `SUCCEEDED`, `HEALTHY`, không cờ. `ct-replay`: 6 job tính lại, ĐẠT.

### 2026-12-22 — Bước 3: TEC-04, xu hướng H4 và D1

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `analysts/technical_ext.py`. Khác: thiếu một khung lớn thì không nói "thuận" theo khung còn lại (bot vàng bỏ qua khung thiếu); phải có đúng nến vừa đóng, không cho trễ 30 phút; nến H4 / D1 về cũng làm chạy lại.
- Đổi thành `technical-2`: kết quả cũ giữ nguyên, `ct-replay` bỏ qua vì khác phiên bản.
- **Kiểm:** 1.580 thời điểm thật, xu hướng H4 / D1 khớp pandas 100 %, có đưa thêm nến tương lai vào để chắc nó bị bỏ. Đột biến 21/21 (lần đầu lọt 2, đã thêm test), giao diện 18/18. Xem trên bản chạy thử, cả khổ 375 px.
- **Docker dev:** bốn job đầu của `technical-2` xong, cả ba khung đều dùng được. Chưa gặp mốc nến H4 đóng khi bot đang chạy (mốc đầu tiên: 12:00 UTC).

### 2026-12-22 — Bước 2: ANA-02, thẻ Phân tích kỹ thuật

- `GET /api/analysis/technical?symbol=`: kết quả ghi sau cùng của đúng phiên bản đang chạy, trạng thái tính **tại lúc hỏi**. Đọc từ `job_log`, không thêm bảng.
- Thẻ ở trang Thị trường, đi theo cặp đang chọn, luôn là H1 dù biểu đồ xem khung khác. Không tô xanh / đỏ cho chiều giá, để không bị đọc thành lời khuyên mua / bán. Khoảng cách tới vùng giá tính từ **giá đóng của nến đã phân tích**, không phải giá đang chạy.
- Trang Bộ điều phối hiện tên việc bằng tiếng Việt.
- **Kiểm:** đột biến API 12/13 (kiểu còn lại tương đương: DB chỉ cho dòng `SUCCEEDED` có kết quả), giao diện 15/15. Xem trên bản chạy thử với 5 tình huống (kết quả thật, cờ cảnh báo, không có vùng, hết hạn, thiếu nến), khổ 375 px không tràn ngang.

### 2026-12-22 — Bước 1: ANA-01, TEC-01..03

- **Nguồn:** `gold_trading@72b7dd2` `analysts/indicators.py` (gần nguyên), `analysts/technical.py`, `market/quality.py`, `contracts/analyst.py` (viết lại). Khác: 24/7 nên thiếu một nến là chặn; đúng 500 nến; đổi `confidence` thành `data_quality`; nến cực đoan không bị loại; không thêm bảng.
- **Kiểm:** 2 năm nến thật × 2 cặp = 8.514 cửa sổ, chỉ báo khớp pandas; đỉnh/đáy không đổi khi thêm 50 nến tương lai. Đột biến 50 kiểu: lần đầu lọt 15 (một kiểu chỉ sửa chú thích), thêm test và một kết quả tham chiếu, giờ bắt hết.
- **Lỗi tự tìm ra:** NaN trong đặc trưng lặng lẽ thành `null` khi xuất JSON, nên lớp chặn của `job_log` không thấy → contract tự chặn.
- **Docker dev:** nâng cấp xong, hai job đầu (BTC, ETH) `SUCCEEDED`, `HEALTHY`, tính trên nến đóng 09:00 UTC.
