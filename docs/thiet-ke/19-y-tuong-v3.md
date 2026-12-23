# Ý tưởng cho chiến lược v3

> 2026-12-23. **Ý G đã kiểm: KHÔNG ĐẠT, bỏ** ([`21`](21-ban-dong-bi-bao-go.md)). Phần dưới giữ nguyên như lúc viết, trước khi chạy thử lời lỗ của bất kỳ ý nào.
> Đã bỏ: v1 phá vỡ giá ([`13`](13-kiem-chien-luoc.md)), thu funding hai chân ([`16`](16-thu-funding-buoc-1.md)). Các ý B, C và danh sách đã loại: [`15-y-tuong-v2.md`](15-y-tuong-v2.md).
> Ý G là **lần thử thứ ba** trong tối đa năm lần trên dữ liệu 2020 – 11/2026 (DEC-52).

## Kết luận trước

- **Chưa ý nào đủ chắc để chạy thử lời lỗ ngay.**
- **Khuyên: làm bước kiểm khả thi cho ý G, bán đồng vừa bị báo gỡ.** Đây là ý duy nhất vừa có nguồn lãi khác hẳn v1, vừa chưa bị funding ăn hết. Nhưng còn một câu hỏi có thể loại nó ngay: sau khi sàn báo gỡ, hợp đồng còn giao dịch được bao lâu. Bước này không tính lời lỗ nên **không tốn lượt thử**.
- **Ý F, theo xu hướng trên nhiều đồng,** có bằng chứng đã công bố mạnh nhất nhưng cùng họ với v1, tức đang bị loại bởi luật của người dùng ("v2 phải có nguồn lãi khác hẳn").
- **Không thử D và E.**

## So sánh

| | D. Bán đồng mới lên sàn | E. Bán trước ngày mở khóa token | F. Theo xu hướng, khoảng 20 đồng | G. Bán đồng vừa bị báo gỡ |
| --- | --- | --- | --- | --- |
| Ai trả tiền | Người mua đuổi đồng mới | Như D, có lịch biết trước | Không rõ: người phản ứng chậm, người đu theo muộn | Người đang giữ, buộc phải bán trước hạn |
| Giá có đi đúng hướng không | Có, bằng chứng mạnh | Có, bằng chứng trung bình | Có, tới đầu 2025 | Có, một nguồn, chưa rõ có đúng cho hợp đồng Futures không |
| Còn lãi **sau** funding và phí không | **Nghiêng về không** | Chưa ai chứng minh | Có, do chính tác giả báo | **Chưa ai đo** |
| Dữ liệu cần thêm | khoảng 115 MB, miễn phí | Lịch mở khóa đúng như lúc đó: thấy ở gói trả phí | khoảng 41 MB, miễn phí | Giờ sàn báo gỡ: phải tự gom |
| Phải đổi | DEC-02, 36, 42 | DEC-02, 36, 42 | DEC-02, 36, 42 và luật "không lấy biến thể của v1" | DEC-02, có thể DEC-42 và luật SL |

## D. Bán đồng mới lên sàn, mua BTC + ETH để bù

Khi Binance mở hợp đồng cho một đồng mới, bán đồng đó sau ngày đầu, giữ 30 ngày, đồng thời mua BTC và ETH cùng giá trị.

**Lãi từ đâu.** Quỹ, đội dự án, người nhận token miễn phí có giá vốn rất thấp nên bán ra bất kể giá, trong khi người mua mới trả giá cao vì đồng đang nóng. **Vì sao có thể còn:** bán khống đồng mới dễ bị ép, vốn lớn ngại vào.

**Bằng chứng ủng hộ: giá đúng là giảm**

- Mọi đồng USDT Binance niêm yết 2021–2026, tính cả đồng đã chết (470 lần): trung vị −11,5 % sau 7 ngày, **−21,5 % sau 30 ngày**, chỉ 29 % tăng ([Asalio](https://github.com/Asalio123/binance-listing-study)). Chưa trừ biến động chung của thị trường, chưa có funding.
- Một thử nghiệm khóa luật trước, đúng cách làm này: 155 lần từ 07/2020 tới 05/2023, đồng mới kém rổ đồng cũ **8,2 % mỗi 30 ngày**; 90 lần sau đó kém 7,1 %. Nhưng bán không có chân bù thì lần lượt +0,109 R và **−0,06 R**, tác giả ghi "không kết luận được" ([EXP-026](https://github.com/Analysis-King/NexusTrade/pull/19)). Trang không nói có tính funding hay không.
- [Robot James](https://robotjames.substack.com/p/shorting-perp-listings-on-binance): giá trung bình giảm trong khoảng 100 ngày sau niêm yết, và cảnh báo làm đơn giản thì có thể cháy tài khoản. Chỉ đọc được phần miễn phí.

**Bằng chứng chống lại: tiền đó đã nằm trong funding**

- **Tôi đo chi phí funding của bên bán** trên 470 lần niêm yết trong kho đã tải ở lần thử 2 (đồng có Spot, ngày 1 tới 31; cửa sổ chốt trước khi đo, không đụng tới giá):

| Năm lên sàn | Số lần | Trung bình bên bán nhận trong 30 ngày | Trung vị |
| --- | --- | --- | --- |
| 2020 | 69 | +0,4 % | +1,0 % |
| 2021 | 56 | +5,0 % | +3,3 % |
| 2022 | 23 | −1,7 % | −0,7 % |
| 2023 | 93 | −1,3 % | +0,7 % |
| 2024 | 102 | +0,4 % | +0,9 % |
| 2025 | 108 | **−4,8 %** | −0,7 % |
| 2026 | 19 | **−9,7 %** | −4,8 % |

  Lần xấu nhất: người bán phải trả 58 % giá trị vị thế trong 30 ngày. Nhiều người cùng bán đồng mới nên giá thuê vị thế bán tăng lên.

- **Bài kiểm sát nhất, đã trừ phí, trượt giá và funding thật:** 691 hợp đồng từ 2022. Mua đồng mới 3–30 ngày tuổi, bán đồng đã lâu: −0,065 % mỗi ngày, khoảng 95 % từ −0,164 % tới +0,032 %. Lấy ngược dấu, tức ý D, thì ước giữa chỉ khoảng 2 % mỗi 30 ngày, còn phải trừ phí của chính nó, và **không phân biệt được với 0** ([Daru](https://daru.finance/alpha/market-maturity)).

**Ước lãi còn lại mỗi lần 30 ngày** (hiệu ứng 7,6 %, trừ khớp lệnh 0,54 %, funding chân bù khoảng 0,5 %, funding chân bán theo bảng trên):

| | Cả giai đoạn | Mức funding 2025 |
| --- | --- | --- |
| Còn lại | khoảng 5,5 % | khoảng **1,7 %** |
| Lãi mỗi năm trên vốn, giữ luật tổng rủi ro mở ≤ 2 % (DEC-36), SL ở +40 % | khoảng 3 % | khoảng **1 %** |

Với DEC-36 thì tổng giá trị bán khống chỉ được 5 % vốn, nên **dù ý này đúng, lãi vẫn thấp hơn mức 5 % lấy theo lãi gửi USDC** ở [văn bản 16](16-thu-funding-buoc-1.md). Muốn đáng công phải nới tổng rủi ro lên khoảng 10 % ở nhóm đồng dễ bị ép nhất. Trái nguyên tắc số 1.

**Số lần:** 81, 59, 26, 99, 131, 242 hợp đồng mới mỗi năm từ 2020 tới 2025. Năm 2026 có 297 nhưng nhiều cái là **cổ phiếu Mỹ** (AAPL, AMZN…), phải lọc ra.

**Cái gì chứng tỏ nó sai:** lãi sau mọi chi phí ở riêng 2025 – 11/2026 không dương.

## E. Bán trước ngày mở khóa token

Bán khoảng 30 ngày trước đợt mở khóa lớn, mua BTC + ETH để bù, đóng quanh ngày mở khóa.

- **Lãi từ đâu:** như D, nhưng ngày bán biết trước. **Vì sao yếu:** lịch công khai nên ai cũng làm được.
- **Ủng hộ:** Keyrock xem hơn 16.000 lần mở khóa, 90 % tạo áp lực giảm, và khuyên thoát ra 30 ngày trước ([Keyrock](https://keyrock.com/from-locked-to-liquidity-what-16000-token-unlocks-teach-us/)). Chỉ có 40 đồng, không có kiểm định thống kê, phí hay funding.
- **Chống lại:** một phân tích 36–38 đợt lớn thấy giá giảm 15 % so với thị trường nhưng kết luận **không giao dịch riêng được**. Trang gốc đã gỡ, tôi chỉ thấy qua đoạn trích tìm kiếm nên coi là yếu.
- **Vướng nhất là dữ liệu:** lịch mở khóa hay bị sửa về sau. Dùng lịch hôm nay để kiểm quá khứ là nhìn trước tương lai. Bản "đúng như lúc đó" chỉ thấy ở gói trả phí của Tokenomist.
- **Cái gì chứng tỏ nó sai:** không hơn bán cùng đồng đó vào ngày ngẫu nhiên.

## F. Theo xu hướng trên khoảng 20 đồng lớn

Mỗi ngày xét từng đồng trong 20 đồng giao dịch nhiều nhất **lúc đó**. Đồng nào đang lên theo nhiều khung (từ 5 tới 360 ngày) thì mua, đang xuống thì bán. Đồng biến động mạnh thì vị thế nhỏ lại.

**Khác v1 ở đâu.** Cùng ý "giá đang chạy thì chạy tiếp", nên **là họ hàng của v1**, không phải nguồn lãi khác. Khác ở ba chỗ: khoảng 20 đồng thay vì 2, trung bình nhiều khung thay vì một bộ số, nến ngày thay vì H4. V1 không chứng minh được gì một phần vì chỉ có hai đồng: khoảng tin cậy của nó còn chứa cả mức lãi khá.

> **Cập nhật 2026-12-23:** người dùng đã bỏ luật "nguồn lãi khác hẳn" cho ý này (DEC-67), luật đầy đủ ở [`22`](22-xu-huong-20-dong.md). **Đã kiểm: KHÔNG ĐẠT, bỏ hẳn họ xu hướng.** Đọc bản gốc thấy hai chỗ dưới đây ghi chưa đủ: Sharpe trên 1,5 là của bản **chỉ mua**, bản mua lẫn bán là 1,24; và bài **không tính funding**.

**Bằng chứng ủng hộ**

- Zarattini, Pagani, Barbon (2025): 20 đồng thanh khoản nhất, sau phí, Sharpe trên 1,5, alpha 10,8 %/năm so với Bitcoin ([tóm tắt](https://concretumgroup.com/catching-crypto-trends-a-tactical-approach-for-bitcoin-and-altcoins/)). Dữ liệu tới 3/2025.
- Bui và Nguyen (2026): hơn 150 hợp đồng Binance, cả mua lẫn bán, 2022–2024, sau phí và funding: Sharpe 2,41, sụt sâu nhất 12,7 %. Một luật xu hướng đơn giản hơn trong cùng bài: 1,83 ([arXiv 2602.11708](https://arxiv.org/html/2602.11708v1)). Bài tự viết, chưa phản biện; ngày kết thúc dữ liệu trong bài mâu thuẫn nhau.

**Bằng chứng chống lại**

- **Dữ liệu dừng ở 3/2025 và cuối 2024.** Tôi không tìm được kết quả nào sau phí cho giai đoạn sau đó.
- V1 yếu dần theo thời gian: +0,137 R, +0,068 R, +0,022 R, và không hơn vào lệnh ngẫu nhiên.
- Bài Zarattini chỉ mua. Lãi có thể chủ yếu đến từ việc coin tăng giá nhiều năm.
- Các đồng thường cùng lên cùng xuống, nên 20 đồng không phải 20 cơ hội độc lập.

**Kiểm được không.** Cần một năm đầu để tính khung dài nhất nên còn khoảng 5,9 năm. Ở mức tin cậy 99 %: Sharpe thật 1,5 thì cơ hội qua riêng điều kiện này khoảng 86 %; 1,0 thì 44 %; 0,7 thì 19 %. Còn các điều kiện khác nên cơ hội đạt cả bộ thấp hơn.

**Luật sơ bộ** (lấy từ bài báo, không lấy từ kết quả v1)

- 20 đồng có giá trị giao dịch 30 ngày lớn nhất, gồm cả đồng về sau bị gỡ; đã lên sàn từ 1 năm.
- Chín khung 5, 10, 20, 30, 60, 90, 150, 250, 360 ngày, tính trung bình, không chọn khung. (Bài báo dùng chín khung từ 5 tới 360; danh sách chính xác phải đối chiếu bản gốc trước khi chốt.)
- Cả mua lẫn bán. Tính đủ funding thật.

**Chi phí:** nếu mỗi đồng đổi vị thế trọn vòng 10–20 lần mỗi năm, phí 0,05 % và trượt giá 0,10 % mỗi lần khớp thì tốn 3–6 %/năm trên giá trị vị thế. Đây là giả định.

**Dữ liệu:** nến ngày của mọi hợp đồng USDT, 24.050 file, 41 MB, từ data.binance.vision. Funding đã có 481 đồng, thiếu các đồng không có Spot.

**Cái gì chứng tỏ nó sai** (bất cứ điều nào)

1. Không hơn việc **mua giữ đúng 20 đồng đó ở cùng mức biến động**. Đây là bẫy lớn nhất.
2. Không hơn 99 % số lần vào ngẫu nhiên cùng tần suất, cùng tỉ lệ mua / bán.
3. Riêng 4/2025 – 11/2026, phần **chưa bài báo nào xem**, không dương.
4. Bỏ đồng tốt nhất và 1 % số lệnh tốt nhất thì hết lãi.

**Phải đổi:** DEC-02 (nhiều đồng), DEC-42 (một lệnh một lúc), DEC-36 (tổng rủi ro 2 % phải chia cho khoảng 20 vị thế, mỗi lệnh rất nhỏ). Bot hiện chỉ theo dõi BTC và ETH nên đạt rồi vẫn còn nhiều việc.

## G. Bán đồng vừa bị báo gỡ

Khi Binance báo sẽ gỡ một đồng, bán hợp đồng của đồng đó, đóng trước khi sàn ngừng giao dịch.

- **Lãi từ đâu:** người đang giữ phải bán trước hạn, bên tạo thanh khoản rút đi. **Vì sao có thể còn:** mỗi lần chỉ chứa được ít tiền, dễ bị kéo giá ngược rất mạnh, nên vốn lớn không làm.
- **Ủng hộ:** 73 đồng bị gỡ thật từ 2021: giảm 28,5 % trong ngày báo, rồi **giảm thêm 51,5 %** (trung vị) từ cuối ngày báo tới lúc giao dịch cuối ([Asalio](https://github.com/Asalio123/binance-listing-study)). Tức là không cần nhanh từng giây.
- **Chưa biết lúc viết bản này** (điều 2 đã có câu trả lời ở [`20-kiem-kha-thi-bao-go.md`](20-kiem-kha-thi-bao-go.md): khoảng 6 ngày, vào được lệnh):
  1. Trang không nói số trên là giá Spot hay Futures, cũng không nói bao nhiêu đồng lúc đó có hợp đồng.
  2. Hợp đồng còn mở bao lâu sau khi báo. Một bài blog nói cả quá trình "vài ngày" và sàn cấm mở vị thế mới 30 phút trước khi đóng ([mathquant](https://blog.mathquant.com/2026/05/18/shorting-binance-delisted-perpetuals-a-grid-strategy-from-monitoring-to-auto-execution.html)), không có số thống kê. Nếu Futures đóng trước Spot nhiều ngày thì phần giảm 51,5 % phần lớn nằm ngoài tầm với.
- **Chi phí funding tôi đo được** (112 hợp đồng đã ngừng, 7 ngày cuối, cửa sổ chốt trước, không đụng tới giá): trung vị +0,1 %, trung bình **−2,8 %**, một phần mười xấu nhất từ −8,6 % trở xuống, lần xấu nhất **−97 %**. Bình thường thì rẻ, nhưng có lần đủ xóa sạch nhiều lần thắng.
- **Điểm yếu lớn nhất:** funding −97 % trong 7 ngày là dấu hiệu bị ép rất dữ. Không được đặt lệnh to.
- **Số lần:** trong kho có 24, 30, 41 hợp đồng ngừng ở 2024, 2025, 2026, rơi vào 74 ngày khác nhau tính cả các năm trước. Một phần là đổi tên hay gộp token chứ không phải bị gỡ, phải lọc ra.
- **Kiểm được không:** đo lại ở [bước khả thi](20-kiem-kha-thi-bao-go.md): 71 lần nhưng chỉ 26 ngày báo khác nhau, nên lãi thật phải từ khoảng 17–24 % mỗi lần mới dễ chứng minh ở mức 99 %.
- **Bước kiểm khả thi, chỉ về thời gian và số lần:** gom giờ Binance đăng thông báo gỡ từ trang thông báo công khai, đối chiếu với giờ hợp đồng ngừng. **Không xem giá sau khi báo.** Đề xuất dừng luôn nếu có ít hơn 60 lần mà hợp đồng còn mở từ 24 giờ trở lên sau khi báo.
- **Cái gì chứng tỏ nó sai:** không đủ số lần ở bước khả thi; hoặc sau funding và phí không hơn bán ngẫu nhiên các đồng nhỏ khác trong cùng ngày.

## Đã xem và loại

| Ý tưởng | Vì sao loại |
| --- | --- |
| Nhịp 15 phút của máy giao dịch tự động (BTC, ETH) | Có thật và rất chắc về thống kê, nhưng chỉ khoảng 0,005 % mỗi lần, phí một vòng là 0,10 % ([arXiv 2607.09426](https://arxiv.org/html/2607.09426v2)) |
| Bán khống mọi đồng nhỏ, mua BTC | Đồng nhỏ đúng là thua BTC lâu dài, nhưng các đợt đồng nhỏ tăng mạnh làm lệnh bán chạm SL hàng loạt (EXP-026); không tìm được bài kiểm nào sau phí |
| Theo giờ trong ngày sau khi có ETF | Không tìm được bằng chứng nào còn lãi sau phí |

## Khuyên gì

**1. Làm bước kiểm khả thi của G trước.** Rẻ, không tốn lượt thử, và trả lời đúng câu hỏi có thể loại ý này. Qua được thì mới viết luật và điều kiện đạt để người dùng duyệt.

**2. Không thử D và E.** Funding bên bán của D tăng mạnh từ 2025, và bài kiểm sát nhất (Daru, 2022–2026, đã trừ chi phí thật) không thấy lãi rõ. E vướng dữ liệu.

**3. F chỉ đáng thử nếu người dùng tự bỏ luật "không lấy biến thể của v1".** Luật đó có lý do đúng: thử lại một họ cho tới khi có bản đạt là tự lừa mình. Điều khác lần này: bộ số lấy từ bài đã công bố chứ không từ kết quả v1, dự án chưa xem giá của đồng nào ngoài BTC và ETH, và có 20 tháng dữ liệu mà bài báo chưa xem. Nếu trượt thì **bỏ hẳn họ xu hướng**, không thử bản thứ ba.

**4. G không khả thi và người dùng không muốn F thì nên dừng tìm.** Bot vẫn dùng được làm người canh cho lệnh tự đánh: tính khối lượng và giá thanh lý, chặn quanh giờ ra tin, báo Telegram. Phần này không cần chiến lược nào đạt.

## Điều kiện đạt (sẽ viết đủ rồi mới xin duyệt)

Giữ như lần thử 2: mức tin cậy 99 %, các điều ở mục "Cái gì chứng tỏ nó sai", trượt giá gấp đôi vẫn dương, sụt vốn ≤ 30 %, chương trình đối chiếu viết riêng. Trình tự: viết luật → người dùng duyệt → khóa code → tải dữ liệu → chạy chính thức **một lần**.

## Giới hạn

- Hầu hết nguồn là bài tự công bố, chưa phản biện. GSR, BitMEX và Animoca không đọc được bản gốc nên không dùng số của họ.
- Mức 7,6 % ở phần ước của ý D là trung bình hai số của EXP-026, so với rổ đồng cũ chứ không phải với BTC + ETH. Không rõ số đó đã trừ funding chưa; nếu rồi thì phần ước ở trên trừ hai lần.
- Bảng funding chỉ gồm đồng có Spot. Năm 2025 có 242 hợp đồng mới, chỉ 109 có Spot trong kho; phần còn lại chưa đo. Năm 2026 chỉ có 19 lần nên số −9,7 % rất thô.
- **Bẫy dữ liệu:** 91 trong 113 hợp đồng đã ngừng funding vẫn có file nến tới 11/2026, và 50 trong 113 có đuôi funding giữ nguyên một giá trị sau khi ngừng. Không được dùng "còn file" để biết đồng còn giao dịch. Số ở ý G đã bỏ phần đuôi đó; ngày ngừng là suy ra, chưa đối chiếu với thông báo của sàn.
