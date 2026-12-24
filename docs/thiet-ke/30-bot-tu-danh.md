# 30. Bot tự đánh bằng tiền giả (EXE-04, EXE-05, EXE-06)

> 2026-12-24. Bước 3, 4, 5 của [kế hoạch GĐ9](../ke-hoach/GD9-ke-hoach.md). Dựa trên [28](28-gui-lenh-demo.md) (gửi lệnh), [29](29-giu-lenh-an-toan.md) (giữ lệnh), [18](18-cong-duyet-lenh.md) (cổng duyệt), [17](17-so-rui-ro.md) (sổ rủi ro).

## Khi nào phần này chạy

Cần đủ hai điều: `CT_BINANCE_ENV=TESTNET`, và có `CT_DEMO_TRADE_API_KEY` + `CT_DEMO_TRADE_API_SECRET` đúng dạng, **khác** mọi khóa sàn thật đã điền. Thiếu một điều thì app chạy như cũ, phần Tiền giả của trang "Lệnh & vị thế" nói thiếu gì. Khởi động lại thì bot luôn tạm dừng, người dùng bấm **Mở lại** mới vào lệnh mới; lệnh đang giữ vẫn được canh ngay.

## Các phần

| File | Việc |
| --- | --- |
| `contracts/demo_profile.py`, bảng `demo_profiles` (migration 0019) | Năm số của người dùng (DEC-81), mỗi lần lưu một phiên bản |
| `storage/risk_ledger.py`, `storage/risk_profile.py` | Một bộ code, hai sổ: `PAPER` và `TESTNET`. Cột `mode` tách riêng, không trộn |
| `strategy/drill.py` | Lệnh tập `drill-1` |
| `strategy/registry.py` `DEMO_ONLY` | Danh sách riêng cho tiền giả (DEC-80, 88). `PASSED` vẫn rỗng |
| `execution/auto.py` | Mỗi nhịp: khép sổ → theo lệnh đang giữ (dời SL hoặc ra) → vào lệnh nếu được |
| `execution/keeper.py` | Thêm dời SL, thoát theo giờ, đóng khi dừng khẩn, lấy phí và funding |
| `execution/bot.py`, `api/bot.py` | Ghép lại cho app; `GET /api/bot`, `POST /api/bot/profile` |
| `notify/bot_trades.py` | Tin Telegram, sinh từ sổ lệnh |

`Auto` chạy trong cùng luồng với `Keeper` nên không có hai nơi cùng gửi lệnh. Mọi thứ quan trọng đọc lại từ DB, không giữ trong bộ nhớ.

## Vào lệnh

1. **Lệnh tập** tới khi đủ 100 lệnh đã đóng. Mỗi giờ đồng hồ có đúng một mã lệnh, nên sập máy rồi mở lại không vào hai lần trong một giờ. ETH, BTC và mua, bán xen kẽ; x10; SL 0,5 %; giữ tối đa 30 phút. Vẫn theo mọi luật chặn (tin, dữ liệu, bảo trì), không vào sổ rủi ro.
2. **Theo tín hiệu** sau đó, mỗi tuần một luật (DEC-89, [32](32-thu-nhieu-chien-luoc-demo.md)). Cổng duyệt xét như cũ, giữ chỗ trong sổ `TESTNET`, rồi bot gửi. Đang ở giai đoạn lệnh tập thì cổng từ chối với lý do `DRILLING`; không tới lượt thì `NOT_TURN`.

- Cỡ lệnh tính theo **giá xấu hơn** giữa sàn thật và sàn demo. Không đọc được giá demo thì coi như không có giá.
- Duyệt rồi mà 2 phút chưa vào được thì bỏ, trả chỗ trong sổ. Giá demo xấu hơn giá đã tính quá 0,1 % thì không vào.
- **Sập máy sau khi duyệt, trước khi gửi: không vào nữa**, dù lệnh còn hạn.
- SL tròn bước giá **về phía giá vào**, như bản đã kiểm, nên không lỗ quá mức đã tính; đòn bẩy là mức trần, tự hạ theo DEC-34, DEC-35.

## Dời SL

Theo đúng bản đã kiểm: sau mỗi nến H4 đóng kể từ lúc vào, SL theo đáy (mua) hoặc đỉnh (bán) 10 nến của **sàn thật**, chỉ dời theo hướng có lợi.

- Đặt SL mới, **đọc lại thấy nó trên sàn, rồi mới hủy SL cũ**. Hỏng ở đâu thì vẫn còn ít nhất một SL. Sàn chỉ cho một SL đóng-hết mỗi chiều nên SL mới đặt theo khối lượng.
- Giá đã qua mức SL mới: đóng lệnh luôn.
- Sàn từ chối: giữ SL cũ, thử lại thưa dần từ 10 giây tới 10 phút.

## Đóng và lãi lỗ

- Lãi lỗ = lãi lỗ sàn tính − phí − funding phải trả, lấy từ từng lần khớp và lịch sử thu chi của sàn. Đóng sát giờ thu funding thì đợi 1 phút cho sàn ghi xong.
- Quá 2 phút không đọc được funding, hoặc phí trả bằng đồng khác: trang ghi "chưa rõ lãi lỗ"; sổ rủi ro tạm tính theo mức dự phòng, thà ghi lỗ nhiều hơn.
- **Tạm dừng** không đụng lệnh đang giữ. **Dừng khẩn** đóng lệnh của bot ngay, không đợi nhịp kế tiếp, và không đụng lệnh thật.
- DB hỏng đúng lúc hỏi "có đang dừng khẩn không" thì coi là không: việc canh SL phải chạy tiếp.

## Năm số và mức lỗ

- Đây là bộ số của **tiền giả**. Tiền thật có bộ số riêng, cùng một kiểu ô (DEC-87), không tự chép qua nhau.
- Nhận: vốn tới 10 triệu, lỗ mỗi lệnh / ngày / tuần trên 0 tới 100 %, đòn bẩy 1 tới 125. Không chặn ở mức của tiền thật.
- Màn hình nói trước hệ quả ngay lúc nhập: lệnh bị thu nhỏ vì mức ngày, tuần thấp hơn; thua mấy lệnh thì dừng; thua 5 lệnh liên tiếp còn bao nhiêu; ví demo ít hơn vốn nhập.
- Kỳ (ngày, tuần) đã có lệnh thì **nâng số không nới mức** của kỳ đó, hạ thì siết ngay. Không gỡ được khóa lỗ bằng cách gõ lại số.
- Khi có bot tiền giả, khóa lỗ ngày / tuần của Safety theo sổ `TESTNET`. Lệnh thật tự đánh có sổ riêng ([26](26-so-lai-lo.md)), không ảnh hưởng nhau.

## Bảng lịch lãi lỗ

Người dùng yêu cầu 24/12: *"T muốn tỉnh tổng lãi lỗi theo bảng như này được không"*, kèm ảnh lịch lãi lỗ của app Binance. Một component, hai chỗ, **không cộng chung**:

| Lệnh & vị thế, phần | Tiền | Số lấy từ |
| --- | --- | --- |
| Tiền thật | Tài khoản của người dùng, chỉ Futures | Sổ thu chi của sàn (`account_income`), ghi vào ngày phát sinh, 90 ngày |
| Tiền giả (bot) | Tiền giả | Sổ lệnh của bot, ghi vào ngày **đóng** |

- Ngày bắt đầu 7 giờ sáng VN (DEC-58), nên có thể lệch với lịch trong app Binance ở các lệnh đóng ban đêm. Đơn vị USDT.
- Ô có dấu + / − chứ không chỉ có màu. Ngày trước khi có lịch sử là "chưa biết", không phải 0.
- Ngày còn thiếu lần khớp: tiền vẫn đủ (từ sổ thu chi) nhưng **số lệnh ghi "chưa rõ"**, tổng ghi "≥ N lệnh".

## Telegram

Theo mẫu đã duyệt ở [14](14-thong-bao-telegram.md): vào lệnh, dời SL, đóng lệnh. Lệnh tập chỉ có một tin lúc đóng và **không bao giờ có chuông** (khoảng 24 tin mỗi ngày). Mỗi việc trong sổ một mã tin nên khởi động lại không gửi lại; việc cũ hơn 12 giờ thì bỏ. Đang giữ lệnh mà quá 2 phút không đọc được sàn demo thì báo. Tin 07:00 có thêm mục 🧪.

## Chưa làm, chưa kiểm

- Đã chạy với sàn demo thật từ 20:12 ngày 24/12; mới xong một lệnh tập, đóng vì hết giờ. Chưa thấy lệnh nào chạm SL, dời SL hay đóng khẩn trên sàn thật.
- Kế hoạch có nói trang web sẽ ghi rõ lệnh nào bị quét SL bởi giá chỉ có trên sàn demo. **Chưa làm**: muốn biết phải tự so với biểu đồ sàn thật.
- Bot có lãi hay không: không chứng minh được ở đây. Phá vỡ giá đã kiểm và không đạt.
