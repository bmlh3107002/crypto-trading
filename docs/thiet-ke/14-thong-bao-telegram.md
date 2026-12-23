# Thông báo Telegram

> Người dùng duyệt 2026-12-23 (DEC-46..50). Việc và case: [`../giai-doan/GD8-chay-gia-lap.md`](../giai-doan/GD8-chay-gia-lap.md).
> Làm sớm phần cảnh báo của GĐ8 theo yêu cầu người dùng. Bot vàng không có phần này, viết mới.

## Phạm vi

- **Một chiều.** Backend chỉ gọi `sendMessage` (và `getMe` để kiểm token). Không đọc tin nhắn, không webhook, không nút bấm. Có test quét mã nguồn như `binance_gateway`.
- Ngoại lệ duy nhất: lệnh `ct-telegram chat-id` do người dùng tự chạy, đọc `getUpdates` một lần để tìm chat ID.
- Chỉ gửi tới `CT_TELEGRAM_CHAT_ID`. Chỉ nhận ID **chat riêng** (số dương); ID nhóm hoặc kênh bị từ chối vì người khác đọc được.
- Tin là văn bản thường, không Markdown / HTML: ký tự lạ không làm Telegram từ chối tin.
- Thiếu token hoặc chat ID → không chạy phần gửi, mọi thứ khác như cũ, Dashboard ghi "chưa cài Telegram".
- Chỉ **một máy** giữ token. Mac và Windows cùng gửi thì hai bot báo hai trạng thái khác nhau vào một chat.

## Cách chạy

```
trạng thái đang có ──► luồng ct-alerts (10 giây / lần) ──► hàng đợi trong DB ──► luồng ct-telegram ──► Telegram
(Safety, cổng chặn, đồng hồ, job…)   chỉ đọc, xét mở / hết sự cố                  client HTTP riêng, có timeout
```

- Hai luồng riêng, không ai chờ chúng. Safety, cổng chặn, nạp giá không gọi vào phần Telegram; chính luồng `ct-alerts` đi đọc trạng thái. Luồng này chết thì chỉ mất tin nhắn.
- Safety đọc **từ DB** nên thấy cả HALT do `ct-break-glass` ghi.
- Hai bảng chỉ-thêm (migration mới), cùng kiểu `job_log`:
  - `notices`: một dòng = một sự việc. Khóa tất định (loại, chủ thể, mốc), nên khởi động lại không sinh thêm.
  - `notice_log`: `SENDING` ghi **trước** khi gọi mạng, rồi `SENT` / `FAILED` / `DROPPED`.
- Lần chạy đầu tiên lấy mốc hiện tại, không gửi lại lịch sử cũ. Tin đầu tiên là "đã bật cảnh báo", kèm trạng thái Safety lúc đó; mỗi DB chỉ một lần.

**Khi gửi hỏng**

| Tình huống | Xử lý |
| --- | --- |
| Không nối được | Thử lại 5 giây, nhân đôi, trần 5 phút |
| 429 | Chờ đúng `retry_after` của Telegram |
| Timeout sau khi đã gửi, hoặc backend tắt giữa chừng | Không biết tới chưa → gửi lại, ghi "có thể trùng"; mã tin (`#…`) giống tin trước. Chờ tối đa 15 phút giữa hai lần, vì mỗi lần thử có thể là một tin trùng |
| Sai token (401, 404), bot bị chặn (403), sai chat ID (400 "chat not found") | Dashboard báo đỏ, giữ hàng đợi, thử lại mỗi giờ |
| Telegram chê nội dung một tin (400 khác) | Bỏ đúng tin đó, tin sau vẫn đi |
| DB hỏng nên không ghi được hàng đợi | Tin "không ghi được DB" gửi thẳng từ bộ nhớ; khởi động lại thì có thể trùng |

## Cảnh báo lấy từ đâu

**Nặng**: luôn gửi ngay, có chuông, cả ban đêm.

| Tin | Nguồn | Điều kiện |
| --- | --- | --- |
| Safety chuyển HALTED | bảng `safety_transitions` | Ngay |
| Safety mở lại từ HALTED | như trên | Ngay. Không phải bạn mở thì phải biết liền |
| Binance cấm IP (418) | `RateGuard.banned` | Ngay. Đọc riêng, vì **đang HALTED sẵn thì 418 không sinh dòng Safety mới** |
| Khóa API sai quyền | `KeyCheckMonitor.snapshot` = `FAILED` | Ngay, đọc riêng vì cùng lý do trên |
| Sàn sắp gỡ cặp, cặp ngừng giao dịch | cổng chặn `DELIST`; `RulesFeed` lỗi của cặp | Ngay |
| Không đọc / ghi được DB | cổng chặn `GATE_ERROR`, lỗi đọc của chính luồng này, nhật ký chặn không ghi được | Quá 1 phút |
| Ổ đĩa ≥ 95 % | `ops/disk.py` | 2 lần đo liền |

**Vừa**: gửi ngay; 23:00–07:00 giờ VN không chuông (DEC-48).

| Tin | Nguồn | Điều kiện |
| --- | --- | --- |
| Safety PAUSED, hoặc ACTIVE từ PAUSED | `safety_transitions` | Ngay |
| Mất dữ liệu Binance: giá đứng, nến trễ, không đọc được bộ lọc, không biết sàn có bảo trì | cổng chặn `PRICE_STALE`, `CANDLES_BAD`, `PAIR_UNUSABLE`, `MAINTENANCE_UNKNOWN` | 2 phút liền. Gộp **một** tin |
| Binance bảo trì | cổng chặn `MAINTENANCE` | Ngay |
| Binance trả 429 kéo dài | `RateGuard.limited` | 5 phút liền |
| Đổi bộ lọc sàn | `symbol_rules`, so hai bản liền nhau | Ngay, nêu trường nào đổi |
| Lệch đồng hồ | `ClockMonitor.snapshot` | 2 lần đo liền |
| Không kiểm được khóa API (chỉ MAINNET) | `KeyCheckMonitor` = `UNKNOWN` | 15 phút |
| Sao lưu lỗi, quá hạn, không thấy | `backup_info` | Ngay; "không thấy" chỉ báo khi bot đã chạy 30 phút |
| Ổ đĩa > 85 % | `ops/disk.py` | 2 lần đo liền |
| Job phân tích hỏng hẳn, bị treo, vòng job đứng | `job_log` = `DEAD`; `JobRunner.stuck()`; `EventScanner.scanned_at` | Ngay; vòng đứng: 5 phút |
| Không đọc được lịch tin hoặc tin Fed | cổng chặn `CALENDAR_UNKNOWN`, `FED_NEWS_UNKNOWN` | 30 phút |
| Máy vừa ngủ hoặc đứng | luồng `ct-alerts` thấy khoảng hở giữa hai nhịp | Hở ≥ 5 phút, báo sau khi chạy lại ổn 2 phút; vừa báo trong 2 giờ thì chờ ổn 15 phút, gộp các lần chợp mắt |
| Bot chạy lại sau khi tắt lâu, hoặc khởi động lại liên tục | giờ ghi cuối trong DB; dòng `START` của `entry_block_log` | Tắt ≥ 5 phút, hoặc ≥ 3 lần trong 30 phút. Báo hết khi sống đủ 1 giờ |

**Chỉ đếm trong tin tóm tắt**: lần đứt ngắn, job hỏng rồi tự chạy lại được, và các lần chặn **bình thường** (tin mạnh, giá chạy mạnh, funding cao, chênh lệch giãn). Đó là bot làm đúng việc, không phải sự cố.

## Chống dội tin

- **Sự cố, không phải lần lỗi.** Mỗi sự cố có một tin lúc bắt đầu, một tin lúc hết. Hết = tốt liền 5 phút; trong lúc đó bị lại thì vẫn là sự cố cũ, tin "đã hết" ghi số lần chập chờn.
- **Vừa báo hết đã bị lại trong 30 phút** → báo lại ("LẠI MẤT…"), và lần này phải tốt liền 30 phút mới báo hết. Bản thiết kế đầu ghi "không nhắn thêm"; đổi lúc viết code vì im lặng ở đây làm người dùng tưởng dữ liệu còn tốt.
- **Không xét được thì giữ nguyên**, không coi là đã hết: DB hỏng, chưa đo được giờ, chưa đọc được sàn.
- Một nguyên nhân, một tin: đang bảo trì hoặc bị 418 thì không nhắn thêm "mất dữ liệu"; DB hỏng thì không nhắn thêm "bộ điều phối đứng".
- **Đếm bằng số nhịp bot tự thấy**, không bằng đồng hồ: máy ngủ 50 phút không phải "mất giá 50 phút".
- 3 phút đầu sau khởi động không xét dữ liệu giá (đang nạp).
- Hơn 3 tin vừa cùng chờ → gộp thành một tin. Tối đa 10 tin vừa trong 10 phút, phần còn lại chờ rồi gộp. Tin nặng và tin có hạn không bị gộp hay giới hạn.

Thử trên nhật ký thật của máy Mac, 20 giờ (22–23/12): 1.128 dòng chặn / hết chặn do thiếu dữ liệu. Báo từng dòng là hơn 1.100 tin. Phát lại đúng nhật ký đó qua code (1.219 dòng, 29 lần khởi động, máy ngủ khoảng 6 giờ): còn **11 tin**, gồm 1 tin chào, 1 lần mất dữ liệu (mở và hết), 5 tin máy ngủ, 3 tin về khởi động lại liên tục do lập trình. Bản đầu cho 25 tin; hai luật gộp máy ngủ và khởi động lại ở trên thêm vào từ kết quả này.

## Tin cũ

- Gửi trễ quá 5 phút → ghi giờ xảy ra và "gửi trễ N phút".
- Sự cố đã hết trước khi tin đầu đi được → gửi một tin "đã xảy ra và đã hết".
- Tin vừa cũ hơn 24 giờ → bỏ. Tin nặng không bao giờ bị bỏ vì cũ.
- Đề xuất lệnh hết hạn → không gửi. Nhắc tin sắp ra quá giờ → không gửi. Tóm tắt trễ quá 3 giờ → bỏ.

## Giữ kín token

Đã thử bằng token giả ngày 2026-12-23:

- Bộ che log hiện tại **không** nhận ra token Telegram → đăng ký qua `Secret` và thêm mẫu `<số>:<35 ký tự>`.
- Lỗi HTTP của `httpx` có nguyên URL kèm token → chỉ ghi mã ngắn (`error_code_for_*`), không ghi thông điệp.
- **Lỗi thoát ra khỏi một luồng nền bị Python in thẳng ra stderr, không qua bộ che** → bắt hết lỗi trong luồng, và đặt `threading.excepthook` đi qua bộ che.
- Địa chỉ `api.telegram.org` cố định trong code, không đổi được bằng biến môi trường. Test thay bằng máy chủ giả qua tham số.

## Mẫu tin

Số trong mẫu là **ví dụ**.

```
🔴 DỪNG KHẨN (HALTED) · TESTNET
10:42 23/12 (giờ VN)
Lý do: Binance cấm IP (418).
Bot không mở lệnh mới. Chỉ mở lại được trên Dashboard, phải nhập mật khẩu.
#a41f
```

```
🟢 ĐÃ MỞ LẠI (ACTIVE) · TESTNET
11:05 23/12 (giờ VN)
Người mở: bạn, trên Dashboard. Đã dừng 23 phút.
Không phải bạn? Vào Dashboard bấm HALT ngay.
#b07c
```

```
🟡 MẤT DỮ LIỆU BINANCE · TESTNET
14:20 23/12 (giờ VN) · BTC, ETH
Giá đứng từ 14:18. Đang chặn mở lệnh mới.
Có lại thì tôi nhắn.
#c5d2
```

```
🟢 CÓ LẠI DỮ LIỆU BINANCE · TESTNET
14:51 23/12 (giờ VN) · BTC, ETH
Đứt từ 14:18 tới 14:46, chập chờn 3 lần.
#c5d2
```

```
🔵 ĐỀ XUẤT LỆNH, CHƯA GỬI LÊN SÀN · TESTNET
11:01 23/12 (giờ VN)
ETHUSDT · MUA · chiến lược <tên>
Giá lúc 11:01: 1.546,23
SL: 1.463,16
Khối lượng: 0,227 ETH (351 USDT)
Đòn bẩy: x11 · Thanh lý: 1.413,15
Lỗ nếu chạm SL: 19,96 USDT, gồm phí và trượt giá
Tính theo vốn giả lập 1.000 USDT, rủi ro 2 %
Hết hạn: 12:00
Chưa qua bước duyệt lệnh.
Đây là kết quả tính của bot, không phải lời khuyên mua bán.
Còn 59 phút.
#d913
```

Tiền lỗ và giá thanh lý làm tròn về phía xấu. "Còn N phút" tính lúc gửi, không phải lúc soạn. Lúc đó không vào được (Safety, cổng chặn, giá chạy quá xa) thì có thêm dòng "LÚC NÀY KHÔNG VÀO ĐƯỢC" kèm lý do.

Chưa có hồ sơ rủi ro thì các dòng khối lượng, đòn bẩy, thanh lý, lỗ thay bằng một dòng: "Thiếu: chưa đặt hồ sơ rủi ro nên chưa tính được khối lượng, đòn bẩy, giá thanh lý, mức lỗ."

```
⚪ TÓM TẮT 24 GIỜ · TESTNET
07:00 23/12 (giờ VN)
Safety: HALTED từ 09:12 16/12, lý do: bấm HALT trên Dashboard.
Chế độ: PAPER. Bot chưa có phần đặt lệnh nên không có lệnh nào.
Chiến lược đã đạt bài kiểm: chưa có.
Cảnh báo 24 giờ qua: 3 tin, không có tin nặng.
CHƯA HẾT: Ổ ĐĨA GẦN ĐẦY, báo lúc 22:14 22/12.
Dữ liệu Binance: đang đủ. 24 giờ qua đứt 2 lần.
Chặn mở lệnh theo luật: funding cao 1 lần.
Phân tích: 139 lượt xong.
Sao lưu: xong lúc 03:10.
Ổ Docker (chứa DB): đã dùng 86 %.
Khóa API: không dùng (Testnet).
Tin Mỹ 48 giờ tới:
20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.
#e220
```

- Một nguồn hỏng thì dòng đó ghi "không đọc được", tin vẫn đi: đây là dấu hiệu duy nhất cho biết bot còn sống (DEC-50).
- "Đứt N lần" đếm **số lần**, không cộng số phút: máy ngủ giữa chừng thì không biết đứt bao lâu. Hai cặp cùng đứt là một lần; lúc bot đang nạp giá sau khi khởi động (3 phút đầu) thì không tính. Thử trên nhật ký thật 21 giờ: 255 dòng còn 12 lần.
- Câu "chưa có phần đặt lệnh" phải sửa khi GĐ8–GĐ9 có lệnh.

```
⚪ SẮP CÓ TIN KINH TẾ MỸ · TESTNET
20:00 23/12 (giờ VN)
20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.
Theo luật chặn, bot không mở lệnh mới từ 20:15 tới 20:45.
#77ab
```

- Tin ra trong vòng 30 phút sau tin mạnh đầu tiên nằm chung một tin nhắc (lãi suất và họp báo Fed). Tin bị dời giờ → nhắc lại theo giờ mới. Tin chưa rõ giờ không nhắc được, chỉ có trong tin tóm tắt.

## Ô trạng thái trên Dashboard

`GET /api/status` → `telegram`: đã cài chưa (thiếu hay sai biến nào), luồng cảnh báo còn xét không, lần gửi cuối, lỗi đang có, lỗi gần nhất, số tin chờ, chiến lược được báo vào lệnh. Không bao giờ có token hay chat ID. Chỉ tô xanh khi **đã từng gửi được** và không có lỗi.

## Thông báo vào lệnh

Ba khóa, thiếu một là không gửi:

1. Tên chiến lược nằm trong danh sách **đã qua bài kiểm** (`PASSED` trong `notify/orders.py`). Danh sách đang **rỗng**, không có biến môi trường hay nút nào bật được; thêm tên phải có DEC. `breakout-1` nằm trong danh sách chặn riêng: thêm nhầm vào `PASSED` cũng không gửi.
2. Đề xuất còn hạn lúc gửi.
3. Chưa từng gửi mã đề xuất đó (`proposal_id`).

Khi có cổng duyệt (RSK-04) thì tin ghi thêm đã duyệt hay bị từ chối. Đã khớp, dời SL, đã đóng, lãi / lỗ: thêm khi GĐ8–GĐ9 có lệnh.

## Canh app (NTF-07)

Backend đã tắt thì không tự báo được, nên phần này là chương trình riêng (`ct-watchdog`) trong container riêng, **nhóm compose riêng**.

- Gọi `GET /api/health` qua cổng Dashboard mỗi 30 giây. Hỏng 5 lần liền → "APP ĐÃ DỪNG"; sống 2 lần liền → "APP ĐÃ CHẠY LẠI". Hai nhịp cách nhau từ 5 phút (máy ngủ) → đếm lại từ đầu.
- DB hỏng thì `/api/health` vẫn trả lời: việc đó do backend tự báo, phần canh không báo lại.
- Tin nặng, luôn có chuông (DEC-48). Mốc "đã báo" ghi vào file sau khi Telegram xác nhận: thà trùng còn hơn mất. App sống lại trước khi gửi được thì bỏ tin báo dừng.
- Chỉ nhận token và chat ID; không đọc DB nên không dùng hàng đợi `notices`, và tin của nó không hiện ở ô Telegram trên Dashboard.

## Quyết định

| Mã | Nội dung |
| --- | --- |
| DEC-46 | Làm sớm cảnh báo Telegram, **một chiều**. Nhận lệnh từ Telegram là việc khác, phải duyệt riêng |
| DEC-47 | Thông báo vào lệnh: làm sẵn, **tắt** tới khi có chiến lược qua bài kiểm. Tín hiệu `breakout-1` không bao giờ được gửi như lời báo vào lệnh |
| DEC-48 | 23:00–07:00 giờ VN: tin nặng có chuông, các tin khác **gửi ngay nhưng không chuông** (`disable_notification`) |
| DEC-49 | Tin tóm tắt lúc **07:00** giờ VN, kèm tin Mỹ trong 48 giờ. Nhắc **30 phút trước** tin mạnh (cách xếp của DEC-20) |
| DEC-50 | Chưa dùng dịch vụ theo dõi bên ngoài. Xét lại trước khi chạy lệnh Testnet (GĐ9); đã xem healthchecks.io: miễn phí 20 mục, báo qua email hoặc Telegram |
| DEC-54 | Canh app bằng container riêng, nhóm compose riêng; app dừng khoảng 2–3 phút thì nhắn, chạy lại thì nhắn |

## Giới hạn

- Máy tắt, ngủ, mất mạng hoặc Docker tắt: **không có gì báo được**, kể cả phần canh app. Chỉ biết khi không thấy tin tóm tắt, hoặc nhờ dịch vụ bên ngoài.
- Phần canh app chết thì không có gì canh lại nó; Docker tự bật lại khi nó lỗi.
- Telegram báo "đã nhận" không có nghĩa là người dùng đã đọc.
- Mạng của máy Windows tới `api.telegram.org` chưa thử.
