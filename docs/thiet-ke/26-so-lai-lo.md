# 26. Sổ lãi lỗ ngày, tuần của tài khoản (MAN-05)

> Bước 4 của [kế hoạch canh lệnh tự đánh](../ke-hoach/canh-lenh-ke-hoach.md). Dựa trên [24](24-doc-tai-khoan.md) (đọc tài khoản), [25](25-canh-lenh-dang-mo.md) (cảnh báo) và [23](23-kiem-lenh.md) (kiểm lệnh). Quyết định: DEC-58, 60, 61, 63, 72, 74, 75.

Bot lấy lãi lỗ thẳng từ lịch sử của Binance, so với mức lỗ ngày và tuần **người dùng tự nhập** (DEC-87; chưa nhập thì tạm tính 5 % và 10 %), rồi hiện trên trang Lệnh & vị thế (phần Tiền thật), nhắn Telegram và tự điền phần Tính lệnh. Bot không khóa được tài khoản và không đóng lệnh hộ.

Sổ này tách hẳn sổ của phần tự động ([17](17-so-rui-ro.md)): không trộn số, không khóa phần kia.

## Lấy số từ đâu

`GET /fapi/v1/income`, chỉ xem, 30 lượt mỗi lần hỏi, tối đa 1.000 dòng, chỉ giữ **3 tháng**. Mỗi dòng là một lần số dư ví đổi: lãi lỗ lúc đóng lệnh, phí, funding, nạp, rút.

**Cách biết là đủ:** `số dư ví − tổng mọi dòng` phải là một con số không đổi (số dư lúc đầu tuần). Lệch nghĩa là lịch sử đang thiếu dòng. Bot hỏi lại mỗi 10 giây (12 lần), rồi mỗi phút, và nói rõ là đang thiếu bao nhiêu; không đoán.

Đã kiểm trên tài khoản demo thật: 10 lần đọc số dư trong 10 giờ, qua vào lệnh, nhồi, đóng, phí và funding, đều ra đúng một số tới 8 số lẻ.

| Việc | Cách làm |
| --- | --- |
| Nhịp hỏi | 5 phút một lần, và ngay khi số dư đổi. Mỗi lần đọc lại **cả tuần** |
| Lúc mới bật | Khoảng một phút đầu chưa có số: chờ số dư và lịch sử đứng yên cùng nhau 60 giây rồi mới chốt mốc |
| Quá 1.000 dòng | Đọc nhiều trang, tối đa 5 trang; quá nữa thì báo không đọc kịp, không cắt bớt |
| Trùng dòng | Nhận theo loại, mã, cặp, đồng, mã lệnh. Cùng mã mà khác nội dung thì bỏ cả lần đọc |
| Đọc hỏng | Lùi dần 10 → 300 giây, dùng số cũ tối đa 15 phút, sau đó là "chưa đọc được" |
| 429, 418 | Cùng lùi, cùng dừng với phần lấy giá |

Trần gọi của phần đọc tài khoản nâng từ 300 lên **330 lượt mỗi phút** để có chỗ cho đường này (giới hạn của sàn là 2.400).

## Cách tính

- **Ngày mới 7 giờ sáng, tuần mới 7 giờ sáng thứ Hai** (DEC-58), tính theo giờ **sàn ghi**. Lệnh mở hôm qua đóng hôm nay là lãi lỗ hôm nay.
- **Đã chốt** = lãi lỗ đóng lệnh + phí + funding. Thưởng, hoàn phí xếp vào "tiền vào ra": không bù cho lỗ.
- **Vốn đầu kỳ** = số nhỏ hơn giữa số dư ví đầu kỳ và vốn người dùng nhập (DEC-60). Chưa nhập thì dùng số dư ví.
- **Phần trăm ngày, tuần:** đổi giữa kỳ thì theo đúng cách của vốn (DEC-61). Kỳ đã có lệnh thì nâng số **không nới** mức của kỳ đó, trang ghi "Mức 30 % áp dụng từ ngày mai"; hạ thì siết ngay.
- **Nạp, rút trong kỳ:** nạp trước lệnh đầu tiên của kỳ thì cộng vào vốn. Nạp sau khi đã có lệnh thì **không nới mức** của ngày và tuần đó. Rút thì siết ngay.
- **Chạm mức** xét trên phần đã chốt, ở điểm lỗ sâu nhất trong kỳ, và giữ tới hết kỳ kể cả sau đó có lãi (DEC-61). Các dòng cùng một giây cộng gộp rồi mới xét, để phí ghi trước lãi vài phần nghìn giây không tạo ra điểm lỗ giả.
- **Đã dùng bao nhiêu** = đã chốt + các lệnh **đang treo lỗ**. Lệnh đang treo lãi không bù vào.
- **Phí bằng BNB** hoặc đồng khác: quy ra USDT theo giá đánh dấu lúc này, nên là số gần đúng. Không có giá thì nói là chưa quy đổi được.
- **Loại dòng lạ:** không tính vào lãi lỗ, nêu tên, và coi như sổ chưa đủ.

## Cảnh báo Telegram

| Loại | Báo khi | Hết khi |
| --- | --- | --- |
| 🚨 `LOSS_DAY`, `LOSS_WEEK` chạm mức lỗ | Phần đã chốt tới mức ngày / tuần. Báo ngay. Nặng thêm (1,5 lần, 2 lần mức) thì báo lại | Sang ngày / tuần mới. Phí BNB quy theo giá đang chạy nên số lỗ có thể lùi lại một chút: đã chạm thì vẫn là đã chạm |
| ⚠️ `NEAR_DAY`, `NEAR_WEEK` gần chạm | Đã dùng **80 %** mức, tính cả lỗ đang treo | Còn dưới 70 %, hoặc đã chạm mức (tin kia thay) |
| ⚠️ `NO_LEDGER` chưa chắc đã lỗ bao nhiêu | **15 phút** liền không đọc được lịch sử hoặc còn khoản chưa giải thích | Đọc đủ lại |

- **Nhắc lại 15 phút** (DEC-75) cho tin chạm mức chỉ chạy **khi còn đang giữ lệnh**. Không giữ lệnh thì không lỗ thêm được, báo một lần là đủ; nếu không thì chạm mức tuần từ thứ Ba sẽ ra hàng trăm tin tới thứ Hai. Vào lệnh mới sau khi đã chạm mức thì nhắc tiếp.
- Sổ còn thiếu thì được báo xấu, **không bao giờ** được báo "đã ổn".
- Phần tính sổ hỏng không làm mất cảnh báo thiếu SL.

## Phần Tính lệnh

Đọc được sổ của **tài khoản thật** thì ba ô (lệnh đang mở, lỗ hôm nay, lỗ tuần này) ẩn đi và bot tự lấy số lúc bấm. Khóa của tài khoản thử thì không dùng, vì tiền thử không nói gì về tiền thật.

- Vốn dùng để tính là số nhỏ hơn giữa số dư ví và vốn người dùng nhập.
- Đã chạm mức → luôn có cảnh báo tới hết kỳ (trước DEC-87 là "vướng luật").
- Sổ còn thiếu → "Chưa kiểm đủ", ba ô hiện lại; bot dùng số **lớn hơn** giữa số khai và số đọc được.
- Hết chỗ cho lệnh nhỏ nhất (DEC-63) không còn chặn lệnh tự đánh; chỉ còn cho phần tự động.

## Cất vào DB

Bảng `account_income` (migration 0016), chỉ thêm, không sửa, không xóa. Sàn chỉ giữ 3 tháng nên bot cất lại để bước 5 thống kê; **các con số ở trên không lấy từ DB**. Lần đầu đọc bù 89 ngày theo thứ tự thời gian; bot tắt nhiều ngày thì lần sau bù tiếp từ dòng cuối đã có.

Khóa API không lưu; bảng chỉ có 16 ký tự băm của khóa để phân biệt tài khoản. Đổi khóa mới của cùng một tài khoản thì thành dấu khác: bước 5 phải gộp theo mã dòng.

## Đối chiếu

`tests/ledger_oracle.py`: chương trình viết riêng, đi xuôi thời gian qua từng dòng, tính bằng số nguyên 1e-8 USDT, không gọi hàm nào của hệ thống. 4.000 lịch sử ngẫu nhiên có nạp, rút, phí, funding, nhiều dòng cùng giây: khớp hết.

Trên tài khoản demo thật (500 dòng trong tuần, 24/12): mọi số của ngày và tuần khớp chương trình riêng, số dư ví khớp với các dòng tới từng số lẻ.

## Giới hạn

- Tin tới sau khi lỗ đã chốt. Lệnh bị trượt giá mạnh thì có thể vượt mức ngay trong một lần đóng.
- Số quy đổi từ BNB xê dịch theo giá.
- Đóng lệnh sát 7 giờ sáng: tính vào ngày mà sàn ghi, có thể lệch vài giây so với lúc bấm.
- Chưa so với file lịch sử người dùng tải từ Binance.
