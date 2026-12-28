# Chạy Crypto Trading trên máy Windows (OPS-02)

Hệ thống chạy bằng Docker, **song song bot vàng** mà không đụng tới nó: tên container `ct-*`, dữ liệu riêng, Dashboard ở cổng **8090** (bot vàng ở 8080). Không cần cài git, Python hay Node: Docker tự tải code từ GitHub và build.

Máy Windows **chỉ cài commit mà CI trên GitHub đã chạy xanh**. Script `cap-nhat.ps1` tự tìm commit đó; nó không lấy thẳng đầu nhánh `develop`, vì commit vừa push có thể chưa chạy CI xong hoặc CI đang đỏ.

> Mặc định là **TESTNET** (tiền giả). Bản này chưa đặt lệnh nào: giai đoạn 0 chỉ có nền móng, đăng nhập, kill switch và sao lưu.

## 1. Chuẩn bị (một lần)

1. **Docker Desktop** đã có (bot vàng đang dùng). Mở lên, đợi trạng thái "running".
2. **Tắt chế độ ngủ** khi cắm điện: Settings → System → Power → *Sleep* đặt **Never** (laptop: cả khi gập nắp). Máy ngủ thì bot dừng hẳn: không nhận giá, không phân tích, không theo dõi vị thế.
3. **Chỉnh đồng hồ:** Settings → Time & language → Date & time, bật *Set time automatically* rồi bấm *Sync now*. Lệch quá 1 giây so với Binance thì app báo lỗi và sau này không gửi được lệnh (đã gặp thật: nhanh 1,2 giây sau khi khởi động lại máy). Kiểm bằng `docker exec ct-backend ct-gateway check` sau khi cài.

   Windows mặc định chỉnh giờ rất chậm: đã gặp máy trôi khoảng 35 ms mỗi giờ, và cho hỏi giờ mỗi giờ một lần vẫn chậm nửa giây. Đặt theo thông số Microsoft khuyên cho máy cần giờ chính xác ([tài liệu](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/configuring-systems-for-high-accuracy)), hỏi giờ mỗi 64 giây; không cần khởi động lại máy hay app. Câu này in các số cũ trước khi đổi, giữ lại để quay về được: chạy `Start-Process powershell -Verb RunAs`, bấm *Yes*, rồi trong cửa sổ mới có chữ **Administrator** chạy một lần câu dưới. Đạt khi dòng `Source` là `time.windows.com`, không phải `Local CMOS Clock`:

```powershell
$c='HKLM:\SYSTEM\CurrentControlSet\Services\W32Time\Config'; $n='HKLM:\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpClient'; Get-ItemProperty $c | Format-List MinPollInterval,MaxPollInterval,UpdateInterval,FrequencyCorrectRate,PhaseCorrectRate; (Get-ItemProperty $n).SpecialPollInterval; Set-ItemProperty $c MinPollInterval 6; Set-ItemProperty $c MaxPollInterval 6; Set-ItemProperty $c UpdateInterval 100; Set-ItemProperty $c FrequencyCorrectRate 2; Set-ItemProperty $n SpecialPollInterval 64; Set-Service w32time -StartupType Automatic; Start-Service w32time; w32tm /config /manualpeerlist:"time.windows.com,0x9" /syncfromflags:manual /update; Restart-Service w32time; Start-Sleep 5; w32tm /resync; w32tm /query /status; w32tm /stripchart /computer:time.windows.com /samples:3 /dataonly
```

4. Tạo thư mục **riêng**, khác thư mục bot vàng, ví dụ `C:\crypto-trading`.
5. Mở **PowerShell** trong thư mục đó, tải script:

```powershell
curl.exe -fsSLO https://raw.githubusercontent.com/bmlh3107002/crypto-trading/develop/deploy/cap-nhat.ps1
```

```powershell
Unblock-File .\cap-nhat.ps1
```

`Unblock-File` gỡ dấu "tải từ mạng" để Windows cho chạy script này. Nếu PowerShell vẫn báo *running scripts is disabled*, chạy bằng lệnh sau (chỉ bỏ chặn cho lần chạy đó):

```powershell
powershell -ExecutionPolicy Bypass -File .\cap-nhat.ps1
```

## 2. Cài lần đầu

```powershell
.\cap-nhat.ps1
```

Script sẽ:

1. Tạo `.env` với **mật khẩu DB ngẫu nhiên** và `CT_BINANCE_ENV=TESTNET`. Bí mật không được in ra màn hình.
2. Chọn commit CI xanh mới nhất, tải `docker-compose.yml` của đúng commit đó.
3. Build image từ GitHub. Lần đầu mất vài phút.
4. Hỏi **mật khẩu Dashboard** hai lần (ít nhất 12 ký tự, không hiện ra màn hình). Trong `.env` chỉ lưu **chuỗi băm**, không lưu mật khẩu.
5. Chạy hệ thống, chờ backend sẵn sàng, rồi in địa chỉ Dashboard.

Mở **http://localhost:8090** và đăng nhập bằng mật khẩu vừa đặt. Trang Tổng quan phải hiện:

- nhãn **Bot: tiền giả** ở đầu trang;
- Safety **Tạm dừng** (hoặc HALT);
- Chế độ **Paper**;
- Kiểm quyền khóa **Không áp dụng (Testnet)**;
- thẻ Dữ liệu nến: 6 dòng "Đủ, mới" sau khoảng 1 phút (lần đầu nạp 2 năm nến BTC/ETH từ sàn thật; chỉ đọc, không cần khóa);
- thẻ Đồng hồ, Ổ đĩa, Sao lưu. Thẻ Sao lưu báo "Chưa có thông tin" trong 5 phút đầu, sau đó chuyển "Đã sao lưu".

**Nên làm ngay:** đặt nơi chứa bản sao lưu ra **ổ khác** hoặc thư mục **OneDrive**. Nếu để cùng ổ với DB, hỏng ổ là mất cả hai. Mở `.env` bằng Notepad và sửa dòng:

```
CT_BACKUP_DIR=D:/ct-backups
```

Lưu file, rồi chạy lại script (script **tạo sẵn thư mục** trên máy trước khi chạy Docker):

```powershell
.\cap-nhat.ps1
```

Không tự sửa `CT_BACKUP_DIR` rồi chỉ chạy `docker compose up -d`. Nếu thư mục chưa có trên máy, Docker Desktop có thể tạo nó **bên trong máy ảo của Docker**: bản sao lưu vẫn báo "xong" nhưng không nằm trong thư mục bạn thấy (đã gặp khi thử). Sau lần sao lưu đầu, mở thư mục đó và kiểm có file `crypto_trading-....dump`.

## 3. Cập nhật và quay về bản cũ

```powershell
.\cap-nhat.ps1
```

- Trước khi cập nhật, script **sao lưu DB**. Sao lưu lỗi, hoặc `ct-backup` không chạy, thì script dừng, không cập nhật. Nếu chấp nhận rủi ro, thêm `-BoQuaSaoLuu`.
- Script in commit đang chạy và lệnh để quay về bản đó.
- Báo *running scripts is disabled* (đã gặp thật): thêm `powershell -ExecutionPolicy Bypass -File` trước `.\cap-nhat.ps1`, các tham số sau đó giữ nguyên.
- Báo *Không đọc được trạng thái CI trên GitHub* dù mạng vẫn tốt (đã gặp thật): GitHub chỉ cho 60 lượt gọi mỗi giờ, tính chung mọi máy trong nhà. Đợi tối đa một giờ rồi chạy lại; chưa có gì bị thay đổi.
- **Quay về** một commit cũ (commit đó cũng phải có CI xanh):

```powershell
.\cap-nhat.ps1 -Ref <sha 40 ký tự>
```

- Đổi mật khẩu Dashboard:

```powershell
.\cap-nhat.ps1 -DoiMatKhau
```

- Nếu script báo *có cap-nhat.ps1 mới*: tải lại script (lệnh `curl.exe` ở mục 1).

Sau mỗi lần khởi động, Safety **không bao giờ tự ở trạng thái Hoạt động**: ACTIVE chuyển về PAUSED, HALTED giữ nguyên, chế độ chạy về PAPER. Muốn mở lại phải bấm trên Dashboard.

## 4. Mở từ điện thoại / máy khác (HTTPS qua Tailscale Serve)

Cookie đăng nhập bắt buộc HTTPS khi mở từ máy khác. Dashboard vẫn chỉ mở ở `127.0.0.1`; Tailscale Serve cấp HTTPS, và chỉ máy trong mạng Tailscale của bạn vào được. Bot vàng đã dùng cổng HTTPS mặc định (443), nên bot crypto dùng **cổng 8443**:

1. Trên máy chạy Docker, mở PowerShell:

```powershell
tailscale serve --bg --https=8443 http://127.0.0.1:8090
```

2. Xem địa chỉ bằng lệnh dưới. Kết quả có dạng `https://<tên-máy>.<tailnet>.ts.net:8443`. Kiểm luôn rằng dòng của bot vàng (`:443` → `127.0.0.1:8080`) **vẫn còn**.

```powershell
tailscale serve status
```

3. Trong `.env`, sửa dòng sau (đủ `:8443`, không có `/` ở cuối):

```
CT_PUBLIC_URL=https://<tên-máy>.<tailnet>.ts.net:8443
```

4. Chạy `docker compose up -d`. Mở địa chỉ đó trên máy tính và trên điện thoại (điện thoại phải bật Tailscale).

- **Từ lúc này dùng địa chỉ đó ở mọi nơi, kể cả ngay trên máy chạy Docker.** App chỉ nhận đúng một địa chỉ, nên `http://localhost:8090` vẫn mở được trang nhưng không đăng nhập hay bấm HALT được. Tailscale hỏng thì dừng khẩn bằng `ct-break-glass` (mục 5).
- Không mở bằng địa chỉ IP: không có HTTPS thì không đăng nhập được.
- Backend từ chối khởi động nếu `CT_PUBLIC_URL` là `http://` mà không phải `localhost`.
- **Không** đổi cổng Dashboard sang `0.0.0.0`.

## 5. Dừng khẩn cấp

- **Trên Dashboard:** bấm **HALT — dừng khẩn** rồi xác nhận. Muốn mở lại phải nhập lại mật khẩu.
- **Khi web hỏng hoặc không đăng nhập được** (lệnh này chỉ dừng, không bao giờ mở lại):

```powershell
docker exec ct-backend ct-break-glass halt --reason web_hong
```

```powershell
docker exec ct-backend ct-break-glass status
```

## 6. Sao lưu và khôi phục

Sao lưu tự chạy mỗi 24 giờ và giữ 14 bản trong `CT_BACKUP_DIR`. Muốn sao lưu ngay:

```powershell
docker exec ct-backup /usr/local/bin/ct/backup.sh once
```

**Khôi phục** (khi mất volume DB, ổ hỏng...). Phải dừng backend trước; nếu backend còn chạy, lệnh khôi phục tự từ chối:

```powershell
docker compose stop backend
```

```powershell
docker compose run --rm backup restore latest
```

```powershell
docker compose up -d
```

- Muốn chọn bản cụ thể: thay `latest` bằng tên file, ví dụ `crypto_trading-20261217T030000Z.dump`.
- File hỏng (sai SHA-256, đọc không được) → bị từ chối, DB hiện tại không đổi.
- DB trước khi khôi phục được giữ ở `crypto_trading_truoc_khoi_phuc`. Khi đã chắc chắn, xóa bằng:

```powershell
docker exec ct-db psql -U ct -d postgres -c "DROP DATABASE crypto_trading_truoc_khoi_phuc"
```

- Lúc sao lưu, `pg_dump` in cảnh báo *circular foreign-key constraints*. Đây là cảnh báo bình thường của TimescaleDB, không phải lỗi.

## 7. Chạy song song bot vàng: cái gì tách riêng

| | Bot vàng | Bot crypto |
| --- | --- | --- |
| Project Docker | `gold_trading` | `crypto-trading` |
| Container | `gold_trading-*` | `ct-db`, `ct-backend`, `ct-backup`, `ct-frontend`; nhóm riêng `crypto-trading-canh`: `ct-canh-app` |
| Dashboard | `127.0.0.1:8080` | `127.0.0.1:8090` |
| HTTPS Tailscale | `:443` | `:8443` |
| Dữ liệu | volume `gold_trading_db_data`... | volume `crypto-trading_ct_db_data` |
| Bản sao lưu | `GT_BACKUP_DIR` | `CT_BACKUP_DIR` (đặt thư mục khác) |
| Biến môi trường | `GT_*` | `CT_*` |

Không chạy `docker compose down -v` ở thư mục bot crypto khi chưa chắc: lệnh đó xóa toàn bộ dữ liệu **của bot crypto** (bot vàng không bị đụng), và khi đó chỉ còn cách khôi phục từ bản sao lưu.

## 8. Lệnh thường dùng

| Việc | Lệnh |
| --- | --- |
| Xem trạng thái | `docker compose ps` |
| Xem log | `docker compose logs -f backend` |
| Kiểm kết nối Binance (giờ server, cặp BTC/ETH) | `docker exec ct-backend ct-gateway check` |
| Chạy lại nhật ký, so với dữ liệu gốc (chỉ đọc) | `docker exec ct-backend ct-replay` |
| Lúc nào có / không có nhận định thị trường, 72 giờ qua (chỉ đọc) | `docker exec ct-backend ct-views` |
| So mọi nến đã lưu với Binance (chỉ đọc, khoảng 10 giây) | `docker exec ct-backend ct-market verify --env MAINNET` |
| Gửi một tin thử tới Telegram của bạn (mục 10) | `docker exec ct-backend ct-telegram test` |
| Phần canh app có hỏi được app không (mục 11) | `docker exec ct-canh-app ct-watchdog --check` |
| Dừng (giữ dữ liệu) | `docker compose down` |
| Chạy lại đúng bản đang cài | `docker compose up -d` |
| Dọn image cũ sau nhiều lần cập nhật | `docker image prune -f` |

**Bản đang cài chưa có `ct-market verify`** (cài trước 28/12/2026): ba lệnh dưới chép riêng file đó vào container rồi chạy. App không bị cập nhật, không khởi động lại; lần cài sau file tự mất.

```powershell
curl.exe -fsSLO https://raw.githubusercontent.com/bmlh3107002/crypto-trading/develop/backend/src/crypto_trading/ingestion/candle_verify.py
docker cp candle_verify.py ct-backend:/tmp/candle_verify.py
docker exec ct-backend python /tmp/candle_verify.py --env MAINNET
```

Dòng cuối là `KẾT QUẢ`: **ĐẠT**, **KHÔNG ĐẠT** (có nến thiếu hoặc khác số, kèm giờ từng nến), hoặc **CHƯA KIỂM XONG** (lỗi mạng, chạy lại sau vài phút). Báo Binance cấm địa chỉ mạng (418) thì đừng chạy lại.

## 9. Kiểm Gate GĐ0 trên máy này

Trên máy Windows, bạn tự kiểm từng mục dưới đây rồi báo lại kết quả, nếu được thì kèm ảnh chụp:

1. [ ] Cài lần đầu bằng `cap-nhat.ps1` đạt; Dashboard `http://localhost:8090` đăng nhập được.
2. [ ] Bot vàng **vẫn chạy bình thường**: `http://localhost:8080` mở được, đăng nhập được, dữ liệu vẫn như trước.
3. [ ] Tailscale Serve: mở `https://<máy>.<tailnet>.ts.net:8443` trên **máy tính** và **điện thoại**, đăng nhập được; địa chỉ HTTPS của bot vàng vẫn chạy.
4. [ ] Kill switch trên web: bấm HALT → Safety về "Dừng khẩn"; bấm Mở lại → hỏi mật khẩu.
5. [ ] `docker exec ct-backend ct-break-glass halt --reason thu_gate` → Dashboard hiện HALT ngay.
6. [ ] Khởi động lại máy (hoặc Docker Desktop) → hệ thống tự chạy lại, Safety vẫn HALT. Docker Desktop phải bật **Start Docker Desktop when you sign in** (Settings → General), giống bot vàng.
7. [ ] Mở thư mục `CT_BACKUP_DIR` trong File Explorer, thấy file `crypto_trading-....dump` + `.sha256`. Diễn tập khôi phục (mục 6): sao lưu ngay → khôi phục khi backend **đang chạy** (phải bị từ chối) → dừng backend → khôi phục → chạy lại → đăng nhập được.
8. [ ] `docker exec ct-backend ct-gateway check` với TESTNET: các dòng **ĐẠT**.
9. [ ] (Khi có khóa MAINNET chỉ đọc + Futures, **không quyền rút**, **có giới hạn IP** theo IP máy này) đặt vào `.env` cùng `CT_BINANCE_ENV=MAINNET` → Dashboard "Kiểm quyền khóa: Đạt" → **đặt lại TESTNET** ngay sau đó. Khóa chỉ nằm trong `.env`; không dán vào chat.

## 10. Cảnh báo Telegram (tùy chọn)

Bot nhắn cho bạn khi bot dừng khẩn hoặc mở lại, mất dữ liệu giá, sao lưu lỗi, ổ đĩa gần đầy... và một tin tóm tắt lúc 7 giờ sáng. Bot **chỉ gửi**: nhắn gì cho nó cũng không điều khiển được hệ thống. Không cài thì mọi thứ khác vẫn chạy như thường.

> **Chỉ cài trên một máy.** Hai máy cùng giữ token thì tin của hai bên lẫn vào nhau, và bạn không biết tin nào của máy nào.
>
> **Token giống như mật khẩu của bot.** Chỉ dán vào `.env`. Không gửi cho ai, không dán vào chat, không chụp màn hình. Lỡ lộ thì nhắn `/revoke` cho @BotFather để đổi.

**Bước 1. Tạo bot.** Trong Telegram, mở [@BotFather](https://t.me/BotFather) (có dấu tích xanh), gửi `/newbot`. Đặt tên hiển thị tùy ý, rồi đặt tên tài khoản kết thúc bằng `bot`. BotFather trả lại token dạng `123456789:AAE...`. Dùng bot **mới**, không dùng chung với việc khác.

**Bước 2. Ghi token vào `.env`.** Mở `.env` bằng Notepad, thêm dòng này (chép nguyên token, không thêm dấu cách hay dấu nháy), rồi lưu:

```
CT_TELEGRAM_BOT_TOKEN=<token của bạn>
```

```powershell
docker compose up -d
```

**Bước 3. Lấy chat ID.** Chạy lệnh dưới. Nó hiện tên bot và một mã 6 số. Mở bot trong Telegram, bấm **Start**, gửi đúng mã đó. Lệnh sẽ in ra dòng `CT_TELEGRAM_CHAT_ID=...`.

```powershell
docker exec ct-backend ct-telegram chat-id
```

**Bước 4. Ghi dòng đó vào `.env`** rồi chạy lại lệnh dưới. Vài giây sau bạn nhận tin "🔔 ĐÃ BẬT CẢNH BÁO" (chỉ gửi một lần duy nhất).

```powershell
docker compose up -d
```

**Bước 5. Thử lại bất cứ lúc nào:**

```powershell
docker exec ct-backend ct-telegram test
```

- **Không nhận được tin?** Lệnh thử nói rõ vì sao: sai token, chưa bấm Start, sai chat ID, hoặc máy không vào được `api.telegram.org`.
- **Tắt cảnh báo:** xóa giá trị của hai dòng trên trong `.env`, chạy `docker compose up -d`.
- **7 giờ sáng không thấy tin tóm tắt** nghĩa là máy tắt, ngủ, mất mạng, hoặc bot đã dừng. App dừng thì có phần canh app báo (mục 11); máy mất điện, ngủ, mất mạng thì có dịch vụ bên ngoài báo (mục 12).
- Từ 23 giờ đến 7 giờ, tin thường không kêu chuông. Tin nặng (dừng khẩn, Binance cấm IP, khóa sai quyền, cơ sở dữ liệu lỗi, ổ đĩa sắp hết chỗ) luôn kêu. Muốn nghe được ban đêm thì cho phép chat này vượt chế độ Không làm phiền của điện thoại.

## 11. Canh app: app dừng thì nhắn Telegram

App tắt thì nó không tự báo được. Vì vậy có thêm một container nhỏ, `ct-canh-app`, nằm ở **nhóm riêng** `crypto-trading-canh`: tắt cả nhóm `crypto-trading` thì nó vẫn sống.

- Nó hỏi app mỗi 30 giây. App không trả lời **5 lần liền** (khoảng 2 đến 3 phút) thì nhắn "🚨 APP KHÔNG PHẢN HỒI", và **nhắc lại mỗi 15 phút** tới khi app chạy lại. App chạy lại thì nhắn "✅ APP ĐÃ CHẠY LẠI" kèm dừng bao lâu. Từ 23 giờ đến 7 giờ, tin đầu có chuông, các lần nhắc sau thì không.
- Dùng chung token và chat ID ở mục 10. Chưa cài Telegram thì nó chỉ ghi log.
- Trên Windows, `cap-nhat.ps1` tự bật phần này. Bật bằng tay (sau khi app đã chạy lần đầu, và sau mỗi lần đổi token hoặc chat ID):

```powershell
docker compose -f docker-compose.canh-app.yml up -d
```

Kiểm nó có hỏi được app và đã có token chưa (không gửi tin):

```powershell
docker exec ct-canh-app ct-watchdog --check
```

- **Muốn tắt app mà không bị nhắn:** tắt phần canh trước, `docker compose -f docker-compose.canh-app.yml down`.
- **Không tự báo được** khi máy tắt, ngủ, mất mạng, hoặc Docker Desktop tắt: lúc đó phần canh cũng tắt theo. Muốn biết cả những lúc này thì làm mục 12.

## 12. Báo khi máy mất điện (tùy chọn)

Máy đã tắt thì không gì trên máy báo được, nên phải nhờ một dịch vụ bên ngoài: healthchecks.io, gói miễn phí là đủ. Phần canh app gọi họ mỗi 5 phút; khoảng 15 phút không thấy gọi thì **họ** nhắn bạn. Họ chỉ thấy địa chỉ mạng của máy và giờ gọi, không thấy dữ liệu của bot.

1. Vào https://healthchecks.io, tạo tài khoản bằng email.
2. Tạo một mục (check), đặt tên **App không phản hồi**, **Period** 5 phút, **Grace Time** 10 phút.
3. Vào **Integrations**, chọn **Telegram**: mở bot HealthchecksBot của họ, gửi `/start`, bấm link nó trả về, chọn **Connect Telegram**. Bỏ qua bước này thì họ chỉ gửi email.
4. Chép địa chỉ dạng `https://hc-ping.com/...` của mục đó vào `.env` rồi lưu. Địa chỉ này là riêng của bạn, đừng gửi cho ai:

```
CT_HEARTBEAT_URL=<địa chỉ của bạn>
```

Nạp lại phần canh, rồi kiểm (phải thấy "Dịch vụ bên ngoài: đã nối."):

```powershell
docker compose -f docker-compose.canh-app.yml up -d
```

```powershell
docker exec ct-canh-app ct-watchdog --check
```

- **Máy ngủ cũng bị báo**, vì từ bên ngoài không phân biệt được ngủ với mất điện. Máy chạy bot thì nên tắt chế độ ngủ.
- **Muốn tắt máy mà không bị nhắn:** bấm **Pause** ở mục đó trên healthchecks.io. Máy chạy lại thì nó tự canh tiếp.
- **Chuyển máy:** mỗi máy một mục riêng, hoặc xóa giá trị dòng trên ở máy cũ. Hai máy dùng chung một địa chỉ thì một máy chết sẽ không ai báo.

## 13. Xem tài khoản của bạn trên Dashboard (tùy chọn)

Trang **Lệnh & vị thế**, phần **Tiền thật**, hiện số dư, vị thế và SL đang có trên sàn. Bot **chỉ xem**: không gửi, sửa hay đóng lệnh. Phần này dùng một khóa API **riêng**, không đổi `CT_BINANCE_ENV`.

> **Khóa giống như mật khẩu.** Chỉ dán vào `.env`. Không gửi cho ai, không dán vào chat, không chụp màn hình. Lỡ lộ thì xóa khóa trên Binance ngay.

**Bước 1. Tạo khóa.** Trên Binance, vào phần quản lý API, tạo khóa mới kiểu do hệ thống sinh:

| Quyền | Chọn |
| --- | --- |
| Đọc | **Bật** |
| Giới hạn IP | **Bật**, chỉ điền IP của mạng đang chạy bot |
| Futures, Spot, Margin | Tắt (đã thử thật: bot vẫn đọc được) |
| Rút tiền, chuyển tiền | **Tắt**. Bật thì bot không dùng khóa này |

Nhà mạng đổi IP thì khóa ngừng chạy: trang sẽ báo Binance từ chối khóa, bạn vào sửa IP của khóa.

**Bước 2. Điền vào `.env`** rồi lưu (`TESTNET` là tiền thử, `MAINNET` là tài khoản thật):

```
CT_ACCOUNT_ENV=MAINNET
CT_ACCOUNT_API_KEY=<khóa của bạn>
CT_ACCOUNT_API_SECRET=<khóa bí mật của bạn>
```

```powershell
docker compose up -d
```

**Bước 3. Kiểm.** Lệnh này in số dư, vị thế, SL bot đọc được, không in khóa. So từng số với app Binance:

```powershell
docker exec ct-backend ct-account check
```

**Thử bằng tiền thử trên máy Mac, không cần bật app:** đăng nhập [demo.binance.com](https://demo.binance.com), bấm biểu tượng tài khoản, vào **API Management**, chọn **Create API** ([hướng dẫn của Binance](https://www.binance.com/en-IN/support/faq/detail/ab78f9a1b8824cf0a106b4229c76496d)). Điền ba dòng trên vào `backend/.env.taikhoan` với `CT_ACCOUNT_ENV=TESTNET`, rồi trong thư mục `backend/`:

```bash
uv run --env-file .env.taikhoan ct-account check
```

Làm ở ba lúc: không có lệnh, có lệnh kèm SL, có lệnh không SL.

## 14. Bot tự đánh bằng tiền giả (tùy chọn)

Bot tự vào lệnh trên **sàn demo** của Binance. Không gửi được lệnh tiền thật. Cần `CT_BINANCE_ENV=TESTNET` (mặc định).

**Bước 1. Tạo khóa** ở [demo.binance.com](https://demo.binance.com): biểu tượng tài khoản → **API Management** → **Create API**. Đừng dùng khóa của tài khoản thật: bot thấy trùng thì từ chối.

**Bước 2. Điền vào `.env`** rồi lưu:

```
CT_DEMO_TRADE_API_KEY=<khóa demo>
CT_DEMO_TRADE_API_SECRET=<khóa bí mật demo>
```

```powershell
docker compose up -d
```

**Bước 3. Bật.** Mở trang **Lệnh & vị thế**, chọn **Tiền giả (bot)**, nhập năm số rồi lưu, bấm **Mở lại**. Khởi động lại app thì phải bấm Mở lại lần nữa.

- Tài khoản demo này chỉ để bot dùng. Bạn tự đặt lệnh trên đó thì bot ngừng vào lệnh mới.
- Chỉ **một máy** có hai dòng khóa này. Hai máy cùng chạy sẽ giành nhau một tài khoản.
- Muốn bỏ: xóa giá trị hai dòng rồi `docker compose up -d`. Đang giữ lệnh thì bấm **HALT** trước, đợi trang báo đã đóng.
