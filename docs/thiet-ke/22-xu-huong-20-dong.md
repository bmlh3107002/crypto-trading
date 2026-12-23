# Chiến lược `trend-1`: theo xu hướng trên 20 đồng lớn

> **KẾT QUẢ: KHÔNG ĐẠT, bỏ** (chạy chính thức một lần ngày 2026-12-23). Theo DEC-67 và DEC-69, **bỏ hẳn họ xu hướng**. Xem mục [Kết quả](#kết-quả).

> **Người dùng đã duyệt** ngày 2026-12-23 (*"Duyệt luật ý F"*), không đổi số nào: DEC-68, DEC-69. Code khóa trước khi tải thêm dữ liệu và trước khi tính lời lỗ.
> Ý tưởng: [`19`](19-y-tuong-v3.md) mục F. Người dùng đã bỏ luật "nguồn lãi phải khác hẳn v1" cho riêng ý này (DEC-67).
> Đây là **lần thử thứ tư** trong tối đa năm lần. **Trượt thì bỏ hẳn họ xu hướng**, không thử bản khác.

## Tóm tắt

- Mỗi ngày lúc 7 giờ sáng VN, bot xét 20 đồng giao dịch nhiều nhất. Đồng đang lên thì mua, đang xuống thì bán, đồng nhảy mạnh thì vị thế nhỏ.
- Luật và bộ số lấy **nguyên từ bài đã công bố**, không lấy từ kết quả v1.
- **Giữ nguyên mức rủi ro 2 % vốn** cho tất cả vị thế cộng lại (DEC-36). Vì vậy lãi kỳ vọng cũng nhỏ: nếu bài báo đúng thì khoảng **7 %/năm trên vốn, chưa trừ funding**.
- Kiểm trên 68 tháng, 4/2021 – 11/2026. Phải đủ cả tám điều kiện mới đạt.
- **Khả năng đạt khoảng một nửa nếu bài báo đúng hoàn toàn**, thấp hơn nếu lãi thật đã giảm.

## Kết quả

Chạy một lần lúc 20:52 ngày 2026-12-23, code `8a96841`, 23.489 file đúng mã SHA-256. Số đầy đủ: [`docs/ket-qua/trend-1/`](../ket-qua/trend-1/).

| | Điều kiện | Kết quả | |
| --- | --- | --- | --- |
| 1 | 68 tháng, bỏ vì thiếu dữ liệu ≤ 1 % | 68 tháng, 0,74 % | đạt, nhưng xem ghi chú dưới |
| 2 | Cận dưới 99 % của lãi trung bình tháng > 0 | trung bình +0,04 %, cận dưới −0,46 % | **trượt** |
| 3 | Lãi không giải thích được bằng mua giữ, cận dưới 95 % > 0 | +0,04 % mỗi tháng, cận dưới −0,33 % | **trượt** |
| 4 | Hơn 99 % số lần dời tín hiệu | hơn 95,1 % | **trượt** |
| 5 | 4/2025 – 11/2026 từ 5 %/năm trên vốn | 1,4 % | **trượt** |
| 6 | Bỏ đồng tốt nhất; bỏ 1 % lượt giữ tốt nhất: vẫn dương | cả đoạn còn +1,1 %; −14,5 % | **trượt** ở vế sau |
| 7 | Trượt giá gấp đôi vẫn dương | −0,4 %/năm | **trượt** |
| 8 | Ngày ≤ 5 %, tuần ≤ 10 %, sụt ≤ 20 % | 2,0 %; 1,7 %; 11,1 % | đạt |

**Lãi 0,4 % mỗi năm trên vốn**, trong khi vốn dao động 5,9 %/năm. Mua giữ cùng cách chia cỡ thì lỗ 0,7 %/năm.

- **Tín hiệu có chút giá trị nhưng quá nhỏ.** Trước chi phí được khoảng 2,0 %/năm; phí và trượt giá lấy mất 1,1 %, funding 0,4 %.
- **Lãi dồn vào vài lượt:** 2.472 lượt giữ, chỉ 23 % có lãi. 25 lượt tốt nhất góp +17,3 % vốn; bỏ chúng thì cả đoạn lỗ 14,5 %.
- **Từng năm:** 2021 (9 tháng) −2,0 %; 2022 +3,4 %; 2023 −0,2 %; 2024 −1,5 %; 2025 −1,3 %; 2026 (11 tháng) +3,4 %.
- **Không giống bài báo** (16 %/năm, Sharpe 1,24): ở đây Sharpe khoảng 0,1. Bài có 2015–2020, dùng giá Spot, không tính funding và không có trần 2 %. Bỏ SL được 1,4 %/năm; nâng trần lên 5 % thì lỗ 0,6 %/năm. Vậy SL và trần rủi ro không phải lý do chính.

**Các bản chỉ để đọc:** chỉ mua 0,0 %/năm; 10 đồng 0,7 %. Từng khung một: từ −4,0 % (250 ngày) tới +3,5 % (30 ngày). Không khung nào tới 5 %/năm, và chọn khung 30 ngày sau khi đã xem kết quả là tự lừa mình, nên không làm.

**Ghi chú về điều 1, lỗi trong quy ước của tôi.** Kho Binance thiếu nến 26–28/02/2022 ở 48 hợp đồng và 01–02/04/2022 ở 49 hợp đồng. Quy ước "mất nến thì tính lại một năm tuổi" làm các đồng này, gồm SOL và XRP, vắng mặt tới 4/2023: 101 trên 1.360 tháng-đồng (7,4 %) bị thay bằng đồng đứng sau, mà không được đếm vào điều 1. Tính cả chỗ này thì điều 1 không đạt. Tôi lấp các quãng thiếu tối đa 7 ngày bằng giá đóng trước đó rồi tính lại, **chỉ để đo ảnh hưởng**: lãi 0,8 %/năm, cận dưới 99 % là −0,42 % mỗi tháng, hơn 96,4 % số lần dời tín hiệu, vẫn trượt đúng sáu điều trên. Kết luận không đổi.

**Đối chiếu:** chương trình viết riêng khớp cả 2.070 ngày, 2.472 lượt giữ, danh sách đồng của 68 tháng, 40 lần dời tín hiệu tính lại và cả tám điều kiện.

## Bằng chứng, đọc từ bản gốc

[Zarattini, Pagani, Barbon (2025)](https://concretumgroup.com/catching-crypto-trends-a-tactical-approach-for-bitcoin-and-altcoins/), 20 đồng, 2015 – 3/2025, sau phí 0,10 %:

| | Lãi mỗi năm | Dao động | Sharpe | Sụt sâu nhất |
| --- | --- | --- | --- | --- |
| Chỉ mua (bản chính) | 18 % | 9 % | 1,57 | 11 % |
| **Mua lẫn bán (phụ lục), bản dùng ở đây** | 16 % | 10 % | **1,24** | 13 % |

**Phải nói thẳng những chỗ yếu:**

- **Bài báo không tính funding**, vì dùng giá Spot. Bot đánh Futures nên phải trả hoặc nhận khoản này.
- Theo chính bài báo, các đoạn ăn mạnh nhất là 2017, 2020–2021 và cuối 2023. Bài dừng ở 3/2025.
- [Bui và Nguyen (2026)](https://arxiv.org/html/2602.11708v1) báo Sharpe 2,41, nhưng số đó cần dò lại tham số mỗi tháng; để tham số cố định chỉ còn 1,34. Hai luật xu hướng đơn giản nhất trong chính bài đó chỉ 0,54 và 0,65. Bài có vài con số tự mâu thuẫn.
- V1 cùng họ, trên BTC và ETH, không đạt và yếu dần theo năm.

**Vì sao vẫn chọn bản mua lẫn bán** dù bản chỉ mua đẹp hơn: đã ghi ở tài liệu 19 trước khi đọc bản gốc. Bản chỉ mua ăn theo việc coin tăng giá nhiều năm, khó biết lãi là do luật hay do thị trường lên.

## Luật

| | |
| --- | --- |
| **Chọn đồng** | Đầu mỗi tháng: hợp đồng vĩnh cửu USDT đã lên sàn từ **365 ngày**, giá trị giao dịch trung vị 30 ngày từ 2 triệu USDT. Lấy **20 đồng** có trung vị lớn nhất. Bỏ chỉ số, đồng neo đô la và vàng. Tháng nào không đủ 20 đồng thì phần còn lại để tiền mặt |
| **Xu hướng** | Chín khung: **5, 10, 20, 30, 60, 90, 150, 250, 360 ngày**, trên giá đóng cửa ngày. Đóng cao nhất khung → khung đó là *mua*. Đóng thấp nhất khung → *bán* |
| **Thoát của từng khung** | Giá đóng cửa chạm mức chặn thì khung đó về 0. Mức chặn là điểm giữa của khung, chỉ dời theo hướng có lợi |
| **Hướng và cỡ** | Trung bình chín khung, từ −1 tới +1. Chín khung cùng mua thì mua đủ cỡ; năm mua, bốn bán thì chỉ mua 1/9 cỡ |
| **Cỡ đủ của một đồng** | (25 % ÷ dao động mỗi năm của đồng đó, đo 90 ngày, tối đa 2) × 1/20 vốn. Ví dụ đồng dao động 90 %/năm thì tối đa 1,4 % vốn |
| **SL trên sàn** | Cách giá mở ngày **4 lần dao động một ngày**, đặt lại mỗi ngày. Xa hơn 60 % thì không mở đồng đó |
| **Trần rủi ro** | Mọi SL chạm cùng lúc thì lỗ **không quá 2 % vốn**, gồm phí và trượt giá. Vượt thì thu nhỏ đều mọi vị thế |
| **Lúc đổi vị thế** | 00:00 UTC (7 giờ sáng VN), lệnh thị trường. Đổi khi có khung đổi hướng, hoặc khi vị thế lệch quá 20 % so với cỡ cần có |
| **Chạm SL** | Đóng đồng đó, hôm sau xét lại như thường |
| **Đòn bẩy** | x1 tới x2, isolated, sao cho giá thanh lý xa ít nhất 1,5 lần SL (DEC-35) |

**Khác bài báo ở đâu, và vì sao:**

| Bài báo | Ở đây | Vì sao |
| --- | --- | --- |
| Không có SL trên sàn | SL 4 lần dao động ngày | Luật cứng của dự án. Trên giá giả, mỗi đồng chỉ chạm khoảng 0,3 % số ngày nên ít làm méo luật gốc |
| Không có trần rủi ro | 2 % vốn | DEC-36. Trên giá giả, trần này thu nhỏ vị thế trong khoảng 3/4 số ngày, dao động còn 5,8 %/năm thay vì 9 % |
| Phí 0,10 % | 0,15 % mỗi lần khớp, 0,55 % khi chạm SL | Phí 0,05 % (DEC-38) cộng trượt giá 0,10 % và 0,50 %. Trượt giá là giả định cho đồng nhỏ hơn BTC |
| Không có funding | Funding thật từng kỳ | Đánh Futures |
| Chia vốn đầu tháng | Tính trên vốn hiện tại mỗi ngày | Đơn giản hơn, khớp DEC-60 |

## Danh sách hợp đồng, khóa trước

[`docs/ket-qua/trend-1/hop-dong.csv`](../ket-qua/trend-1/hop-dong.csv): 616 hợp đồng từng đủ một năm tuổi, **gồm cả đồng về sau bị gỡ**. Bảy cái bị loại sẵn: năm chỉ số (BTCDOM, DEFI, ALL, FOOTBALL, BLUEBIRD), USDC và PAXG.

## Cách tính

| | |
| --- | --- |
| **Đoạn kiểm** | 01/04/2021 – 30/11/2026, 68 tháng. Bắt đầu ở quý đầu tiên có đủ 20 đồng một năm tuổi |
| **Tín hiệu** | Chỉ dùng giá đóng cửa ngày hôm trước. Khớp ở giá mở ngày mới, cộng phí và trượt giá |
| **SL** | Xét bằng giá cao, thấp của nến ngày. SL đặt lại theo giá mở nên không có chuyện không rõ cái nào tới trước |
| **Funding** | Theo tỉ lệ thật. Kỳ 00:00 tính cho vị thế của ngày vừa hết. Ngày chạm SL: phải trả thì tính đủ, được nhận thì không tính |
| **Hợp đồng đóng khi đang giữ** | Ra ở giá đóng của ngày cuối có giao dịch, chịu trượt giá như chạm SL |
| **Thiếu dữ liệu** | Đồng nào thiếu nến hoặc funding trong tháng thì tháng đó không chọn, có đếm lại |
| **Khoảng tin cậy** | Theo tháng. Tính hai cách, lấy cận thấp hơn: bốc lại 100.000 lần, và khoảng t |

### Quy ước chi tiết, chốt khi viết code, trước khi tính lời lỗ

Luật ở trên chưa nói rõ những chỗ này. Không chỗ nào chọn theo kết quả.

- **Đủ một năm tuổi** = 365 ngày giao dịch liền nhau, tính lại từ đầu nếu có ngày mất nến hoặc không có giao dịch. Vài tên hợp đồng đã được sàn dùng lại sau khi đóng, nên không nối hai đời với nhau.
- **Hợp đồng đóng đúng lúc sang tháng** thì không xét, đồng kế tiếp vào thay. **Đồng được chọn mà thiếu dữ liệu** thì bỏ và **không thay**, phần đó để tiền mặt, có đếm vào điều 1.
- **Thiếu funding** = có quãng quá 8 giờ không có kỳ nào trong tháng. Hai số khác nhau cho cùng một giờ thì lấy số thấp hơn, có đếm.
- **Đỉnh hoặc đáy khung mà cả khung chỉ có một giá** thì không có tín hiệu.
- **Rủi ro của một vị thế** = khoảng SL + phí và trượt giá lúc vào + lúc chạm SL. Kiểm trần sau khi đã giữ nguyên các vị thế chưa lệch quá 20 %: nếu tổng vẫn vượt 2 % thì cắt phần thừa của những vị thế lớn hơn cỡ cần có.
- **Trượt giá gấp đôi** chỉ làm đắt hơn, không đổi cỡ vị thế.
- **Mua giữ để so sánh** (điều 3): chín khung luôn là mua, mọi thứ khác y hệt, gồm SL và trần 2 %.
- **Dời tín hiệu** (điều 4): mỗi lần chọn ngẫu nhiên một số ngày từ 180 tới 1.800, dời tín hiệu của mọi đồng đi bấy nhiêu ngày, hết thì xoay vòng trong quãng đời của chính đồng đó. Giá, dao động, funding và danh sách đồng giữ nguyên.
- **Lãi mỗi năm** = lãi trung bình tháng × 12, không cộng dồn lãi kép.
- **Lãi của một lượt giữ hay một đồng** = tổng phần nó góp vào lãi từng ngày của cả danh mục.

Code: `backtest/trend.py`, lệnh `ct-trend`. Tải dữ liệu: `scripts/fetch_trend.py`. Chương trình đối chiếu viết riêng: `scripts/check_trend.py`.

## Đạt khi đủ cả tám điều

| | Điều kiện | Vì sao |
| --- | --- | --- |
| 1 | Đủ 68 tháng; số tháng-đồng bị bỏ vì thiếu dữ liệu không quá **1 %** | Thiếu dữ liệu thì không kết luận |
| 2 | Lãi trung bình tháng có cận dưới **99 % trên 0** | Giữ mức chặt của lần hai và ba |
| 3 | Phần lãi **không giải thích được bằng mua giữ** chính 20 đồng đó, cùng cách chia cỡ: cận dưới 95 % trên 0 | Bẫy lớn nhất: tưởng luật hay, thật ra là coin lên giá |
| 4 | Hơn **99 %** của 1.000 lần chạy với tín hiệu bị dời lệch thời gian | Dời lệch giữ nguyên tần suất và tỉ lệ mua, bán, chỉ làm mất đúng lúc |
| 5 | Riêng **4/2025 – 11/2026** (20 tháng, chưa bài nào xem): từ **5 %/năm trên vốn** | Cùng mức đã duyệt ở lần ba. **Mức này do người dùng quyết** |
| 6 | Bỏ **đồng tốt nhất**, và riêng rẽ bỏ **1 % số lượt giữ tốt nhất**: vẫn dương | V1 chỉ dương nhờ ba lệnh |
| 7 | Trượt giá **gấp đôi** (0,20 % mỗi lần khớp, 1,00 % khi chạm SL): vẫn dương | Trượt giá là giả định |
| 8 | Không ngày nào lỗ quá **5 %**, không tuần nào quá **10 %**, sụt vốn ≤ **20 %** | DEC-05. Có ngày chạm mức thì bot thật đã bị khóa, kết quả không còn đúng |

- **Một lượt giữ** là chuỗi ngày liền nhau một đồng được giữ cùng một chiều.
- **Điều 6 nhẹ hơn bản nháp ở tài liệu 19**, vốn bỏ gộp cả hai. Trên giá giả, bỏ gộp làm mất khoảng 5–7 %/năm, tức gần bằng toàn bộ lãi kỳ vọng, nên sẽ loại cả chiến lược tốt thật. Sửa trước khi có dữ liệu.
- **Không đạt thì bỏ hẳn họ xu hướng.** Không đổi khung, số đồng, SL hay sang bản chỉ mua rồi chạy lại.

## Bài kiểm nhận ra được lãi cỡ nào

Mô phỏng số giả, 68 tháng, dao động 5,8 %/năm. Chỉ tính điều kiện 2 và 5; sáu điều còn lại làm cơ hội thấp hơn nữa.

| Lãi thật | Sharpe thật | Qua điều kiện 2 | Qua cả 2 và 5 |
| --- | --- | --- | --- |
| 0 | 0 | dưới 1 % | dưới 1 % |
| 2,9 %/năm | 0,5 | 8 % | 6 % |
| 5,8 %/năm | 1,0 | 43 % | 33 % |
| **7,2 %/năm** | **1,24, như bài báo** | 64 % | **52 %** |
| 8,7 %/năm | 1,5 | 82 % | 70 % |

Khó đạt nhầm, nhưng dễ bỏ oan. Chấp nhận, vì sai theo hướng kia thì mất tiền.

## Cần bao nhiêu vốn

Sàn đòi mỗi lệnh tối thiểu 5 USDT, riêng BTC 50, và ETH, BCH, LTC, ETC, LINK là 20 (đọc từ `exchangeInfo` ngày 23/12/2026). Mô phỏng trên giá giả với trần 2 %, chỉ tính mức riêng của BTC và ETH:

| Vốn | Bot làm được gì |
| --- | --- |
| từ 10.000 USDT | Bám đúng luật |
| 3.000 USDT | Gần đúng, vị thế nhỏ hơn khoảng 7 % |
| 1.000 USDT | Chạy được, vị thế nhỏ hơn khoảng 30 % nên lãi lỗ cũng nhỏ hơn cỡ đó |
| 500 USDT | Không nên, bỏ mất hơn nửa vị thế |

**Lãi tính bằng tiền rất nhỏ khi vốn nhỏ:** nếu bài báo đúng, 1.000 USDT được khoảng 50 USDT mỗi năm, 10.000 USDT được khoảng 720 USDT, đều chưa trừ funding.

## Đã biết trước những gì

- Kết quả v1 trên BTC và ETH, 2020 – 11/2026: hai trong 20 đồng, cùng họ luật.
- Nhóm so sánh ở lần ba: bán 309 đồng nhỏ, 26 đợt, mỗi đợt khoảng 5 ngày, lỗ trung bình 4,0 %. Một số đồng trong đó có thể lọt vào 20 đồng lớn.
- Bài báo đã xem đoạn tới 3/2025 bằng gần đúng bộ luật này. **Chỉ 20 tháng cuối là chưa bài nào xem.**
- Tin tức chung: 2022 giảm mạnh, 2023–2024 tăng, 10/2025 có một phiên sập lớn.

## Dữ liệu cần tải (đã duyệt)

Từ kho công khai data.binance.vision, đối chiếu mã SHA-256, để ở thư mục tạm, không vào repo.

| | File | Dung lượng |
| --- | --- | --- |
| Nến ngày của 609 hợp đồng | 21.988, đã có 11.809 từ lần ba, tải thêm **10.179** | 17 MB |
| Funding của các đồng được chọn mà chưa có | không quá **3.151** | khoảng 3 MB |

Tải sau khi khóa code. Danh sách 20 đồng mỗi tháng tính ra từ giá trị giao dịch, không chọn tay.

## Kiểm code trước khi khóa

- Số tính tay cho từng luật: chín khung, dời mức chặn, cỡ vị thế, trần 2 %, ngưỡng 20 %, SL, funding hai chiều.
- Trường hợp xấu: đồng bị gỡ giữa tháng, nến đứng yên sau khi đóng, tên hợp đồng dùng lại, thiếu nến, thiếu funding, tháng có dưới 20 đồng.
- Đổi giá sau một ngày thì mọi quyết định trước ngày đó không đổi. Giá giả không xu hướng phải ra không đạt; giá giả có xu hướng mạnh phải ra đạt.
- Chương trình viết riêng, không dùng code dự án, phải ra đúng từng ngày, từng vị thế.

## Báo cáo thêm, không dùng để xét hay chọn số

Từng năm; riêng phần mua và phần bán; riêng funding; bản chỉ mua; trần rủi ro 5 % thay cho 2 %; không có SL; 10 đồng thay vì 20; từng khung.

## Giới hạn

- Trượt giá là giả định. Ngày thị trường sập, trượt giá thật có thể lớn hơn nhiều.
- SL đặt lại mỗi ngày theo giá mở, nên nhiều ngày xấu liên tiếp vẫn cộng dồn lỗ. Trần 2 % là cho **một ngày**, không phải cho cả đợt giữ.
- Không mô phỏng cổng chặn theo tin (GĐ2). Riêng luật chặn khi funding cao (DEC-25) có thể chặn đúng lúc xu hướng mạnh.
- Không tính thuế, không tính lãi của phần vốn nằm chờ.

## Nếu đạt thì còn phải làm gì

1. **Chạy giả lập ít nhất sáu tháng**, từ dữ liệu mới. Chủ yếu để thử vận hành; sáu tháng không đủ chứng minh lãi.
2. Bot phải theo dõi thêm nhiều đồng, chọn lại 20 đồng mỗi tháng, đặt và dời 20 SL mỗi ngày. Hiện chưa có.
3. Đổi quyết định cũ:

| Quyết định | Hiện tại | Phải đổi thành |
| --- | --- | --- |
| DEC-02, DEC-03 | BTC + ETH, khung H1 | 20 đồng lớn nhất, khung ngày, chỉ cho chiến lược này |
| DEC-32 | Phải có nhận định thị trường | Không áp dụng cho chiến lược này |
| DEC-36 | Hai cặp cộng lại ≤ 2 % | **Giữ mức 2 %**, tính cho mọi vị thế |
| DEC-38, 43 | Một mức trượt giá, funding dự phòng | Mức riêng cho chiến lược này |
| DEC-42 | Một lệnh một lúc | Tối đa 20 vị thế một lúc |

## Quyết định đã ghi

| Mã | Nội dung |
| --- | --- |
| DEC-68 | Luật `trend-1` và danh sách 616 hợp đồng như trên, giữ trần rủi ro 2 % vốn |
| DEC-69 | Tám điều kiện đạt, gồm mức 5 %/năm cho 4/2025 – 11/2026; là lần thử thứ tư; trượt thì bỏ hẳn họ xu hướng |
