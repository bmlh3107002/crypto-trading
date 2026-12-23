# Thu funding hai chân: bước 1, phép tính loại nhanh

> **Người dùng duyệt 2026-12-23** (DEC-52), giữ nguyên mọi con số. Viết **trước** khi tải và xem funding của các đồng. Ý tưởng, nguồn lãi, điểm yếu: [`15-y-tuong-v2.md`](15-y-tuong-v2.md), ý A.
> Trình tự: duyệt → viết code và test bằng dữ liệu giả → commit để khóa → tải dữ liệu → chạy chính thức **một lần**.

## Kết quả chính thức: KHÔNG ĐẠT, bỏ ý A

Chạy một lần ngày 2026-12-23, code khóa ở commit `db8c38a`, trước khi tải dữ liệu. Số đầy đủ: [`../ket-qua/carry-1/`](../ket-qua/carry-1/).

| | Cần | Phí 0,70 % (dùng để xét) | Phí 0,38 % (chỉ để đọc) |
| --- | --- | --- | --- |
| 1. 2022 – 11/2026 | ≥ 8 %/năm | **3,9 %** ✗ | 5,7 % ✗ |
| 2. 2025 – 11/2026 | ≥ 5 %/năm | **3,7 %** ✗ | 7,1 % ✓ |
| 3. Cận dưới 99 % | > 0 | 1,4 % ✓ | 2,9 % ✓ |
| 4. Bỏ đồng tốt nhất và 1 % lần mở tốt nhất | ≥ 5 %/năm | **2,3 %** ✗ | 4,0 % ✗ |

- **Kết luận chắc, không phải sát ngưỡng:** với phí 0,38 % vẫn trượt điều kiện 1 và 4. Coi phí bằng 0 thì cũng chỉ được khoảng 7,7 %/năm, chưa tới 8 %.
- **Tiền funding có lớn hơn phí, nhưng quá mỏng:** khoảng 99 % nằm trên 0, song chỉ cỡ lãi gửi USDC, đổi lại phải chịu rủi ro sàn, ADL và đồng nhỏ bị gỡ. Con số này còn chưa tính chênh giá giữa hai chân.
- **Vì sao mỏng:** hơn nửa số vốn (56 %) nằm chờ, và **57 % số lần mở bị lỗ** vì funding tắt trước khi hòa phí. Một nửa số lần giữ không quá 6 ngày, trong khi cần khoảng 8 ngày để hòa phí ở mức 0,03 %.
- **Tiền kiếm được phần lớn đã thuộc quá khứ:** 2020: 16 %, 2021: 27 %, 2022: −0,2 %, 2023: 3,8 %, 2024: 8,5 %, 2025: 5,0 %, 2026 (11 tháng): 2,4 %.
- **Gần hai phần ba phần lãi (2,5 trên 3,9 điểm) đến từ các đồng về sau bị gỡ khỏi Futures**, là nơi khó giao dịch thật nhất.
- **Các số lân cận cũng không cứu được:** cả tám biến thể đều dưới 5,2 %/năm. Không biến thể nào được dùng để chọn lại số.
- **Đã kiểm:** chương trình viết riêng ra trùng cả 288 lần mở và mọi con số. Dữ liệu 481 đồng, 18.036 file, đúng mã SHA-256, không có dòng lạ. Trong 27 lần đóng vì funding đứt, 26 lần là hợp đồng ngừng hẳn; nối liền mọi chỗ đứt trong kho thì kết quả không đổi.

Danh mục có 481 đồng chứ không phải 482: MONUSDT không có tháng Spot nào nên không bao giờ được mở.

## Bước này trả lời câu gì

Mua đồng coin ở Spot và bán đúng lượng đó ở Futures lúc funding cao, thì **tiền funding thu được có đủ bù phí và đáng công không?**

- **Không đạt → bỏ ý A.** Không chỉnh số chạy lại.
- **Đạt → mới được viết luật cho bước 2**, chưa phải là có lãi. Bước 1 chưa tính chênh giá giữa hai chân, khối lượng giao dịch, chân bán bị thanh lý hay bị sàn tự đóng (ADL).

Đây là **lần thử thứ hai** trên dữ liệu 2020 – 11/2026. Bước 1 và bước 2 tính chung là một lần.

## Luật

Mọi quyết định ở 00:00, 08:00, 16:00 UTC, là lúc mọi đồng đều vừa thu funding. Chỉ dùng funding đã thu tới lúc đó.

| | |
| --- | --- |
| **Đồng được xét** | Có hợp đồng vĩnh cửu USDT và cặp Spot USDT trong tháng đó, kể cả đồng nay đã bị gỡ. Tên có tiền tố 1000 (như 1000PEPE) ghép với đồng gốc |
| **Funding 3 ngày** | Tổng funding 72 giờ gần nhất chia 9, tức mức trung bình mỗi 8 giờ; đúng cho cả đồng thu mỗi 1, 2, 4 giờ. Có chỗ cách nhau quá 8 giờ → chưa đủ dữ liệu, không vào |
| **Mở** | Funding 3 ngày từ **0,03 %** |
| **Đóng** | Funding 3 ngày dưới **0,01 %**; hoặc hợp đồng hay cặp Spot ngừng; hoặc dữ liệu đứt |
| **Số đồng một lúc** | Tối đa **5**. Nhiều hơn thì chọn funding 3 ngày cao nhất. Đang giữ thì không đổi sang đồng khác |
| **Vốn** | Mỗi đồng 1/5 vốn: 2/3 mua Spot, 1/3 ký quỹ cho chân bán x2. Không cộng lãi vào vốn. Tiền nằm chờ tính lãi 0 |
| **Thu nhập** | Funding từ kỳ **sau** lúc mở tới hết kỳ lúc đóng. Funding âm thì phải trả |
| **Chi phí** | **0,70 %** giá trị vị thế mỗi vòng, một nửa lúc mở, một nửa lúc đóng. Phí Spot 0,10 % và Futures 0,05 % mỗi lần khớp; trượt giá 0,10 % mỗi lần khớp (giả định cho đồng nhỏ) |

Hai ngưỡng 0,03 % và 0,01 % chọn bằng lý lẽ, không phải từ dữ liệu: ở 0,03 % thì khoảng 8 ngày là hòa phí; 0,01 % là mức gốc của sàn, dưới đó tiền thu không đáng rủi ro.

## Đạt khi đủ cả bốn điều

Lãi là phần trăm mỗi năm **trên toàn bộ vốn, kể cả lúc nằm chờ**, sau phí.

| | Điều kiện | Vì sao |
| --- | --- | --- |
| 1 | 2022 – 11/2026: từ **8 %/năm** | Phải hơn hẳn việc để yên USDT, vì có rủi ro sàn, ADL và chân bán bị ép. Không tính 2020–2021, lúc funding cao bất thường |
| 2 | Riêng 2025 – 11/2026: từ **5 %/năm** | Nguồn lãi này được báo là đã cạn từ 2025; giờ không còn thì quá khứ đẹp cũng vô ích. Chặt hơn bản ý tưởng, vốn chỉ đòi dương |
| 3 | Cận dưới của khoảng tin cậy **99 %** trên 0, bốc lại theo quý 10.000 lần | Lần thử thứ hai nên chặt hơn mức 95 % của v1. Tối đa năm lần thử trên dữ liệu này |
| 4 | Bỏ đồng góp nhiều nhất **và** 1 % số lần mở tốt nhất: vẫn từ **5 %/năm** | V1 chỉ dương nhờ ba lệnh |

Mức 5 % lấy theo lãi gửi USDC và quỹ tiền tệ, được báo là cỡ giữa một chữ số phần trăm. Mức 8 % là phần bù thêm cho rủi ro, **do người dùng quyết**.

**Tính lại với phí 0,38 %** (mức của BTC, ETH), chỉ để biết chắc tới đâu:

- Không đạt ngay cả với 0,38 % → bỏ, kết luận chắc.
- Đạt với 0,38 % nhưng không đạt với 0,70 % → **vẫn là không đạt**. Báo cáo ghi rõ là sát ngưỡng.

## Quy ước chi tiết

Chốt lúc viết code, **trước khi tải dữ liệu**. Chỗ nào văn bản trên chưa nói rõ thì chọn cách bất lợi hơn cho kết quả.

- **Lần xét:** đóng trước, mở sau; chỗ vừa trống dùng được ngay. Funding bằng nhau thì xếp theo tên. Lần cuối là 16:00 ngày 30/11/2026: đóng hết và trả đủ phí, không mở thêm.
- **Đủ dữ liệu:** kỳ cuối phải đúng giờ xét, kỳ đầu cách mốc 72 giờ trước không quá 8 giờ. Đồng mới niêm yết xét được từ khoảng ngày thứ ba.
- **Tiền tính theo lúc phát sinh.** Vị thế vắt qua hai đoạn thì chia theo từng kỳ funding và từng nửa phí. Một năm là 365 ngày, cộng đơn.
- **Điều kiện 3:** trên đoạn 2022 – 11/2026, gồm 20 quý, quý cuối chỉ có hai tháng và tính theo số ngày thật. Cận dưới là mức 0,5 % thấp nhất.
- **Điều kiện 4:** 1 % đếm trên mọi lần mở, làm tròn lên, bỏ sau khi đã bỏ đồng tốt nhất. Chỗ trống không lấp bằng đồng khác.
- **Dữ liệu lạ:** dòng lệch quá 10 phút so với giờ tròn thì bỏ; hai số khác nhau cho cùng một giờ thì lấy số thấp hơn; cả hai đều đếm vào báo cáo. Dòng không đọc được, thiếu file, thừa file thì dừng, không tính.

Code: `backtest/carry.py`, lệnh `ct-carry`. Tải dữ liệu: `scripts/fetch_funding.py`. Chương trình đối chiếu viết riêng: `scripts/check_carry.py`.

## Báo cáo thêm, không dùng để xét hay chọn số

Từng năm, gồm cả 2020–2021; số lần mở, thời gian giữ, tỉ lệ lần lỗ, tỉ lệ thời gian nằm chờ; phần lãi từ 3 đồng lớn nhất và từ các đồng về sau bị gỡ; các số lân cận (mở 0,02 / 0,05 %, đóng 0 / 0,02 %, trung bình 1 / 7 ngày, 3 / 10 đồng một lúc).

## Dữ liệu

- Funding theo tháng từ data.binance.vision, 01/2020 – 11/2026: **482 đồng, 18.050 file, 18 MB**. Ít hơn mức đã xin (22.633 file) vì bỏ các đồng không có Spot. Đối chiếu mã SHA-256 của Binance. Để ở thư mục tạm, không vào repo.
- Tháng nào có Spot: đọc từ danh mục tên file, không tải nến.
- 113 đồng trong số này đã ngừng hợp đồng trước 11/2026; giữ lại để không chỉ tính những đồng sống sót.
- **Đã biết trước:** funding BTC và ETH, và funding trung vị mỗi năm của 30 đồng lớn do người khác công bố. Funding từng đồng khác thì chưa xem.

## Kiểm code trước khi khóa

- Số tính tay cho từng luật; đồng thu 1, 4, 8 giờ; đổi chu kỳ giữa chừng; đứt dữ liệu; đồng bị gỡ lúc đang giữ; hơn 5 đồng cùng đủ điều kiện; funding âm lúc đang giữ.
- Đổi số funding sau lúc quyết định thì quyết định không đổi (không nhìn trước tương lai).
- Funding giả luôn thấp phải ra không đạt; funding giả cao và đều phải ra đạt.
- Một chương trình viết riêng, không dùng code dự án, phải ra đúng từng lần mở, đóng.

## Giới hạn

- **Không lọc theo khối lượng giao dịch** vì chưa có dữ liệu đó, nên có thể gồm đồng quá nhỏ để giao dịch thật. Lệch về phía đẹp hơn.
- **Chưa tính chênh giá giữa hai chân.** Lúc funding cao, giá hợp đồng thường cao hơn Spot rồi thu hẹp lại, tức có thể lãi thêm; cũng có thể ngược lại. Phần tính lại với phí 0,38 % cho thấy kết luận có nhạy với khoản cỡ này không.
- Giá trị vị thế coi như không đổi trong lúc giữ.
- Spot xét theo tháng, không theo ngày.

## Nếu đạt cả hai bước thì phải đổi

DEC-01 (thêm Spot), DEC-02 (nhiều đồng), DEC-09 (quyền Spot của khóa API, vẫn không quyền rút), DEC-25 (cổng đang **chặn** mở lệnh khi funding từ 0,03 %, đúng lúc ý này cần mở), và luật rủi ro theo SL. **Chưa đổi quyết định nào ở bước này.**
