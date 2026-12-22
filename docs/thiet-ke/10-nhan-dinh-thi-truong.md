# Nhận định thị trường (GĐ4)

> Code: `backend/src/crypto_trading/fusion/market_view.py`, `contracts/market_view.py`, `storage/job_log.py::results`, `fusion/coverage.py`, `api/market_view.py`. Phiên bản `market-view-1`. Không có migration. Ý tưởng: `gold_trading@72b7dd2` `docs/thiet-ke/33-snapshot-fusion-marketview.md`, `intelligence/`; không chép code.

Gộp năm bản phân tích của GĐ3 thành **một** câu trả lời cho mỗi cặp: giá vừa qua thế nào, có rủi ro gì, dữ liệu có đủ để dùng không. Không có nhận định dùng được → **không có tín hiệu, không có lệnh mới** (bất biến của dự án; chỗ thực thi là GĐ5).

## Không nêu hướng nên đặt lệnh (DEC-31)

Bot vàng ghi nghiêng mua / nghiêng bán theo luật: xu hướng H1 cùng chiều trạng thái "có xu hướng", không sát ngưỡng, H4 và D1 không ngược. Luật này viết ra **trước** rồi mới đo trên nến thật, 20/02/2025 – 22/12/2026, 16.090 giờ mỗi cặp. Số là % giá đi theo hướng luật nói, đã trừ mức tăng giảm chung, **chưa trừ phí**; ngoặc vuông là khoảng tin cậy 95 % (lấy mẫu lại theo khối 7 ngày).

| Luật | Cặp | Sau 24 giờ | Đi đúng hướng | Sau 72 giờ |
| --- | --- | --- | --- | --- |
| Gộp như bot vàng (có hướng 24 % số giờ) | BTC | +0,10 [−0,18; +0,40] | 49 % | +0,32 [−0,45; +1,06] |
| | ETH | +0,13 [−0,36; +0,57] | 48 % | +0,33 [−0,90; +1,55] |
| Gộp, H4 và D1 phải cùng chiều (13–14 %) | BTC | +0,19 [−0,26; +0,66] | 49 % | +0,44 [−0,61; +1,50] |
| | ETH | +0,46 [−0,24; +1,04] | 50 % | +0,73 [−1,03; +2,35] |
| Xu hướng H1 riêng | BTC / ETH | +0,02 / +0,01 | 47 % / 47 % | +0,05 / +0,05 |
| Xu hướng H4 riêng | BTC / ETH | +0,11 / +0,07 | 49 % / 48 % | +0,34 / +0,33 |
| Xu hướng D1 riêng | BTC / ETH | +0,09 / +0,22 | 50 % / 52 % | +0,27 / +0,66 |

**Không khoảng nào tách khỏi số 0.** Riêng phí vào ra đã cỡ 0,1 %. Đây không phải bằng chứng là theo xu hướng vô ích, chỉ là chưa có bằng chứng nó có ích. Người dùng chọn: nhận định chỉ mô tả; hướng lệnh do chiến lược GĐ5 đề xuất và phải qua backtest GĐ6. Contract không có trường mua / bán, xác suất hay độ tin cậy; test khóa danh sách trường.

> GĐ6 lưu ý: bảng trên **đã nhìn vào** dữ liệu tới 12/2026. Chiến lược nào chọn vì bảng này phải được đánh giá trên dữ liệu khác.

## Bắt buộc và tùy chọn (DEC-32)

| Bản phân tích | Vai trò | Thiếu, cũ, hỏng hoặc hết hạn |
| --- | --- | --- |
| Kỹ thuật, trạng thái, sự kiện | bắt buộc | không có nhận định, lý do `<LOẠI>:<trạng thái>` |
| Vị thế, tin Fed | tùy chọn | vẫn có nhận định, cờ `<LOẠI>:<trạng thái>`, `data_quality` không quá 0,5 |

- **Kỹ thuật và trạng thái phải nói về cùng một nến**, không thì `BARS_DIFFER`. Hai job cách nhau dưới 1 giây nên chuyện này chỉ thoáng qua đầu giờ.
- **Không quay về kết quả cũ hơn.** Kết quả mới nhất hỏng thì là hỏng, dù kết quả trước đó còn hạn.
- `data_quality` = **thấp nhất** trong các bản đã dùng, không lấy trung bình. Chỉ nói dữ liệu đầu vào, không phải xác suất.
- `risk_flags` = gộp cờ của các bản đã dùng. Nhận định không dùng được **không mang cờ nào**: danh sách rủi ro lúc thiếu dữ liệu dễ bị đọc thành "chỉ có chừng này rủi ro".
- Hết hạn cùng bản **đã dùng** hết hạn sớm nhất.
- Kết quả sai cặp, sai phiên bản hoặc có giờ ở tương lai là lỗi code → ném lỗi, không lặng lẽ bỏ qua.

## Hàm thuần của `job_log`, không có bảng riêng

`view_at(cặp, lúc)` đọc kết quả ghi sau cùng tính tới lúc đó rồi gộp. `job_log` chỉ thêm và có giờ ghi, nên hỏi lại lúc cũ ra đúng nhận định cũ. Khác bot vàng (ba bảng, có bước vô hiệu hóa): không có bản lưu thì không có bản cũ nào còn "sống" khi nguồn vừa chết.

- `view_id` băm từ phiên bản, cặp, mã job và trạng thái của từng đầu vào: cùng đầu vào → cùng mã.
- GĐ5: quyết định nào dùng nhận định thì **lưu nguyên nhận định đó** cùng quyết định, và kiểm lại `usable_at` ngay lúc dùng.
- Giờ ghi (`at`) được đặt trước khi dòng vào DB vài mili giây. Job chạy tuần tự trong một luồng nên job đọc luôn đủ; trang web hỏi đúng khoảnh khắc đó có thể thấy bản mới chậm một nhịp.

## Quan hệ với cổng chặn

Nhận định **không** chép lệnh cấm của cổng chặn và không thay cổng chặn. Bản sự kiện chạy mỗi giờ một lần, nên lịch đổi giữa giờ thì cờ `EVENT_WINDOW` tới giờ sau mới đúng; cổng chặn đọc lịch trực tiếp nên đúng ngay. GĐ5 phải hỏi cả hai.

## Lệnh kiểm `ct-views`

`docker exec ct-backend ct-views [--hours N]`, mặc định 72 giờ. Chỉ đọc. Nêu tỉ lệ thời gian có nhận định, và từng khoảng không có nhận định từ **5 phút** trở lên kèm lý do. Chạy bình thường thì không có khoảng nào: job đầu giờ xong trong khoảng nửa phút, còn kết quả giờ trước vẫn còn hạn 2 phút.

Mã thoát: 0 = ĐẠT · 1 = có khoảng trống · 2 = chưa đủ giờ hoặc không kiểm được. Chỉ xét kết quả của phiên bản đang chạy, nên sau khi tăng `VERSION` của một bản bắt buộc thì phải tính giờ lại từ đầu.

## Giới hạn

- Nguồn lịch chết rồi sống lại giữa giờ: nhận định chờ tới giờ sau mới dùng được lại. Cũng gặp khi cài lần đầu hoặc máy tắt quá 26 giờ (lịch quá hạn). Hướng an toàn, giữ nguyên.
- Mức 0,5 khi thiếu bản tùy chọn là quy ước, chưa đo.
