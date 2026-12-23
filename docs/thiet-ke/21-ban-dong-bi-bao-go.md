# Chiến lược `delist-1`: bán đồng vừa bị báo gỡ

> **KHÔNG ĐẠT, bỏ** (chạy chính thức một lần, 2026-12-23, commit `86d8b85`). Xem mục "Kết quả".
> **Người dùng đã duyệt** ngày 2026-12-23 (*"Duyệt luật"*), không đổi số nào: DEC-65, DEC-66. Code được khóa **trước khi tải hay xem giá** của bất kỳ đồng nào trong danh sách.
> Ý tưởng: [`19`](19-y-tuong-v3.md) mục G. Bước khả thi: [`20`](20-kiem-kha-thi-bao-go.md).
> Đây là **lần thử thứ ba** trong tối đa năm lần. Lượt thử tính khi chạy chính thức.

## Kết quả

**Trượt bốn trong bảy điều kiện.** Lãi trung bình **+1,8 % mỗi đợt**, quá nhỏ so với độ dao động nên không phân biệt được với may rủi.

| | Điều kiện | Kết quả | |
| --- | --- | --- | --- |
| 1 | Từ 60 lệnh, 24 đợt | 68 lệnh, 26 đợt, không thiếu dữ liệu | đạt |
| 2 | Cận dưới 99 % của lãi mỗi đợt trên 0 | **−12,3 %** | **trượt** |
| 3 | Hơn nhóm so sánh, cận dưới 95 % trên 0 | Hơn 5,8 điểm (nhóm so sánh −4,0 %), cận dưới **−3,2** | **trượt** |
| 4 | Riêng 2025 – 11/2026 từ 5 %/năm trên vốn | **1,1 %/năm** | **trượt** |
| 5 | Bỏ hai đợt tốt nhất, hoặc bỏ đồng tốt nhất, vẫn dương | **−1,0 %** · +0,3 % | **trượt** |
| 6 | Trượt giá gấp đôi vẫn dương | +1,0 % | đạt |
| 7 | Đợt lỗ nặng nhất ≤ 3 % vốn, sụt vốn ≤ 30 % | 2,0 % · 4,6 % | đạt |

- **Vì sao không ăn:** 62 % số lệnh có lãi, lệnh giữa bảng lãi 10,6 %. Nhưng 18 trên 68 lệnh chạm SL, mỗi lệnh mất khoảng 41 %, ăn mất khoảng ba phần tư phần lãi của 50 lệnh còn lại. Đồng sắp bị gỡ hay giảm thật, và cũng hay bị kéo ngược rất mạnh.
- **Funding không phải thủ phạm:** trung bình mất 0,9 % mỗi lệnh, nặng nhất 7,0 % (BOND). ALPACA mất 6,9 % funding chỉ trong 7 giờ rồi chạm SL; nhờ tính funding vào SL nên vẫn chỉ lỗ 41 %.
- **Từng năm:** 2024 −1,7 % · 2025 −3,8 % · 2026 +7,3 % mỗi đợt (2023 chỉ có một đợt).
- **Để đọc, không dùng để chọn lại số:** SL 25 % ra +1,3 %, SL 60 % ra −0,5 %, ra sớm một ngày ra +0,2 % mỗi đợt. Lệnh ra theo giờ đóng hợp đồng +7,1 %, ra theo giờ đóng Spot −8,4 %. Chia nhỏ sau khi đã xem kết quả thì nhóm nào cũng có thể đẹp do tình cờ.
- **Đối chiếu:** chương trình viết riêng khớp cả 68 lệnh, 680 lệnh so sánh và bảy điều kiện. Chạy đúng một lần, không đổi code, luật hay danh sách sau khi có giá.
- Số đầy đủ: [`docs/ket-qua/delist-1/`](../ket-qua/delist-1/). Dữ liệu 13.249 file, 66,5 MB, SHA-256 `6bf858be…`.

**Đã dùng ba trong tối đa năm lần thử** trên dữ liệu 2020 – 11/2026.

## Tóm tắt

- Binance báo gỡ một đồng khỏi Spot → 7 giờ 05 sáng hôm sau (giờ VN) bán hợp đồng của đồng đó → giữ khoảng 5 ngày → đóng 2 giờ trước khi sàn đóng.
- **Lỗ tối đa dự tính 2 % vốn cho cả đợt**, dù đợt đó có một hay sáu đồng. Đòn bẩy x1.
- Kiểm trên **68 lệnh trong 26 đợt**, 3/2023 – 11/2026. Phải đủ cả bảy điều kiện mới đạt.
- **Khả năng không đạt cao hơn đạt.** Lãi thật phải khoảng 15–20 % mỗi đợt thì bài kiểm mới thường nhận ra.

## Vì sao có thể có lãi

Người đang giữ phải bán trước khi Spot đóng, bên tạo thanh khoản rút đi, gần như không còn ai muốn mua. Vốn lớn khó tham gia vì mỗi đồng chỉ chứa được ít tiền và hay bị kéo giá ngược.

## Luật

| | |
| --- | --- |
| **Đồng được xét** | Binance báo gỡ khỏi Spot, và lúc đó có hợp đồng vĩnh cửu USDT đang mở |
| **Vào** | Bán, lệnh thị trường, lúc **00:05 UTC** ngày hôm sau ngày báo (7:05 sáng VN) |
| **Bỏ qua nếu** | Từ lúc vào tới lúc ra còn dưới **24 giờ** |
| **Ra** | **2 giờ trước** lúc hợp đồng đóng hoặc lúc Spot đóng, cái nào tới trước |
| **SL** | Tổng lỗ vì giá **và** funding đã trả bằng **40 %** giá trị lúc vào. Trả thêm funding thì SL siết lại ngay sau kỳ đó. Nhận funding thì không nới |
| **Chốt lời** | Không có |
| **Khối lượng** | Cả đợt rủi ro **2 % vốn**, chia đều cho các đồng trong đợt, đã gồm phí và trượt giá khi chạm SL. Tổng vị thế khoảng 4,8 % vốn |
| **Đòn bẩy** | x1, ký quỹ isolated |
| **Chạm SL** | Không vào lại đồng đó. Các đồng khác trong đợt giữ nguyên |
| **Hai đợt chồng nhau** | Tổng rủi ro vẫn ≤ 2 %, nên đợt sau bỏ qua. Trong danh sách không có đợt nào chồng |

**Vì sao chọn các số này** (chọn bằng lý lẽ, không từ giá):

- **00:05 UTC hôm sau:** con số −51,5 % của nguồn tính từ lúc đóng cửa ngày báo. Bot cũng không cần chạy đua từng giây. 5 phút là để kỳ funding 00:00 qua đi.
- **Ra trước 2 giờ:** sàn cấm mở mới 30 phút cuối, và quỹ bảo hiểm không hỗ trợ trong giờ cuối.
- **SL 40 %:** lấy theo [EXP-026](https://github.com/Analysis-King/NexusTrade/pull/19), bài bán khống đồng nhỏ có khóa luật trước. SL gần hơn dễ bị quét vì đồng loại này nhảy giá mạnh.
- **Tính cả funding vào SL:** ở bước khả thi có đồng phải trả 95 % giá trị vị thế. DEC-05 yêu cầu mức 2 % gồm cả funding.
- **x1:** SL cách 40 % thì giá thanh lý phải cách ít nhất 60 % (DEC-35).

## Danh sách lệnh, khóa trước khi xem giá

[`docs/ket-qua/delist-1/su-kien.csv`](../ket-qua/delist-1/su-kien.csv): từng hợp đồng, giờ báo, giờ đóng, giờ vào, giờ ra.

- 68 lệnh, 26 đợt: 2023 có 1 đợt, 2024 có 7, 2025 có 8, 2026 có 10. Giữ ngắn nhất 54 giờ, trung vị 126, dài nhất 312.
- 54 lệnh ra theo giờ đóng hợp đồng, 14 lệnh ra theo giờ đóng Spot. 66 giờ đóng khớp cả thông báo lẫn kho funding.
- Bốn lệnh (KDA, FIS, REI, VOXEL) có giờ đóng hợp đồng được báo **sau** lúc vào nhưng trước lúc ra. Bot thật cũng biết kịp nên không phải nhìn trước.
- HEI, MOVR, PNUT bị báo gỡ trong 12/2026: **không dùng**, thuộc phần dữ liệu để dành (DEC-52).
- Sai sót tìm thấy trong danh sách trước khi tải giá thì được sửa và ghi lại. Sau khi tải giá thì **không sửa nữa**.

## Cách tính

| | |
| --- | --- |
| **Lãi mỗi lệnh** | Phần trăm trên giá trị lúc vào, sau phí, trượt giá và funding thật |
| **Lãi mỗi đợt** | Trung bình cộng các đồng trong đợt. **Đợt là đơn vị thống kê**, vì các đồng cùng đợt không độc lập |
| **Phí** | 0,05 % mỗi lần khớp (DEC-38) |
| **Trượt giá** | Vào và ra **0,30 %**, chạm SL **1,00 %**. Là giả định cho đồng ít thanh khoản, cao gấp nhiều lần mức của BTC, ETH |
| **SL** | Xét trên nến 1 phút. Giá mở nến đã vượt SL thì khớp ở giá mở, cộng trượt giá |
| **Nhóm so sánh** | Mỗi đồng bị gỡ ghép **10 đồng** có giá trị giao dịch 30 ngày trước đó gần nhất, có cả Spot và Futures, không bị báo gỡ trong 30 ngày trước hoặc sau. Bán cùng giờ, cùng luật ra, cùng SL, trên nến 1 giờ |
| **Khoảng tin cậy** | Tính hai cách, lấy **cận thấp hơn**: bốc lại theo đợt 100.000 lần, và khoảng t theo số đợt |

## Đạt khi đủ cả bảy điều

| | Điều kiện | Vì sao |
| --- | --- | --- |
| 1 | Chạy được từ **60 lệnh** và **24 đợt** | Thiếu dữ liệu thì không kết luận, tức là không đạt |
| 2 | Lãi trung bình mỗi đợt có cận dưới khoảng tin cậy **99 % trên 0** | Lần thử thứ ba, giữ mức chặt của lần hai |
| 3 | Hơn nhóm so sánh: chênh trung bình có cận dưới **95 % trên 0** | Không hơn thì lãi chỉ do đồng nhỏ nói chung giảm giá |
| 4 | Riêng 2025 – 11/2026 (18 đợt): từ **5 %/năm trên vốn** | Bằng mức lãi gửi USDC đã dùng ở lần hai. Tương đương khoảng 11 % mỗi đợt. Người dùng đã duyệt mức này |
| 5 | Bỏ **hai đợt tốt nhất**, và riêng rẽ bỏ **đồng tốt nhất**: vẫn dương | V1 chỉ dương nhờ ba lệnh |
| 6 | Trượt giá **gấp đôi** (0,60 % và 2,00 %): vẫn dương | Trượt giá là giả định, chưa đo |
| 7 | Đợt lỗ nặng nhất không quá **3 % vốn**, và vốn sụt sâu nhất ≤ **30 %** | Mức 2 % phải giữ được cả khi giá nhảy qua SL |

**Không đạt thì bỏ hẳn ý này.** Không đổi giờ vào, SL hay danh sách rồi chạy lại.

## Bài kiểm nhận ra được lãi cỡ nào

Mô phỏng trên **số giả**, đúng 26 đợt và 68 lệnh như danh sách, có SL và chi phí. Biến động mỗi ngày và độ tương quan là giả định.

| Lãi thật mỗi đợt | Cơ hội qua điều kiện 2, đồng dao động 10 %/ngày | Dao động 16 %/ngày |
| --- | --- | --- |
| khoảng 0 | dưới 1 % | dưới 1 % |
| khoảng 7 % | 24 % | 5 % |
| khoảng 10 % | 57 % | 20 % |
| khoảng 15 % | 90 % | 47 % |
| khoảng 20 % | gần 100 % | 79 % |

Tức là khó đạt nhầm, nhưng lãi thật cỡ 7–10 % thì nhiều khả năng bị bỏ oan. Chấp nhận điều đó, vì sai theo hướng kia thì mất tiền.

## Đã biết trước những gì

- Con số −28,5 % và −51,5 % của [Asalio](https://github.com/Asalio123/binance-listing-study) (73 đồng, nhiều khả năng trùng một phần danh sách này). Vì vậy đây **không phải dữ liệu hoàn toàn mới**, và là lý do phải chạy giả lập thêm nếu đạt.
- Funding của các hợp đồng này trong lúc giữ, đo ở bước khả thi. Luật tính funding vào SL được viết **sau khi** thấy con số −95 % của ALPACA.
- Tin tức chung cho biết ALPACA từng tăng rất mạnh sau khi bị báo gỡ. Đồng này vẫn nằm trong danh sách.
- Chưa xem giá của 68 lệnh này, cũng chưa xem giá nhóm B (chỉ gỡ hợp đồng). Nhóm B không dùng ở bài kiểm này.

## Dữ liệu cần tải (đã duyệt)

Từ kho công khai data.binance.vision, đối chiếu mã SHA-256, để ở thư mục tạm, không vào repo.

| | File | Dung lượng |
| --- | --- | --- |
| Nến 1 phút theo ngày của 68 lệnh | 482, đã kiểm danh mục là đủ | 23 MB |
| Nến ngày của 481 đồng, để chọn nhóm so sánh | 19.052 | 33 MB |
| Nến 1 giờ của nhóm so sánh | ước không quá 1.400 | ước không quá 40 MB |
| Funding | đã có | 0 |

Tải sau khi khóa code.

## Quy ước chi tiết

Chốt lúc viết code, **trước khi tải giá**. Chỗ nào văn bản trên chưa nói rõ thì chọn cách bất lợi hơn cho kết quả.

- **Vào:** giá mở của phút đầu tiên có giao dịch từ 00:05. Sau 60 phút vẫn không có giao dịch thì bỏ lệnh. **Ra** cũng vậy, tính từ giờ ra.
- **Nến đứng yên** (không có giao dịch) không cho vào, không cho ra, không chạm SL. Vì vậy nến kho ghi tiếp sau khi hợp đồng đóng không được tính.
- **Mất nến:** quá 60 phút liền trong lúc đang giữ thì không tính được lệnh đó. **Mất funding:** hai kỳ, hoặc lúc vào, lúc ra với kỳ gần nhất, cách nhau quá 8 giờ thì cũng không tính được. Ít hơn 60 lệnh tính được là trượt điều kiện 1.
- **Funding** nhân với giá lúc thu. Kỳ rơi đúng phút ra vẫn tính. Hai số khác nhau cho cùng một giờ thì lấy số thấp hơn.
- **SL xét từ ngay phút vào.** Trong một phút: thu funding, siết SL, rồi mới xét giá. Ở phút ra chỉ xét giá mở.
- **Nhóm so sánh:**
  - Chọn trong 481 đồng đã có funding ở lần thử hai, phải có Spot trong tháng báo gỡ.
  - "Gần nhất" là theo tỉ lệ giữa hai tổng giá trị giao dịch của 30 ngày trước ngày báo. Đồng có ngày không giao dịch thì loại.
  - Lịch báo gỡ gồm cả thông báo gỡ Spot và gỡ hợp đồng, khóa ở [`bao-go.csv`](../ket-qua/delist-1/bao-go.csv) (161 dòng).
  - Trên nến 1 giờ: vào ở giá mở nến 00:00, không nhận funding 00:00. Đồng thiếu file hoặc mất nến thì bỏ riêng đồng đó và ghi lại.
  - Đồng bị gỡ mà không tính được thì nhóm so sánh của nó cũng bỏ.
- **Điều kiện 2 và 3:** khoảng tin cậy hai phía, tức cận dưới là mức 0,5 % và 2,5 % thấp nhất.
- **Điều kiện 4:** cộng đơn lãi các đợt vào lệnh từ 01/01/2025, chia cho 699 ngày tới hết 11/2026, một năm 365 ngày.
- **Điều kiện 5:** "đồng tốt nhất" là lệnh mà thiếu nó thì trung bình mỗi đợt thấp nhất.
- **Điều kiện 7:** vốn cộng dồn kép từng đợt theo thứ tự.

Code: `backtest/delist.py`, lệnh `ct-delist`. Tải dữ liệu: `scripts/fetch_delist.py`. Chương trình đối chiếu viết riêng: `scripts/check_delist.py`.

## Kiểm code trước khi khóa

- Số tính tay cho từng luật: vào, ra theo hợp đồng, ra theo Spot, chạm SL, giá nhảy qua SL, funding âm làm SL siết lại, funding dương không nới SL.
- Trường hợp xấu: thiếu nến, nến đứng yên sau khi hợp đồng đóng (kho vẫn ghi file), đồng được mở lại sau khi gỡ (AERGO), tên có tiền tố 1000, SL và giờ ra ở cùng một phút.
- Đổi giá sau lúc ra thì kết quả không đổi. Giá giả không có xu hướng phải ra không đạt; giá giả giảm mạnh và đều phải ra đạt.
- Một chương trình viết riêng, không dùng code dự án, phải ra đúng từng lệnh.

## Báo cáo thêm, không dùng để xét hay chọn số

Từng năm, từng đợt, số lần chạm SL, funding, lãi khi SL ở 25 % và 60 %, lãi nếu ra sớm hơn một ngày, phần lãi đến từ nhóm ra theo Spot và nhóm ra theo hợp đồng.

## Giới hạn

- **Không biết thanh khoản thật** lúc đó. Trong những ngày này sàn có thể đổi đòn bẩy, ký quỹ và funding không báo trước.
- SL xét theo giá khớp, không theo giá mark. Với đồng ít thanh khoản hai giá có thể lệch nhau nhiều.
- Không mô phỏng cổng chặn theo tin (GĐ2). Bot thật có thể phải vào trễ hơn.
- Giờ báo lấy từ `releaseDate` của Binance. Nội dung bài có thể đã được sửa về sau.
- Vốn dưới khoảng **625 USDT** thì đợt sáu đồng không đủ mức tối thiểu 5 USDT mỗi lệnh của sàn; đồng nào không đủ thì bỏ. Bài kiểm tính theo phần trăm nên không gồm chuyện này.
- Mỗi năm chỉ khoảng 8–10 đợt. Đạt rồi thì bot vẫn đứng yên phần lớn thời gian.

## Nếu đạt thì còn phải làm gì

1. **Chạy giả lập ít nhất 5 đợt mới**, tính từ 12/2026, khoảng nửa năm. Trong đó phải không lệch hẳn với bài kiểm.
2. Bot phải tự đọc được thông báo gỡ đồng của Binance. Hiện chưa có.
3. Đổi quyết định cũ:

| Quyết định | Hiện tại | Phải đổi thành |
| --- | --- | --- |
| DEC-02 | Chỉ BTC + ETH | Thêm đồng bị báo gỡ, chỉ cho chiến lược này |
| DEC-32 | Phải có nhận định thị trường | Không áp dụng cho chiến lược này, vì nhận định chỉ có cho BTC, ETH |
| DEC-36 | Hai cặp cộng lại ≤ 2 % | Mọi vị thế cộng lại ≤ 2 % |
| DEC-38, 43 | Một mức trượt giá, funding dự phòng | Mức riêng cho đồng ít thanh khoản |
| DEC-42 | Một lệnh một lúc | Một **đợt** một lúc, tối đa sáu đồng |

## Quyết định

| Mã | Nội dung |
| --- | --- |
| DEC-65 | Luật `delist-1` và danh sách 68 lệnh như trên |
| DEC-66 | Bảy điều kiện đạt, gồm mức 5 %/năm; là lần thử thứ ba |
