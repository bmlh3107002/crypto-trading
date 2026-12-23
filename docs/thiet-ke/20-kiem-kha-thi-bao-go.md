# Bán đồng vừa bị báo gỡ: kiểm khả thi

> Ý G trong [`19-y-tuong-v3.md`](19-y-tuong-v3.md). Người dùng cho làm 2026-12-23: *"Kiểm ý G đi"*.
> **Chỉ đếm số lần và đo thời gian. Không xem giá sau khi báo**, nên không tính là một lượt thử. **Kết quả: qua mốc**, xem bên dưới.

## Cách đếm (chốt trước khi đọc nội dung thông báo; lúc chốt mới chỉ thấy tiêu đề và ngày)

| Mục | Luật |
| --- | --- |
| Nguồn | Mục "Delisting" trên trang thông báo công khai của Binance: 458 bài từ 17/02/2022 |
| Giờ báo | Giờ đăng bài (`releaseDate`). Một đồng có nhiều bài thì lấy bài **đầu tiên** báo gỡ |
| Giờ đóng | Giờ sàn đóng vị thế và tất toán hợp đồng, ghi trong bài. Bài sau dời giờ thì lấy giờ cuối cùng |
| **Nhóm A, dùng để xét** | Đồng bị gỡ khỏi **Spot** Binance và lúc báo vẫn còn hợp đồng vĩnh cửu USDT. Đây đúng là loại mà con số −51,5 % nói tới |
| Nhóm B, chỉ để đọc | Chỉ gỡ **hợp đồng**, đồng vẫn còn trên Spot hoặc chưa từng có Spot |
| Không tính | Hợp đồng COIN-M, BUSD, USDC; chỉ số (DEFI, FOOTBALL…); cổ phiếu; đồng đổi tên hoặc gộp token |
| Mỗi đồng | Tính một lần |

**Điều kiện đi tiếp:** nhóm A có **từ 60 lần** mà hợp đồng còn mở **từ 24 giờ** sau khi báo. Ít hơn thì bỏ ý G.

Báo kèm, không dùng để xét: số ngày báo khác nhau (nhiều đồng báo cùng lúc thì không phải nhiều lần độc lập).

## Kết quả (2026-12-23): QUA mốc 60, nhưng ít lần độc lập

| | Kết quả |
| --- | --- |
| Đồng báo gỡ khỏi Spot, 02/2022 – 12/2026 | 169 |
| Hợp đồng USDT còn mở từ 24 giờ sau khi báo | **71** theo thông báo, trong đó **65** khớp cả với ngày kho funding thật sự dừng (lệch ≤ 24 giờ). Mốc cần: 60 |
| Nếu chỉ tính tới hết 11/2026 | 68 |
| **Số ngày báo khác nhau** (tới 11/2026) | **26**. Sàn thường báo 3–6 đồng một lúc |
| Mỗi năm (số đồng) | 2023: 1, 2024: 12, 2025: 22, 2026: 36 |
| Từ lúc báo tới lúc hợp đồng đóng | trung vị 147 giờ, tức khoảng 6 ngày |
| Sàn cấm mở vị thế mới | 30 phút trước lúc đóng (19 trong 20 bài có ghi giờ, bài còn lại 1 giờ) |
| Nhóm B, chỉ để đọc, chưa lọc chỉ số và cổ phiếu | 66 hợp đồng, 32 ngày báo |

**Vào được lệnh:** có. Vào sau khi báo một ngày thì thường còn khoảng năm ngày để giữ.

**Ba điều làm ý này kém hấp dẫn hơn lúc đầu**

1. **Chỉ với tới được một phần mức giảm.** Con số −51,5 % tính tới lúc giao dịch cuối cùng. Hợp đồng thường đóng trước Spot, khi mới đi được khoảng 44 % quãng thời gian đó. Phần còn lại không giao dịch được bằng Futures.
2. **Ít lần độc lập.** (Ước thô; mô phỏng kỹ hơn có SL ở [`21`](21-ban-dong-bi-bao-go.md) ra khoảng 15–20 %.) Với 26 ngày báo, lãi thật phải từ khoảng 17 % mỗi lần (độ phân tán giả định 25 %) tới 24 % (phân tán 35 %) thì mới có 80 % cơ hội chứng minh ở mức 99 %.
3. **Funding có lần rất đắt.** Trên 53 hợp đồng đóng trong 15 ngày sau báo, giữ từ 24 giờ sau báo tới lúc đóng: trung vị −0,5 %, trung bình **−3,6 %**, lần xấu nhất ALPACA **−95 %** giá trị vị thế.

**Tiền kiếm được nếu mọi thứ đúng:** giữ tổng rủi ro 2 % (DEC-36) và SL giả định ở +40 % thì tổng vị thế mỗi lần chỉ bằng 5 % vốn. Lãi thật 17–24 % mỗi lần và 6–10 ngày báo mỗi năm cho khoảng **5–12 %/năm trên vốn**. Lãi thật nhỏ hơn thì vừa không đáng, vừa không chứng minh được.

## Đã sửa cách đo giữa chừng

- Lượt đếm đầu coi hợp đồng là "còn chạy" khi funding có từ 3 giá trị khác nhau trong 5 ngày. Cách đó ra 50, **dưới mốc**, nhưng loại nhầm hợp đồng đang chạy êm (funding đứng ở 0,01 %), ví dụ XMR và UNFI.
- Đã đổi sang: đã đóng khi có thông báo đóng trước đó. **Luật đếm không đổi, chỉ đổi cách nhận biết.** Vì lần sửa này đưa kết quả qua mốc nên đã kiểm lại bằng đường khác, chỉ dùng ngày kho funding dừng: 65 lần khớp.

## Giới hạn

- Binance trả 429 sau 119 bài nên dừng tải. 17 bài thiếu đều ở 2022; theo tiêu đề thì không đồng Spot nào trong đó có hợp đồng, nên nhóm A không đổi. Nhóm B thiếu các bài đó.
- Bộ lọc tiêu đề còn bỏ nhầm hai bài về đồng ALPHA; đã tải bù lúc lập [danh sách lệnh](21-ban-dong-bi-bao-go.md), số đếm không đổi. Lúc đó cũng sửa vài giờ đóng bị tách nhầm.
- Chưa xem thanh khoản, chênh lệch giá hay giới hạn vị thế trong những ngày này. Sàn ghi rõ có thể đổi đòn bẩy, ký quỹ và funding **không báo trước**, và quỹ bảo hiểm không hỗ trợ trong giờ cuối.
- XMR được tính vì đúng luật đếm, dù hợp đồng của nó tới nay vẫn còn.
