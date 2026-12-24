# Chiến lược v1: phá vỡ đỉnh / đáy 20 nến H4 (`breakout-1`)

> **Đã kiểm 2026-12-23: KHÔNG ĐẠT, bỏ** ([`13-kiem-chien-luoc.md`](13-kiem-chien-luoc.md)). Không dùng để đặt lệnh. Văn bản giữ nguyên như lúc duyệt để tra lại.
> Người dùng duyệt 2026-12-23 (STR-01, DEC-40..44). Code: `strategy/breakout.py`, `contracts/strategy.py`. Luật đã khóa: đổi bất kỳ số nào là chiến lược khác, phải đổi tên `breakout-1` và duyệt lại.
> Đây là **giả thuyết**, chưa có bằng chứng là có lãi. Mọi con số dưới đây viết ra **trước** khi xem lời lỗ; GĐ6 kiểm đúng các luật này, không chỉnh số cho đẹp.

## Ý tưởng

Khi giá đóng cửa vượt đỉnh cao nhất của khoảng 3 ngày qua, đi theo chiều đó. Sai thì cắt sớm, đúng thì giữ tới khi giá quay đầu. Phần lớn lệnh dự kiến **thua nhỏ**; nếu có lãi thì lãi đến từ ít lệnh thắng lớn.

## Luật

Mọi phép tính chỉ dùng nến H4 **đã đóng** của sàn thật (DEC-12). Nến H4 đóng lúc 7, 11, 15, 19, 23, 3 giờ Việt Nam.

| | Mua | Bán |
| --- | --- | --- |
| **Vào khi** nến H4 vừa đóng có giá đóng | cao hơn đỉnh cao nhất của **20** nến H4 trước nó | thấp hơn đáy thấp nhất của **20** nến H4 trước nó |
| **SL ban đầu** | giá đóng − **2** × ATR14 (H4) | giá đóng + 2 × ATR14 (H4) |
| **Dời SL**, mỗi khi một nến H4 đóng | lên đáy thấp nhất của **10** nến H4 gần nhất, nếu cao hơn SL cũ | xuống đỉnh cao nhất của 10 nến H4 gần nhất, nếu thấp hơn SL cũ |
| **Ra khi** | giá chạm SL | giá chạm SL |

- **Không có mức chốt lời cố định.** SL dời theo giá chính là chỗ chốt lời. Đặt chốt lời gần sẽ cắt mất ít lệnh thắng lớn mà luật này trông vào.
- **ATR14** tính trên đúng 500 nến H4 gần nhất, như phân tích kỹ thuật. **SL làm tròn** theo bước giá của sàn về phía giá vào, để không lỗ quá mức đã tính.
- **SL không bao giờ nới ra.** Mức SL mới đã bị giá vượt qua lúc định dời → đóng lệnh ngay bằng lệnh thị trường.
- **Lệnh vào** là lệnh thị trường. SL đặt trên sàn ngay khi khớp. Đề xuất kích hoạt SL theo giá mark, cùng loại giá sàn dùng để thanh lý; chốt ở GĐ9.
- **Đang có lệnh thì bỏ qua mọi tín hiệu**, kể cả ngược chiều hoặc của cặp kia. Không nhồi lệnh, không đảo chiều, không gỡ lỗ bằng lệnh lớn hơn. Lệnh đóng rồi thì xét lại từ đầu, kể cả ở chính nến H4 vừa chạm SL khi nến đó đóng.
- **Hai cặp cùng có tín hiệu ở một nến:** chọn ETH, vì phí chiếm phần rủi ro nhỏ hơn và cần ít vốn hơn (bảng dưới).
- **Khối lượng và đòn bẩy** do phần đã làm ở [`11-khoi-luong-don-bay.md`](11-khoi-luong-don-bay.md) tính, theo giá lúc vào thật. Chiến lược không tự chọn hai số này.

## Khi nào đứng ngoài

Tín hiệu có hạn **60 phút** từ lúc nến đóng. Trong hạn đó, bot vào ngay khi mọi điều sau đều đúng; hết hạn thì bỏ, chờ nến H4 sau.

| Điều kiện | Nguồn |
| --- | --- |
| Có đủ **500 nến H4** liền nhau, không thiếu, không đứng giá | như khung lớn của phân tích kỹ thuật |
| Có nhận định thị trường còn hạn (DEC-32) | GĐ4 |
| Cổng chặn đang mở: tin, giá chạy mạnh, funding, chênh lệch, gỡ cặp | GĐ2, DEC-16..27 |
| Giá hiện tại vẫn ở ngoài đỉnh / đáy 20 nến, và cách giá đóng ≤ **0,5** ATR | tránh đuổi giá và tránh vào khi phá vỡ đã hỏng |
| Có hồ sơ rủi ro, khối lượng đủ mức tối thiểu của sàn, chưa chạm mức lỗ ngày / tuần | GĐ5 bước 2, 5, 6 |

- **Vì sao 60 phút:** nến phá vỡ thường là nến mạnh. Ở 17 % (BTC) và 23 % (ETH) số tín hiệu, giờ cuối có biên độ đủ lớn để cổng chặn **có thể** đang đóng. Chỉ chờ vài phút thì sẽ bỏ đúng những cú phá vỡ mạnh nhất.
- **Đang giữ lệnh mà mất nhận định, mất dữ liệu hoặc cổng chặn đóng:** không đóng lệnh vì lý do đó. SL trên sàn vẫn còn; thiếu nến H4 thì giữ nguyên SL và cảnh báo.
- **Giữ lệnh qua giờ ra tin:** vẫn giữ. Lúc đó SL có thể khớp xấu hơn mức trượt dự phòng 0,10 %; GĐ6 phải báo riêng các lệnh này.
- **Không dùng để lọc lệnh:** nhãn có xu hướng / đi ngang, khung D1, funding, open interest, long/short. Đã đo ở GĐ3, GĐ4: chưa số nào báo trước được hướng giá. Mỗi bộ lọc thêm vào là một cơ hội tự khớp với quá khứ. Các nhãn này vẫn được lưu cùng lệnh để GĐ6 xem lại.

## Trong code

- Job `STRATEGY` chạy khi nến H4 đóng, kết quả lưu trong `job_log`, `ct-replay` tính lại được. API `GET /api/strategy`, thẻ ở trang Tổng quan.
- **Một nến một đề xuất:** mã đề xuất tính từ tên chiến lược, cặp và giờ đóng nến, nên chạy lại hay sàn sửa nến vẫn ra cùng mã. Lịch sử giữ bản tạo đầu tiên.
- `TradeProposal.entry_problem(giá, giờ)` trả lời còn được vào không; `trail()` tính mức SL mới. Cổng duyệt gọi hàm đầu; `trail()` chờ GĐ8.
- Làm tròn SL theo bước giá thuộc phần khối lượng (`stop_on_tick`).

## Vì sao chọn như vậy

**Vì sao H4, không phải H1 (DEC-03).** Cùng một luật, đếm trên 2 năm nến thật. "R" là khoảng lỗ từ giá vào tới SL. Funding tính ở mức 0,01 % mỗi 8 giờ.

| Khung | Cặp | Tín hiệu / năm | SL cách giá vào (trung vị) | Giữ lệnh (trung vị) | Phí + trượt giá + funding mỗi lệnh |
| --- | --- | --- | --- | --- | --- |
| H1 | BTC / ETH | 309 / 288 | 1,16 % / 1,86 % | 0,5 ngày | **0,21 R / 0,13 R** |
| **H4** | BTC / ETH | 76 / 73 | 2,43 % / 3,80 % | 2 ngày | **0,12 R / 0,07 R** |
| D1 | BTC / ETH | 11 / 13 | 5,76 % / 9,41 % | 16 ngày | 0,12 R / 0,07 R |

H1 tốn phí gần gấp đôi cho cùng mức rủi ro, nên cần lợi thế lớn hơn nhiều mới hòa vốn. D1 mỗi năm chỉ hơn chục lệnh, không đủ để biết có lãi thật hay do may. H1 vẫn là khung chính của các bản phân tích; chỉ tín hiệu vào lệnh dùng H4.

**Vì sao 20 / 10 / 2 ATR.** Đây là bộ số kinh điển của cách giao dịch theo phá vỡ, có từ nhiều chục năm trước crypto. Lấy nguyên để **không phải chọn số trên dữ liệu của mình**; chỉ dùng ATR14 đã có sẵn trong code thay cho ATR20 của bản gốc. Không có căn cứ nào nói đây là bộ số tốt nhất.

**Một lệnh một lúc.** Tổng rủi ro hai cặp tối đa 2 % (DEC-36), nên một lệnh đủ 2 % là hết chỗ. Hai năm qua có 296 tín hiệu; chỉ giữ một lệnh một lúc còn 173 lệnh, khoảng **87 lệnh mỗi năm**.

**Điều đã biết chống lại ý tưởng này**

- Các luật theo xu hướng đơn giản đã đo ở [`10-nhan-dinh-thi-truong.md`](10-nhan-dinh-thi-truong.md): xu hướng H4 chỉ cho +0,11 % (BTC), +0,07 % (ETH) sau 24 giờ, không tách được khỏi số 0 và chưa trừ phí. Luật phá vỡ có họ hàng gần với chúng.
- Có nghiên cứu báo kết quả tốt với cùng họ luật trên crypto ([Zarattini và cộng sự, 2025](https://ideas.repec.org/p/chf/rpseri/rp2580.html); mới đọc phần tóm tắt). Nhưng họ gộp nhiều độ dài kênh giá và xoay vòng 20 đồng coin, khác hẳn hai cặp ở đây. Không coi là bằng chứng cho bản này.

## Tiền: những điều cần biết trước khi duyệt

**Vốn tối thiểu** để lệnh nhỏ nhất của sàn không vượt mức rủi ro (theo giá 2 năm qua):

| Rủi ro mỗi lệnh | BTC: nửa số lệnh / 95 % số lệnh | ETH: nửa số lệnh / 95 % số lệnh |
| --- | --- | --- |
| 2 % | 119 / 192 USDT | 44 / 69 USDT |
| 1 % | 238 / 384 USDT | 89 / 138 USDT |

**Vốn có thể sụt sâu ngay cả khi chiến lược có lãi thật.** Mô phỏng 20.000 lần, 5 năm, 87 lệnh mỗi năm. Tỉ lệ thắng và mức lãi là **số giả định để minh họa, không phải dự báo** cho luật này:

| Giả định | Rủi ro mỗi lệnh | Sụt vốn sâu nhất: thường gặp | Trường hợp xấu (1/20) |
| --- | --- | --- | --- |
| Có lãi, trung bình +0,2 R mỗi lệnh | 2 % | 38 % | 59 % |
| | 1 % | 21 % | 35 % |
| | 0,5 % | 11 % | 19 % |
| Không có lợi thế, trung bình 0 R | 2 % | 54 % | 77 % |
| | 1 % | 31 % | 51 % |

Trong giả định có lãi, chuỗi thua dài nhất thường là 11 lệnh liền. 2 % là mức **trần** (DEC-05); mức đang dùng chỉnh ở khối Năm số của bạn (phần tự động vẫn bị kẹp ở 2 %, DEC-87).

**Funding dự phòng phải tăng.** 0,03 % (DEC-38) là ba kỳ, trong khi lệnh H4 thường giữ 2 ngày và có khi tới 2 tuần. Theo funding thật, 13 % (BTC) và 23 % (ETH) số lệnh đã trả quá 0,03 % trước khi SL kịp dời qua giá vào; nhiều nhất là 0,10 %. Vì vậy dự phòng **0,10 %** (DEC-43), lệnh nhỏ đi khoảng 2 %.

## GĐ6 kiểm thế nào

Viết trước để sau này không tự nới tiêu chuẩn.

**Dữ liệu.** Kho công khai của Binance có nến và funding từ 01/2020.

| Đoạn | Thời gian | Đã nhìn chưa |
| --- | --- | --- |
| A | 2020 – 2021 | chưa, nhưng ai cũng biết đây là lúc giá chạy rất mạnh |
| B | 01/2022 – 11/2024 | chưa |
| C | 12/2024 – 12/2026 | **đã nhìn một phần**: các luật xu hướng ở GĐ3, GĐ4. Với luật này mới đếm số lệnh, thời gian giữ, chi phí; chưa xem lời lỗ |

**Đạt khi đủ cả năm điều:**

1. Có ít nhất **400 lệnh** trên cả ba đoạn. Ít hơn thì coi là chưa đủ để kết luận, tức là không đạt.
2. Lãi trung bình mỗi lệnh sau mọi chi phí, tính cả ba đoạn, có khoảng tin cậy 95 % **nằm hẳn trên 0**. Nếu nhịp như hai năm đã đo thì có khoảng 580 lệnh, và trung bình phải cỡ 0,14 R trở lên (ước với độ phân tán 1,75 R mỗi lệnh).
3. Lãi trung bình **dương ở riêng đoạn B và riêng đoạn C**. Chỉ lãi nhờ 2020–2021 thì không đạt.
4. Vẫn dương khi trượt giá **gấp đôi** (0,04 % lúc vào, 0,20 % khi chạm SL).
5. Vốn sụt sâu nhất **≤ 30 %** ở mức rủi ro sẽ dùng. Vượt thì hạ mức rủi ro, không sửa luật.

**Cách chạy**

- Khóa code trước, rồi mới tải dữ liệu đoạn A, B. Chạy **một lần** cho kết quả chính thức.
- Dùng nến 1 phút cho giờ vào, SL và cổng giá chạy mạnh. Giá nhảy qua SL thì khớp ở giá xấu hơn. Dùng funding thật.
- Lịch tin 2020–2024 có thể không dựng lại đủ; khi đó báo cáo phải nói rõ là thiếu cổng tin.
- Báo cáo thêm, **không dùng để chọn số**: các bộ số lân cận (10/5, 55/20, SL 1,5 và 3 ATR), so với vào lệnh ngẫu nhiên cùng cách ra, từng chiều mua / bán, từng cặp.
- **Không đạt thì bỏ v1.** Không chỉnh số rồi chạy lại trên cùng dữ liệu. V2 phải là ý tưởng khác, và báo cáo ghi rõ đây là lần thử thứ mấy.

Đạt cả năm điều vẫn chưa phải là được dùng tiền thật: còn chạy giả lập (GĐ8), Testnet (GĐ9) và người dùng duyệt LIVE (GĐ10).

## Đã duyệt (2026-12-23)

| Mã | Nội dung | Khác quyết định cũ |
| --- | --- | --- |
| DEC-40 | Tín hiệu vào lệnh dùng nến **H4** | DEC-03 (khung chính H1) giữ cho các bản phân tích |
| DEC-41 | Luật vào, SL, dời SL và khi nào đứng ngoài như trên; đánh cả hai chiều; không chốt lời cố định | mới |
| DEC-42 | Một lệnh một lúc cho cả hai cặp; cùng lúc thì chọn ETH | chặt hơn DEC-36 |
| DEC-43 | Funding dự phòng **0,10 %** cho chiến lược này | thay mức 0,03 % của DEC-38 |
| DEC-44 | Năm điều kiện đạt ở GĐ6, gồm sụt vốn tối đa 30 % | mới |

## Giới hạn

- Số tín hiệu, thời gian giữ, funding và vốn tối thiểu đo trên 12/2024 – 12/2026; giai đoạn khác có thể khác nhiều.
- Riêng khung H4 đã đếm lại bằng một cách viết khác, trên nến H4 thật trong DB: khớp.
- Trượt giá vẫn là số giả định. Mỗi 0,05 % sai lệch ở trượt giá đổi khoảng 0,02 R mỗi lệnh BTC.
- Tỉ lệ tín hiệu có thể bị cổng chặn giữ lại ước từ nến H1 nên là mức cao nhất có thể; số thật cần nến 1 phút.
