# 25. Canh lệnh đang mở, báo Telegram (MAN-04)

> Bước 3 của [kế hoạch canh lệnh tự đánh](../ke-hoach/canh-lenh-ke-hoach.md). Dựa trên [24](24-doc-tai-khoan.md) (đọc tài khoản) và [14](14-thong-bao-telegram.md) (khung tin, hàng đợi, luật chuông). Quyết định: DEC-72, 75, 76.

Bot chỉ nêu sự việc. Không khuyên đóng hay giữ, không nêu hướng, không đặt SL hộ, không đụng Safety.

## Cách chạy

`AccountFeed` đọc sàn khoảng 10 giây một lần → `notify/held.py` nhìn số vừa đọc, nói có gì xấu → `AlertWatcher` đếm, nhắc lại, xếp hàng → `TelegramSender` gửi. Lệnh đang mở được coi là "sự cố" như các sự cố hệ thống: một tin lúc bắt đầu, một tin lúc hết, thêm nhắc lại.

- Đếm theo **lần đọc mới**, không theo nhịp: số cũ nhìn lại không tính thêm.
- Không đọc được tài khoản → mọi sự cố **giữ nguyên**. Không bao giờ vì không thấy mà báo là đã hết.
- Mất DB → vẫn báo thiếu SL (năm số dùng bản đọc được lần cuối, chưa có thì dùng số dư ví và các mức mặc định).

## Khi nào báo

| Loại | Báo khi | Hết khi |
| --- | --- | --- |
| 🚨 `NO_STOP` lệnh thiếu SL | Không có SL, SL không che hết, hoặc SL nằm sau giá thanh lý: liền **1 phút**. Lệnh từng có SL đủ mà mất: liền **30 giây**, để người dùng kịp sửa SL | Hai lần đọc liền thấy SL che hết |
| 🚨 `NEAR_LIQ` sắp bị thanh lý | Giá đã đi **2/3** quãng đường từ giá vào tới giá thanh lý. Báo ngay lần đọc đầu | Giá lùi về còn cách ít nhất **1/2** quãng đường, 6 lần đọc liền. Ở giữa thì giữ nguyên |
| 🚨 `HELD_GONE` cặp sắp bị gỡ | Sàn có ngày gỡ cho cặp đang giữ. Báo lại khi còn 24 giờ và 1 giờ | Sàn bỏ lịch gỡ |
| 🚨 `ACCOUNT_BLIND` không canh được lệnh | Khoảng **2 phút** không đọc được mà lần đọc cuối đang giữ lệnh; hoặc chưa đọc được lần nào từ lúc bật | Đọc lại được 1 phút |
| ⚠️ `ACCOUNT_IDLE` không đọc được tài khoản | Như trên nhưng lần đọc cuối không có lệnh: **15 phút** | Như trên |
| ⚠️ `LIQ_CLOSE` thanh lý quá gần SL | Từ giá vào, giá thanh lý gần hơn **1,5 lần** SL xa nhất (DEC-35), liền 1 phút. SL đã qua giá vào thì không xét | Đủ xa |
| ⚠️ `OPEN_RISK` có thể lỗ quá mức | Tổng mọi lệnh, mọi cặp có thể mất hơn **mức lỗ mỗi lệnh người dùng nhập** (DEC-87; chưa nhập thì 2 %, DEC-36), liền 1 phút. Báo lại khi vượt gấp 2 và gấp 4 mức đó | Trong mức |
| ⚠️ `CROSS`, `HEDGE`, `MULTI` | Đang giữ lệnh mà dùng ký quỹ chung, chế độ hai chiều, nhiều loại tài sản ký quỹ | Tắt chế độ đó |
| ⚠️ `FUNDING` | Người dùng là bên trả và mức dự kiến từ **0,03 %** mỗi kỳ (mức của DEC-25) | Khoảng 30 phút dưới mức |
| 🚨 `LOSS_DAY`, `LOSS_WEEK`; ⚠️ `NEAR_DAY`, `NEAR_WEEK`, `NO_LEDGER` | Mức lỗ ngày, tuần: xem [26](26-so-lai-lo.md) | |
| 📅 Nhắc tin Mỹ | Tin nhắc sẵn có, thêm dòng "Bạn đang giữ: …", ghi luôn lệnh nào thiếu SL | |

**Nhắc lại:** thiếu SL, sắp bị thanh lý, không canh được lệnh: mỗi **15 phút** tới khi hết (DEC-75). Tin đầu luôn có chuông. Tin nhắc lại ban đêm (23–7 giờ) không chuông, giống cách container canh app đang làm (DEC-56). Nặng thêm (vd. từ thiếu một phần thành không có SL, còn 1/10 đường tới giá thanh lý) thì báo ngay, có chuông.

**Bớt tin:**
- Lệnh đóng → một tin "LỆNH ĐÃ ĐÓNG" cho mọi cảnh báo của lệnh đó. Không dùng dấu ✅: bot không biết lệnh chốt lời, cắt lỗ hay bị thanh lý.
- Đóng lệnh cuối cùng → cảnh báo chung cho cả tài khoản (quá mức lỗ, ký quỹ chung) hết theo, không có tin riêng. Nếu lệnh đó không có cảnh báo nào thì gửi một tin "KHÔNG CÒN LỆNH NÀO ĐANG MỞ". Không bao giờ nói "đã trong mức lỗ" chỉ vì lệnh đã đóng.
- Vừa thiếu SL vừa sát thanh lý → chỉ nhắc lại tin sát thanh lý, tin đó đã nói lệnh có SL hay không.
- Lệnh thiếu SL đã nêu số tiền có thể mất → không thêm tin "quá mức" nếu mọi lệnh khác đều không còn rủi ro.
- Tin nhắc lại có hạn 15 phút: Telegram hỏng lâu thì không dồn. Đã có tin "hết" trong hàng đợi thì tin nhắc lại bị bỏ, để "chưa hết" không tới sau "đã hết".

## Phép tính

**Có thể mất bao nhiêu** (`risk/open_risk.py`, DEC-76), tính theo SL đang có trên sàn:

- Phần có SL: (giá vào − giá thoát) × khối lượng + phí thoát 0,05 %. Giá thoát = SL trượt thêm 0,1 % (DEC-38). SL đã qua giá vào → 0. Nhiều SL thì cái gần giá nhất khớp trước.
- Phần không có SL: ký quỹ riêng (isolated) → mất phần ký quỹ tương ứng; ký quỹ chung (cross) → mất hết số dư ví.
- Không bao giờ quá ký quỹ của lệnh (isolated), tổng không quá số dư ví.
- Không tính phí vào và funding đã trả: sàn đã trừ vào số dư.
- Ký quỹ không phải USDT → không quy đổi, nói rõ là chưa tính. Khi đó không kết luận "đã trong mức".

Vốn = số nhỏ hơn giữa **số dư ví** và **vốn người dùng nhập** (DEC-60). Phần trăm vốn làm tròn **lên**: 2,01 % không được hiện thành 2 %.

Đối chiếu: chương trình viết riêng trong `tests/test_held.py` (thoát từng mẩu 1/200 khối lượng theo đường giá), 3.000 lệnh ngẫu nhiên, khớp hết.

**Quãng đường tới giá thanh lý** dùng giá đánh dấu và giá thanh lý của sàn. Giá thanh lý đã qua giá vào (rút bớt ký quỹ lúc đang lãi) thì lấy quãng đường lúc mới mở: giá vào ÷ đòn bẩy.

## Nguồn thêm mới

- `GET /fapi/v1/premiumIndex` (công khai, 1 lượt mỗi lần hỏi một cặp, đo thật): funding dự kiến của cặp đang giữ, 5 phút một lần, quá 15 phút coi như không biết. Hỏng thì chỉ mất cảnh báo funding.
- `RulesFeed.ends_at`: ngày gỡ của **mọi** hợp đồng vĩnh cửu, lấy từ lần đọc `exchangeInfo` sẵn có mỗi giờ. Hợp đồng theo quý, dòng lạ, số quá 2 giờ → "không biết".

## Chân tin

Ghi **Tài khoản thật** / **Tài khoản thử** thay cho sàn của phần tự động, vì hai thứ có thể khác nhau.

## Đổi khóa, bỏ khóa, khởi động lại

- Khởi động lại: sự cố đang mở lấy lại từ DB, không báo lại từ đầu; lượt nhắc tính từ lúc báo nên không nhắc trùng.
- Đổi sang tài khoản khác hoặc bỏ khóa: cảnh báo cũ đóng bằng tin "BOT KHÔNG CÒN CANH LỆNH NÀY", không nói là đã ổn.

## Đã thử trên demo (24/12/2026)

Bot đọc tài khoản demo của người dùng, ghi tin ra file (không qua Telegram). Lệnh bán BTCUSDT x10 isolated.

| Người dùng làm | Bot thấy | Bot nhắn |
| --- | --- | --- |
| Xóa SL rồi đặt lại ngay | 09:10:25 mất, 09:10:36 có lại | Không nhắn, đúng thiết kế |
| Bán thêm, không SL cho phần thêm | 09:10:47 | 09:11:20 🚨 SL chỉ che 0,8306 trên 1,4184 BTC. Số có thể mất khớp số tính tay |
| Xóa hẳn SL | 09:13:20 | 09:13:31 🚨 bản cập nhật, không còn SL nào |
| Đóng lệnh | 09:23:26 | 09:23:37 🔔 lệnh đã đóng |

Ngay trước lần đọc 09:23:26 có vài lần đọc hỏng, chưa rõ vì sao, liền nhau chưa tới 1 phút. Bot giữ nguyên cảnh báo, đọc lại được rồi mới báo đóng.

Chưa thử: tin đi qua Telegram thật; nhắc lại 15 phút trên tài khoản thật.

## Giới hạn

- Tin tới trễ nhất khoảng: 10 giây đọc + thời gian chờ ở bảng trên + Telegram. Giá giật trong vài giây thì tin tới sau khi mọi chuyện đã xong. SL trên sàn mới là thứ bảo vệ.
- Bot nhìn 10 giây một lần: mở rồi đóng trong khoảng đó thì không thấy.
- Lệnh đóng mà trước đó không có cảnh báo nào thì không có tin. Lãi lỗ của lệnh đó xem ở trang Lệnh & vị thế, phần Tiền thật ([26](26-so-lai-lo.md)).
- Trailing không tính là SL, kể cả khi đã chạy: chưa có dữ liệu thật để biết chắc.
- Số có thể mất là ước tính. Giá nhảy qua SL thì mất nhiều hơn, tối đa bằng ký quỹ của lệnh (isolated).
