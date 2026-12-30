# GĐ6 — Kiểm trên dữ liệu quá khứ

> Mở sớm, **trước** GĐ5 bước 5–6 (DEC-45), chỉ để biết chiến lược v1 có đáng làm tiếp không. Năm Gate GĐ0–GĐ4 vẫn mở. Thiết kế và kết quả: [`../thiet-ke/13-kiem-chien-luoc.md`](../thiet-ke/13-kiem-chien-luoc.md).

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-44 | Năm điều kiện đạt (chốt ở GĐ5) | Đã chốt |
| DEC-45 | Kiểm luật v1 trước khi làm sổ rủi ro và cổng duyệt. Lý do: luật hỏng thì biết sớm; phần kiểm dùng lại được cho chiến lược khác. Tải dữ liệu từ data.binance.vision về thư mục tạm, không vào repo (người dùng 2026-12-23: *"Cho tải và kiểm"*) | Đã chốt |
| DEC-51 | Chọn ý A (thu funding hai chân), làm **bước 1** trước: phép tính loại nhanh trên funding của các đồng có cả Spot và Futures (người dùng 2026-12-23: *"Làm bước 1"*). DEC-01, 02, 09, 25 **chưa đổi** | Đã chốt |
| DEC-52 | Luật và bốn điều kiện đạt của bước 1; mức tin cậy 99 %, tối đa năm lần thử trên dữ liệu 2020 – 11/2026 (người dùng 2026-12-23: *"duyệt luật bước 1"*) | Đã chốt |
| DEC-65 | Luật `delist-1` (bán đồng vừa bị báo gỡ) và danh sách 68 lệnh khóa trước khi xem giá (người dùng 2026-12-23: *"Duyệt luật"*) | Đã chốt |
| DEC-66 | Bảy điều kiện đạt của `delist-1`, gồm mức 5 %/năm trên vốn cho 2025 – 11/2026; là lần thử thứ ba trên năm. Cho tải khoảng 21.000 file, gần 100 MB từ data.binance.vision sau khi khóa code | Đã chốt |
| DEC-67 | Bỏ luật "nguồn lãi phải khác hẳn v1" **cho riêng ý F** (theo xu hướng trên 20 đồng). Trượt thì bỏ hẳn họ xu hướng (người dùng 2026-12-23: *"Bỏ luật, viết ý F"*) | Đã chốt |
| DEC-68 | Luật `trend-1` (theo xu hướng trên 20 đồng lớn) và danh sách 616 hợp đồng khóa trước khi chạy; giữ trần rủi ro 2 % vốn (người dùng 2026-12-23: *"Duyệt luật ý F"*) | Đã chốt |
| DEC-69 | Tám điều kiện đạt của `trend-1`, gồm mức 5 %/năm trên vốn cho 4/2025 – 11/2026; là lần thử thứ tư; trượt thì bỏ hẳn họ xu hướng | Đã chốt |
| DEC-70 | **Dừng tìm chiến lược tự động**, giữ lại lần thử thứ năm (người dùng 2026-12-23: *"Dừng tìm chiến lược tự động, giữ lại lượt thử thứ 5"*). Lý do: bốn lần thử đều không đạt. Không chỉnh số chạy lại bốn chiến lược cũ. Muốn dùng lần thứ năm phải có quyết định mới của người dùng | Đã chốt |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| BTE-01 | Đọc nến 1 phút, funding từ kho Binance; ghép H4 | `[x]` | `backtest/data.py` |
| BTE-02 | Chạy lệnh trên nến 1 phút: vào, dời SL, ra, phí, funding, cổng chặn | `[x]` | `backtest/engine.py` |
| BTE-03 | Thống kê, vốn, năm điều kiện | `[x]` | `backtest/stats.py` |
| BTE-04 | Lệnh `ct-backtest`, chạy chính thức một lần | `[x]` | `backtest/run.py`; kết quả ở `docs/ket-qua/breakout-1/` |
| BTE-05 | DB backtest riêng; xem lại các ngưỡng cổng chặn (DEC-16, 24, 26, 27) | `[x]` | Đã đo DEC-16, 26 ([01](../thiet-ke/01-chan-lenh-theo-tin.md) mục "Đo lại trên giá thật"); DEC-24 đã bỏ (DEC-53). DB riêng: không cần, các bài kiểm đọc thẳng file nến. Họp báo Fed đổi thành 60 phút (DEC-93). DEC-27 xem lại bằng số đo sống 30/12, giữ nguyên |
| BTE-06 | Ý tưởng v2, người dùng chọn | `[x]` | [`../thiet-ke/15-y-tuong-v2.md`](../thiet-ke/15-y-tuong-v2.md); chọn bước 1 của ý A |
| BTE-07 | Thu funding, bước 1: luật, code, chạy chính thức một lần | `[x]` | **Không đạt, bỏ.** Luật và kết quả [`../thiet-ke/16-thu-funding-buoc-1.md`](../thiet-ke/16-thu-funding-buoc-1.md). `backtest/carry.py`, `ct-carry`, `scripts/fetch_funding.py`, `scripts/check_carry.py`; số đầy đủ ở `docs/ket-qua/carry-1/` |
| BTE-08 | Ý tưởng v3, người dùng chọn | `[x]` | [`../thiet-ke/19-y-tuong-v3.md`](../thiet-ke/19-y-tuong-v3.md); chọn ý G, qua [bước khả thi](../thiet-ke/20-kiem-kha-thi-bao-go.md) |
| BTE-09 | Chiến lược `delist-1`: luật, code, chạy chính thức một lần | `[x]` | **Không đạt, bỏ.** Luật và kết quả: [`../thiet-ke/21-ban-dong-bi-bao-go.md`](../thiet-ke/21-ban-dong-bi-bao-go.md). `backtest/delist.py`, `ct-delist`, `scripts/fetch_delist.py`, `scripts/check_delist.py`. Số đầy đủ ở `docs/ket-qua/delist-1/` |
| BTE-10 | Chiến lược `trend-1`: luật, code, chạy chính thức một lần | `[x]` | **Không đạt, bỏ hẳn họ xu hướng.** Luật và kết quả: [`../thiet-ke/22-xu-huong-20-dong.md`](../thiet-ke/22-xu-huong-20-dong.md). `backtest/trend.py`, `ct-trend`, `scripts/fetch_trend.py`, `scripts/check_trend.py`. Số đầy đủ ở `docs/ket-qua/trend-1/` |

## Case

C01–C16 ở `tests/test_backtest.py`; C17–C24 ở `tests/test_carry.py`; C25–C34 ở `tests/test_delist.py`.

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 6-C01 | Thiếu phút, phút không giao dịch | Để thiếu; không nội suy, không vào lệnh | `[x]` |
| 6-C02 | Dòng trùng, sai giờ, giá vô lý, `nan`; thiếu file; file hỏng; nến và funding không cùng đoạn | Dừng | `[x]` |
| 6-C03 | Lệnh mua / bán chạm SL | Khớp số tính tay, đủ phí và trượt giá | `[x]` |
| 6-C04 | Giá nhảy qua SL | Khớp ở giá mở, xấu hơn SL | `[x]` |
| 6-C05 | Chạm SL ngay phút vào | Tính là lỗ | `[x]` |
| 6-C06 | Dời SL; SL mới đã bị giá vượt | Hiệu lực sau 1 phút; đóng theo giá thị trường | `[x]` |
| 6-C07 | Thiếu nến H4 khi đang giữ | Giữ SL cũ | `[x]` |
| 6-C08 | Funding dương, âm, cả hai chiều | Trả / nhận đúng kỳ đang giữ | `[x]` |
| 6-C09 | Giá quay vào, chạy quá xa, không có giá | Chờ, xét lại từng phút | `[x]` |
| 6-C10 | Hết 60 phút | Bỏ tín hiệu | `[x]` |
| 6-C11 | Funding cao; chưa biết funding kỳ này | Không vào; không dùng số của tương lai | `[x]` |
| 6-C12 | Giá chạy mạnh | Chờ tới khi yên 30 phút | `[x]` |
| 6-C13 | Hai cặp cùng có tín hiệu | Chọn ETH | `[x]` |
| 6-C14 | Có tín hiệu khi đang giữ lệnh | Bỏ hẳn | `[x]` |
| 6-C15 | Đổi giá sau lúc ra lệnh | Kết quả lệnh không đổi | `[x]` |
| 6-C16 | Từng điều kiện đạt hỏng một mình | Cả bài kiểm không đạt | `[x]` |
| 6-C17 | Đồng thu funding mỗi 1, 2, 4, 8 giờ; đổi chu kỳ giữa chừng | Cùng một mức trung bình mỗi 8 giờ | `[x]` |
| 6-C18 | Funding đứt quá 8 giờ | Không vào cho tới khi đủ 3 ngày liền; đang giữ thì đóng | `[x]` |
| 6-C19 | Hợp đồng hoặc cặp Spot ngừng lúc đang giữ | Đóng, vẫn trả đủ phí | `[x]` |
| 6-C20 | Hơn 5 đồng cùng đủ điều kiện | Lấy 5 đồng cao nhất, không đổi đồng đang giữ | `[x]` |
| 6-C21 | Đổi funding sau lúc quyết định | Quyết định trước đó không đổi | `[x]` |
| 6-C22 | Funding giả luôn thấp; luôn cao; chỉ đạt với phí 0,38 % | Không đạt; đạt; không đạt, ghi là sát ngưỡng | `[x]` |
| 6-C23 | Trùng giờ, lệch giờ, số lạ, thiếu hoặc thừa file | Lấy số thấp, bỏ và đếm, dừng | `[x]` |
| 6-C24 | Kết quả bị sửa một dòng | Chương trình đối chiếu báo không khớp | `[x]` |
| 6-C25 | Bán: vào, ra theo hợp đồng, theo Spot, chạm SL, giá nhảy qua SL | Khớp số tính tay; chạm SL thì cả đợt lỗ đúng 2 % vốn | `[x]` |
| 6-C26 | Phải trả funding; được nhận; trả rồi nhận lại; một kỳ quá lớn | SL siết ngay; không nới; giữ mức đã siết; đóng lệnh | `[x]` |
| 6-C27 | Nến đứng yên sau khi hợp đồng đóng; không có giao dịch lúc vào hoặc ra | Không khớp; chờ tối đa 60 phút rồi ghi là không tính được | `[x]` |
| 6-C28 | Mất nến quá 60 phút; mất kỳ funding khi đang giữ | Không tính lệnh đó, ghi lại lý do | `[x]` |
| 6-C29 | SL và giờ ra cùng một phút | Chỉ xét giá mở của phút đó | `[x]` |
| 6-C30 | Đổi giá, funding sau lúc ra; đổi giá trị giao dịch từ ngày báo trở đi | Kết quả và nhóm so sánh không đổi | `[x]` |
| 6-C31 | Đồng so sánh vừa bị báo gỡ, thiếu ngày giao dịch, không có Spot, thiếu file | Không chọn, hoặc bỏ riêng đồng đó | `[x]` |
| 6-C32 | Từng điều kiện trong bảy điều kiện hỏng một mình | Cả bài kiểm không đạt | `[x]` |
| 6-C33 | Danh sách sai giờ, trùng, hai đợt chồng nhau, khác bản đã khóa; thừa hoặc thiếu file | Dừng | `[x]` |
| 6-C34 | Giá giả không có xu hướng; giảm mạnh và đều; kết quả bị sửa một dòng | Không đạt; đạt; chương trình đối chiếu báo lệch | `[x]` |
| 6-C35 | Chín khung, mức chặn chỉ dời theo hướng có lợi, chạm đúng mức chặn, giá đứng yên | Đúng số tính tay | `[x]` |
| 6-C36 | Cỡ vị thế, trần 2 %, ngưỡng 20 %, SL hai chiều, funding hai chiều và ngày chạm SL, đổi chiều | Đúng số tính tay | `[x]` |
| 6-C37 | Hợp đồng đóng giữa tháng, đóng đúng cuối tháng, tên dùng lại, mất nến, mất funding, chưa đủ một năm | Đóng ở nến cuối; không chọn; tính lại từ đầu; bỏ và có đếm | `[x]` |
| 6-C38 | Đổi mọi giá từ một ngày trở đi | Các ngày trước đó không đổi | `[x]` |
| 6-C39 | Từng điều kiện trong tám điều kiện hỏng một mình; có số không hợp lệ | Không đạt; dừng | `[x]` |
| 6-C40 | Giá giả không có xu hướng; có xu hướng mạnh; kết quả bị sửa một số | Không đạt; đạt; chương trình đối chiếu báo lệch | `[x]` |
| 6-C41 | Thư mục thừa hoặc thiếu file, danh sách khác bản khóa, thư mục kết quả đã có | Dừng | `[x]` |

## Nhật ký

### 2026-12-25 — BTE-05: đo lại ngưỡng chặn quanh giờ ra tin

- Đo độ rộng giá BTC, ETH quanh 430 lần ra tin và 123 thông cáo Fed ngoài lịch, từ 02/2020 tới 11/2026. Không tính lãi lỗ chiến lược nào, **không dùng lượt thử thứ năm**.
- **Kết quả:** 15 / 15 phút (tin mạnh) và 5 / 10 phút (tin vừa) hợp lý, giữ nguyên. Họp báo Fed thì giá còn rộng 2–3 lần bình thường trong khoảng một tiếng, nên 15 phút là ngắn. Đề xuất 60 phút; người dùng duyệt sáng 25/12 (*"Duyệt 60 phút"*, **DEC-93**), đã code, xem nhật ký GĐ2.
- **Kiểm:** đọc thẳng file nén của Binance, tính tay hai lần (CPI 10/11/2026 rộng 1,936 % so với 0,23–0,32 % các tuần trước), khớp hình dạng trong bảng. Tách đôi dữ liệu Fed, hai nửa giống nhau.

### 2026-12-23 — Dừng tìm chiến lược tự động (DEC-70)

- Đã dùng 4 / 5 lần thử, không chiến lược nào đạt. Lần thứ năm giữ lại, chưa dùng.
- Hướng tiếp theo người dùng chọn: bot canh lệnh tự đánh. Kế hoạch chờ duyệt: [`../ke-hoach/canh-lenh-ke-hoach.md`](../ke-hoach/canh-lenh-ke-hoach.md).
- BTE-05 và Gate GĐ6 vẫn mở. *(BTE-05 xong ngày 30/12, khi có số đo sống cho DEC-27.)*

### 2026-12-23 — Chạy chính thức `trend-1`: KHÔNG ĐẠT

- Chạy một lần trên code `8a96841` (CI xanh 4 phần). Lãi 0,4 %/năm trên vốn, trượt sáu trong tám điều kiện. Chương trình viết riêng khớp hoàn toàn.
- **Đã dùng 4 / 5 lần thử. Bỏ hẳn họ xu hướng** (DEC-67, DEC-69).
- **Bài học về dữ liệu:** kho Binance thiếu nến 26–28/02 và 01–02/04/2022 ở gần 50 hợp đồng. Quy ước tính lại tuổi khi mất nến làm 7,4 % tháng-đồng bị thay mà không được đếm. Đã đo: kết luận không đổi. Lần sau phải kiểm quãng thiếu trên **toàn bộ** hợp đồng trước khi khóa quy ước; lần này mới kiểm trên phần đã tải.

### 2026-12-23 — Code `trend-1`, khóa trước khi chạy

- **Người dùng duyệt luật** (DEC-68, DEC-69), không đổi số nào. Các chỗ luật chưa nói rõ được ghi ở mục "Quy ước chi tiết" của tài liệu 22 trước khi tính lời lỗ.
- Trước khi viết code chỉ đọc ngày và cờ có giao dịch của nến đã tải ở lần ba, không đọc giá: thấy hai đồng mất nến giữa chừng (TLM 29 ngày, MDT 8 ngày) và năm tên hợp đồng có từ 294 tới 848 ngày không giao dịch rồi chạy lại, nên luật một năm tuổi phải tính lại từ đầu.
- 59 test. Thử làm hỏng code ở 152 chỗ: test bắt được 151, chỗ còn lại không làm đổi kết quả. Chương trình viết riêng khớp cả 15 kho dữ liệu giả ngẫu nhiên.

### 2026-12-23 — Viết luật `trend-1` (ý F), chờ duyệt

- Người dùng: *"Bỏ luật, viết ý F"* (DEC-67). Bộ số lấy nguyên từ bản gốc bài Zarattini và cộng sự; khóa danh sách 616 hợp đồng: `docs/ket-qua/trend-1/hop-dong.csv`.
- **Đọc bản gốc thấy khác tài liệu 19:** bản mua lẫn bán chỉ có Sharpe 1,24 (1,57 là bản chỉ mua), và bài không tính funding.
- Giữ trần rủi ro 2 % của DEC-36, nên lãi kỳ vọng chỉ khoảng 7 %/năm nếu bài báo đúng.
- Mô phỏng số giả: nếu bài báo đúng thì cơ hội qua hai điều kiện chính khoảng một nửa. Vốn từ 3.000 USDT mới bám sát luật.

### 2026-12-23 — Chạy chính thức `delist-1`: KHÔNG ĐẠT

- **68 lệnh, 26 đợt, trung bình +1,8 % mỗi đợt, cận dưới 99 % là −12,3 %.** Riêng 2025 – 11/2026 chỉ 1,1 %/năm trên vốn, cần 5 %. Trượt bốn trong bảy điều kiện (2, 3, 4, 5). Bỏ ý G.
- 62 % số lệnh có lãi, nhưng 18 lệnh chạm SL ăn mất khoảng ba phần tư phần lãi. Mức rủi ro giữ đúng: đợt nặng nhất lỗ 2,0 % vốn.
- Chương trình đối chiếu trùng cả 68 lệnh và 680 lệnh so sánh. Chạy đúng một lần, không đổi gì sau khi có giá.
- Đã dùng **ba trong tối đa năm lần thử** trên dữ liệu 2020 – 11/2026.

### 2026-12-23 — Code `delist-1`, khóa trước khi tải giá

- **Người dùng duyệt luật** (DEC-65, DEC-66), không đổi số nào. Các chỗ luật chưa nói rõ được chốt trước khi tải: mục "Quy ước chi tiết" trong file luật.
- Khóa thêm lịch báo gỡ `docs/ket-qua/delist-1/bao-go.csv` (161 dòng) để loại đồng vừa bị báo gỡ khỏi nhóm so sánh. `ct-delist` từ chối chạy nếu hai bảng khác bản đã khóa.
- **Đối chiếu:** chương trình viết riêng khớp cả 4.200 tình huống **giả** (mất nến, nến đứng yên, funding rất lớn) và ba lượt chạy trọn đường từ tải tới kết quả.
- **Đột biến:** 114/114. Lần đầu 14 chỗ sống → thêm test cho từng chỗ.

### 2026-12-23 — Viết luật `delist-1` (ý G), chờ duyệt

- Người dùng: *"Viết luật ý G"*. Khóa danh sách 68 lệnh, 26 đợt trước khi tải giá: `docs/ket-qua/delist-1/su-kien.csv`.
- Bảy điều kiện đạt. Mô phỏng trên số giả: không có lãi thì gần như không đạt nhầm; lãi thật khoảng 15–20 % mỗi đợt thì thường nhận ra.

### 2026-12-23 — Kiểm khả thi ý G (bán đồng vừa bị báo gỡ): qua mốc

- Cách đếm khóa ở commit `6a2de90` trước khi đọc nội dung thông báo. **Không xem giá, không tốn lượt thử.**
- 71 hợp đồng còn mở từ 24 giờ sau khi báo (mốc 60), 65 khớp cả hai nguồn; thường còn khoảng 6 ngày, sàn chỉ cấm mở mới 30 phút cuối.
- Nhưng chỉ có 26 ngày báo khác nhau, và hợp đồng đóng trước Spot. Lãi thật phải rất lớn mới chứng minh được.

### 2026-12-23 — Bản nháp ý tưởng v3, chờ người dùng chọn

- **Chưa có code, chưa tính lời lỗ.** Đọc nghiên cứu bên ngoài, đếm số lần niêm yết từ danh mục kho, đo riêng khoản funding bên bán phải trả sau niêm yết (dữ liệu đã tải ở lần thử 2).
- **Bán đồng mới lên sàn:** giá giảm thật, nhưng funding bên bán phải trả tăng từ gần 0 (2024) lên trung bình 4,8 % mỗi 30 ngày (2025). Không khuyên thử.
- **Bán đồng vừa bị báo gỡ:** khuyên làm bước kiểm khả thi trước (hợp đồng còn mở bao lâu sau khi báo), không tính lời lỗ nên không tốn lượt thử.
- **Theo xu hướng trên nhiều đồng** có bằng chứng mạnh nhất nhưng cùng họ với v1. Chỉ thử nếu người dùng bỏ luật "nguồn lãi khác hẳn".

### 2026-12-23 — Chạy chính thức bước 1 của ý A: KHÔNG ĐẠT

- **3,9 %/năm** trên toàn bộ vốn (2022 – 11/2026, sau phí 0,70 %), cần 8 %. Trượt ba trong bốn điều kiện; với phí 0,38 % vẫn trượt hai. Bỏ ý A, không sang bước 2.
- Chương trình đối chiếu trùng cả 288 lần mở. Chạy đúng một lần, không đổi code hay luật sau khi có dữ liệu.
- Đã dùng **hai trong tối đa năm lần thử** trên dữ liệu 2020 – 11/2026.

### 2026-12-23 — Code bước 1 của ý A, khóa trước khi tải dữ liệu

- **Người dùng duyệt luật** (DEC-52), không đổi số nào. Các chỗ luật chưa nói rõ được chốt trước khi tải: mục "Quy ước chi tiết" trong file luật.
- **Đối chiếu:** chương trình viết riêng ra trùng cả 866 lần mở và mọi con số trên 16.600 file **giả** cỡ dữ liệu thật.
- **Đột biến:** 53/54; cái còn lại không đổi kết quả nào (mở ở lần xét cuối thì không bao giờ thành vị thế). Lần đầu 3 sống → thêm test khoảng cách đúng 9 giờ và danh mục nhiều trang.

### 2026-12-23 — Luật bước 1 của ý A, chờ duyệt

- Viết trước khi tải và xem funding của các đồng. Danh mục kho: 482 đồng có cả Spot và Futures, 18.050 file, 18 MB.
- **Thấy khi viết luật:** cổng chặn DEC-25 cấm mở lệnh khi funding từ 0,03 %, trong khi ý A chỉ mở đúng lúc đó. Bước 1 chưa đụng tới; đi tiếp thì phải xét lại.

### 2026-12-23 — Bản nháp ba ý tưởng v2, chờ người dùng chọn

- **Chưa có code, chưa tính lời lỗ.** Chỉ đếm số lần xảy ra, chi phí, dung lượng, và đọc nghiên cứu bên ngoài. Không tải file dữ liệu nào.
- **Giữ khung BTC + ETH, chỉ Futures thì không ý nào đáng thử.** Mở thêm giao ngay và nhiều đồng thì khuyên thu funding hai chân, bắt đầu bằng một phép tính loại nhanh trên 23 MB.
- **Đo lại funding hai năm qua** (2.127 kỳ mỗi cặp, tới 30/11/2026): không kỳ nào vượt 0,01 %, nên thu funding chỉ trên BTC và ETH sẽ không có lệnh nào.
- **Đề xuất cho lần thử thứ hai:** mức tin cậy 99 %, tối đa năm lần thử trên dữ liệu này. Chưa chốt.

### 2026-12-23 — Chạy chính thức: chiến lược v1 KHÔNG ĐẠT

- **538 lệnh, trung bình +0,069 R, khoảng 95 % −0,089 … +0,228.** Vướng điều kiện 2 (lãi rõ ràng); bốn điều kiện kia đạt.
- Bỏ 3 lệnh tốt nhất là lỗ; không hơn vào lệnh ngẫu nhiên cùng cách ra.
- Theo DEC-44 thì bỏ v1. Thẻ ở Tổng quan đổi thành "đã kiểm, không đạt".
- Chương trình viết riêng khớp 538/538 lệnh.

### 2026-12-23 — Viết code kiểm, trước khi tải dữ liệu

- Quy ước tính ghi ở thiết kế và commit trước khi tải đoạn A, B.
- Không chép code từ bot vàng: bên đó chạy theo nến M15 và lot MT5.
