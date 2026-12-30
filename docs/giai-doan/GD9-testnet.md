# GĐ9 — Bot tự đặt lệnh trên Binance Futures Testnet

> Bot tự vào lệnh, tự đặt SL, tự dời SL, tự thoát bằng **tiền giả**. Không có đường gửi lệnh tiền thật.
> Kế hoạch 6 bước (người dùng duyệt 2026-12-24: *"Duyệt, làm bước 1"*): [`../ke-hoach/GD9-ke-hoach.md`](../ke-hoach/GD9-ke-hoach.md).

## Quyết định

Lý do từng dòng ở kế hoạch. Tất cả đã chốt 2026-12-24.

| Mã | Nội dung |
| --- | --- |
| DEC-78 | Mở sớm phần Testnet của GĐ9 khi các Gate GĐ0–GĐ8 còn mở; các Gate đó **không** coi là đạt. Không làm phần tự mô phỏng khớp lệnh của GĐ8 |
| DEC-79 | Phần gửi lệnh ở package riêng `binance_orders`, địa chỉ sàn demo ghi cứng trong code. `binance_gateway` vẫn chỉ đọc. Tiền thật cần sửa code và quyết định mới |
| DEC-80 | `breakout-1` và `drill-1` được ra lệnh **chỉ trên Testnet** bằng danh sách riêng. `PASSED` vẫn rỗng |
| DEC-81 | Hồ sơ riêng cho bot tiền giả: vốn, lỗ mỗi lệnh, trần đòn bẩy, lỗ ngày, lỗ tuần do người dùng nhập, không chặn ở 2 % / x30 / 5 % / 10 %. Tiền thật giữ DEC-05, DEC-36, DEC-39 |
| DEC-82 | SL kích hoạt theo giá đánh dấu, không bật bảo vệ giá. Quá 5 giây không có SL trên sàn thì đóng vị thế |
| DEC-83 | **Tạm dừng**: không vào lệnh mới, vẫn canh lệnh đang giữ. **Dừng khẩn**: hủy lệnh chờ, đóng vị thế ngay |
| DEC-84 | Tài khoản demo chỉ để bot dùng. Thấy vị thế hoặc lệnh lạ thì không đụng vào, không vào lệnh mới, báo Telegram |
| DEC-85 | Làm liền bước 3–5 và cài lên máy Windows ngay tối 24/12, không đợi 13:13 ngày 29/12 (*"làm bước 3 nhưng tối nay dựng luôn không đợi được khong, t đã bảo làm xong hết mới test mà"*). Hệ quả đã nói với người dùng: 5 ngày của Gate GĐ1 đếm lại từ lúc cài. Thay phần "không cập nhật máy Windows" của DEC-77 |
| DEC-86 | Phần tiền giả dùng chung khung sáu khối với tiền thật, ở [CL](CL-canh-lenh.md); thiết kế [31](../thiet-ke/31-giao-dien-chung.md). Không đổi cách bot vào lệnh |
| DEC-88 | `reversal-1` và `range-1` được ra lệnh **chỉ trên sàn demo**, như DEC-80. `PASSED` vẫn rỗng: chưa luật nào qua bài kiểm |
| DEC-89 | Sau lệnh tập, bot chạy **mỗi tuần một luật**: phá vỡ giá → đảo chiều → phá khung đầu ngày, đổi lúc 7 giờ sáng thứ Hai. Lệnh đang giữ thì giữ tới khi đóng theo luật của nó. Vì bot chỉ giữ một lệnh một lúc, chạy chung thì chúng giành chỗ nhau |
| DEC-90 | Vẫn đủ 100 lệnh tập trước. Vòng đầu **ba tuần** thay cho "14 ngày với phá vỡ giá" ở điều kiện 3 của bước 6 |
| DEC-91 | Lãi lỗ demo **không** dùng để chọn luật cho tiền thật. Không tính là lượt thử thứ năm (DEC-70), vì không kiểm trên quá khứ |
| DEC-92 | Cài lên máy Windows **sau 22:23 ngày 29/12**. Cài sớm thì 5 ngày của Gate GĐ1 đếm lại từ đầu |

DEC-88..92: người dùng duyệt ngày 2026-12-24 (*"Duyệt cả năm điều"*). Lý do và số đo: [32](../thiet-ke/32-thu-nhieu-chien-luoc-demo.md).

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| EXE-01 | Package gửi lệnh chỉ biết sàn demo | `[x]` | `binance_orders/`; thiết kế [28](../thiet-ke/28-gui-lenh-demo.md). Đã thử thật 24/12 |
| EXE-02 | Lệnh thử `ct-order thu` | `[x]` | `ops/order_try.py`, `config/demo_trade.py`. Người dùng đã chạy thật 24/12: xong, sổ khớp |
| EXE-03 | Vòng đời lệnh trong DB, đối soát (bước 2) | `[x]` | `execution/`, `storage/execution.py`, bảng `demo_trade_log` (migration 0018); thiết kế [29](../thiet-ke/29-giu-lenh-an-toan.md). Nối vào app ở bước 3. Chưa thử với sàn demo thật |
| EXE-04 | Hồ sơ năm ô, sổ riêng, nối cổng duyệt, hai nguồn tín hiệu (bước 3) | `[x]` | `execution/auto.py`, `strategy/drill.py`, `contracts/demo_profile.py`, migration 0019; thiết kế [30](../thiet-ke/30-bot-tu-danh.md) |
| EXE-05 | Dời SL, thoát, tạm dừng, dừng khẩn (bước 4) | `[x]` | `execution/keeper.py` |
| EXE-06 | Phần Tiền giả của trang "Lệnh & vị thế", bảng lịch lãi lỗ, Telegram (bước 5) | `[x]` | `execution/bot.py`, `api/bot.py`, `notify/bot_trades.py`, `TradingPage.tsx`, `BotPage.tsx`, `PnlCalendar.tsx`. Còn thiếu: ghi rõ lệnh bị quét SL bởi giá chỉ có trên sàn demo |
| EXE-07 | Chạy trên máy Windows (bước 6), cài từ tối 24/12 (DEC-85) | `[ ]` | Điều kiện 1 (100 lệnh tập, SL trong 5 giây) đạt 29/12; còn điều kiện 2–5 |
| EXE-08 | Hai luật mới và lịch luân phiên (DEC-88..92) | `[~]` | Code xong: `strategy/reversal.py`, `day_range.py`, `rotation.py`, `h4.py`; thiết kế [32](../thiet-ke/32-thu-nhieu-chien-luoc-demo.md). **Còn:** cài lên máy Windows sau 22:23 ngày 29/12 |

## Bảng case (bước 1)

Test: `binance_orders/tests/test_orders.py`, `backend/tests/test_order_try.py` (sàn giả có trạng thái: `tests/demo_exchange.py`).

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C01 | Có ai sửa địa chỉ, thêm đường dẫn, sàn trả chuyển hướng | Không gửi |
| 9-C02 | Khóa thiếu, sai dạng, trùng khóa sàn thật; khóa bị sàn từ chối | Không gửi, nói rõ sai gì, không nhắc lại khóa |
| 9-C03 | Hết giờ chờ, đứt mạng, 5xx, 408, trả lời hỏng | "Không biết": hỏi lại theo mã, không gửi lại |
| 9-C04 | Lệnh tới sàn trễ; sàn chưa thấy lệnh | Chỉ kết luận "không có" sau khi lệnh hết hạn |
| 9-C05 | Sàn trả lời về lệnh khác, thiếu trường, số lạ | Coi như không biết |
| 9-C06 | Khối lượng, giá, đòn bẩy, mã lệnh sai dạng | Không gửi |
| 9-C07 | Đồng hồ lệch; máy vừa ngủ dậy lúc đang giữ lệnh | Không ký; đo lại giờ rồi đóng |
| 9-C08 | 429, gần hết weight | Lệnh vào dừng trước; SL và lệnh đóng dùng phần để dành |
| 9-C09 | 418 lúc đang giữ lệnh | Dừng gọi, báo 🚨 |
| 9-C10 | SL bị từ chối, mất, quá 5 giây không thấy trên sàn | Đóng vị thế ngay |
| 9-C11 | Đóng bị từ chối, mất trả lời, vướng SL | Thử lại, không đảo chiều |
| 9-C12 | Sàn báo vị thế trễ, hoặc trả rỗng một lần | Không tin là đã đóng |
| 9-C13 | Ctrl+C, lỗi code, màn hình bị đóng ở bất kỳ lần gọi nào | Vẫn đóng hết, hoặc báo 🚨 |
| 9-C14 | Tài khoản đang có vị thế, lệnh chờ, hai chiều, nhiều loại ký quỹ, thiếu tiền | Không bắt đầu |
| 9-C15 | Có lệnh không phải của bot xuất hiện giữa chừng | Không hủy lệnh đó |

## Bảng case (bước 2)

Test: `backend/tests/test_keeper.py`, `backend/tests/test_execution_store.py` (bàn thử: `tests/keeper_rig.py`).

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C16 | Chương trình bị giết ở **từng** điểm: trước và sau mỗi lần gọi sàn, mỗi lần ghi DB (7 kiểu lỗi × 4 cách kết thúc); bị giết tiếp lúc đang mở lại | Lệnh vào gửi nhiều nhất một lần; mở lại thì có SL hoặc đóng; sổ khớp lãi lỗ của sàn |
| 9-C17 | Sập sau khi ghi sổ, trước khi gửi | Không vào nữa |
| 9-C18 | Mất trả lời lúc gửi lệnh vào; mất mạng 5 phút ngay sau khi khớp | Hỏi lại, không gửi lại; có mạng là đặt SL ngay |
| 9-C19 | Kết luận "không khớp" rồi lệnh mới tới | Nhận lại, đóng ngay, tạm dừng |
| 9-C20 | DB hỏng ngay khi khớp, hoặc lúc đang đóng; DB hỏng rồi máy cũng sập | SL và lệnh đóng không chờ DB; ghi lại sau |
| 9-C21 | Không biết `SEND` đã ghi được chưa | Không gửi |
| 9-C22 | Hai bản của bot cùng chạy trên một DB | Chỉ một bản được gửi |
| 9-C23 | Khớp một phần; không khớp gì | SL che đúng phần đã khớp; khép lệnh |
| 9-C24 | SL bị hủy, hết hạn, sai giá, sai chiều, thiếu khối lượng | Đặt lại; mất hẳn thì tạm dừng |
| 9-C25 | SL đóng-hết của người khác đang chiếm chỗ | Đặt SL theo khối lượng, không đụng SL kia |
| 9-C26 | SL đã chạm mà vị thế còn | Quá 5 giây thì tự đóng |
| 9-C27 | Người dùng tự đóng, thêm, bớt, đảo chiều vị thế | Ghi sổ; tạm dừng nếu không khớp phần của bot; chỉ đóng phần của bot |
| 9-C28 | Danh sách vị thế hoặc lịch sử khớp trễ, trả rỗng, sai dạng | Đợi, không kết luận, không đặt gì thêm |
| 9-C29 | Bị thanh lý, bị sàn tự giảm vị thế | Dừng khẩn |
| 9-C30 | Sàn xóa tài khoản demo | Khép lệnh sau 2 phút, không ghi lãi lỗ, tạm dừng |
| 9-C31 | 418, 429, máy ngủ 3 giờ, đồng hồ máy lệch 5 giây lúc đang giữ lệnh | 418 dừng khẩn; còn lại giữ và đóng được lệnh |
| 9-C55 | SL vừa chạm mà sàn chưa ghi số lệnh nó sinh ra, hoặc chưa tra được lệnh đóng | Đợi tối đa 60 giây rồi mới ghi lý do; không ghi nhầm là người dùng đóng |

## Bảng case (bước 3, 4, 5)

Test: `backend/tests/test_auto.py`, `test_keeper_exit.py`, `test_bot_api.py` (bàn thử: `tests/bot_rig.py`), `frontend/src/pages/BotPage.test.tsx`, `components/pnl/PnlCalendar.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C32 | Môi trường MAINNET, thiếu khóa, khóa sai dạng, khóa trùng khóa sàn thật | Không có bot; app chạy như cũ, trang nói thiếu gì |
| 9-C33 | Vốn lớn hơn ví demo, vốn quá nhỏ, lỗ mỗi lệnh lớn hơn lỗ ngày, đổi số lúc đang giữ lệnh | Nói trước lúc nhập; lệnh bị thu nhỏ hoặc không vào; số mới chỉ cho lệnh sau |
| 9-C34 | Đã duyệt mà chưa vào được sau 2 phút; sập máy sau khi duyệt, trước khi gửi | Không vào, trả chỗ trong sổ |
| 9-C35 | Sập máy giữa giờ của lệnh tập | Không vào hai lệnh trong một giờ |
| 9-C36 | Giá sàn demo lệch giá sàn thật; không đọc được giá demo | Tính theo giá xấu hơn; không đọc được thì không vào |
| 9-C37 | Dời SL: SL chạm đúng lúc đang dời, sàn từ chối, mất trả lời, sập máy giữa hai SL | Lúc nào cũng còn ít nhất một SL; mở lại thì giữ SL chặt hơn |
| 9-C38 | Giá đã qua mức SL mới | Đóng lệnh |
| 9-C39 | Dừng khẩn lúc đang giữ lệnh, lúc mất mạng, lúc DB hỏng | Đóng ngay; có mạng thì đóng; DB hỏng thì việc canh SL vẫn chạy |
| 9-C40 | Hết giờ giữ đúng lúc rớt mạng hoặc máy tắt | Bật lại là đóng |
| 9-C41 | Đóng sát giờ thu funding; không đọc được funding; phí trả bằng BNB | Đợi sàn ghi xong; quá 2 phút thì ghi "chưa rõ", sổ rủi ro tính dự phòng |
| 9-C42 | Bấm hai lần, hai màn hình cùng lưu, mất kết nối khi đang bấm | Một lệnh; bản sau bị từ chối; nói chưa rõ đã lưu chưa |
| 9-C43 | Telegram tắt lâu, tin tới trễ, app khởi động lại | Không gửi lặp; việc cũ hơn 12 giờ thì bỏ |
| 9-C44 | Bảng lịch: ngày trước khi có lịch sử, phí bằng đồng lạ, còn thiếu lần khớp | "Chưa biết", "còn thiếu", "chưa rõ số lệnh"; không hiện 0 |

## Bảng case (EXE-08)

Test: `backend/tests/test_rules_demo.py` (luật), `test_rotation_bot.py` (từ nến tới lúc đóng lệnh). Đối chiếu: `tests/rules_oracle.py`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| 9-C45 | Cả ba luật cùng có tín hiệu ở một nến | Chỉ luật tới lượt được duyệt; hai luật kia bị từ chối `NOT_TURN`, không giữ chỗ trong sổ |
| 9-C46 | Nến đóng đúng 7 giờ sáng thứ Hai; nến đóng ngay trước đó (3 giờ sáng) | Nến đầu thuộc tuần mới, nến sau thuộc tuần cũ. Tín hiệu chỉ sống 60 phút nên tín hiệu tuần cũ không lọt sang tuần mới |
| 9-C47 | Lệnh tuần trước còn giữ khi sang tuần mới, máy sập đúng lúc đó | Lệnh cũ theo luật cũ; tín hiệu mới bị từ chối vì đang giữ lệnh |
| 9-C48 | Thiếu nến khung 7–11 giờ sáng; không có nến nào; biết nến trễ quá 60 phút | Thiếu nến thì không có tín hiệu, không có số; biết trễ thì có tín hiệu nhưng không có đề xuất |
| 9-C49 | Khung đầu ngày quá hẹp | Giá chỉ được chạy nửa khoảng SL, quá thì không vào |
| 9-C50 | Giá về đường trung bình đúng lúc chạm SL | Đóng một lần, sổ ghi chạm SL |
| 9-C51 | Nến giữa đã về trung bình lúc máy tắt, nến cuối lại rớt ra | Bật lên là đóng |
| 9-C52 | Mất mạng hoặc máy tắt qua giờ phải thoát; mất mạng đúng lúc muốn đóng | SL vẫn trên sàn; có mạng là đóng ngay |
| 9-C53 | DB không đọc được nến | Giữ nguyên SL; đọc lại được thì xét tiếp |
| 9-C54 | Đang tạm dừng mà tới lúc thoát | Vẫn thoát (DEC-83), không vào lệnh mới |

## Nhật ký

### 2026-12-30 — Thiếu: lúc gửi lệnh chưa xét chênh lệch mua / bán tức thời

- Nhật ký GĐ2 (22/12) dặn GĐ9 phải làm vì cổng DEC-27 không bắt được cú giãn vài giây. Xem số đo sống thì thấy cú đó có thật (ETH giãn 0,66 % lúc 20:01 ngày 25/12), kiểm lại code thì **bước này chưa có**. Chi tiết: [01](../thiet-ke/01-chan-lenh-theo-tin.md) mục "DEC-27 trên số đo sống".
- Chưa sửa: làm đổi cách bot vào lệnh, chờ người dùng quyết.

### 2026-12-29 — EXE-03, EXE-07: đủ 100 lệnh tập; sửa lý do đóng ghi nhầm "bạn đóng trên trang demo"

- **100 lệnh tập đã đóng**, từ 20:15 ngày 24/12 tới 23:30 ngày 28/12, đúng 100 giờ liền không sót giờ nào. 89 lệnh hết 30 phút giữ, 9 ghi "chạm SL", 2 ghi "bạn đóng trên trang demo". Đọc qua trang trên máy Windows lúc 15:38, chỉ xem.
- Lãi lỗ trước phí +1,20517, phí 3,25285273, còn **-2,04768273 USDT** tiền giả. Tính lại cả 100 lệnh từ giá vào, giá ra, khối lượng, phí: khớp hết. Funding đều bằng 0 vì lệnh tập luôn vào ngay sau giờ thu, nên **funding chưa được thử trên sàn demo thật**.
- 11 lần giá đánh dấu của sàn demo qua mức SL thì giá đánh dấu của sàn thật cũng qua: không lệnh nào bị quét bởi giá chỉ có trên sàn demo.
- **Lỗi:** hai lệnh lúc 01:06 ngày 25/12 (BTCUSDT) và 11:16 ngày 28/12 (ETHUSDT) ghi là người dùng đóng, trong khi giá đánh dấu của sàn demo đã qua SL. Bot chỉ nhận "chạm SL" khi sàn đã ghi số lệnh do SL sinh ra; chưa có số đó thì kết luận luôn là người dùng đóng. Tài liệu Binance (Algo Order Update, đọc 2026-12-29): `TRIGGERING` là đã chạm và mới chuyển sang máy khớp lệnh. **Tiền không sai**, chỉ sai lý do trên trang và trong tin Telegram.
- **Sửa:** chưa chắc thì đợi và hỏi lại mỗi nhịp, tối đa 60 giây (`WHO_BUDGET`, chọn tay, chưa có số đo), rồi mới kết luận; SL đã chạm mà sàn vẫn không cho số lệnh thì ghi "chưa rõ", không đoán. Thanh lý và lệnh do chính bot đóng không phải đợi. Vị thế lúc này đã hết nên đợi không thêm rủi ro. Bot ghi log câu sàn trả lời để lần sau tra được.
- **Kiểm:** test tái hiện đỏ 41 bài trên code cũ. Đột biến 28 chỗ, ban đầu lọt 2, thêm test thì bắt đủ. Đủ bộ backend 3514 passed, 877 bỏ qua (cần TimescaleDB hoặc Docker, CI chạy).
- **Chưa chắc:** không có log của hai lần đó nên nguyên nhân là suy ra, không phải nhìn thấy. Tra được một lệnh (28/12): bot ghi sổ khoảng 1 tới 2 giây sau lần khớp. Hai dòng cũ trong sổ giữ nguyên, không sửa tay.
- **SL trên sàn trong 5 giây: 100/100 lệnh, chậm nhất 1,69 giây.** Người dùng chạy câu hỏi sổ trên máy Windows: `drill-1` khớp 100, đóng 100, trong 5 giây 100. Đo từ giờ khớp của sàn tới giờ máy lúc bot đọc lại thấy SL, nên gồm cả độ lệch đồng hồ (dưới 1 giây). **Điều kiện 1 của bước 6 đạt.**
- Chưa cài bản này (DEC-92). Còn điều kiện 2 (rút mạng, tắt máy khi đang giữ lệnh), 3 (vòng ba tuần), 4 (đối chiếu tổng với Binance), 5 (người dùng xác nhận).

### 2026-12-25 — EXE-06: test trang Tiền giả hỏng khi sang ngày mới

- Sau 7 giờ sáng 25/12, `BotPage.test.tsx` đỏ: dữ liệu mẫu ghi ngày 24/12 còn test lấy giờ thật của máy, nên "Hôm nay 0,00 USDT" (đúng) bị coi là số bịa. **Trang không sai**, chỉ test sai.
- Ghim ngày cho cả file; thêm test "Hôm nay" đổi đúng 7 giờ sáng Việt Nam. Đã chạy cả bộ test giao diện với đồng hồ dời 0, 5 và 400 ngày: không file nào khác phụ thuộc ngày thật.

### 2026-12-25 — EXE-06: tin Telegram ghi rõ LONG / SHORT và lãi lỗ, nhãn "Bot: tiền giả"

- Người dùng: *"thông báo vào lệnh sẽ rõ ràng hơn nữa, Hiển thị rõ sshort hay long, lãi lỗ"*. Mẫu mới ở [14](../thiet-ke/14-thong-bao-telegram.md): tiêu đề có chiều lệnh, tin đóng có số tiền lãi hay lỗ ngay đầu, tin vào lệnh có số tiền mất nếu chạm SL. Lệnh tập vẫn chỉ báo lúc đóng.
- Tin về lệnh tự đánh cũng ghi LONG / SHORT thay cho mua / bán.
- Nhãn `TESTNET` ở đầu trang thành **Bot: tiền giả**; xem trên khổ máy tính và 375 px, chữ "Đã kết nối" hết bị xuống dòng.
- **Kiểm:** thử đột biến 65 chỗ, ban đầu lọt 5. Bốn chỗ đã thêm test; chỗ còn lại (SL lấy từ lệnh hay từ kế hoạch lúc vừa vào) đổi mà kết quả không khác.
- Chưa cài lên máy Windows (DEC-92).

### 2026-12-24 — EXE-08: hai luật mới và lịch luân phiên, code xong, chưa cài

- Người dùng: *"Duyệt cả năm điều"* (DEC-88..92). Chi tiết cách làm: [32](../thiet-ke/32-thu-nhieu-chien-luoc-demo.md) mục "Đã làm".
- Lịch: tuần 28/12 `range-1` (đang là lệnh tập, hoặc vừa xong), **vòng đầu từ 04/01/2027**: `breakout-1`, 11/01 `reversal-1`, 18/01 `range-1`, hết vòng 25/01.
- `breakout-1` không đổi dòng nào trong cách tính; nhật ký job cũ vẫn chạy lại ra đúng.
- Tin Telegram của bot thêm tên luật và giờ tự đóng; tin 07:00 thêm luật của tuần và lãi lỗ từng luật. Bổ sung luôn chữ cho lý do "mất SL trên sàn", trước đây hiện "chưa rõ".
- **Kiểm:** hai luật khớp chương trình viết riêng trên 421 cửa sổ nến ngẫu nhiên, lịch khớp 1.600 ngày. Thử đột biến 51 chỗ: ban đầu sót 7; 5 chỗ đã thêm test và bắt được, 2 chỗ còn lại đổi mà không đổi hành vi (nến khung không thể tự phá chính nó; tín hiệu sống 60 phút nên xét theo giờ nến hay giờ xét đều cùng tuần).
- Đủ bộ trên TimescaleDB thật: backend 4231 passed, 7 bỏ qua (cần PowerShell, CI chạy), frontend 469 passed. Một test khôi phục sao lưu đỏ khi chạy chung vì DB test sót chiếm hết 16 worker; chạy lại trên DB sạch thì đạt cả 21.
- Đã xem trang Tiền giả và Tổng quan với sàn giả, 1280 px và 375 px, nền tối và nền sáng.
- CI của `3c8df12` đỏ ở job giao diện: một test viết cứng "07:00", chỉ đúng ở giờ Việt Nam. Đã sửa test; trang không sai.
- **Chưa kiểm được:** hai luật chưa chạy với sàn demo thật lần nào, và chưa có bằng chứng nào là chúng có lãi.

### 2026-12-24 — Rà các nhóm chiến lược, đề xuất thử ba luật trên demo (chờ duyệt)

- Người dùng: *"hãy tìm hiểu tất cả các chiến lược và thử chạy demo đi"*. Đề xuất: [32](../thiet-ke/32-thu-nhieu-chien-luoc-demo.md). **Chưa có code, bot chưa đổi.**
- Không tìm được nhóm nào có bằng chứng đủ chắc là còn lãi sau phí cho BTC và ETH. Đề xuất chạy luân phiên theo tuần `breakout-1`, `reversal-1`, `range-1` để thử máy, không để chọn chiến lược cho tiền thật.
- Đếm tín hiệu trên nến H4 sàn thật 12/2024 – 11/2026, cố ý không tính lãi lỗ nên không dùng lượt thử thứ năm (DEC-70).

### 2026-12-24 — EXE-07: SL tự đóng lệnh trên sàn demo, bot chạy lại sau lần cài 22:23

- Người dùng bấm Mở lại lúc 22:29, bot vào lệnh tập thứ tư lúc 23:00:09, SL nằm trên sàn.
- **Lần đầu thấy SL chạm trên sàn demo thật**, hai lệnh BTCUSDT 0,0012: mua 48546,2 ra 48386,6 (lãi lỗ -0,23804773 USDT), bán 48986 ra 49310 (-0,43598208). Tính tay cả hai đều khớp sổ, lệch nhiều nhất một đơn vị ở số lẻ thứ tám.
- SL kích hoạt theo giá đánh dấu nên giá khớp có thể khác mức SL cả hai phía: lệnh mua ra tốt hơn SL 0,24 %, lệnh bán xấu hơn 0,07 %.
- Người dùng hỏi sao vào lệnh tập không có tin Telegram, đã giải thích và **chọn giữ nguyên**: lệnh tập chỉ có một tin lúc đóng, không chuông.
- **Còn mở:** chưa biết tin Telegram của lệnh tập có tới không.

### 2026-12-24 — EXE-06: phần tiền giả dùng khung chung (DEC-86)

- Lệnh bot đang giữ vẽ bằng cùng ô có thước giá như lệnh thật, thêm giờ vào và giờ tự đóng. Trang nói rõ "Hôm nay", "Tuần này" gồm cả lệnh tập, còn mức lỗ thì không. Chi tiết và kết quả kiểm: nhật ký [CL](CL-canh-lenh.md) cùng ngày.

### 2026-12-24 — EXE-07: cài bản có trang gộp (20:48), lệnh tập đầu tiên đóng xong

- Bản `b504830`, CI Run 104 xanh. `ct-backend` khỏe từ 20:48:10, đủ 5 container `Up` (cả `ct-canh-app`), đồng hồ lệch 102 ms, đọc được tài khoản thật, không có dòng lỗi hay cảnh báo trong log. Người dùng đồng ý cài ngay (*"Cài tối nay"*) vì lượt đếm 5 ngày mới được chưa tới một giờ.
- **Lệnh tập đầu tiên trọn vòng trên sàn demo thật:** bán ETHUSDT 0,015, vào 1568,91, đóng 1570,85 lúc 20:45:38 vì hết 30 phút giữ. Lãi lỗ -0,04793856 USDT gồm phí 0,01883856, tính tay ra đúng từng chữ số.
- **Còn mở:** app khởi động lại nên bot đang tạm dừng, chờ người dùng bấm Mở lại. Chưa thấy lệnh tập nào chạm SL trên sàn thật, chưa biết tin Telegram của lệnh tập có tới không.

### 2026-12-24 — EXE-06, MAN-03: gộp "Bot tự đánh" và "Lệnh & vị thế" thành một trang

- **Người dùng yêu cầu:** *"t muốn menu bot tự đánh và lệnh, vị thế cho vào làm 1 được không, có ô chọn lệnh và vị thế, tiền ... trên demo và trên thật"*.
- **Có gì:** một mục menu **Lệnh & vị thế**, đầu trang có ô chọn **Tiền thật** (lệnh người dùng tự đánh, chỉ đọc) và **Tiền giả (bot)**. Mỗi lúc chỉ dựng một phần, hai loại tiền không cộng vào nhau; phần tiền giả luôn có chữ TIỀN GIẢ ở tiêu đề. Địa chỉ `#orders` và `#bot` giữ như cũ nên tải lại trang vẫn đúng phần đang xem.
- **Sửa kèm:** câu "Thua n lệnh là bot dừng" dưới năm số đếm thiếu, vì tính mọi lệnh thua bằng nhau. Bot tính trên vốn còn lại nên lệnh sau mất ít hơn: 15 % mỗi lệnh, mức tuần 70 % là 8 lệnh chứ không phải 5. Chỉ sai câu chữ; mức dừng của bot vẫn đúng.
- **Kiểm:** 441 test giao diện, xem trên trình duyệt ở 1280 px và 375 px với sàn giả, thử đột biến 15 chỗ (lọt 2: một chỗ đã thêm test, một chỗ là code thừa đã bỏ).

### 2026-12-24 — EXE-07: cài lên máy Windows (20:03)

- Bản `c5f1632`, CI Run 100 xanh. `ct-backend` khỏe từ 20:03:53, đồng hồ lệch 78 ms (trước khi khởi động lại Docker Desktop: khoảng 0,5 giây), hai cặp `TRADING`, đọc được tài khoản thật, không có dòng lỗi hay cảnh báo trong log.
- **Lần cài đầu dừng giữa chừng:** Docker tắt sau bước kiểm Docker, script hiểu "không hỏi được" là "phần sao lưu không chạy" nên bỏ qua sao lưu, rồi dừng ở bước build. Đã sửa `cap-nhat.ps1`: không hỏi được Docker, hoặc `ct-backup` không chạy, thì dừng. Có test chạy đúng đoạn PowerShell đó (trên CI).
- **Sau khi cài, bot báo thiếu khóa bí mật xem tài khoản** (`NO_SECRET`); khoảng 5 phút sau, backend chạy lại thì đọc được. Chưa rõ vì sao dòng đó trống.
- **Sau khi cài:** `ct-canh-app` lúc đầu ở trạng thái `Created`, người dùng chạy lại thì `Up`. Bot đọc được sàn demo thật lần đầu lúc 20:12.
- **Lệnh tập đầu tiên trên sàn demo thật:** 20:15:29, bán ETHUSDT 0,015 x10, vào 1568,91, SL 1576,76 đã nằm trên sàn. Lãi lỗ tạm tính và giá thanh lý tính tay khớp với trang.

### 2026-12-24 — EXE-04, EXE-05, EXE-06: bot tự đánh bằng tiền giả (bước 3, 4, 5)

- **Có gì:** bot tự vào lệnh tập mỗi giờ, đủ 100 lệnh thì chuyển sang phá vỡ giá theo năm số người dùng nhập; tự dời SL, thoát theo giờ, đóng khi dừng khẩn; lãi lỗ lấy từ sàn; trang "Bot tự đánh", tin Telegram, bảng lịch lãi lỗ ở hai trang. Thiết kế: [30](../thiet-ke/30-bot-tu-danh.md).
- **Bảng lịch** là yêu cầu mới của người dùng trong ngày, kèm ảnh mẫu.
- **Kiểm:** đủ bộ test; xem trên trình duyệt ở 1280 px và 375 px, nền sáng và tối, với sàn giả. Bấm dừng khẩn trên web lúc bot đang giữ lệnh: 0,7 giây sau lệnh đã đóng.
- **Thử đột biến:** cố ý làm sai 115 chỗ phía máy chủ và 76 chỗ giao diện. Lúc đầu test không bắt được 42 và 24 chỗ; đã thêm test hoặc bỏ code thừa rồi thử lại, nay bắt hết trừ một chỗ vô hại: bỏ phép so mức giá trong `Keeper._covers` thì `_shift` vẫn đặt lại SL đúng mức, giữ cả hai lớp.
- **Lỗi tự tìm ra và đã sửa:** ngày còn thiếu chi tiết khớp từng ghi "đóng 0 lệnh" dù có lỗ, nay ghi "chưa rõ số lệnh"; phần quét bí mật của CI chưa biết hai khóa demo mới.
- **CI bắt được:** Run 98 và 99 đỏ vì `BotPage.test.tsx` nhập thẳng `contracts/openapi.json`, mà Docker chỉ có thư mục `frontend/` nên không dựng được image; `npm run build` ở máy có đủ repo nên không thấy. Đã đổi sang `?raw` như các file khác. `ci_stack.sh` nay ghi rõ chỗ hỏng ra ghi chú của lần chạy.
- **Một bài học về cách kiểm:** lượt đột biến đầu coi bài chạy quá 90 giây là "đã bắt", mà lúc máy quá tải thì bài đúng cũng quá giờ. Đã bỏ lượt đó, chạy lại từ đầu và ghi riêng lần quá giờ.
- **Chưa biết:** chưa chạy với sàn demo thật và Telegram thật. Chưa làm phần ghi rõ lệnh bị quét SL bởi giá chỉ có trên sàn demo.
- **Còn người dùng:** cài lên máy Windows, chép hai dòng khóa demo vào `.env`, nhập năm số, bấm Mở lại.

### 2026-12-24 — EXE-03: giữ một lệnh an toàn; EXE-01, EXE-02 đã thử thật

- Người dùng chạy `ct-order thu` trên máy Windows bằng khóa demo: hai vòng xong, sổ khớp với sàn. Câu trả lời ghi ở thiết kế 28. Hai điều ảnh hưởng lớn nhất: **sàn nhận lệnh trùng mã đã khớp** (vị thế gấp đôi), và **không cho đặt SL trước khi có vị thế**. Sàn giả trong test đã chỉnh theo.
- Giết chương trình ở từng điểm (khoảng 100 điểm mỗi kịch bản, 28 kịch bản) rồi mở lại: lệnh vào không gửi hai lần, không bỏ sót vị thế hay SL, lãi lỗ khớp sàn giả.
- Đột biến trên bản sao: 115 cái. Lượt đầu lọt 17, đã thêm test hoặc bỏ đoạn code thừa; cuối cùng bắt đủ.
- Lỗi thật tìm được khi thử đột biến: Windows chỉnh giờ đúng lúc vừa khớp thì bot coi là sàn từ chối SL và đóng lệnh. Đã sửa: đo lại giờ rồi đặt lại.
- `binance_gateway` thêm tham số thời gian chờ: phần đặt lệnh đọc sàn chờ tối đa 3 giây thay vì 10, vì một lần đọc treo là hết hạn 5 giây của SL.
- **Chưa kiểm:** phần này với sàn demo thật. App chưa dùng; bước 3 nối vào.

### 2026-12-24 — EXE-01, EXE-02: tay gửi lệnh, chưa thử bằng khóa thật của sàn demo

- Người dùng duyệt kế hoạch và DEC-78..84.
- Phân loại kết cục theo tài liệu Binance (General Info, Error Codes, đọc 2026-12-24) và mẫu phản hồi trong thư viện Python chính thức. Mã -4130 không có trong trang Error Codes.
- Đột biến trên bản sao: 85 cái. Lượt đầu lọt 9, đã thêm test; lượt cuối bắt đủ 85.
- Gọi thật tới sàn demo bằng khóa ngẫu nhiên: cả 7 đường tới nơi, bị từ chối -2015, `ct-order thu` dừng trước khi gửi.
- **Chưa kiểm:** mọi thứ cần khóa demo thật (bảng câu hỏi ở thiết kế 28).
