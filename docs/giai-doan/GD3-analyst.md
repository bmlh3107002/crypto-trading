# GĐ3 — Các bản phân tích (bản luật)

> Làm song song khi Gate GĐ0, GĐ1, GĐ2 còn chờ máy Windows (DEC-28). **Ba Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD3-ke-hoach.md`](../ke-hoach/GD3-ke-hoach.md).
> Mọi bản phân tích **chỉ mô tả dữ liệu đã biết**: không ra tín hiệu mua/bán, không đụng cổng chặn mở lệnh.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-28 | Bắt đầu GĐ3 khi GĐ0–GĐ2 còn chờ chạy trên máy Windows (người dùng 2026-12-22: *"đi tiếp phần sau, GĐ3"*). Gate GĐ3 chỉ đóng sau khi ba Gate trước đóng | Đã chốt |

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
| EVT-01 | Sự kiện: tin sắp ra, mức quan trọng | `[ ]` | Dùng lại lịch và cách xếp loại của DEC-20 |
| POS-01 | Vị thế: funding, open interest, long/short | `[ ]` | |
| NWS-01 | Tin tức | `[ ]` | Chọn cách làm và chi phí: hỏi người dùng |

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

## Gate GĐ3

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật: các bản phân tích chạy ≥ 3 ngày, không có job `DEAD` chưa giải thích, `ct-replay` báo ĐẠT với số job tính lại > 0.
3. Gate GĐ0, GĐ1, GĐ2 đã đóng; người dùng xác nhận.

## Nhật ký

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
