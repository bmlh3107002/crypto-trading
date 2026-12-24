# Kế hoạch: bot canh lệnh tự đánh

> 2026-12-23. **Người dùng đã duyệt** (DEC-71..76). Bước 1 xong; bước 2 đã chạy với tài khoản thật, còn người dùng đối chiếu; bước 3, 4, 5 code xong, trên máy Windows từ 13:13 ngày 24/12, còn người dùng đối chiếu. Theo dõi: [`../giai-doan/CL-canh-lenh.md`](../giai-doan/CL-canh-lenh.md).
> Người dùng tự quyết hướng và tự đặt lệnh trên Binance. Bot tính toán, kiểm luật, cảnh báo. Bot **không** gửi, sửa, hủy lệnh nào và **không** nêu hướng mua / bán.
> Vì sao có việc này: đã dừng tìm chiến lược tự động (DEC-70).

## Tóm tắt

| Bước | Bạn được gì | Cần khóa API |
| --- | --- | --- |
| **1. Kiểm lệnh trước khi vào** | Nhập cặp, hướng, giá vào, SL → khối lượng, đòn bẩy, giá thanh lý, lỗ tối đa, đang vướng luật nào | Không |
| **2. Đọc tài khoản** | Dashboard hiện số dư, vị thế, SL đang có trên sàn | Có |
| **3. Canh lệnh đang mở** | Telegram báo khi thiếu SL, sắp bị thanh lý, sắp có tin mạnh | Có |
| **4. Sổ lãi lỗ ngày / tuần** | Tự lấy lãi lỗ từ sàn, báo gần chạm 5 % / 10 %, tự điền vào bước 1 | Có |
| **5. Nhìn lại** | Tin tóm tắt sáng có lệnh của bạn; thống kê phí, trượt giá, lệnh nào vướng luật | Có |

**Khuyên làm bước 1 trước:** dùng được ngay, không cần khóa, phép tính đã có và đã kiểm.

## Trước khi vào lệnh (bước 1)

Bạn nhập **cặp, hướng, giá vào, SL**. Ba ô tùy chọn: các lệnh đang mở có thể lỗ tổng bao nhiêu, đã lỗ hôm nay, đã lỗ tuần này (tới bước 4 thì bot tự điền).

Ví dụ vốn 1.000 USDT, mua ETH giá 1.550, SL 1.500, chưa lỗ gì:

| Bot trả lời | Số |
| --- | --- |
| Khối lượng tối đa | 0,364 ETH (564,32 USDT) |
| Đòn bẩy cao nhất nên đặt | x18, ký quỹ 31,36 USDT |
| Giá thanh lý | 1.471,62 |
| Lỗ nếu chạm SL | 19,98 USDT, gồm phí, trượt giá, funding dự phòng |

Cũng lệnh này mà để x30 thì giá thanh lý khoảng 1.504, **tới trước SL**: SL không bao giờ khớp. Đây là lỗi bot phải bắt được.

**Kết luận chỉ có ba loại:**

- **Vướng luật:** nêu đủ mọi luật đang vướng, không dừng ở luật đầu.
- **Chưa kiểm đủ:** thiếu giá, bộ lọc sàn, lịch tin, hoặc bạn để trống ba ô tùy chọn. Nêu thiếu gì.
- **Không vướng luật nào bot kiểm được.** Không ghi "nên vào", "an toàn" hay "đạt".

| Nhóm luật | Nội dung |
| --- | --- |
| Tiền | 2 % mỗi lệnh; tổng 2 %; ngày 5 %; tuần 10 %; đòn bẩy ≤ x30; giá thanh lý xa ≥ 1,5 lần SL; mức tối thiểu và bước giá của sàn |
| Thời điểm | Tin Mỹ, thông cáo Fed ngoài lịch, funding cao, chênh lệch giãn, bảo trì, sắp gỡ cặp. Nêu cả lần chặn **sắp tới** trong 4 giờ |
| Chỉ để xem | Nhận định thị trường (biến động, cờ rủi ro). Không tính là vướng luật |

Kết quả ghi giờ tính và hết hạn sau 1 phút, vì giá và luật thời điểm đổi liên tục.

## Khi đang giữ lệnh (bước 3)

| Mức | Báo khi |
| --- | --- |
| 🚨 | **Không có SL trên sàn:** lệnh mở quá 1 phút chưa thấy SL, SL vừa mất, hoặc SL không che hết khối lượng |
| 🚨 | **Giá thanh lý tới trước SL** |
| 🚨 | **Sắp bị thanh lý:** giá đã đi quá 2/3 quãng đường từ giá vào tới giá thanh lý. Nếu theo đúng luật 1,5 lần thì tới mốc này SL đáng lẽ đã khớp |
| 🚨 | **Bot không đọc được tài khoản** quá 2 phút khi bạn đang giữ lệnh |
| 🚨 | **Chạm mức lỗ** ngày 5 % hoặc tuần 10 % (bước 4); cặp đang giữ sắp bị gỡ |
| ⚠️ | Giá thanh lý gần hơn 1,5 lần SL; lệnh đang mở có thể lỗ quá 2 %, kể cả do nhồi thêm hoặc nới SL |
| ⚠️ | **Gần chạm mức lỗ:** đã dùng 80 % mức (lỗ 4 % ngày hoặc 8 % tuần), tính cả lỗ đang treo (bước 4) |
| ⚠️ | Đang dùng cross, chế độ hai chiều, hoặc nhiều loại tài sản ký quỹ; funding cao mà bạn là bên trả |
| 📅 | Tin mạnh trong 30 phút tới: tin nhắc sẵn có, thêm dòng "Bạn đang giữ: ETH" |

🚨 luôn có chuông, còn bị thì nhắc lại mỗi 15 phút. ⚠️ ban đêm không chuông (DEC-48). Tin chỉ nêu sự việc, không khuyên đóng hay giữ.

## Lấy lãi lỗ từ đâu

| | Nhập tay | Đọc bằng khóa API |
| --- | --- | --- |
| Ưu | Không có khóa để lộ; làm được ngay | Đúng số của sàn, gồm phí, funding, đóng từng phần; tự chạy; **biết SL có thật trên sàn không** |
| Nhược | Quên, gõ sai, gõ trễ; phải tự cộng phí và funding | Phải tạo khóa; mạng nhà đổi IP là khóa ngừng chạy |
| Rủi ro | Quên nhập một lệnh lỗ thì bot tưởng còn chỗ. Sai theo hướng **nguy hiểm** và không ai biết | Lộ khóa thì người khác xem được số dư. Khóa có bật Futures thì còn **đặt được lệnh**, nếu họ dùng được đúng IP của bạn |
| Cảnh báo khi giữ lệnh | Gần như không | Đủ |

**Khuyên: đọc bằng khóa API, không làm sổ nhập tay.** Hai nguồn số thì lúc lệch không biết tin bên nào. Ba ô tùy chọn ở bước 1 là đủ dùng tạm, và không lưu lại.

### Khóa dùng riêng để xem

- Khóa mới, biến riêng `CT_ACCOUNT_API_KEY` và `CT_ACCOUNT_API_SECRET`. Bạn tự tạo, tự điền vào `.env` trên máy Windows.
- **`CT_BINANCE_ENV` vẫn là TESTNET.** Phần xem tài khoản đi đường riêng, chỉ có lệnh đọc, nên không phải mở khóa MAINNET (DEC-08).
- **Thử khóa chỉ có quyền đọc trước**, có giới hạn IP. Nếu Binance không trả đủ số thì mới bật thêm Futures. Không bao giờ bật rút tiền hay chuyển nội bộ.
- **Bẫy:** trên diễn đàn lập trình Binance có người báo khóa thiếu quyền Futures nhận về **danh sách rỗng, không báo lỗi**. Bot sẽ tưởng bạn không có lệnh nào. Vì vậy: số dư bằng 0 hoặc quyền khóa không rõ thì ghi "chưa đọc được", và bước 2 chỉ xong khi bạn đối chiếu thấy khớp với app Binance.

### Đã đọc ở tài liệu Binance (2026-12-23)

| Điều | Ảnh hưởng |
| --- | --- |
| Từ 09/12/2025 các lệnh SL / TP nằm ở **danh sách riêng** (`openAlgoOrders`) ([nhật ký thay đổi](https://developers.binance.com/docs/derivatives/usds-margined-futures/change-log)) | Chỉ đọc danh sách lệnh chờ thường thì báo nhầm "thiếu SL". Phải đọc cả hai |
| Luồng báo tức thời cần `POST listenKey` ([trang](https://developers.binance.com/docs/derivatives/usds-margined-futures/user-data-streams/Start-User-Data-Stream)) | Trái luật "chỉ đọc" tới GĐ9. Dùng cách hỏi lại mỗi 10 giây, nên biết trễ khoảng đó |
| Lịch sử lãi lỗ (`income`) chỉ giữ 3 tháng (mới đọc bản tóm tắt, kiểm lại khi gọi thử); từ 16/10/2026 bỏ phân trang theo `page` | Phải lưu vào DB, và lấy tiếp theo thời gian |
| Khóa không giới hạn IP chỉ được quyền đọc; khóa tạo trước khi mở tài khoản Futures thì không bật Futures được ([trang](https://www.binance.com/en/support/faq/360002502072)) | Tạo khóa mới sau khi đã có tài khoản Futures |

**Chưa đọc được trang gốc, phải gọi thử trước khi code bước 2:** các trường và mức tốn lượt của `openAlgoOrders`, `positionRisk` (giá thanh lý, giá vào), cách biết đang dùng cross hay isolated; Testnet có các đường này không.

## Dùng lại và làm mới

| Dùng lại nguyên | Dùng lại, phải sửa | Làm mới |
| --- | --- | --- |
| Tính khối lượng, đòn bẩy, giá thanh lý (`risk/sizing.py`, `risk/liquidation.py`) | Cổng chặn (`safety/entry_gate.py`): thêm lần chặn sắp tới | Phần kiểm lệnh tự đánh và thẻ trên trang Rủi ro |
| Mức rủi ro, chi phí (`risk/policy.py`), hồ sơ rủi ro | Kiểm quyền khóa (`security/api_key_check.py`): đang bắt buộc bật Futures | Đường đọc tài khoản trong `binance_gateway` (chỉ GET, soát riêng) |
| Hàng đợi, chống dội, khung tin Telegram | Luồng cảnh báo (`notify/watch.py`): đếm riêng từng vị thế, thêm nhắc lại | Nhận biết SL: đúng chiều, đủ khối lượng, còn hiệu lực |
| Nhắc tin Mỹ, tóm tắt 07:00, canh app, healthchecks.io | Dòng cuối tin nhắn đang ghi "Testnet" theo `CT_BINANCE_ENV`: tin về lệnh của bạn phải ghi "Tài khoản thật" | Bảng lưu lãi lỗ và ảnh chụp vị thế, chỉ thêm (migration mới) |
| Cách chia ngày / tuần (`risk/budget.py`) | Bốn mức giới hạn, cùng file: đang đọc từ sổ giả lập; vốn đầu kỳ phải tính cả nạp, rút | |

**Không dùng cho lệnh tự đánh:** cổng duyệt (`risk/approval.py`) và sổ rủi ro (`storage/risk_ledger.py`). Cả hai gắn với đề xuất của chiến lược và vốn giả lập, đòi giữ chỗ **trước** khi vào lệnh. Để nguyên cho phần tự động; số thật không trộn vào sổ giả lập.

## Quyết định cũ

| Mã | Với lệnh tự đánh |
| --- | --- |
| DEC-02 (BTC + ETH) | **Đổi một phần.** Tính trước khi vào: chỉ BTC, ETH. Canh lệnh đang mở và lãi lỗ: **mọi cặp** trên tài khoản, vì lệnh ở đồng khác cũng ăn vào 2 % và 5 % |
| DEC-08, 09, 11 (môi trường, một khóa) | **Bổ sung.** Thêm khóa thứ hai chỉ để xem; môi trường đặt lệnh vẫn TESTNET; vẫn cấm rút và chuyển nội bộ |
| DEC-15 (không dùng API nội bộ của Binance) | Giữ. Có khóa thì làm được kênh thông báo chính thức (DEC-18), nhưng là việc khác, không nằm trong kế hoạch này |
| DEC-16, 17, 20..23, 25..27 (chặn theo tin, funding…) | Giữ số. Bot không chặn được bạn, chỉ **báo vướng luật** |
| DEC-31 (không nêu hướng) | Giữ nguyên |
| DEC-32 (phải có nhận định) | **Chỉ cho lệnh tự động.** Với bạn, nhận định chỉ để xem |
| DEC-34, 35, 39 (đòn bẩy, thanh lý) | Giữ. Bot nêu mức đòn bẩy, bạn tự đặt trên sàn |
| DEC-36 (tổng ≤ 2 %) | **Giữ mức**, tính cho mọi cặp. **Đổi cách tính:** theo SL đang có trên sàn, nên dời SL qua giá vào thì phần rủi ro của lệnh đó về 0, nới SL thì tăng. Không có SL thì tính mất hết ký quỹ; dùng cross thì mất hết số dư ví |
| DEC-37 (một chiều), DEC-01 (isolated) | Giữ. Thấy khác thì cảnh báo |
| DEC-42 (một lệnh một lúc, ưu tiên ETH) | **Chỉ cho lệnh tự động.** Bạn mở mấy lệnh cũng được, miễn tổng ≤ 2 % |
| DEC-47 (tin báo vào lệnh) | Giữ tắt. Tin canh lệnh là loại khác |
| DEC-58 (ngày mới 7 giờ sáng) | Giữ. Lãi lỗ vào đúng ngày **sàn ghi**, không phải ngày bot đọc |
| DEC-59 (gần mức thì thu nhỏ lệnh) | Giữ. Bot nêu khối lượng nhỏ hơn |
| DEC-60 (tính trên vốn hiện tại) | **Đổi nguồn.** Lấy số **nhỏ hơn** giữa số dư ví Futures và vốn trong hồ sơ. Nạp thêm giữa ngày không nới mức của ngày đó; rút ra thì siết ngay |
| DEC-61 (chạm mức thì khóa) | **Đổi.** Bot không khóa được tài khoản của bạn. Nó báo đỏ tới hết kỳ, kể cả sau đó có lãi, và mọi lần kiểm lệnh đều ra "vướng luật". Không đụng công tắc Safety của phần tự động |
| DEC-62 (Gate GĐ2) | Không liên quan |
| DEC-63 (hết chỗ cho lệnh nhỏ nhất) | Giữ, tính như chạm mức, báo như trên |
| DEC-64 (luật cổng duyệt) | **Chỉ cho lệnh tự động.** Giữ hai nguyên tắc: thiếu dữ liệu không bao giờ thành "không vướng", và nêu đủ mọi lý do |

Công tắc Safety đang `PAUSED` **không** tính là vướng luật với lệnh của bạn: sau mỗi lần khởi động nó đều `PAUSED`, tính vào thì lúc nào cũng đỏ và bạn sẽ quen bỏ qua.

## Từng bước

Mỗi bước theo đúng quy trình: code → test cả trường hợp xấu → thử đột biến trên bản sao → xem trên trình duyệt cả khổ điện thoại → tài liệu → commit, push, CI. Phép tính tiền có chương trình viết riêng để đối chiếu. Xong bước nào thì bạn cập nhật máy Windows và dùng luôn bước đó.

### Bước 1. Kiểm lệnh trước khi vào ✅ 2026-12-23

- **Làm:** thẻ "Kiểm lệnh" trên trang Rủi ro, dùng vốn và trần đòn bẩy trong hồ sơ. Không rõ vốn đã trừ phần lỗ hôm nay chưa thì tính theo cách ra lệnh **nhỏ hơn**. Thẻ "Tính thử" cũ giữ nguyên.
- **Kiểm:** số tính tay mua và bán; hàng nghìn lệnh ngẫu nhiên so với chương trình riêng; từng luật vướng một mình và vướng cùng lúc; quét chữ để không có câu nào giống lời khuyên mua / bán.
- **Xấu:** SL sai phía hoặc quá gần; giá vào lệch xa giá đang chạy (gõ nhầm số 0); vốn không đủ lệnh nhỏ nhất; giá đứng; chưa có hồ sơ; còn 5 phút tới giờ ra tin; để trống ba ô tùy chọn; kết quả cũ còn trên màn hình.

### Bước 2. Đọc tài khoản (code xong 2026-12-23, đã chạy với tài khoản thật)

- **Làm:** gọi thử các đường còn chưa rõ; đường đọc riêng; kiểm quyền khóa; thẻ "Tài khoản" ghi giờ đọc. Chưa có cảnh báo.
- **Kiểm:** thử bằng **tài khoản Testnet tiền thử** trước. Sau đó khóa thật, bạn đối chiếu số dư, vị thế, SL với app Binance ở ba lúc: không có lệnh, có lệnh kèm SL, có lệnh không SL. Test quét mã nguồn: vẫn chỉ có GET. So giá thanh lý của sàn với công thức của bot.
- **Xấu:** khóa sai, hết hạn, thiếu quyền, IP đổi; trả về rỗng; 429, 418 (cùng IP với phần lấy giá nên phải hỏi thưa); số liệu dở dang; cross, hai chiều; cặp lạ; khóa lọt vào log.

### Bước 3. Canh lệnh đang mở (code xong và thử trên demo 2026-12-24, trên máy Windows từ 24/12)

- **Làm:** các cảnh báo ở bảng trên, trừ phần lỗ ngày / tuần.
- **Kiểm:** trên Testnet, tôi hướng dẫn, bạn mở lệnh tiền thử không SL, xóa SL, đặt SL thiếu khối lượng, rồi bấm giờ tin tới. Phát lại chuỗi vị thế giả để đếm số tin.
- **Xấu:** vừa vào chưa kịp đặt SL; SL đặt bằng lệnh giới hạn (có thể không khớp) hoặc trailing chưa kích hoạt; SL sai chiều; đóng một phần, nhồi thêm; đóng rồi mở lại ngay; sàn trả số chậm; bot khởi động lại giữa lúc giữ lệnh; mất mạng rồi có lại.

### Bước 4. Sổ lãi lỗ ngày / tuần (code xong 2026-12-24, trên máy Windows từ 24/12)

- **Làm:** lưu lãi lỗ, phí, funding từ sàn; tính mức còn được lỗ; báo gần chạm và chạm mức; tự điền ba ô của bước 1.
- **Kiểm:** chương trình riêng tính lại từ dữ liệu gốc; tổng của bot khớp với lịch sử giao dịch bạn tải từ Binance, không lệch.
- **Xấu:** nạp, rút, chuyển ví (không phải lãi lỗ); phí trả bằng BNB; bot tắt nhiều ngày; trùng dòng, thiếu dòng; lệnh đóng sát 7 giờ sáng; hơn 1.000 dòng một lần đọc; lỗ vượt mức vì trượt giá.

### Bước 5. Nhìn lại (code xong 2026-12-24, trên máy Windows từ 24/12)

- **Làm:** thêm lệnh của bạn vào tin 07:00; trang thống kê: số lệnh, lãi lỗ, phí, trượt giá thật so với mức giả định 0,10 %, lệnh nào vướng luật lúc vào.
- **Kiểm:** khớp sổ bước 4; ít lệnh thì ghi "chưa đủ để kết luận", không có tỉ lệ thắng dự báo.
- **Xấu:** chưa có lệnh nào; một lệnh chia nhiều lần khớp; lệnh kéo qua nhiều ngày.

## Bot không bảo vệ được bạn khỏi những gì

- **Không ngăn được bạn vào lệnh**, không đóng lệnh hay đặt SL hộ. Mọi luật chỉ là lời báo.
- **Không biết lệnh của bạn tốt hay xấu.** "Không vướng luật" không phải "nên vào". Bốn chiến lược đã kiểm đều không đạt, và chưa có gì cho thấy đánh tay sẽ lãi. Mười lệnh thua liền ở mức 2 % là mất khoảng 18 % vốn.
- **SL có thể khớp xấu hơn giá đặt** khi giá nhảy, nên một lệnh có thể lỗ quá 2 %, một ngày quá 5 %.
- **Tin có thể tới trễ:** hỏi sàn mỗi 10 giây, cộng Telegram, cộng lúc bạn ngủ. Ở x30 giá đi ngược khoảng 3 % là bị thanh lý. **SL trên sàn mới là thứ bảo vệ bạn, không phải tin nhắn.**
- **Máy tắt, mất mạng, IP nhà đổi, Binance trục trặc:** bot không canh. Phần canh app và healthchecks.io chỉ báo là bot đã ngừng.
- **Không thấy** lệnh ở Spot, COIN-M, tài khoản phụ, sàn khác; lệnh chờ chưa khớp không tính vào tổng 2 %.
- **Bước 1 chưa thấy tài khoản:** ba ô tùy chọn đúng hay sai là do bạn nhập.
- Trượt giá đang là số giả định. Bảng bậc ký quỹ chép từ web, tới bước 2 mới đọc được từ sàn.
- Tin Telegram có khối lượng và số tiền của bạn, đi qua máy chủ Telegram.

## Đã duyệt 2026-12-23

Dòng 1–6 thành DEC-71..76.

| # | Quyết định | Cần cho bước |
| --- | --- | --- |
| 1 | Mở nhánh này khi các Gate GĐ0–GĐ6 còn mở. Các Gate đó **không** coi là đạt | 1 |
| 2 | Quyết định cũ đổi như bảng trên | 1 |
| 3 | Bước 1 lấy vốn từ hồ sơ rủi ro. Bạn cần nhập đúng số tiền thật đang để ở ví Futures | 1 |
| 4 | Dùng khóa API riêng để xem, không làm sổ nhập tay | 2 |
| 5 | Mốc cảnh báo: thiếu SL sau 1 phút, 2/3 đường tới thanh lý, 80 % mức lỗ, nhắc lại mỗi 15 phút | 3, 4 |
| 6 | Rủi ro lệnh đang mở tính theo SL hiện có trên sàn | 3, 4 |
