# Ý tưởng cho chiến lược v2

> Người dùng chọn **bước 1 của ý A** ngày 2026-12-23 (DEC-51); luật ở [`16-thu-funding-buoc-1.md`](16-thu-funding-buoc-1.md). Lúc viết trang này chưa có luật nào được duyệt, chưa viết code, **chưa chạy thử lời lỗ** của ý tưởng nào. Các số dưới đây chỉ là số lần xảy ra, chi phí, dung lượng và số của người khác công bố.
> **Kết quả: ý A không đạt ngay ở bước 1, bỏ** ([số liệu](16-thu-funding-buoc-1.md)). Còn ý B và C, trang này không khuyên thử ý nào.
> V1 và lý do bỏ: [`13-kiem-chien-luoc.md`](13-kiem-chien-luoc.md).

## Kết luận trước

- **Giữ nguyên khung hiện tại (chỉ BTC + ETH, chỉ Futures) thì không ý nào đáng thử.** Ý C là ý duy nhất vừa khung đó, và bằng chứng đang nghiêng về phía nó sai.
- **Nếu chấp nhận thêm giao ngay (Spot) và nhiều đồng coin:** nên thử **ý A, thu funding bằng hai chân**, nhưng chỉ **bước 1**: một phép tính loại nhanh trên 23 MB dữ liệu, chưa đụng tới bot. Lý do ở cuối trang.
- Ý A có đạt thì cũng là lãi nhỏ và đều, không phải lãi lớn. Khả năng không đạt là thật: nguồn lãi này đã co lại mạnh từ 2024.

## So sánh

| | A. Thu funding hai chân | B. Mua đồng bị ghét, bán đồng được chuộng | C. Đi ngược cú thanh lý dây chuyền |
| --- | --- | --- | --- |
| Ai trả tiền | Người mua bằng đòn bẩy | Người mua đuổi các đồng đang nóng | Người bị thanh lý, phải bán bằng mọi giá |
| Có phải đoán hướng giá không | Không | Đoán đồng nào hơn đồng nào | Có |
| Bằng chứng nguồn lãi có thật | Mạnh, nhưng đang cạn | Yếu | Yếu, nghiêng về sai |
| Dữ liệu cần thêm | 23 MB (bước 1); tối đa khoảng 1,4 GB (bước 2) | khoảng 0,7 GB | khoảng 32 MB |
| Dữ liệu chưa ai trong dự án xem | Gần hết | Gần hết | OI trước 12/2024 |
| Kiểm xong có kết luận được không | Được | Gần như không | Chỉ khi lợi thế lớn |
| Quyết định phải đổi | DEC-01, 02, 09, 25, cách tính rủi ro | DEC-02, 36, 42 | Không |

## A. Thu funding bằng hai chân

Mua một đồng coin ở thị trường giao ngay, đồng thời bán đúng lượng đó ở hợp đồng vĩnh cửu. Giá lên hay xuống thì hai chân bù nhau. Phần còn lại là funding mà bên mua trả cho bên bán.

**Lãi từ đâu.** Người muốn mua bằng đòn bẩy trả tiền để giữ vị thế. Nghiên cứu của BIS quy khoản này cho nhà đầu tư nhỏ chạy theo xu hướng, cộng với việc ít vốn chịu đứng phía đối diện; trung bình nhiều năm trên 10 %/năm ([BIS 1087](https://www.bis.org/publ/work1087.htm)).

**Vì sao chưa mất.** Với BTC và ETH thì **gần như đã mất**:

- Đo ở [`08-vi-the.md`](08-vi-the.md): hai năm qua funding chưa lần nào vượt 0,01 % mỗi 8 giờ, và âm 18–22 % số kỳ.
- Bài tổng quan của Borri và cộng sự: Sharpe của cách này giảm từ 2024 và chuyển **âm** trong 2025 (số tới 5/2025, chưa trừ phí) ([arXiv 2510.14435](https://arxiv.org/abs/2510.14435)).
- Một phân tích tự công bố trên 30 đồng lớn: funding trung vị 7,3 %/năm (2023), 13,4 % (2024), 2,8 % (2025), 0,6 % (tới 5/2026) ([Vine, 2026](https://bryanvine.github.io/alpha-research/paper2.html)).

Chỗ có thể còn là **đồng nhỏ lúc đang nóng**: ít chỗ cho vốn lớn, chân bán dễ bị ép. Đây là **giả thuyết, chưa đo**.

**Luật sơ bộ**

- Chỉ xét đồng có cả giao ngay và hợp đồng vĩnh cửu USDT (482 đồng từng có cả hai).
- Mở khi funding trung bình 3 ngày từ **0,03 %** mỗi 8 giờ. Đóng khi xuống dưới **0,01 %**.
- Chân bán đòn bẩy tối đa x2. Tối đa 5 đồng một lúc, vốn chia đều.

**Số lệnh.** Chỉ BTC + ETH: **0 lệnh** trong hai năm qua. Nhiều đồng: chưa biết, bước 1 sẽ đếm.

**Chi phí mỗi vòng** (mở và đóng cả hai chân, tính trên giá trị vị thế):

| | Phí + trượt giá | Số ngày thu 0,03 % / 8 giờ để hòa vốn |
| --- | --- | --- |
| BTC, ETH (trượt 0,02 % mỗi lần khớp) | 0,38 % | 4 ngày |
| Đồng nhỏ (giả định trượt 0,10 %) | 0,70 % | 8 ngày |

Phí giao ngay 0,10 % lấy từ nguồn thứ cấp, phải kiểm lại trên trang Binance. Với x2, mỗi 100 USDT vị thế cần 150 USDT vốn. Vì vậy ngay cả khi funding đứng yên ở 0,01 % suốt năm, lãi trên vốn cũng chỉ khoảng 7 % trước phí.

**Dữ liệu**

- Bước 1: funding mọi cặp USDT, gồm cả **163 cặp đã ngừng giao dịch hoặc đổi tên**: 22.633 file, 23 MB.
- Bước 2, chỉ khi bước 1 không loại: nến 1 giờ giao ngay và hợp đồng, tối đa khoảng 1,4 GB (ước từ mẫu). Chỉ cần các đồng từng có tín hiệu nên thực tế ít hơn.

**Điểm yếu**

- Giá tăng gần gấp rưỡi thì chân bán x2 bị thanh lý, trong khi lãi của chân mua nằm ở ví khác. Phải nạp thêm ký quỹ hoặc đóng sớm.
- Lúc thị trường sập, sàn có thể tự đóng chân bán đang lãi (ADL), để lại chân mua trơ trọi. Trong đợt 10/2025 có vị thế bán đã phòng hộ bị cắt như vậy ([FTI](https://www.fticonsulting.com/en/canada/insights/articles/crypto-crash-october-2025-leverage-met-liquidity)).
- Hai chân cùng nằm trên một sàn; đồng nhỏ có thể bị gỡ.
- Funding cao có thể tắt trước khi hòa phí. Một nghiên cứu về chênh lệch funding giữa các sàn mô phỏng 20 cơ hội lớn nhất, 12 cơ hội vẫn lỗ sau phí; mẫu chỉ 8 ngày và không phải cách làm này ([Zhivkov, 2026](https://www.mdpi.com/2227-7390/14/2/346)).

**Cái gì chứng tỏ nó sai.** Bước 1: tổng funding thu được trừ phí, chia cho toàn bộ vốn kể cả lúc nằm chờ, thấp hơn mức người dùng đặt trước (đề xuất **8 %/năm**), hoặc không dương ở riêng 2025 – 11/2026. Bước 1 chưa tính chênh giá giữa hai chân, nên chỉ dùng để **loại**, không dùng để kết luận là đạt.

**Phải đổi:** DEC-01 (thêm Spot), DEC-02 (nhiều đồng), DEC-09 (khóa API thêm quyền giao dịch Spot; vẫn không quyền rút), DEC-25 (cổng đang chặn mở lệnh khi funding từ 0,03 %). Luật 2 % mỗi lệnh theo SL không áp dụng được cho hai chân, phải viết luật rủi ro riêng.

## B. Mua đồng bị ghét, bán đồng được chuộng

Mỗi tuần xếp hạng các đồng lớn theo funding 7 ngày. Mua nhóm funding thấp nhất, bán nhóm cao nhất, hai bên bằng tiền nhau. Đây là bản chỉ dùng Futures của ý A: bỏ chân giao ngay thì phải chịu thêm rủi ro giá của từng đồng.

- **Lãi từ đâu:** đám đông trả funding và trả giá cao để giữ đồng đang nóng; đứng phía ngược lại thì nhận khoản đó. **Vì sao có thể còn:** phải giữ vị thế bán ở đồng đang tăng mạnh, dễ bị ép, vốn lớn khó vào.
- **Luật sơ bộ:** 30 đồng có khối lượng giao dịch lớn nhất **tại thời điểm đó**, mua 10, bán 10, đổi mỗi tuần.
- **Số lệnh:** nếu mỗi tuần đổi một nửa thì khoảng 1.000 lệnh khớp mỗi năm. **Chi phí:** khoảng 4–8 %/năm trên tổng giá trị vị thế (giả định trượt giá 0,02–0,10 %).
- **Dữ liệu:** funding 23 MB, cộng nến 1 giờ mọi cặp khoảng 680 MB (ước từ mẫu 48 cặp).
- **Điểm yếu:** phải mở rộng toàn bộ phần dữ liệu, cổng chặn, sổ rủi ro cho 30 đồng và 20 vị thế cùng lúc.

**Bằng chứng chống lại**

- Phân tích của Vine đúng với ý này: Sharpe ngoài mẫu chỉ **0,39**, năm 2023 âm, sụt sâu nhất 35 %. Funding không đoán được lãi 7 ngày sau (tương quan −0,005). Chưa tính các đồng đã chết, nên số thật có thể còn thấp hơn.
- **Không chứng minh được:** với Sharpe 0,39 thì cần khoảng 25 năm dữ liệu cho mức tin cậy 95 %. Dữ liệu có gần 7 năm; ở mức 99 %, cơ hội đạt chỉ khoảng 6 % **ngay cả khi lợi thế đó có thật**.

**Cái gì chứng tỏ nó sai:** lãi sau phí không tách khỏi 0, hoặc mất khi tính cả các đồng đã ngừng giao dịch.

**Phải đổi:** DEC-02, DEC-36 (hai cặp cộng lại ≤ 2 %), DEC-42 (một lệnh một lúc).

## C. Đi ngược cú thanh lý dây chuyền

Khi giá rơi nhanh và nhiều vị thế bị sàn đóng cưỡng bức, lệnh bán đó không quan tâm giá. Mua lại lúc đó, chờ giá hồi. Làm ngược lại với cú giá vọt lên.

- **Lãi từ đâu:** người bị thanh lý bán thấp hơn giá hợp lý. **Vì sao có thể còn:** lúc đó ít người dám đứng ra mua. Nhưng máy của các nhà tạo lập nhanh hơn bot này rất nhiều và có thể đã lấy hết phần hồi.
- **Luật sơ bộ:** trong 60 phút giá chạy từ **2 %** và open interest giảm từ **2 %** → chờ cổng chặn mở lại → vào ngược chiều, SL bằng đúng độ dài cú chạy, ra sau 24 giờ.
- **Số lệnh:** khoảng **50 mỗi năm** (98 lần trong 12/2024 – 11/2026, một lệnh một lúc). Đếm bằng hai chương trình viết khác nhau, lệch nhau do cách lấy mốc giờ: BTC 21–22 cú mỗi năm, ETH 50–57. Thời 2021–2022 nhiều hơn, tổng ước khoảng 350.
- **Chi phí:** 0,07 R khi ra theo giờ, 0,14 R khi chạm SL (SL khoảng 2,5 %, trượt giá tính gấp đôi vì vào lúc thị trường loạn).
- **Dữ liệu:** open interest 5 phút, BTC từ 09/2020, ETH từ 12/2021. Cần thêm khoảng 2.690 file, 32 MB. Kho không có số liệu thanh lý, nên open interest giảm chỉ là dấu hiệu thay thế.

**Bằng chứng chống lại**

- **100 % số cú xảy ra lúc cổng chặn đang đóng** (DEC-24), và cổng còn đóng thêm ít nhất 30 phút. Phần hồi nhanh nhất đã qua khi bot được phép vào. *(Từ 2026-12-23 luật này đã bỏ, DEC-53, nên lý do này không còn. Ba lý do dưới vẫn đứng.)*
- Đo ở [`08-vi-the.md`](08-vi-the.md): sau khi open interest giảm từ 3 % trong 24 giờ, giá 24 giờ sau chỉ chênh +0,07 % (BTC), +0,08 % (ETH), không khác 0.
- Muốn đạt mức 99 % với khoảng 350 lệnh, giá phải hồi trung bình cỡ **0,5–0,7 %** tính từ lúc vào, gấp nhiều lần số vừa nêu.
- Caporale và Plastun: đi ngược cú giá quá đà trên crypto không có lãi ([CESifo 6861](https://cesifo.org/DocDL/cesifo1_wp6861.pdf)); bài sau của họ thấy giá thường **đi tiếp** ([2020](https://link.springer.com/10.1007/s11408-020-00357-1)). Mới đọc phần tóm tắt.

**Cái gì chứng tỏ nó sai:** lãi sau phí không tách khỏi 0, hoặc không hơn vào lệnh ở giờ ngẫu nhiên cùng cách ra.

**Phải đổi:** không đổi quyết định nào; tín hiệu dùng số 5 phút thay cho nến H4 (DEC-40 chỉ áp dụng cho v1).

## Đã nghĩ tới và loại

| Ý tưởng | Vì sao loại |
| --- | --- |
| Bán quyền chọn để thu phí bảo hiểm | Có người trả thật, nhưng một cú giật giá có thể lỗ gấp nhiều lần khoản thu và không có SL nào chặn chắc. Trái nguyên tắc số 1 |
| Xoay vòng các đồng đang tăng | Họ hàng với v1. Số đẹp trong nghiên cứu là chưa trừ phí và gồm cả đồng rất nhỏ, khó bán khống |
| Chỉ mua rồi giữ | Lãi là tiền công chịu rủi ro giá giảm, không cần bot. "Chỉ mua" cũng là thứ vừa thấy từ v1 |
| Tỉ giá ETH / BTC quay về trung bình | Không chỉ ra được ai trả tiền |
| Hợp đồng vĩnh cửu so với hợp đồng quý | Chỉ cần Futures, nhưng tiền thu ở chân này gần bằng tiền trả ở chân kia |
| Theo giờ trong ngày, quanh giờ thu funding | Một vòng tốn ít nhất 0,14 %, không có người trả rõ ràng |
| Theo dòng tiền quỹ ETF | Mới có từ 2024, quá ngắn để kiểm |

## Xử lý việc đây là lần thử thứ hai

Càng thử nhiều ý trên cùng dữ liệu thì càng dễ có một ý đạt do may. Đề xuất cho v2 và các lần sau:

1. **Mức tin cậy 99 % thay cho 95 %.** Tính cho tối đa **năm** lần thử, xác suất có ít nhất một lần đạt nhầm vẫn không quá 5 %. Hết năm lần thì ngừng tìm trên dữ liệu 2020 – 11/2026.
2. **Ưu tiên dữ liệu chưa ai xem.** Kết quả báo riêng phần chưa xem; phần này không dương thì không đạt.
3. **Phải hơn cách làm đơn giản nhất.** Ý C: hơn 99 % số lần vào ngẫu nhiên. Ý A: hơn mức lãi đặt trước. Bỏ 1 % số lệnh tốt nhất vẫn phải dương. Đây là hai lý do chính khiến +0,069 R của v1 không đáng tin.
4. **Dữ liệu từ 12/2026 trở đi giữ làm bài kiểm cuối.** Đạt trên quá khứ rồi vẫn phải chạy giả lập (GĐ8) trước khi dùng tiền thật.
5. **Quy trình như v1:** viết luật và điều kiện đạt → người dùng duyệt → khóa code → chạy chính thức một lần. Không đạt thì bỏ.

## Vì sao khuyên bước 1 của ý A

- **Người trả tiền rõ ràng và đo được thẳng.** Funding là số sàn đã thu thật, không phải thứ phải đoán. V1 hỏng vì không có nguồn lãi nào kiểu này.
- **Kiểm xong là biết.** Thu nhập funding dao động ít nên vài năm dữ liệu đủ để kết luận; ý B và C thì không.
- **Sai thì mất ít.** 23 MB, không sửa bot, không đổi quyết định nào cho tới khi bước 1 qua.
- **Dữ liệu mới.** Funding của các đồng ngoài BTC và ETH chưa ai trong dự án xem.

Đổi lại: nếu qua bước 1 thì phần việc phía sau lớn hơn hẳn v1 (thêm Spot, nhiều đồng, luật rủi ro hai chân). Người dùng nên quyết trước là **có chấp nhận hướng đó không**. Không thì đừng chạy bước 1.

## Giới hạn

- Số của Vine là bài tự công bố, chưa ai phản biện, 30 đồng do tác giả chọn. Số của Borri và cộng sự đọc từ bản đầy đủ; BIS, Caporale – Plastun và FTI mới đọc tóm tắt hoặc trích đoạn.
- Số cú ở ý C đo trên giai đoạn 12/2024 – 11/2026; tổng 350 lệnh cho cả giai đoạn là ước, chưa có open interest cũ để đếm.
- Mức lãi cần có tính với độ phân tán 1 R mỗi lệnh, là giả định.
- Danh mục kho Binance xem ngày 2026-12-23: chỉ đọc tên file và dung lượng, chưa tải file nào.
