# Nhánh canh lệnh tự đánh

> Người dùng tự quyết hướng và tự đặt lệnh trên Binance. Bot tính toán, kiểm luật, cảnh báo. Bot **không** gửi, sửa, hủy lệnh nào và **không** nêu hướng mua / bán.
> Kế hoạch 5 bước (duyệt 2026-12-23): [`../ke-hoach/canh-lenh-ke-hoach.md`](../ke-hoach/canh-lenh-ke-hoach.md). Nhánh này chạy riêng, không phải một giai đoạn trong lộ trình GĐ0–GĐ10.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-71 | Mở nhánh này khi các Gate GĐ0–GĐ6 còn mở. Các Gate đó **không** coi là đạt | Đã chốt |
| DEC-72 | Với lệnh tự đánh, quyết định cũ đổi như bảng "Quyết định cũ" trong kế hoạch: DEC-32, 42, 64 chỉ cho lệnh tự động; DEC-02, 36, 60, 61 đổi một phần; DEC-08, 09, 11 thêm khóa thứ hai chỉ để xem. Mức 2 %, 5 %, 10 %, x30 giữ nguyên | Đã chốt |
| DEC-73 | Bước 1 lấy vốn từ hồ sơ rủi ro; người dùng nhập đúng số tiền thật đang để ở ví Futures. Không rõ vốn nhập lúc nào thì tính theo cách ra lệnh **nhỏ nhất** | Đã chốt |
| DEC-74 | Bước 2 trở đi dùng khóa API riêng để xem, không làm sổ lãi lỗ nhập tay | Đã chốt |
| DEC-75 | Mốc cảnh báo: thiếu SL sau 1 phút, giá đi 2/3 đường tới giá thanh lý, đã dùng 80 % mức lỗ; nhắc lại mỗi 15 phút | Đã chốt |
| DEC-76 | Rủi ro của lệnh đang mở tính theo SL hiện có trên sàn | Đã chốt |
| DEC-77 | **Code xong trước, chạy thử sau** (người dùng 2026-12-24: *"t muốn code xong rồi mới bắt đầu đi vào phần test"*): bỏ lượt đếm 5 ngày đang chạy trên máy Windows, cập nhật máy đó lúc nào cũng được. Làm xong bước 5, cài lần cuối, rồi mới đếm ngày cho các Gate. Test tự động và CI trước mỗi lần push vẫn giữ nguyên | Đã chốt |
| DEC-86 | **Giao diện chung** cho tiền thật và tiền giả: sáu khối giống nhau; menu còn bốn mục (Tổng quan, Lệnh & vị thế, Thị trường, Hệ thống); bỏ trang Rủi ro, Nhật ký lệnh, Bộ điều phối và thẻ Tính thử. Không đổi cách bot tính. Chi tiết: [31](../thiet-ke/31-giao-dien-chung.md) | Đã chốt |
| DEC-87 | **Năm số cho tiền thật** (vốn, lỗ mỗi lệnh, đòn bẩy tối đa, lỗ ngày, lỗ tuần) do người dùng nhập, bỏ khóa 2 % / x30 với **lệnh tự đánh**. Khối lượng tính đúng theo lỗ mỗi lệnh; mức ngày, tuần và tổng các lệnh đang mở chỉ cảnh báo. Giá thanh lý tới trước SL vẫn báo đỏ. Phần **tự động** trên tiền thật vẫn khóa ở 2 % / x30 / 5 % / 10 %. Thay phần "giữ nguyên 2 %, 5 %, 10 %, x30" của DEC-72 | Đã chốt |

DEC-86, DEC-87: người dùng duyệt ngày 2026-12-24 (*"Duyệt, làm cả hai"*). Lý do của DEC-87: *"ở đây t muốn tự nhập rủi ro và đòn bẩy không theo rule cũ nữa mà"*; bot không khóa được tài khoản nên khóa ô nhập không bảo vệ thêm được gì, chỉ làm số tính ra không đúng với cách người dùng đánh.

DEC-71..76: người dùng duyệt cả bảng ngày 2026-12-23, lý do ở kế hoạch.

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| MAN-01 | Kiểm lệnh trước khi vào: phép tính và luật | `[x]` | `risk/check.py`, `api/trade_check.py`, `EntryGate.coming`; thiết kế [23](../thiet-ke/23-kiem-lenh.md) |
| MAN-02 | Nút "Tính lệnh trước khi vào" (trước DEC-86: thẻ Kiểm lệnh ở trang Rủi ro) | `[x]` | `components/money/TradeCheck.tsx` |
| MAN-03 | Đọc tài khoản bằng khóa chỉ để xem (bước 2) | `[~]` | Code xong: `binance_gateway/client.py` (6 đường GET), `account/`, `config/account.py`, `api/account.py`, `AccountPage.tsx`, lệnh `ct-account check`; thiết kế [24](../thiet-ke/24-doc-tai-khoan.md). Đã thử khóa Testnet và khóa thật 23/12; đọc được SL đang đặt trên tài khoản thật 24/12. **Còn:** người dùng đối chiếu với app Binance |
| MAN-04 | Canh lệnh đang mở, báo Telegram (bước 3) | `[~]` | Code xong: `notify/held.py`, `notify/incident.py`, `risk/open_risk.py`, `notify/watch.py`; thiết kế [25](../thiet-ke/25-canh-lenh-dang-mo.md). Đã thử trên demo 24/12. Trên máy Windows từ 24/12. **Còn:** xem tin thật qua Telegram |
| MAN-05 | Sổ lãi lỗ ngày / tuần lấy từ sàn (bước 4) | `[~]` | Code xong: `account/ledger.py`, `account/income.py`, `account/books.py`, `storage/account_income.py` (migration 0016), `notify/held.py`, `api/account.py`, `api/trade_check.py`, `LossCard.tsx`, `TradeCheckCard.tsx`; thiết kế [26](../thiet-ke/26-so-lai-lo.md). Trên máy Windows từ 24/12. **Còn:** người dùng so tổng với lịch sử tải từ Binance |
| MAN-06 | Nhìn lại: tin tóm tắt, thống kê (bước 5) | `[~]` | Code xong: `account/trades.py`, `account/fills.py`, `account/entries.py`, `account/review.py`, `storage/account_trades.py` (migration 0017), `notify/my_day.py`, `api/account.py`, `ReviewPage.tsx`, `TradeRow.tsx`; thiết kế [27](../thiet-ke/27-nhin-lai.md). Trên máy Windows từ 24/12. **Còn:** người dùng so vài lệnh với app Binance |
| MAN-07 | Giao diện chung, menu bốn mục (DEC-86) | `[~]` | Code xong: `components/money/`, `components/system/`, `lib/health.ts`, `SystemPage.tsx`; thiết kế [31](../thiet-ke/31-giao-dien-chung.md). Đã cài lên máy Windows 22:23 ngày 24/12. **Còn:** người dùng xem thử |
| MAN-08 | Năm số cho tiền thật (DEC-87) | `[~]` | Code xong: `contracts/risk_profile.py`, `risk/check.py`, `account/ledger.py`, `notify/held.py`, migration 0020, `NumbersForm.tsx`. Đã cài lên máy Windows 22:23 ngày 24/12. **Còn:** người dùng nhập năm số |

## Bảng case (bước 1)

Test: `tests/test_trade_check.py`, `tests/test_entry_gate.py`, `TradeCheckCard.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C01 | Lệnh mua và bán bình thường | Khớp số tính tay và chương trình viết riêng |
| CL-C02 | SL sai phía, bằng giá vào, lệch bước giá, quá xa; SL quá gần | Vướng luật, nói rõ sai gì. Quá gần: vẫn tính, cho thấy lỗ gần như toàn là phí |
| CL-C03 | Gõ nhầm giá; giá đang chạy đã qua SL | Vướng luật, hoặc "chưa kiểm đủ" nếu có thể là lệnh chờ |
| CL-C04 | Vốn không đủ lệnh nhỏ nhất hoặc không đủ ký quỹ | Vướng luật, nêu số cần |
| CL-C05 | Giá đứng, thiếu bộ lọc sàn, không đọc được lịch | "Chưa kiểm đủ", không so với số cũ |
| CL-C06 | Chưa có hồ sơ rủi ro | "Chưa kiểm đủ", không ra số nào |
| CL-C07 | Đang hoặc sắp ra tin mạnh | Đang chặn: vướng luật. Trong 4 giờ tới: báo trước |
| CL-C08 | Để trống ba ô | Số tính như 0 nhưng luôn ra "chưa kiểm đủ", nói rõ ô nào trống |
| CL-C09 | Gần hoặc chạm mức ngày / tuần; lệnh đang mở chiếm chỗ | Khối lượng giữ nguyên, có cảnh báo (DEC-87; trước đó thu nhỏ lệnh) |
| CL-C10 | Không rõ vốn nhập lúc nào | Tính cách ra lệnh nhỏ nhất |
| CL-C11 | Nhiều luật vướng cùng lúc | Nêu đủ, giá gõ nhầm nêu đầu tiên |
| CL-C12 | Kết quả cũ còn trên màn hình, máy ngủ dậy, trả lời về muộn | Mất sau 1 phút, mất khi đổi ô, không lẫn bộ số |
| CL-C13 | Chữ giống lời khuyên mua / bán, mã chưa có chữ | Test quét chữ và quét đủ mã |
| CL-C14 | Testnet hỏng, nến trễ, Safety `PAUSED` | Không làm lệnh tự đánh bị đỏ |
| CL-C15 | Mất kết nối | "Đây là chưa biết", bấm lại được |

## Bảng case (bước 2)

Test: `tests/test_account.py` (sàn giả: `tests/account_exchange.py`), `binance_gateway/tests/test_gateway.py`, `AccountPage.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C16 | Khóa sai, hết hạn, IP đổi | "Chưa đọc được", nêu lý do, 5 phút thử lại một lần |
| CL-C17 | Khóa rút tiền được, chuyển tiền được, không giới hạn IP | Không đọc gì; số đang hiện mất ngay |
| CL-C18 | Khóa thừa quyền Futures | Đọc, kèm cảnh báo |
| CL-C19 | Trả về rỗng; hai danh sách vị thế lệch nhau | Không bao giờ thành "không có lệnh". Lệch thì đọc lại một lần |
| CL-C20 | Thiếu trường, số lạ, một trong các đường bị lỗi | Bỏ cả lần đọc, không hiện nửa chừng |
| CL-C21 | Số liệu quá 60 giây; đồng hồ máy chạy lùi | Mất khỏi màn hình |
| CL-C22 | 429, 418; đồng hồ lệch | Cùng lùi, cùng dừng với phần lấy giá; không ký khi lệch giờ |
| CL-C23 | SL đủ, thiếu khối lượng, nhiều SL cộng lại, đóng hết vị thế | Tính đúng phần được che |
| CL-C24 | SL nằm sau giá thanh lý, sai chiều, trailing, hết hiệu lực, loại lạ | Không tính là SL |
| CL-C25 | SL bằng lệnh giới hạn, không phải chỉ-giảm, bật bảo vệ giá | Tính, kèm điểm yếu |
| CL-C26 | Cross, hai chiều, nhiều loại tài sản, cặp lạ, đồng rất rẻ | Hiện đúng, kèm cảnh báo |
| CL-C27 | Khóa hoặc số tiền lọt vào log | Test và CI quét log (khóa giả gửi thật tới Testnet) |
| CL-C28 | Điền thiếu, điền sai, dán trùng khóa của phần tự động | App vẫn chạy, nói sai ở ô nào |

## Bảng case (bước 3)

Test: `tests/test_held.py`, `tests/test_daily.py`, `tests/test_account.py`, `tests/test_market_facts.py`, `AccountPage.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C29 | Lệnh mới chưa kịp đặt SL | Chờ 1 phút rồi mới báo, một tin |
| CL-C30 | Đang có SL thì mất; đang sửa SL | Báo sau 30 giây; sửa xong trong 30 giây thì không báo |
| CL-C31 | SL che một phần, nhồi thêm lệnh, đóng bớt | Nêu phần chưa được che; đóng bớt mà SL che hết thì thôi |
| CL-C32 | SL sai chiều, sau giá thanh lý, trailing, chỉ có chốt lời | Vẫn là thiếu SL, nói rõ vì sao lệnh đó không tính |
| CL-C33 | Vẫn chưa sửa | Nhắc lại mỗi 15 phút, ban đêm không chuông; Telegram hỏng thì không dồn |
| CL-C34 | Nặng thêm | Báo ngay, có chuông |
| CL-C35 | Đóng lệnh, mở lại ngay, đổi chiều | Một tin đóng; lệnh mới đếm lại từ đầu |
| CL-C36 | Giá gần giá thanh lý, giật qua lại quanh ngưỡng | Báo ngay lần đọc đầu; không báo đi báo lại |
| CL-C37 | Giá thanh lý quá gần SL | Báo sau 1 phút, nêu số lần |
| CL-C38 | Tổng có thể lỗ quá 2 %, nhiều cặp, nhiều SL, ký quỹ không phải USDT | Khớp chương trình viết riêng; phần chưa quy đổi thì nói rõ |
| CL-C39 | Cross, hai chiều, nhiều loại tài sản | Mỗi chế độ một tin |
| CL-C40 | Cặp đang giữ sắp bị gỡ, sàn dời lịch hoặc bỏ lịch | Báo ngay, báo lại khi còn 24 giờ và 1 giờ |
| CL-C41 | Funding cao | Chỉ báo khi người dùng là bên trả |
| CL-C42 | Mất mạng, khóa bị từ chối, khóa thừa quyền, trả về rỗng | Đang giữ lệnh: 🚨 sau 2 phút. Không coi là lệnh đã đóng |
| CL-C43 | Đổi khóa, bỏ khóa, khởi động lại, mất DB | Không báo lại từ đầu, không nói là đã ổn |
| CL-C44 | Sắp có tin Mỹ | Tin nhắc có dòng đang giữ lệnh nào |
| CL-C45 | Phát lại cả một ngày | Đếm số tin, không dội |

## Bảng case (bước 4)

Test: `tests/test_ledger.py` (đối chiếu: `tests/ledger_oracle.py`), `tests/test_held.py`, `tests/test_trade_check.py`, `binance_gateway/tests/test_gateway.py`, `LossCard.test.tsx`, `TradeCheckCard.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C46 | Lãi, lỗ, phí, funding trong ngày và tuần; đúng mức; trượt giá quá mức; lỗ rồi gỡ | Khớp số tính tay và chương trình riêng. Đã chạm thì giữ tới hết kỳ |
| CL-C47 | Lệnh đóng sát 7 giờ sáng, sang tuần mới | Tính vào ngày sàn ghi |
| CL-C48 | Nạp, rút, chuyển ví; đổi vốn trong hồ sơ | Không phải lãi lỗ. Nạp sau lệnh đầu không nới mức, rút thì siết |
| CL-C49 | Lệnh đang treo lỗ, treo lãi; lệnh không tính được rủi ro | Chỉ lỗ mới bị trừ; không tính được thì nói là chưa đủ |
| CL-C50 | Phí bằng BNB, không có giá quy đổi | Quy theo giá đánh dấu; thiếu giá thì nói rõ đồng nào |
| CL-C51 | Loại dòng lạ, thiếu dòng, số dư đổi mà không có dòng | Coi là chưa đủ, nêu số còn lệch, không đoán |
| CL-C52 | Dòng sai kiểu, thiếu trường, số quá lớn | Bỏ cả lần đọc |
| CL-C53 | Mới bật, số dư và lịch sử đọc lệch lúc | Chờ đứng yên 60 giây mới có số |
| CL-C54 | Dòng ghi trễ; dòng không bao giờ tới | Hỏi dày rồi thưa dần, vẫn hiện là đang lệch |
| CL-C55 | Hơn 1.000 dòng, trùng dòng, cùng mã khác nội dung | Đọc nhiều trang, bỏ trùng; mâu thuẫn hoặc quá 5 trang thì không dùng |
| CL-C56 | Mất mạng, 429, 418 | Lùi dần; quá 15 phút thì thành "chưa đọc được". Không ảnh hưởng số dư, vị thế, cảnh báo thiếu SL |
| CL-C57 | DB hỏng, app tắt nhiều ngày, hai tài khoản | Số vẫn đúng khi DB hỏng; bật lại thì đọc bù; không lẫn sổ |
| CL-C58 | Gần chạm, chạm mức, nặng thêm, sang kỳ mới | Mỗi việc một tin; giật quanh ngưỡng không báo đi báo lại |
| CL-C59 | Không đọc được sổ, sổ chưa đủ | Nhắc sau 15 phút; được báo xấu, không được báo "đã ổn" |
| CL-C60 | Tự điền thẻ Kiểm lệnh; khóa của tài khoản thử | Chỉ dùng tài khoản thật; chưa đủ thì hiện lại ba ô |

## Bảng case (bước 5)

Test: `tests/test_review.py` (đối chiếu: `tests/trades_oracle.py`), `tests/test_daily.py`, `binance_gateway/tests/test_gateway.py`, `ReviewPage.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C61 | Chưa có lệnh nào; dưới 30 lệnh | Nói "không có lệnh nào"; ghi "chưa đủ để kết luận", không có tỉ lệ thắng |
| CL-C62 | Một lệnh chia nhiều lần khớp, vào ra nhiều lần | Vẫn là một lệnh, giá vào và giá ra là trung bình |
| CL-C63 | Lệnh kéo qua nhiều ngày; đóng sát 7 giờ sáng | Tính vào ngày đóng; funding các ngày gộp vào lệnh |
| CL-C64 | Một lần khớp làm đảo chiều; đóng đúng giá vào | Tách làm hai lệnh, phí chia theo khối lượng, không mất số lẻ nào |
| CL-C65 | Hai chiều cùng mở, nhiều cặp cùng lúc | Không lẫn nhau; funding không rõ của ai thì để riêng |
| CL-C66 | Thiếu một lần khớp bất kỳ; vị thế mở từ trước lịch sử | Lệnh đó không tính vào đâu, chỉ đếm là thiếu; lệnh khác vẫn đúng |
| CL-C67 | SL khớp xấu hơn, tốt hơn, đúng giá, khớp nhiều lần; TP, trailing | So với 0,10 %; TP và trailing không tính; chưa có thì để trống |
| CL-C68 | Tắt máy nhiều tháng, ngày có hàng nghìn lần khớp | Tự lấp dần, cũ trước, nhiều trang |
| CL-C69 | Sàn không trả lần khớp, trả dòng sai kiểu, 429, mất mạng | Nói thiếu bao nhiêu, một giờ sau hỏi lại; không ảnh hưởng phần canh lệnh |
| CL-C70 | DB hỏng; đổi khóa; tài khoản thử và thật | Không làm hỏng việc đọc tài khoản; không lẫn sổ |
| CL-C71 | Vướng luật lúc vào: đúng ngưỡng, chưa đọc được, bot không thấy, đóng trong phút đầu | Đúng ngưỡng thì không vướng; bốn trường hợp nói bốn cách khác nhau |
| CL-C72 | Tổng ngày hôm qua, tuần vừa hết | Khớp sổ bước 4; chưa đọc hết ngày thì chưa tổng kết |
| CL-C73 | Tin 07:00: lịch sử chưa xong, DB hỏng, sáng thứ Hai | Chờ tối đa 10 phút; hỏng chỉ mất dòng của nó |

## Bảng case (năm số cho tiền thật)

Test: `tests/test_trade_check.py`, `tests/test_risk_profile.py`, `tests/test_approval.py`, `tests/test_ledger.py`, `tests/test_held.py`, `tests/test_db_postgres.py`, `NumbersForm.test.tsx`, `TradeCheck.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C74 | Vốn 100, lỗ 15 %, x50 | Khớp số tính tay và chương trình viết riêng; SL xa thì nêu đòn bẩy thấp hơn, nói rõ vì sao |
| CL-C75 | Người dùng nhập số lớn | Phần tự động vẫn chỉ thấy tối đa 2 % / x30 / 5 % / 10 % |
| CL-C76 | Mức ngày, tuần theo số người dùng nhập; nâng giữa kỳ sau khi đã lỗ | Không gỡ được mức của kỳ đang chạy; hạ thì siết ngay |
| CL-C77 | Telegram: gần chạm, chạm mức, tổng lệnh đang mở | Theo số người dùng nhập, không theo 5 % / 10 % / 2 % cứng |
| CL-C78 | Nâng cấp từ bản cũ, quay về bản cũ | Hồ sơ cũ được điền đúng mức đang chạy (5 %, 10 %), không mức nào tự đổi |

## Việc tiếp theo

0. MAN-07, MAN-08: đã cài. Bốn trang mở được trên máy thật, không thấy lỗi (xem 24/12 lúc 22:45); hồ sơ tiền thật đã có đủ năm số. Người dùng dùng thử và góp ý. Nhãn `TESTNET` ở đầu trang đã đổi thành "Bot: tiền giả" (25/12), có trên máy Windows từ bản cài sau 22:23 ngày 29/12.
1. Người dùng dùng thử bước 1 trên máy Windows, báo chỗ nào khó hiểu hoặc sai.
2. Bước 2 (MAN-03): người dùng so số trên trang Lệnh & vị thế với app Binance, nhất là SL đặt từ app điện thoại.
3. Bước 4 (MAN-05): người dùng tải lịch sử giao dịch từ Binance, so tổng ngày và tuần với Dashboard.
4. Bước 3 (MAN-04): người dùng xem tin thật qua Telegram. Nhịp nhắc 15 phút giữ nguyên theo DEC-75; đã hỏi có muốn giãn cho lệnh cố ý không SL không, người dùng chưa trả lời.
5. Bước 5 (MAN-06): người dùng so vài lệnh ở khối Lệnh đã đóng với app Binance.
6. Đồng hồ: Windows đã lấy giờ từ `time.windows.com` (24/12), nhưng đo từ 13:46 tới 13:58 bot vẫn chậm đều khoảng 0,42 giây so với Binance. Quá 1 giây thì bot ngừng đọc tài khoản. **Đo thêm tối 24/12:** sau khi Docker khởi động lại lúc 19:59 thì lệch 72 ms, rồi 78 (20:04), 102 (20:49), 157 ms (22:24). Lúc 22:30 đo cùng lúc: Windows chậm 81 ms so với `time.windows.com`, bot chậm khoảng 70 ms so với Binance (đo từ máy Mac). Vậy **Windows trôi, Docker chỉ theo Windows**; số của `ct-gateway check` cao hơn khoảng 85 ms vì đường đi và về tới sàn không đều. Cách chỉnh: thông số giờ chính xác của Microsoft, `deploy/README.md` mục 1. **Đã chạy 22:35, hết trôi:** đo từ máy Mac mỗi 10 phút, từ 22:37 tới 23:17 bot chỉ lệch −4 tới +5 ms, không khởi động lại gì. Số cũ trên máy đó, để quay về nếu cần: `MinPollInterval` 10, `MaxPollInterval` 15, `UpdateInterval` 360000, `FrequencyCorrectRate` 4, `PhaseCorrectRate` 1, `SpecialPollInterval` 16384 (câu chỉnh lần trước đặt 3600 nhưng không còn, chưa rõ vì sao).
7. ~~Không cập nhật máy Windows tới 13:13 ngày 29/12.~~ Thay bằng DEC-85 (GĐ9): cài bản có bot tiền giả tối 24/12, 5 ngày của Gate GĐ1 đếm lại.

## Nhật ký

### 2026-12-24 — Cài giao diện chung và năm số lên máy Windows (22:23)

- Bản `67636f0`, CI xanh cả 5 phần. Người dùng chọn cài ngay (*"CI xanh thì gửi câu lệnh cài tối nay luôn"*) thay vì đợi 29/12, nên 5 ngày của Gate GĐ1 đếm lại từ 22:23.
- Đủ 5 container `Up`, `ct-backend` khỏe từ 22:23:20, đọc được tài khoản thật, thấy SL che hết khối lượng, không có dòng lỗi hay cảnh báo trong log, giao diện mới đã được phục vụ. Đồng hồ lệch 157 ms.
- **Còn mở:** bot tiền giả tạm dừng sau khi cài, chờ người dùng bấm Mở lại; chưa xem được các trang sau đăng nhập trên máy thật.

### 2026-12-24 — Giao diện chung và năm số cho tiền thật (MAN-07, MAN-08, DEC-86, DEC-87)

- **Người dùng thấy gì khác:** hai loại tiền có cùng sáu khối, menu còn bốn mục, trang Tổng quan gọn lại, nhập được mức lỗ và đòn bẩy tùy ý cho tiền thật.
- **Không đổi:** cách bot tiền giả vào lệnh, cách nhận SL, cách tính lãi lỗ, giới hạn của phần tự động trên tiền thật.
- **Khác bảng đã hỏi ý:** bảng ghi "giữ đòn bẩy bạn nhập, cảnh báo". Bản làm ra vẫn nêu đòn bẩy **thấp hơn** khi SL xa (DEC-34, DEC-35), vì cùng khối lượng thì đòn bẩy cao chỉ thêm khả năng bị thanh lý trước SL. Cần nói với người dùng.
- **Lỗi tự tìm ra:** (1) trang Lệnh đã đóng nói "không có lệnh nào" cả khi lịch sử chưa đọc xong; (2) số tiền còn được lỗ có chỗ làm tròn lên, nay luôn làm tròn xuống; (3) Tổng quan nói "đang cho phép lệnh mới" rồi ngay dưới nói "đang không mở lệnh mới"; (4) lịch tin hỏng thì cùng một lý do lặp bảy dòng.
- **Số trong test:** chỉ dùng số bịa, không chép từ tài khoản của ai.
- **Kiểm:** backend 4.152 bài đạt trên TimescaleDB thật (7 bài cần PowerShell bỏ qua trên máy Mac, CI có chạy), giao diện 458 bài đạt, dựng bản đạt, ruff sạch. Xem trên trình duyệt với sàn giả, 1280 px và 375 px: đủ sáu khối ở cả hai loại tiền, không tràn ngang.
- **Phá thử trên bản sao:** backend 76 chỗ, giao diện 119 chỗ. Lượt đầu lọt 8 và 15 chỗ (mỗi phía thêm 1 chỗ kịch bản viết sai, chạy lại thì bắt được). Đã thêm test hoặc bỏ code thừa; còn 2 chỗ ở backend không đổi kết quả (làm tròn ở số lẻ thứ 8; một phép so không bao giờ gặp trường hợp bằng nhau).
- **Lỗi có từ trước, tìm ra khi chạy đủ bộ (NTF-01):** tắt app đúng lúc Telegram đang treo thì luồng gửi tin sống thêm tới 30 giây, vì kết nối bị đóng trong lúc luồng còn đang đọc. Nay luồng còn chạy thì không đóng dưới tay nó. Thêm một khe hở hẹp: lệnh dừng tới đúng lúc luồng xóa tín hiệu thì mất tín hiệu, tắt chậm 5 giây. Đây mới là gốc của `test_hanging_telegram_does_not_slow_the_caller` chập chờn; lần sửa ghi ở nhật ký trước (chờ cứng 0,3 giây) chưa đủ. Không ảnh hưởng việc gửi tin khi app đang chạy.
- **Chưa kiểm:** chưa chạy trên máy Windows, chưa dùng với tài khoản thật.
- **Chưa thử:** máy Windows, tài khoản thật.

### 2026-12-24 — Cài bước 3, 4, 5 lên máy Windows (13:13)

- Bản `f23986a`: 5 container chạy, `ct-backend` khỏe, hai cặp `TRADING`, không có dòng lỗi hay cảnh báo nào trong log. Đọc được tài khoản thật, thấy SL trên sàn che hết khối lượng. Mốc đếm Gate GĐ1: 13:13.
- **Đồng hồ:** lệch 502 ms, tối 23/12 là 126 ms, tức mỗi giờ lệch thêm khoảng 28 ms. Cứ đà này thì sáng 25/12 vượt 1.000 ms: bot không ký request nên ngừng đọc tài khoản, không canh được lệnh (có nhắn Telegram). Thêm vào hướng dẫn cài cách cho Windows tự chỉnh giờ mỗi giờ.
- **CI đỏ sau lần push này do một bài kiểm, không phải do bot:** `test_lost_network_to_database_is_an_error_not_a_hang` dùng tin mẫu 12:00 ngày 23/12 nhưng so với giờ thật, nên quá 24 giờ thì tin bị bỏ đúng thiết kế và bài hỏng. Đã cho bài dùng giờ cố định. Chạy cả bộ test với đồng hồ đẩy tới 200 ngày (trừ bài cần Docker): không còn bài nào hỏng theo ngày.
- **Chưa biết:** tin Telegram thật về lệnh đang mở, số trên trang Nhật ký lệnh và sổ lãi lỗ so với Binance.

### 2026-12-24 — Bước 5: nhìn lại, phần code (MAN-06)

- **Có gì mới:** trang **Nhật ký lệnh** (7, 30, 90 ngày) và phần "Lệnh bạn tự đánh" trong tin 07:00. Hai đường đọc mới của Binance, đều chỉ xem.
- **Số tiền:** lấy từ chính các dòng của sổ bước 4 rồi chia về từng lệnh, nên tổng luôn đối chiếu được; phần không gắn được vào lệnh nào thì nói ra, không giấu.
- **Tự phát hiện thiếu:** mỗi lần đóng, bot so lãi lỗ mình tính với số của sàn. Lệch thì lệnh đó không vào thống kê.
- **Đối chiếu:** 250 tài khoản ngẫu nhiên khớp chương trình viết riêng tới từng lệnh; 300 lượt bỏ mất một lần khớp bất kỳ, không lượt nào ra số sai. Lịch sử demo thật: 9 lần khớp thành 2 lệnh, tổng bằng sổ bước 4.
- **Lỗi tự tìm ra:** (1) thiếu một lần khớp ở giữa từng sinh ra "lệnh ma" ngược chiều; (2) lúc đọc hỏng, trang từng hiện như đã đủ; (3) phí bằng đồng chưa quy đổi được từng bị bỏ qua im lặng trong tin 07:00, nay nói rõ là còn thiếu; (4) sang ngày mới bot đọc lại sớm hơn mức "đã đủ" vài giây nên tin 07:00 trễ tới 07:05, nay ra trong phút đầu.
- **Đột biến:** phía máy chủ 540 chỗ. Lượt đầu lọt nhiều ở đúng ngưỡng 2 %, đòn bẩy, giá thanh lý, nhịp hỏi sàn và đọc nhiều trang; đã thêm hơn 60 bài. Phần còn lọt là đổi mà kết quả không khác, lệch đúng một khoảnh khắc ở biên, hoặc code cũ đã có test ở file khác. Giao diện 71 chỗ, lượt đầu lọt 19 (đáng kể nhất: đảo màu lãi và lỗ), sau khi thêm test còn 2 chỗ không đổi kết quả.
- **Chạy đủ test:** backend 3.722 (TimescaleDB thật, có Docker), phần đọc Binance 208, giao diện 372, đều đạt; bản dựng giao diện đạt. Test của phần này nay dùng lại kết nối DB, vì mở mới từng câu hỏi từng làm cạn cổng mạng của máy.
- **Đã xem trên trình duyệt** với sàn giả, nền sáng, nền tối, khổ 375 px, không tràn ngang. Mở một lệnh không SL rồi cho SL chạm: trang ghi đúng số tiền tính tay và đúng hai luật bị vướng.
- **Đổi so với kế hoạch:** trượt giá chỉ đo được ở SL đã chạm, không đo được ở lệnh vào vì không có giá tham chiếu.
- **Chưa thử:** tài khoản thật, tin 07:00 thật qua Telegram.

### 2026-12-24 — Trang Lệnh & vị thế gọn lại, mỗi vị thế một ô (MAN-03)

- Người dùng xem ba mẫu, chọn mẫu **thước giá**. Chỉ đổi cách hiện, không đổi số nào máy chủ trả và không đổi luật nhận SL. Cách hiện ghi ở thiết kế 24.
- Thẻ lãi lỗ (bước 4) nằm dưới các ô vị thế.
- Giao diện 346 test đạt, có test riêng cho thước giá: mua, bán, thiếu SL, che một phần, sàn không nêu giá thanh lý, giá đã đi qua SL, mọi mức trùng nhau.
- Đã xem trên trình duyệt với dữ liệu giả, nền sáng, nền tối, khổ 375 px: không tràn ngang.

### 2026-12-24 — Bước 4: sổ lãi lỗ ngày, tuần, phần code (MAN-05)

- **Kiểm được là đủ dòng:** `số dư − tổng các dòng` phải đứng yên. Trên demo thật, 10 lần đọc số dư qua vào lệnh, nhồi, đóng, funding đều ra một số.
- **Đối chiếu tiền:** 4.000 lịch sử ngẫu nhiên và tài khoản demo thật (500 dòng trong tuần) khớp chương trình viết riêng.
- **Hiểu DEC-75 hẹp hơn chữ:** tin 🚨 chạm mức chỉ nhắc lại mỗi 15 phút khi còn đang giữ lệnh; không giữ lệnh thì báo một lần. Lý do ở thiết kế 26. Cần nói với người dùng.
- **Lỗi tự tìm ra:** (1) quên đưa bảng mới vào danh sách chỉ-thêm, test DB bắt được; (2) lịch sử quá dài hiện nhầm thành "quá nhiều lệnh đang mở"; (3) phí trả bằng BNB, giá BNB giảm thì mức đã chạm có thể bị coi là chưa chạm và báo hết; nay đã chạm thì giữ tới hết kỳ.
- **Đột biến:** 335 chỗ phía máy chủ, lượt đầu lọt 95 vì chưa có test đúng từng giây cho nhịp hỏi sàn và đúng ngưỡng; thêm test rồi chạy lại các chỗ lọt, phần còn lại đổi mà kết quả không khác hoặc lệch đúng một khoảnh khắc ở biên. Giao diện 45 chỗ, lọt 6, thêm test rồi bắt hết.
- **Chạy đủ test:** backend 3.508 (TimescaleDB thật, có Docker), phần đọc Binance 180, giao diện 330, đều đạt. Lượt đầu hỏng một bài vì nó đếm cả log của file test khác; đã sửa bài đó và chạy lại cả nhóm.
- **Đã xem trên trình duyệt** với sàn giả và Telegram giả, cả khổ 375 px: gần chạm, chạm mức ngày, thẻ Kiểm lệnh tự lấy số.
- **Chưa thử:** tin thật qua Telegram, tài khoản thật, so với file lịch sử của Binance.

### 2026-12-24 — Bước 3: canh lệnh đang mở, phần code (MAN-04)

- **Đối chiếu tiền:** số có thể mất so với chương trình viết riêng (thoát từng mẩu theo đường giá), 3.000 lệnh ngẫu nhiên: khớp hết.
- **Lỗi tự tìm ra:** (1) vượt mức một chút hiện thành "2 %, mức của bạn là 2 %", nay làm tròn lên; (2) tin sắp bị thanh lý nêu số lỗ lúc chạm SL thay vì lúc bị thanh lý; (3) vừa thiếu SL vừa sát thanh lý thì nhắc hai tin mỗi 15 phút, nay nhắc một; (4) tin lệnh đã đóng mang dấu ✅ dù có thể là bị thanh lý, nay dùng 🔔; (5) Telegram hỏng lâu, lệnh hết rồi bị lại và nặng thêm thì tin nặng thêm bị bỏ nhầm.
- **Đột biến:** 414 chỗ, lượt đầu lọt 115 vì bộ test rút gọn bỏ phần cần DB và thiếu test đúng ngưỡng. Thêm test rồi chạy lại các chỗ lọt; các chỗ còn lại là lệch đúng một khoảnh khắc ở biên hoặc đổi mà kết quả không khác.
- **Bản thử đột biến từng cho kết quả sai:** thiếu thư mục migration nên test cần DB hỏng sẵn, đột biến nào cũng tính là "bắt được". Đã chạy lại nhóm đó với bản gốc đạt trước.
- **Test Telegram chập chờn** (`test_hanging_telegram_does_not_slow_the_caller`): do chờ cứng 0,3 giây, đã sửa thành chờ tới khi máy chủ giả nhận tin.
- **Chạy đủ test:** backend 3.342 (TimescaleDB thật, có Docker), phần đọc Binance 166, giao diện 306, đều đạt. Test khôi phục backup hỏng một lần vì DB tạm của lượt đột biến chiếm hết worker nền; dọn xong thì đạt.
- **Đã xem trên trình duyệt** với sàn giả và Telegram giả, cả khổ 375 px: trang Lệnh & vị thế nói rõ Telegram có đang canh hay không.
- **Thử trên demo cùng người dùng, đạt:** xóa rồi đặt lại SL ngay thì không nhắn oan; bán thêm không SL thì báo sau 33 giây; mất hẳn SL thì báo sau 11 giây; đóng lệnh thì báo sau 11 giây. Bảng giờ ở thiết kế 25.
- **Lần thử lộ ra:** (1) đóng lệnh xong còn thêm tin "đã trong mức lỗ" mang dấu ✅, đã bỏ; (2) bậc ký quỹ của Testnet khác bảng chép tay của bot, ghi ở thiết kế 24.
- **Chưa thử:** tin thật qua Telegram.

### 2026-12-23 — Bước 2: đọc tài khoản, phần code (MAN-03)

- **Gọi thử không khóa:** sáu đường cần dùng đều có trên cả sàn thật lẫn Testnet. Trang tài liệu của Binance không đọc được bằng máy, nên lấy tên trường và mức tốn lượt từ thư viện Python chính thức của họ.
- **Gửi khóa giả tới cả hai sàn:** đều bị từ chối, bot báo đúng lý do.
- **Lỗi tự tìm ra:** (1) thiếu tên cặp thì đường đọc sẽ hỏi cho mọi cặp, tốn 40 lượt thay vì 1; (2) so hai chiều giữa số tổng và danh sách vị thế thì báo lệch nhầm với vị thế USDC; (3) đầu trang ghi TESTNET còn thẻ ghi Tài khoản thật, dễ hiểu nhầm, nên thêm câu giải thích.
- **Đột biến:** backend 243/252, chín chỗ còn lại đổi mà kết quả không khác; giao diện 41 chỗ, lọt 3, đã thêm test cho hai, chỗ thứ ba chỉ là màu nhãn.
- **Chạy đủ test:** backend 3.199 (TimescaleDB thật, có Docker), phần đọc Binance 165, giao diện 298, đều đạt. Đã xem trên trình duyệt với sàn giả, cả khổ 375 px.
- **Thử khóa Testnet của người dùng, đạt cả ba lúc:** không có lệnh; lệnh chỉ có chốt lời (bot báo không có SL); lệnh có SL (bot báo che hết). Khối lượng, giá vào, ký quỹ, giá thanh lý khớp ảnh chụp trang demo. Dữ liệu này đã đưa vào test.
- **Lần thử lộ ra:** (1) số 0 in thành `0E-8`, đã sửa; (2) lãi lỗ trên trang Binance khác của bot vì dùng giá khác, đã ghi chú trên Dashboard; (3) người dùng tưởng lệnh chốt lời dưới giá vào là SL của lệnh bán: bước 3 phải báo rõ trường hợp này.
- **Lên máy Windows 23:46 cùng tối**, bản `80e7887`: 5 container chạy, đồng hồ lệch 126 ms. Người dùng chọn cập nhật ngay, 5 ngày của Gate GĐ1 đếm lại từ lúc này.
- **Khóa thật của người dùng:** lần đầu chưa giới hạn IP, bot từ chối và không đọc gì (`IPRESTRICT_OFF`). Sửa xong thì đọc được, **không cần bật quyền Futures**. Lãi lỗ và số dùng được khớp khi tính tay từ các số khác.
- **Người dùng đối chiếu:** bot báo lệnh thật đang không có SL, app Binance cũng không có. Chưa có dịp thử SL đặt từ app điện thoại.
- **Lộ ra thêm:** cặp ngoài BTC, ETH thì `ct-account check` giấu luôn giá thanh lý của sàn; đã sửa (trang Dashboard vẫn hiện đủ).
- Những điều chưa biết còn lại ghi ở cuối thiết kế 24.

### 2026-12-23 — Bước 1: kiểm lệnh trước khi vào (MAN-01, MAN-02, DEC-71..76)

- **Đối chiếu:** 60.000 lệnh ngẫu nhiên so với chương trình viết riêng (`tests/check_oracle.py`, tính bằng phân số, không gọi hàm của hệ thống): không lệch lệnh nào.
- **Trên bản chạy thử, giá thật:** vốn 1.000, mua ETH 1.486,07, SL 1.440 → 0,394 ETH, x19, thanh lý 1.415,28, lỗ 20,00 USDT; chương trình riêng ra cùng số. Xem cả khổ 375 px, không tràn ngang.
- **Lỗi tự tìm ra:** cặp bị sàn ngừng thì ban đầu báo thêm "đang dùng bộ lọc cũ", sai lý do.
- **Đổi chữ:** ô vốn trong hồ sơ từ "Vốn giả lập" thành "Vốn ở ví Futures", vì giờ dùng cho lệnh thật.
- **Đột biến:** backend 101/101 (lần đầu lọt 9), giao diện 34/34 (lần đầu lọt 5). Chỗ lọt vì thừa code thì bỏ code thừa, còn lại thêm test.
- **Lên máy Windows 22:55 cùng tối**, bản `5a7a736` (có cả phần của GĐ0): 5 container chạy, đồng hồ lệch 99 ms, hai cặp `TRADING`. Người dùng chọn cập nhật ngay, 5 ngày của Gate GĐ1 đếm lại từ lúc này.
