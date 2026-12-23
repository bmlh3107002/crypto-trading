# GĐ8 — Chạy giả lập, Safety tự động, cảnh báo

> **Mới mở phần cảnh báo Telegram**, làm sớm theo yêu cầu người dùng (DEC-46). Các phần còn lại (giả lập bằng giá sống, Safety tự động, quản lý vị thế, hiệu suất) chưa bắt đầu và cần GĐ5, GĐ6 xong trước.
> Thiết kế: [`../thiet-ke/14-thong-bao-telegram.md`](../thiet-ke/14-thong-bao-telegram.md).

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-46 | Làm sớm cảnh báo Telegram; một chiều, không nhận lệnh từ Telegram | Đã chốt |
| DEC-47 | Thông báo vào lệnh: làm sẵn, tắt tới khi có chiến lược qua bài kiểm; `breakout-1` bị chặn riêng | Đã chốt |
| DEC-48 | 23:00–07:00 giờ VN: tin nặng có chuông, tin khác gửi ngay không chuông | Đã chốt |
| DEC-49 | Tóm tắt 07:00 giờ VN; nhắc 30 phút trước tin mạnh | Đã chốt |
| DEC-50 | Chưa dùng dịch vụ theo dõi bên ngoài; xét lại trước GĐ9 | Thay bằng DEC-57 |
| DEC-54 | Canh app bằng container riêng, nhóm compose riêng; app dừng khoảng 2–3 phút thì nhắn, chạy lại thì nhắn. Bổ sung DEC-50: máy tắt, ngủ, mất mạng vẫn chưa có gì báo | Đã chốt |
| DEC-55 | Mọi tin một khung: trên cảnh báo, giữa nội dung, dưới thời gian; có biểu tượng, không chữ kỹ thuật | Đã chốt |
| DEC-56 | App chết: tin đầu sau 2–3 phút, nhắc lại mỗi 15 phút tới khi chạy lại; một câu "APP KHÔNG PHẢN HỒI" | Đã chốt |
| DEC-57 | Dùng healthchecks.io để biết máy mất điện, tắt, ngủ, mất mạng; tùy chọn | Đã chốt |

DEC-46..50: người dùng chọn 2026-12-23, khi được hỏi trước lúc viết code. DEC-54: người dùng yêu cầu cùng ngày, sau khi tự tắt cả nhóm container và không thấy tin nào. DEC-55..57: người dùng yêu cầu cùng ngày, và duyệt cả bộ mẫu tin trước khi đưa lên chạy.

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| NTF-01 | Phần gửi: hàng đợi trong DB, chống trùng, thử lại, che token | `[x]` | `notify/telegram.py`, `notify/sender.py`, `storage/notices.py`, `config/telegram.py`; bảng `notices`, `notice_log` (migration 0013) |
| NTF-02 | Cảnh báo hệ thống: mở / hết sự cố, chống dội | `[x]` | `notify/watch.py` (luồng `ct-alerts`), `notify/texts.py`, `storage/alerts.py`; `RateGuard.limited`, `.answered` |
| NTF-03 | `ct-telegram`: lấy chat ID, gửi thử; hướng dẫn trong `deploy/README.md` | `[x]` | `notify/cli.py`, `tests/test_telegram_cli.py`, `deploy/README.md` mục 10. Chưa gửi tin thật nào |
| NTF-04 | Tin tóm tắt mỗi ngày, nhắc tin sắp ra | `[x]` | `notify/daily.py`, `tests/test_daily.py`; chạy trong nhịp của `ct-alerts` |
| NTF-05 | Thông báo vào lệnh, để tắt | `[x]` | `notify/orders.py` (`PASSED` rỗng), `tests/test_orders_notice.py`. Tin đã khớp, dời SL, đã đóng, lãi / lỗ: khi GĐ8–GĐ9 có lệnh |
| NTF-06 | Trạng thái Telegram trên Dashboard | `[x]` | `components/overview/TelegramCard.tsx`; `telegram` trong `/api/status` |
| NTF-07 | Canh app từ bên ngoài, app dừng thì nhắn | `[x]` | `notify/watchdog.py` (`ct-watchdog`), `docker-compose.canh-app.yml`, `tests/test_watchdog.py`, `deploy/README.md` mục 11 |
| NTF-08 | Mẫu tin mới; app chết thì nhắc lại mỗi 15 phút | `[x]` | `notify/texts.py` (khung, chữ), `tests/wording.py` (quét mọi tin), `notify/watchdog.py`. Mẫu tin đặt lệnh đã duyệt, nằm ở tài liệu 14, code khi GĐ9 có lệnh |
| NTF-09 | Báo ra dịch vụ bên ngoài để biết máy mất điện | `[x]` | `notify/heartbeat.py`, `tests/test_heartbeat.py`, `deploy/README.md` mục 12. Đã bật trên máy Mac |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 8-C01 | Thiếu token hoặc chat ID, sai định dạng, ID của nhóm | Hệ thống vẫn chạy; Dashboard nói rõ; không gửi gì | `[x]` `tests/test_telegram.py`, `TelegramCard.test.tsx` |
| 8-C02 | Token lọt vào log, DB, thông báo lỗi, stderr của luồng chết | Không bao giờ | `[x]` như trên |
| 8-C03 | Telegram chết, chậm, treo | Safety, dữ liệu, cổng chặn không chậm đi; tin được gửi sau | `[x]` như trên |
| 8-C04 | Telegram trả 429 | Chờ đúng `retry_after` | `[x]` như trên |
| 8-C05 | Timeout sau khi đã gửi | Gửi lại, ghi "có thể trùng" | `[x]` như trên |
| 8-C06 | Backend tắt giữa lúc gửi, hoặc khởi động lại | Tin đã gửi không gửi lại; tin dở dang gửi lại có ghi chú | `[x]` như trên |
| 8-C07 | Sai token, bot bị chặn, sai chat ID | Ngừng gửi, báo trên Dashboard, giữ hàng đợi | `[x]` như trên |
| 8-C08 | Telegram chê nội dung một tin | Bỏ đúng tin đó, tin sau vẫn đi | `[x]` như trên |
| 8-C09 | 100 lỗi trong một phút | Gộp; tin nặng vẫn đi | `[x]` như trên |
| 8-C10 | Tin cũ quá hạn | Không gửi, hoặc ghi rõ gửi trễ | `[x]` như trên |
| 8-C11 | Đang HALTED mà Binance trả 418 hoặc khóa sai quyền | Vẫn báo, dù Safety không có dòng mới | `[x]` `tests/test_alerts.py` |
| 8-C12 | Dữ liệu giá đứt vài giây, chập chờn nhiều lần | Không dội tin; một tin mở, một tin hết | `[x]` như trên |
| 8-C13 | Máy ngủ rồi thức | Báo "máy vừa ngủ", không báo nhầm mất giá hàng chục phút | `[x]` như trên |
| 8-C14 | DB hỏng | Vẫn báo được | `[x]` như trên, `tests/test_telegram.py` |
| 8-C15 | Lần đầu bật, DB đã có lịch sử cũ | Không gửi lại chuyện cũ | `[x]` như trên |
| 8-C16 | Tín hiệu `breakout-1`, đề xuất hết hạn, thiếu hồ sơ rủi ro | Không gửi; không gửi; ghi rõ thiếu gì | `[x]` `tests/test_orders_notice.py` |
| 8-C17 | Tắt cả nhóm container, hoặc chỉ backend | Một tin "đã dừng", một tin "đã chạy lại"; phần canh không tắt theo | `[x]` `tests/test_watchdog.py`, `tests/test_compose.py`, thử bằng Docker thật |
| 8-C18 | App cập nhật, chập chờn, máy vừa ngủ dậy | Không báo nhầm | `[x]` `tests/test_watchdog.py` |
| 8-C19 | Phần canh khởi động lại giữa lúc app dừng; file nhớ hỏng | Không gửi trùng; file hỏng thì vẫn canh | `[x]` như trên |
| 8-C20 | Telegram hỏng lúc app dừng | Thử tới khi chắc chắn đã tới, ghi "có thể trùng"; app đã sống lại thì bỏ tin | `[x]` như trên |
| 8-C21 | App chết lâu; phần canh khởi động lại, máy ngủ, đồng hồ lùi giữa chừng | Nhắc mỗi 15 phút, không dồn tin, không im luôn | `[x]` như trên |
| 8-C22 | Mã lỗi, trạng thái, lý do mới chưa có chữ | Không lọt mã vào tin | `[x]` `tests/wording.py`, `tests/test_alerts.py` |
| 8-C23 | Telegram chê phần in đậm | Gửi lại đúng tin đó, không in đậm | `[x]` `tests/test_telegram.py` |
| 8-C24 | Sự cố mở bằng tin kiểu cũ, app cập nhật rồi mới hết | Đóng đúng sự cố, đúng cặp | `[x]` `tests/test_alerts.py` |
| 8-C25 | Địa chỉ dịch vụ ngoài sai, hết hiệu lực, chậm, treo | Phần canh vẫn chạy; `--check` nói rõ; địa chỉ không vào log | `[x]` `tests/test_heartbeat.py`, `tests/test_watchdog.py` |
| 8-C26 | App chết đúng lúc Telegram hỏng, hoặc vòng canh hỏng | Ngừng gọi ra ngoài để dịch vụ ngoài báo thay | `[x]` như trên |

## Nhật ký

### 2026-12-23 — Chuyển Telegram sang máy Windows

- Máy Mac: khóa hai dòng Telegram trong `.env` và tạo lại container, nên container cũ không còn giữ token. Cả nhóm trên Mac đang tắt, dữ liệu còn nguyên.
- Máy Windows: người dùng điền token, chat ID và **nhận được tin thử**, tức máy này ra được `api.telegram.org`. Người dùng vướng một lần vì app báo chưa điền chat ID dù đã sửa `.env`.
- **Chưa kiểm trên Windows:** phần canh app (`ct-watchdog --check`), healthchecks.io. Địa chỉ healthchecks.io vẫn còn trong `.env` trên Mac: bật lại app ở đó thì hai máy dùng chung một địa chỉ.

### 2026-12-23 — NTF-08, NTF-09: mẫu tin mới, nhắc 15 phút, dịch vụ bên ngoài

- Lý do: người dùng muốn tin dễ đọc, có biểu tượng, không chữ kỹ thuật; app chết thì nhắc 15 phút một lần; máy mất điện cũng phải biết. Người dùng xem và duyệt cả bộ mẫu trước.
- Mẫu tin đổi ở một chỗ (`texts.message`). Mọi tin sinh ra trong test đều qua bộ quét khung và chữ kỹ thuật.
- **Thử bằng Docker thật** trên bản sao của app, Telegram giả và dịch vụ ngoài giả (khoảng nhắc rút còn 25 giây): tắt backend, tắt cả nhóm, nhắc lại, khởi động lại phần canh lúc app đang tắt, bật lại. Đủ tin, không dồn; phần canh tắt thì hết gọi ra ngoài; token và địa chỉ không có trong log.
- Đột biến: 75 cái, 67 bị bắt ngay; 8 cái lọt, đã thêm test cho 7 (đáng kể nhất: chưa test nào bắt tin nặng phải mở đầu bằng 🚨), cái còn lại không đổi hành vi.
- **Thử với healthchecks.io thật** trên máy Mac: người dùng tự tạo tài khoản, nối Telegram, dán địa chỉ; họ ghi nhận lần gọi đầu lúc 15:10. Tắt phần canh lúc 15:11 để giả mất điện → khoảng 15 phút sau người dùng nhận tin DOWN trên Telegram. Bật lại lúc 15:27, họ ghi nhận ngay.
- **Chưa kiểm:** mất điện, mất mạng, máy ngủ **thật** (mới giả bằng cách tắt phần canh); tin nhắc 15 phút trên Telegram thật.

### 2026-12-23 — NTF-07: canh app

- Lý do: người dùng tắt cả 4 container để thử và không nhận được tin nào. Backend không thể tự báo khi chính nó đã tắt.
- Container `ct-canh-app` ở nhóm compose riêng, dùng lại image backend, đi vào bằng cổng Dashboard. Không có mật khẩu DB, không có khóa Binance; hệ thống file chỉ đọc, bỏ mọi quyền Linux.
- **Thử bằng Docker thật** trên bản sao của app (cổng 8091) với Telegram giả: tắt riêng backend, tắt riêng DB (phần canh im, app tự báo), tắt cả nhóm, khởi động lại và tạo lại phần canh lúc app đang tắt, bật lại cả nhóm. Đúng 4 tin, không trùng, token không có trong log.
- 45/45 đột biến bị bắt (4 cái lọt ở lượt đầu, đã thêm test).
- **Giới hạn:** máy tắt, ngủ, mất mạng, Docker tắt thì không báo được. Phần canh chết thì không có gì canh lại nó. Chưa thử `host.docker.internal` trên máy Windows; kiểm bằng `ct-watchdog --check`.

### 2026-12-23 — Bật Telegram thật trên máy Mac

- Người dùng tự tạo bot, tự điền token và chat ID vào `.env`. Tin chào gửi lúc 13:31 giờ VN, thành công ngay lần đầu; người dùng xác nhận đã nhận, nội dung đúng.
- **Chưa thấy trên Telegram thật:** tin cảnh báo sự cố, tin báo hết, tin nhắc trước tin Mỹ, tin tóm tắt 07:00.

### 2026-12-23 — NTF-06: ô trạng thái, thử cả hệ thống

- Ô "Cảnh báo Telegram" trên trang Tổng quan; xem trên trình duyệt ở khổ máy tính và 375×812, không tràn ngang.
- Bản chạy thử với Telegram **giả**: bấm HALT lúc bot bị chặn (403) → HALT có hiệu lực ngay, tin nằm chờ, Dashboard báo đỏ kèm cách sửa. Giết backend (`kill -9`) rồi chạy lại → tin HALT được gửi bù, tin chào không lặp.
- Docker thật: migration 0013 áp vào DB đang có dữ liệu, chưa điền token thì ghi `OFF` và chạy bình thường. Soạn thử tin tóm tắt từ dữ liệu thật (không gửi): số liệu đúng.
- **Chưa kiểm:** mạng của máy Windows tới `api.telegram.org`. (Gửi tới Telegram thật: xem mục ngay trên.)

### 2026-12-23 — NTF-05: thông báo đề xuất lệnh, để tắt

- Tắt bằng danh sách rỗng trong code. Đang tắt thì không đọc đề xuất nào. Test chạy cả hai trường hợp trên backend và DB thật: tắt (không có tin) và bật giả (đúng một tin).
- Số trong tin mẫu tính tay ra đúng: khối lượng, đòn bẩy, thanh lý, mức lỗ (ghi trong test).
- Chưa có sổ rủi ro (RSK-04) nên tin ghi "chưa qua bước duyệt"; chưa xét luật hai cặp cộng lại ≤ 2 % (DEC-36). **Phải thêm trước khi bật.** (Cổng duyệt và sổ đã có từ GĐ5 bước 6; còn việc cho tin đọc quyết định của cổng.)
- Khi có chiến lược đạt mà đề xuất không theo dạng `TradeProposal` (vd. thu funding hai chân) thì phần này phải viết thêm.
- 28 đột biến đều bị bắt (1 cái lọt lần đầu).

### 2026-12-23 — NTF-04: tin tóm tắt và nhắc tin

- Tóm tắt 07:00, bỏ nếu trễ quá 3 giờ; máy vừa thức thì đợi 3 phút nạp giá rồi mới nói về dữ liệu. Nguồn nào hỏng chỉ mất dòng của nguồn đó.
- Nhắc 30 phút trước tin mạnh; tin nhắc có hạn là giờ ra tin nên không bao giờ tới sau khi tin đã ra.
- 43 đột biến: 42 bị bắt (5 cái lọt lần đầu, đã bổ sung test); 1 cái chỉ thêm một lần đọc DB, kết quả không đổi.

### 2026-12-23 — NTF-03: lệnh cài và gửi thử

- `ct-telegram chat-id` in một mã ngẫu nhiên 6 số; người dùng gửi mã đó cho bot, lệnh tìm đúng chat có mã. Không lấy "tin gần nhất", vì ai tìm thấy bot cũng nhắn cho nó được.
- Đây là chỗ duy nhất đọc tin từ Telegram; backend đang chạy vẫn chỉ gửi (test quét mã nguồn). Chat nhóm bị từ chối.
- 12 đột biến đều bị bắt (2 cái lọt lần đầu).

### 2026-12-23 — NTF-02: cảnh báo hệ thống

- Luồng `ct-alerts` chỉ đọc; chỉ chạy khi đã điền đủ hai biến. Lỗi ở một nguồn không làm mất cảnh báo từ nguồn khác.
- Đổi so với thiết kế: sự cố vừa báo hết đã bị lại thì **báo lại**, không im lặng (lý do ở tài liệu 14, mục "Chống dội tin").
- Phát lại nhật ký thật 21 giờ của máy Mac: 1.219 dòng còn 11 tin. Con số "5 sự cố" ghi ở lần trước là đếm tay, chưa tính tin máy ngủ và khởi động lại.
- Tự tìm ra khi test: sau khi khởi động lại, tin đã báo bị xếp lại vào hàng đợi (DB vẫn loại trùng, nhưng DB hỏng đúng lúc đó thì gửi lại) → nay bỏ qua từ đầu.
- 47 đột biến đều bị bắt (8 cái lọt lần đầu). Lần chạy đầu tiên cho kết quả **giả** vì bản sao thiếu file dữ liệu; công cụ nay chạy đối chứng trước.

### 2026-12-23 — NTF-01: phần gửi

- Chưa nối vào backend; chờ NTF-02 có tin để gửi.
- Token: thêm mẫu che trong `ops/logging.py`; lỗi thoát khỏi luồng nền nay đi qua bộ che (áp dụng cho **mọi** luồng, không riêng Telegram).
- Test dùng máy chủ giả (`tests/telegram_server.py`): treo sau khi đã nhận tin, đứt kết nối, trả lời nhỏ giọt, 429, 401, 403, 400, 502, HTML lạ. 45 đột biến đều bị bắt (4 cái lọt lần đầu, đã bổ sung test).

### 2026-12-23 — Mở sớm phần cảnh báo

- Đọc code tìm nguồn của từng cảnh báo. Hai chỗ dễ sót: đang HALTED sẵn thì 418 và khóa sai quyền **không** sinh dòng Safety mới; giới hạn 429 chưa có chỗ nào đọc ra được.
- Thử với token giả: bộ che log chưa nhận ra token Telegram; lỗi thoát khỏi luồng nền được Python in thẳng ra stderr, không qua bộ che.
- Nhật ký thật 20 giờ trên máy Mac: 1.128 dòng chặn / hết chặn do thiếu dữ liệu, gộp lại còn 5 sự cố, ít nhất 4 trùng lúc máy ngủ (đối chiếu `pmset -g log`).
