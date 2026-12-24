# Thông báo Telegram

> Người dùng duyệt 2026-12-23 (DEC-46..50, 54..57). Việc và case: [`../giai-doan/GD8-chay-gia-lap.md`](../giai-doan/GD8-chay-gia-lap.md).
> Làm sớm phần cảnh báo của GĐ8 theo yêu cầu người dùng. Bot vàng không có phần này, viết mới.

## Phạm vi

- **Một chiều.** Backend chỉ gọi `sendMessage` (và `getMe` để kiểm token). Không đọc tin nhắn, không webhook, không nút bấm. Có test quét mã nguồn như `binance_gateway`.
- Ngoại lệ duy nhất: lệnh `ct-telegram chat-id` do người dùng tự chạy, đọc `getUpdates` một lần để tìm chat ID.
- Chỉ gửi tới `CT_TELEGRAM_CHAT_ID`. Chỉ nhận ID **chat riêng** (số dương); ID nhóm hoặc kênh bị từ chối vì người khác đọc được.
- Tin là văn bản thường, không Markdown / HTML: ký tự lạ không làm Telegram từ chối tin. Dòng đầu in đậm bằng `entities`; Telegram chê thì gửi lại đúng tin đó không in đậm.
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
| Timeout sau khi đã gửi, hoặc backend tắt giữa chừng | Không biết tới chưa → gửi lại, ghi "Tin này có thể đã tới rồi, gửi lại cho chắc.". Chờ tối đa 15 phút giữa hai lần, vì mỗi lần thử có thể là một tin trùng |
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
| Đổi bộ lọc sàn | `symbol_rules`, so hai bản liền nhau | Ngay, nêu tên mục đổi, không nêu số (số xem trên Dashboard) |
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
- **Vừa báo hết đã bị lại trong 30 phút** → báo lại (tiêu đề thêm "(LẦN NỮA)"), và lần này phải tốt liền 30 phút mới báo hết. Bản thiết kế đầu ghi "không nhắn thêm"; đổi lúc viết code vì im lặng ở đây làm người dùng tưởng dữ liệu còn tốt.
- **Không xét được thì giữ nguyên**, không coi là đã hết: DB hỏng, chưa đo được giờ, chưa đọc được sàn.
- Một nguyên nhân, một tin: đang bảo trì hoặc bị 418 thì không nhắn thêm "mất dữ liệu"; DB hỏng thì không nhắn thêm "bộ điều phối đứng".
- **Đếm bằng số nhịp bot tự thấy**, không bằng đồng hồ: máy ngủ 50 phút không phải "mất giá 50 phút".
- 3 phút đầu sau khởi động không xét dữ liệu giá (đang nạp).
- Hơn 3 tin vừa cùng chờ → gộp thành một tin. Tối đa 10 tin vừa trong 10 phút, phần còn lại chờ rồi gộp. Tin nặng và tin có hạn không bị gộp hay giới hạn.

Thử trên nhật ký thật của máy Mac, 20 giờ (22–23/12): 1.128 dòng chặn / hết chặn do thiếu dữ liệu. Báo từng dòng là hơn 1.100 tin. Phát lại đúng nhật ký đó qua code (1.219 dòng, 29 lần khởi động, máy ngủ khoảng 6 giờ): còn **11 tin**, gồm 1 tin chào, 1 lần mất dữ liệu (mở và hết), 5 tin máy ngủ, 3 tin về khởi động lại liên tục do lập trình. Bản đầu cho 25 tin; hai luật gộp máy ngủ và khởi động lại ở trên thêm vào từ kết quả này.

## Tin cũ

- Gửi trễ quá 5 phút → thêm dòng "⏱ Tin tới trễ N phút."; dòng thời gian cuối tin vẫn là giờ xảy ra.
- Sự cố đã hết trước khi tin đầu đi được → gửi một tin "đã xảy ra và đã hết".
- Tin vừa cũ hơn 24 giờ → bỏ. Tin nặng không bao giờ bị bỏ vì cũ.
- Đề xuất lệnh hết hạn → không gửi. Nhắc tin sắp ra quá giờ → không gửi. Tóm tắt trễ quá 3 giờ → bỏ.

## Giữ kín token

Đã thử bằng token giả ngày 2026-12-23:

- Bộ che log hiện tại **không** nhận ra token Telegram → đăng ký qua `Secret` và thêm mẫu `<số>:<35 ký tự>`.
- Lỗi HTTP của `httpx` có nguyên URL kèm token → chỉ ghi mã ngắn (`error_code_for_*`), không ghi thông điệp.
- **Lỗi thoát ra khỏi một luồng nền bị Python in thẳng ra stderr, không qua bộ che** → bắt hết lỗi trong luồng, và đặt `threading.excepthook` đi qua bộ che.
- Địa chỉ `api.telegram.org` cố định trong code, không đổi được bằng biến môi trường. Test thay bằng máy chủ giả qua tham số.

## Mẫu tin (DEC-55)

Người dùng duyệt cả bộ 2026-12-23. Mọi tin một khung, cách nhau bằng dòng trống:

```
<biểu tượng> <CẢNH BÁO> · <cặp, nếu có>

<nội dung>

🕒 HH:MM · dd/mm/yyyy · <Testnet | Sàn thật>
```

Cảnh báo về lệnh người dùng tự đánh ([25](25-canh-lenh-dang-mo.md)) và mức lỗ ngày, tuần ([26](26-so-lai-lo.md)) ghi **Tài khoản thử / Tài khoản thật** ở chân tin.

- **Biểu tượng đầu tin:** 🚨 nặng · ⚠️ vừa · ✅ đã hết · 🔔 chào, lệnh đã đóng · 🔁 chưa hết · 📋 tóm tắt · 📅 sắp có tin Mỹ · 💡 đề xuất lệnh · 🧪 tin thử.
- **Trong nội dung:** ⛔ bot tạm không mở lệnh · 👉 việc bạn cần làm · 🔁 nhắc lại · ⏱ tin tới trễ · ♻️ có thể trùng.
- **Không chữ kỹ thuật:** không tên trạng thái (HALTED…), mã lỗi, mã HTTP, container, tên biến. Mã chưa có chữ thì ghi "xem trên Dashboard", không để lọt mã. `tests/wording.py` quét **mọi** tin sinh ra trong test; chi tiết kỹ thuật nằm ở log và Dashboard.
- Khung và chữ ở `notify/texts.py`. Tin kiểu cũ còn trong DB vẫn gửi và đóng sự cố được.

Số trong mẫu là **ví dụ**.

```
🚨 BOT ĐÃ DỪNG KHẨN

Lý do: Binance tạm cấm bot truy cập.
⛔ Bot tạm không mở lệnh mới.
👉 Muốn chạy lại: vào Dashboard bấm Mở lại, cần nhập mật khẩu.

🕒 10:42 · 23/12/2026 · Testnet
```

```
✅ BOT HOẠT ĐỘNG LẠI

Bot được mở lại sau khi dừng khẩn 23 phút.
👉 Không phải bạn mở? Vào Dashboard bấm Dừng khẩn ngay.

🕒 11:05 · 23/12/2026 · Testnet
```

```
⚠️ MẤT DỮ LIỆU GIÁ · BTC, ETH

Giá đứng yên: BTC, ETH.
Biểu đồ giá bị trễ hoặc thiếu: ETH.
⛔ Bot tạm không mở lệnh mới với các cặp này.
Bắt đầu từ 14:18.

🕒 14:20 · 23/12/2026 · Testnet
```

```
✅ CÓ LẠI DỮ LIỆU GIÁ · BTC, ETH

Bị từ 14:18 tới 14:46.

🕒 14:51 · 23/12/2026 · Testnet
```

```
💡 ĐỀ XUẤT LỆNH, CHƯA GỬI LÊN SÀN

📌 ETHUSDT · MUA · chiến lược <tên>
💵 Giá lúc 11:01: 1.546,23
🛑 SL: 1.463,16
📦 Khối lượng: 0,227 ETH (351 USDT)
⚖️ Đòn bẩy: x11
💥 Giá thanh lý: 1.413,15
📉 Lỗ nếu chạm SL: 19,96 USDT, gồm phí và trượt giá
🧮 Tính theo vốn giả lập 1.000 USDT, rủi ro 2 %
⌛ Hết hạn: 12:00

Chưa qua bước duyệt lệnh.
Đây là kết quả tính của bot, không phải lời khuyên mua bán.
⏳ Còn 59 phút.

🕒 11:01 · 23/12/2026 · Testnet
```

Tiền lỗ và giá thanh lý làm tròn về phía xấu. "Còn N phút" tính lúc gửi, không phải lúc soạn. Lúc đó không vào được (bot đang dừng, đang tạm chặn, giá chạy quá xa) thì có thêm dòng "LÚC NÀY KHÔNG VÀO ĐƯỢC" kèm lý do.

Chưa có hồ sơ rủi ro thì các dòng khối lượng, đòn bẩy, thanh lý, lỗ thay bằng một dòng "THIẾU", ghi rõ thiếu gì.

```
📋 TÓM TẮT 24 GIỜ

🤖 Bot: đang tạm dừng, chưa mở lần nào.
💼 Chế độ: giả lập. Bot chưa có phần đặt lệnh nên không tự vào lệnh nào.
🎯 Chiến lược đã đạt bài kiểm: chưa có.
🔔 Cảnh báo: 3 tin, không có tin nặng.
❗ Chưa hết: Ổ ĐĨA GẦN ĐẦY, báo lúc 22:14 22/12.
📈 Dữ liệu giá: đang đủ, bị đứt 2 lần.
🧠 Phân tích: xong 139 lần, không lỗi.
💾 Sao lưu: xong lúc 03:10.
💽 Ổ chứa dữ liệu app: đã dùng 86 %.
🔑 Khóa Binance: chưa cần dùng.

📅 Tin Mỹ 48 giờ tới:
• 20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.

🕒 07:00 · 23/12/2026 · Testnet
```

- Một nguồn hỏng thì dòng đó ghi "không đọc được", tin vẫn đi: đây là dấu hiệu duy nhất cho biết bot còn sống (DEC-50).
- "Đứt N lần" đếm **số lần**, không cộng số phút: máy ngủ giữa chừng thì không biết đứt bao lâu. Hai cặp cùng đứt là một lần; lúc bot đang nạp giá sau khi khởi động (3 phút đầu) thì không tính. Thử trên nhật ký thật 21 giờ: 255 dòng còn 12 lần.
- Đã cài khóa sàn demo thì câu "chưa có phần đặt lệnh" đổi thành "Bot chỉ tự đánh bằng tiền giả trên sàn thử", và có thêm mục 🧪: lệnh đóng trong 24 giờ, số lệnh tập, phần còn được lỗ (EXE-06). Xong lệnh tập thì thay bằng luật của tuần này, giờ đổi sang luật kế, và lãi lỗ cộng riêng từng luật từ đầu tới nay (EXE-08).
- Đã cài phần xem tài khoản thì cuối tin có thêm phần **💰 Lệnh bạn tự đánh** (MAN-06, thiết kế [27](27-nhin-lai.md)). Tin chờ tối đa 10 phút cho lịch sử ngày vừa hết đọc xong.

```
📅 SẮP CÓ TIN KINH TẾ MỸ

20:30 hôm nay: GDP quý 3/2026 (ước tính lần 3); PCE tháng 11/2026.
⛔ Bot không mở lệnh mới từ 20:15 tới 20:45.

🕒 20:00 · 23/12/2026 · Testnet
```

- Tin ra trong vòng 30 phút sau tin mạnh đầu tiên nằm chung một tin nhắc (lãi suất và họp báo Fed). Tin bị dời giờ → nhắc lại theo giờ mới. Tin chưa rõ giờ không nhắc được, chỉ có trong tin tóm tắt.

## Ô trạng thái trên Dashboard

`GET /api/status` → `telegram`: đã cài chưa (thiếu hay sai biến nào), luồng cảnh báo còn xét không, lần gửi cuối, lỗi đang có, lỗi gần nhất, số tin chờ, chiến lược được báo vào lệnh. Không bao giờ có token hay chat ID. Chỉ tô xanh khi **đã từng gửi được** và không có lỗi.

## Thông báo vào lệnh

Ba khóa, thiếu một là không gửi:

1. Tên chiến lược nằm trong danh sách **đã qua bài kiểm** (`PASSED` trong `strategy/registry.py`). Danh sách đang **rỗng**, không có biến môi trường hay nút nào bật được; thêm tên phải có DEC. `breakout-1` nằm trong danh sách chặn riêng: thêm nhầm vào `PASSED` cũng không gửi.
2. Đề xuất còn hạn lúc gửi.
3. Chưa từng gửi mã đề xuất đó (`proposal_id`).

Cổng duyệt đã có ([`18-cong-duyet-lenh.md`](18-cong-duyet-lenh.md)) nhưng tin này **chưa đọc quyết định của cổng**: phải nối trước khi bật, chỉ gửi khi đã duyệt. Tin về lệnh bot **đã** đặt là phần khác, ngay dưới.

### Tin khi bot đặt lệnh bằng tiền giả (EXE-06)

Code: `notify/bot_trades.py`, thiết kế [30](30-bot-tu-danh.md). Lệnh tập chỉ có tin lúc đóng, luôn không chuông.

Từ EXE-08, tin vào lệnh và đóng lệnh có thêm dòng `📐 Luật: Đảo chiều`; luật có giờ tự đóng thì tin vào lệnh có thêm `⏰ Chậm nhất 07:00 25/12 thì bot tự đóng`. Lý do đóng nói theo từng luật: "giá đã về đường trung bình", "đã giữ đủ 5 ngày", "tới 7 giờ sáng, luật này không giữ qua ngày".

Dòng cuối ghi rõ tiền gì: "Testnet (tiền thử)" hoặc "Sàn thật (TIỀN THẬT)". Số là ví dụ; khi làm phải lấy giá khớp, phí, lãi / lỗ **từ sàn**, thiếu số nào thì ghi thiếu.

**Từ 25/12/2026 (người dùng yêu cầu "hiển thị rõ short hay long, lãi lỗ"):** tiêu đề ghi ngay LONG / SHORT; tin đóng lệnh đặt lãi lỗ lên đầu tiêu đề, vì thông báo trên điện thoại chỉ hiện dòng đó. Chấm 🟢 / 🔴 ở tin vào lệnh là **chiều** lệnh, ✅ / ❌ ở tin đóng lệnh là **lãi / lỗ**. Lúc vừa vào chưa có lãi lỗ thật nên tin vào lệnh ghi số mất nếu chạm SL. Tin về lệnh người dùng tự đánh cũng ghi LONG / SHORT thay cho mua / bán.

```
🟢 LONG ETH · ĐÃ VÀO LỆNH

📌 LONG (mua) ETHUSDT, đòn bẩy x11
💵 Giá vào: 1.546,23
🛑 SL: 1.463,16, đã đặt trên sàn
📉 Nếu chạm SL: khoảng lỗ 19,96 USDT

📦 Khối lượng: 0,227 ETH (351 USDT)
💰 Ký quỹ (margin): 31,91 USDT
💥 Giá thanh lý: 1.413,15
📐 Luật: Phá vỡ giá

🕒 11:01 · 23/12/2026 · Testnet
```

```
🔁 LONG ETH · ĐÃ DỜI SL

🛑 SL: 1.463,16 → 1.600
Nếu chạm SL mới: khoảng lãi 11,85 USDT.

🕒 18:20 · 23/12/2026 · Testnet
```

```
✅ LÃI 11,85 USDT · LONG ETH · ĐÃ ĐÓNG LỆNH

📌 LONG (mua) ETHUSDT, giữ 10 giờ 39 phút
📐 Luật: Phá vỡ giá
💵 Giá vào 1.546,23 → giá ra 1.600 (tăng 3,48 %)
💰 Sau phí 0,36 USDT: lãi 11,85 USDT (1,18 % vốn bạn nhập)
Lý do đóng: chạm SL đã dời.

🕒 21:40 · 23/12/2026 · Testnet
```

```
❌ LỖ 0,05 USDT · SHORT ETH · ĐÃ ĐÓNG LỆNH TẬP

📌 SHORT (bán) ETHUSDT, giữ 30 phút
💵 Giá vào 1.546,23 → giá ra 1.548,15 (tăng 0,12 %)
💰 Sau phí 0,02 USDT: lỗ 0,05 USDT
Lý do đóng: hết 30 phút giữ.

🕒 14:13 · 23/12/2026 · Testnet
```

Tin nặng, luôn có chuông:

```
🚨 KHÔNG ĐẶT ĐƯỢC SL, ĐÃ ĐÓNG LỆNH · ETH

Lệnh vừa vào không có SL trên sàn, nên bot đóng ngay để tránh lỗ lớn.
⛔ Bot đã dừng khẩn, không mở lệnh mới.
👉 Vào Binance kiểm tra không còn lệnh nào đang mở.

🕒 11:01 · 23/12/2026 · Testnet (tiền thử)
```

## Canh app (NTF-07, NTF-08)

Backend đã tắt thì không tự báo được, nên phần này là chương trình riêng (`ct-watchdog`) trong container riêng, **nhóm compose riêng**.

- Gọi `GET /api/health` qua cổng Dashboard mỗi 30 giây. Hỏng 5 lần liền (khoảng 2–3 phút) → "🚨 APP KHÔNG PHẢN HỒI"; sống 2 lần liền → "✅ APP ĐÃ CHẠY LẠI". Hai nhịp cách nhau từ 5 phút (máy ngủ) → đếm lại từ đầu.
- DB hỏng thì `/api/health` vẫn trả lời: việc đó do backend tự báo, phần canh không báo lại.
- **Vẫn chết thì nhắc lại mỗi 15 phút** tới khi app chạy lại (DEC-56). Tin đầu và tin chạy lại luôn có chuông; tin nhắc từ 23:00 tới 07:00 không chuông.
- Chết kiểu gì cũng một câu, không nêu nguyên nhân. Nguyên nhân (backend, web, không nối được) nằm ở log của phần canh.
- Mốc "đã báo" và lần nhắn gần nhất ghi vào file sau khi Telegram xác nhận: thà trùng còn hơn mất. App sống lại trước khi gửi được thì bỏ tin báo dừng.
- Chỉ nhận token và chat ID; không đọc DB nên không dùng hàng đợi `notices`, và tin của nó không hiện ở ô Telegram trên Dashboard.

## Dịch vụ bên ngoài (NTF-09, DEC-57)

Máy mất điện, tắt, ngủ, mất mạng hoặc Docker tắt thì không chương trình nào trên máy báo được. Phần canh app gọi địa chỉ riêng của **healthchecks.io** mỗi 5 phút (lỗi thì thử lại sau 1 phút); quá 15 phút không thấy gọi thì **họ** nhắn người dùng qua bot Telegram của họ hoặc email.

- Tùy chọn: `CT_HEARTBEAT_URL` trống thì không gọi ra ngoài. Chỉ nhận đúng dạng `https://hc-ping.com/<mã>`; sai dạng thì ghi log, phần canh vẫn chạy.
- Địa chỉ là bí mật: giữ trong `Secret`, cả địa chỉ lẫn mã đều được che trong log.
- **Chỉ gọi khi app đang sống, hoặc khi đã báo được cho người dùng là app chết.** App chết mà Telegram của bot cũng hỏng thì ngừng gọi, để họ báo thay.
- Họ trả 200 cả khi địa chỉ không còn tồn tại, nên phải đọc chữ trả về, không chỉ xem mã.
- Họ thấy địa chỉ IP và giờ gọi; không có dữ liệu nào của bot được gửi kèm. Câu chữ trong tin là của họ, không theo khung ở trên.
- Cài ở phía họ: Period 5 phút, Grace 10 phút. Lỡ một, hai lần gọi thì chưa bị báo nhầm.

## Quyết định

| Mã | Nội dung |
| --- | --- |
| DEC-46 | Làm sớm cảnh báo Telegram, **một chiều**. Nhận lệnh từ Telegram là việc khác, phải duyệt riêng |
| DEC-47 | Thông báo vào lệnh: làm sẵn, **tắt** tới khi có chiến lược qua bài kiểm. Tín hiệu `breakout-1` không bao giờ được gửi như lời báo vào lệnh |
| DEC-48 | 23:00–07:00 giờ VN: tin nặng có chuông, các tin khác **gửi ngay nhưng không chuông** (`disable_notification`) |
| DEC-49 | Tin tóm tắt lúc **07:00** giờ VN, kèm tin Mỹ trong 48 giờ. Nhắc **30 phút trước** tin mạnh (cách xếp của DEC-20) |
| DEC-50 | ~~Chưa dùng dịch vụ theo dõi bên ngoài~~ → **thay bằng DEC-57**. Bản cũ: xét lại trước khi chạy lệnh Testnet (GĐ9); đã xem healthchecks.io: miễn phí 20 mục, báo qua email hoặc Telegram |
| DEC-54 | Canh app bằng container riêng, nhóm compose riêng; app dừng khoảng 2–3 phút thì nhắn, chạy lại thì nhắn |
| DEC-55 | Mọi tin một khung: trên cảnh báo, giữa nội dung, dưới thời gian; có biểu tượng, **không chữ kỹ thuật**. Lý do: người dùng cần biết có chuyện gì và phải làm gì, không cần mã lỗi |
| DEC-56 | App chết: tin đầu sau 2–3 phút, rồi **nhắc lại mỗi 15 phút** tới khi chạy lại. Một câu "APP KHÔNG PHẢN HỒI", không nêu nguyên nhân |
| DEC-57 | Dùng healthchecks.io (gói miễn phí) để biết máy mất điện, tắt, ngủ, mất mạng. Tùy chọn, người dùng tự tạo tài khoản |

## Giới hạn

- Chưa điền `CT_HEARTBEAT_URL` thì máy tắt, ngủ, mất mạng hoặc Docker tắt **không có gì báo được**; chỉ biết khi không thấy tin tóm tắt.
- Đã điền thì biết sau khoảng 15 phút. Máy ngủ cũng bị báo như mất điện, vì từ ngoài nhìn vào không phân biệt được.
- App tắt từ 5 phút trở lên rồi bật lại có thể sinh hai tin: "APP ĐÃ CHẠY LẠI" của phần canh và "APP VỪA BẬT LẠI" của app.
- Telegram báo "đã nhận" không có nghĩa là người dùng đã đọc.
- Mạng của máy Windows tới `api.telegram.org` chưa thử.
