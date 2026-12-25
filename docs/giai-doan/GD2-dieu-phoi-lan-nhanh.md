# GĐ2 — Bộ điều phối sự kiện + làn nhanh

> Làm song song khi Gate GĐ0 và Gate GĐ1 còn chờ máy Windows (DEC-19). **Hai Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD2-ke-hoach.md`](../ke-hoach/GD2-ke-hoach.md).
> Chính sách chặn lệnh: [`../thiet-ke/01-chan-lenh-theo-tin.md`](../thiet-ke/01-chan-lenh-theo-tin.md) (DEC-16..18, DEC-20..23, DEC-93).

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-19 | Bắt đầu GĐ2 khi GĐ0, GĐ1 còn chờ chạy trên máy Windows (người dùng 2026-12-22: *"tối nay t dựng máy Windows, hãy đi tiếp phần sau"*). Gate GĐ2 chỉ đóng sau khi Gate GĐ0, GĐ1 đóng | Đã chốt |
| DEC-62 | Điều kiện 2 của Gate GĐ2: tính lần Mỹ công bố PCE + GDP lúc 20:30 giờ VN ngày 23/12/2026 trên **máy Mac**, thay cho máy Windows (người dùng 2026-12-23: *"Đồng ý, tính máy Mac"*). Lý do: máy Windows chưa dựng; tin mạnh kế tiếp là NFP 08/01/2027. Chỉ áp dụng cho lần này; các điều kiện khác của Gate không đổi | Đã chốt |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| FAST-01 | Chặn mở lệnh mới theo lịch kinh tế, nguồn lịch chết, bảo trì sàn, lịch gỡ cặp | `[x]` | `safety/entry_gate.py::EntryGate` (tính lại mỗi lần đọc, theo từng cặp); `/api/status` có `entry_blocks`, `allowed_symbols`; băng "Đang chặn mở lệnh mới" ở Tổng quan. `tests/test_entry_gate.py` |
| FAST-02 | Chặn khi giá sống mất / đóng băng, nến cũ hoặc thiếu | `[x]` | `EntryGate`: `PRICE_STALE` (mua/bán hoặc mark price quá 10 giây không có tin mới), `CANDLES_BAD` (bất kỳ khung nào không `HEALTHY`), theo từng cặp. Ngưỡng dùng lại của ING-04, ING-07 |
| FAST-03 | Chặn khi chênh lệch mua/bán giãn mạnh | `[x]` | DEC-27. `ingestion/spread_guard.py::SpreadGuard` trong `LivePrices`; lý do `SPREAD_WIDE`. `tests/test_spread_guard.py`, `test_entry_gate.py` |
| FAST-04 | ~~Chặn khi giá biến động mạnh bất thường~~ | **bỏ** | Người dùng bỏ ngày 2026-12-23 (DEC-53). Hai mã `VOLATILITY`, `VOLATILITY_UNKNOWN` chỉ còn trong nhật ký cũ |
| FAST-05 | Funding bất thường | `[x]` | DEC-25. Funding dự kiến lấy từ luồng mark price; lý do `FUNDING_HIGH`. `tests/test_entry_gate.py` |
| FAST-06 | Thông cáo chính sách tiền tệ Fed ngoài lịch | `[x]` | DEC-26. `entry_gate.py::policy_block`; lý do `FED_UNSCHEDULED`, `FED_NEWS_UNKNOWN`. `tests/test_entry_gate.py` |
| FAST-07 | Nhật ký chỉ-thêm các lần chặn / mở lại, để giải thích và kiểm lại sau | `[x]` | `safety/block_recorder.py` (luồng nền 2 giây, chỉ ghi khi đổi), bảng `entry_block_log`, `GET /api/blocks/history`, thẻ Lịch sử chặn. `tests/test_block_log.py` |
| ORC-01 | Nhật ký sự kiện suy ra từ dữ liệu đã lưu, theo lúc hệ thống biết; khóa chống trùng | `[x]` | [`02-nhat-ky-su-kien.md`](../thiet-ke/02-nhat-ky-su-kien.md). `orchestrator/scanner.py` (luồng nền 10 giây), `storage/event_log.py`, bảng `event_log`. `tests/test_event_log.py` |
| ORC-02 | Job bền vững: chống trùng, thử lại có giới hạn, quá hạn thì bỏ kết quả, khởi động lại không nhân đôi | `[x]` | [`03-job.md`](../thiet-ke/03-job.md). `orchestrator/jobs.py`, `storage/job_log.py`, bảng `job_log`. Chưa có bộ xử lý nào (GĐ3). `tests/test_jobs.py` |
| ORC-03 | Chạy lại nhật ký (replay) cho kết quả giống hệt | `[x]` | [`04-chay-lai-nhat-ky.md`](../thiet-ke/04-chay-lai-nhat-ky.md). Lệnh `ct-replay`. Gate còn phải chạy trên máy thật. `tests/test_replay.py` |
| DSH-03 | Trang trạng thái bộ điều phối | `[x]` | Trang "Bộ điều phối" (`#orchestrator`), `GET /api/orchestrator` (`api/orchestrator.py`). `tests/test_orchestrator_api.py`, `OrchestratorPage.test.tsx` |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 2-C01 | Quanh giờ ra tin | Chặn đúng khoảng `[đầu, cuối)` theo loại tin; loại lạ → tin mạnh | `[x]` `tests/test_entry_gate.py` |
| 2-C02 | Hai tin cùng giờ | Chặn tới khi khoảng dài nhất hết | `[x]` như trên (PCE + GDP 23/12/2026 thật) |
| 2-C03 | Chưa rõ giờ; ngày đổi giờ 23 / 25 tiếng | Chặn trọn ngày New York | `[x]` như trên |
| 2-C04 | Nguồn lịch chết | Chặn mọi cặp tới khi tải lại được | `[x]` như trên |
| 2-C05 | Sàn bảo trì, hoặc không hỏi được | Chặn mọi cặp | `[x]` như trên |
| 2-C06 | Cặp có lịch gỡ / ngừng giao dịch / không đọc được bộ lọc | Chặn đúng cặp đó, cặp kia vẫn mở | `[x]` như trên |
| 2-C07 | Lỗi khi đang xét (DB…) | Chặn (`GATE_ERROR`); Dashboard vẫn xem được Safety | `[x]` như trên |
| 2-C08 | WebSocket đứt, đứng, tin vẫn tới nhưng giờ cũ | Quá 10 giây → chặn đúng cặp đó, có tin mới thì tự mở | `[x]` như trên |
| 2-C09 | Nến chưa có, trễ, thiếu ở bất kỳ khung nào | Chặn đúng cặp đó | `[x]` như trên |
| 2-C10 | Backend tắt giữa lúc đang chặn | Nhật ký ghi "không rõ hết lúc nào", không bịa giờ | `[x]` `tests/test_block_log.py` |
| 2-C11 | DB lỗi lúc ghi nhật ký | Giữ lại, ghi sau với đúng giờ đã thấy, không nhân đôi | `[x]` như trên; ngắt mạng thật 25 giây |
| 2-C12 | Mất mạng tới DB (truy vấn treo) | Thành lỗi sau vài giây → chặn; câu trả lời mất hơn 5 giây thì bỏ | `[x]` `tests/test_entry_gate.py`, `test_db_postgres.py`; ngắt mạng thật: chặn sau 7 giây |
| 2-C13 | Giá chạy mạnh, cả lên lẫn xuống | Chặn đúng cặp đó từ đúng ngưỡng, không chờ nến đóng; mở sau 30 phút yên; đợt mới thì tính lại | **bỏ** (DEC-53). Nay: **không** chặn, `test_strong_move_no_longer_blocks` |
| 2-C14 | Khởi động lại ngay sau đợt giá mạnh | Vẫn chặn tới đúng giờ cũ | **bỏ** (DEC-53) |
| 2-C15 | Nến 5 phút thiếu, hỏng, hoặc quá 60 giây không đọc được | "Chưa biết" → chặn, không coi là yên | **bỏ** (DEC-53): không còn đọc nến 5 phút |
| 2-C16 | Funding dự kiến chạm ngưỡng, dương hoặc âm | Chặn đúng cặp đó | `[x]` `tests/test_entry_gate.py` |
| 2-C17 | Fed ra thông cáo chính sách ngoài lịch, kể cả nhiều bài hoặc bài không ghi giờ | Chặn mọi cặp 60 phút từ giờ đăng (không ghi giờ: từ lúc nhận); đúng lịch hoặc phát biểu thì không | `[x]` như trên |
| 2-C18 | Không đọc được tin Fed quá 1 giờ | "Chưa biết" → chặn mọi cặp; thông cáo đã biết vẫn chặn đủ giờ | `[x]` như trên |
| 2-C19 | Quét lại, khởi động lại, quét dày hay thưa | Nhật ký giống hệt, không sự kiện trùng | `[x]` `tests/test_event_log.py` |
| 2-C20 | Dữ liệu có lúc biết ở tương lai | Chỉ thành sự kiện khi tới giờ | `[x]` như trên |
| 2-C21 | Nạp lịch sử lần đầu / nạp bù sau khi backend tắt | Lịch sử không thành sự kiện; phần nạp bù thì có, theo lúc nhận thật | `[x]` như trên |
| 2-C22 | Dòng commit chậm; giờ máy từng chạy nhanh rồi chỉnh lại | Không bỏ sót | `[x]` như trên |
| 2-C23 | Sàn sửa nến / số đã lưu | Sự kiện mới cho phiên bản mới | `[x]` như trên |
| 2-C24 | DB lỗi giữa lúc ghi nhật ký sự kiện | Không ghi dở, nhịp sau ghi đủ; log không lộ nội dung lỗi | `[x]` như trên |
| 2-C25 | Khởi động lại, hoặc hai bộ chạy cùng lúc | Mỗi job chỉ có một kết quả | `[x]` `tests/test_jobs.py` |
| 2-C26 | Bộ xử lý lỗi | Thử lại có chờ, hết lượt thì `DEAD`; không cản job khác | `[x]` như trên |
| 2-C27 | Bộ xử lý quá hạn / treo | Bỏ kết quả trễ, không chạy chồng, loại job khác vẫn chạy | `[x]` như trên |
| 2-C28 | Backend bị giết giữa lúc chạy; job cứ làm sập backend | Tính là một lần hỏng rồi thử lại; hết lượt thì bỏ | `[x]` như trên; `kill -9` thật |
| 2-C29 | DB lỗi trước khi lưu kết quả | Chạy lại sau, không nhân đôi, log không lộ nội dung lỗi | `[x]` như trên |
| 2-C30 | Kết quả không dùng được (không phải dict, NaN, quá lớn) | Tính là hỏng, không lưu | `[x]` như trên |
| 2-C31 | Nạp bù nhiều nến; sàn sửa nến cũ | Chỉ chạy cho sự kiện biết sau cùng của mỗi chủ thể | `[x]` như trên |
| 2-C32 | Chạy lại nhật ký không bị đụng tới | Giống hệt, kể cả khi backend đang ghi thêm | `[x]` `tests/test_replay.py` |
| 2-C33 | Nhật ký hoặc kết quả job bị sửa, thiếu, thừa, trùng | Báo `KHÔNG ĐẠT` và nêu chỗ sai | `[x]` như trên |
| 2-C34 | Bộ xử lý cho kết quả không lặp lại được | Báo `KHÔNG ĐẠT` | `[x]` như trên |
| 2-C35 | Nhật ký trống, DB lỗi | Mã thoát 2, không bao giờ nói ĐẠT | `[x]` như trên |
| 2-C36 | Bộ quét chưa chạy, đứng quá 5 phút, hoặc không tải được trang | Không bao giờ hiện màu tốt | `[x]` `tests/test_orchestrator_api.py`, `OrchestratorPage.test.tsx` |
| 2-C37 | Loại việc bị treo; việc bị bỏ hẳn; vòng chạy lỗi | Hiện rõ, chỉ mã lỗi ngắn, không lộ thông điệp | `[x]` như trên |
| 2-C38 | Chênh lệch giãn kéo dài; cú giãn 1–2 giây | Giãn kéo dài: chặn đúng cặp đó, mở sau 60 giây yên. Cú ngắn: không bật / tắt cổng | `[x]` `tests/test_spread_guard.py`, `test_entry_gate.py` |
| 2-C39 | Mất giá giữa lúc đang giữ chặn vì giãn; tin giá đã cũ | Đếm lại 60 giây từ khi có giá; giá cũ không được tính | `[x]` như trên, `test_live.py` |
| 2-C40 | Fed công bố lãi suất rồi họp báo 30 phút sau; họp báo bị gỡ khỏi lịch; họp báo chưa có giờ | Chặn liền từ 15 phút trước thông cáo tới 60 phút sau khi họp báo bắt đầu; không chặn; chặn trọn ngày New York | `[x]` DEC-93. `test_entry_gate.py`, `test_event.py`, `test_daily.py` |

## Gate GĐ2

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật: qua ít nhất một lần công bố tin mạnh thật, chặn và mở lại đúng giờ. **ĐẠT tối 23/12/2026 trên máy Mac (DEC-62).**
3. Replay nhật ký thật cho kết quả giống hệt, không nhân đôi.
4. Gate GĐ0, GĐ1 đã đóng.
5. Người dùng xác nhận.

## Nhật ký

### 2026-12-25 — FAST-01: họp báo Fed chặn tới 60 phút (DEC-93)

- Người dùng: *"Duyệt 60 phút"*. Lý do và số đo: [01](../thiet-ke/01-chan-lenh-theo-tin.md) mục "Đo lại trên giá thật".
- **Code:** `entry_gate.py::PRESS_AFTER`, chỉ cho `FOMC_PRESS_CONFERENCE`. Tin nhắc trên Telegram, trang Thị trường và thẻ Tính lệnh dùng chung hàm này nên tự đổi theo. Phân tích sự kiện lên `event-2`; nhật ký `event-1` giữ nguyên và `ct-replay` bỏ qua.
- **Sau khi cài:** phần Sự kiện trên trang Thị trường chờ tới đầu giờ kế tiếp mới có kết quả `event-2`. Cổng chặn không phụ thuộc phần này nên đổi ngay.
- Chưa cài lên máy Windows (DEC-92). Lần họp Fed kế tiếp có trong lịch: 27/01/2027.

### 2026-12-23 — Kết quả lần ra tin PCE + GDP 20:30: ĐẠT (điều kiện 2 của Gate, DEC-62)

Giờ Việt Nam, từ `entry_block_log` trên máy Mac:

| Tin | Bắt đầu chặn | Mong đợi | Mở lại | Mong đợi |
| --- | --- | --- | --- | --- |
| PCE (tin mạnh) | 20:15:00,86 | 20:15:00 | 20:45:01,15 | 20:45:00 |
| GDP (tin vừa) | 20:25:01,53 | 20:25:00 | 20:40:00,82 | 20:40:00 |

- **Trễ nhiều nhất 1,53 giây**, trong mức 10 giây đã viết trước; vòng ghi nhật ký chạy mỗi 2 giây. Chặn mọi cặp. GDP hết chặn lúc 20:40 nhưng cổng vẫn đóng tới 20:45 vì còn PCE.
- **Không có gì làm hỏng lần kiểm:** từ 20:14 tới 20:46 máy không ngủ, không có dòng `START` hay `GATE_ERROR`; lịch không bị dời. Ngoài hai tin này không có lý do chặn nào khác.
- **`ct-replay` chạy sau đó: ĐẠT** (537 sự kiện, 211 job tính lại). Cũng trên máy Mac; DEC-62 chỉ nói điều kiện 2 nên điều kiện 3 **chưa** đánh dấu xong.
- **Chưa kiểm được:** từ chối một lệnh thật giữa lúc chặn, vì chưa có chiến lược nào nên không có đề xuất lệnh. Mới một lần ra tin.
- **Chênh lệch mua/bán (DEC-27), 20:15–21:15, đủ 61 phút, sàn thật:** trung vị vẫn như ngày thường (BTC 0,021 và ETH 0,066 phần vạn), mẫu rộng nhất 0,43 (BTC, 20:32) và 0,53 (ETH, 20:30), chưa tới ngưỡng 1 phần vạn (0,01 %) nên cổng không chặn, đúng. Giá BTC giảm khoảng 0,9 % trong 3 phút đầu. Không có gì trái với ngưỡng, nhưng cũng **chưa thử được** ngưỡng vì chênh lệch không giãn thật; giữ nguyên.
- **Gate GĐ2 vẫn mở:** còn chờ Gate GĐ0, GĐ1 và người dùng xác nhận.

### 2026-12-23 — Chọn lần ra tin cho Gate (DEC-62), viết trước khi có kết quả

- **Phải thấy trong `entry_block_log`** (giờ VN): `CALENDAR_HIGH` cho `PCE` bắt đầu 20:15 và hết 20:45, lệch không quá 10 giây; khoảng chặn áp cho mọi cặp.
- **Không tính là đạt** nếu từ 20:14 tới 20:46 máy ngủ, backend khởi động lại (dòng `START`) hoặc có `GATE_ERROR`. Khi đó chờ lần ra tin sau.
- **Trước giờ ra tin:** lịch đang có PCE và GDP lúc 20:30, chưa bị dời. Nhật ký chưa từng có lần chặn theo tin mạnh nào.

### 2026-12-23 — Bỏ FAST-04: giá chạy mạnh không còn chặn lệnh (DEC-53)

- **Người dùng quyết**, chấp nhận rủi ro. Mất gì, còn gì: [`../thiet-ke/01-chan-lenh-theo-tin.md`](../thiet-ke/01-chan-lenh-theo-tin.md).
- **Gỡ hẳn** luồng đọc nến 5 phút và hai lý do chặn, không để công tắc tắt: code không chạy thì không ai kiểm. Muốn có lại thì lấy từ git (`3b289a5`).
- **Nhật ký cũ** giữ nguyên (chỉ-thêm); lịch sử chặn trên trang vẫn đọc được, ghi rõ là luật cũ.
- **Test:** thêm test giá chạy 5 % trong một phút mà cổng vẫn mở, và test khóa đúng danh sách lý do chặn.
- **Kiểm:** `ct-backtest` chạy lại trên cùng dữ liệu vẫn ra đúng 538 lệnh và kết luận đã công bố của v1; `ct-replay` ĐẠT (163 job).
- **Đột biến:** 25/25. Lần đầu 2 sống: bỏ khởi động luồng giá hoặc luồng ghi nhật ký chặn mà không test nào trong nhóm đã chọn báo → `test_app_startup.py` nay khóa đủ danh sách luồng lúc chạy và lúc tắt.

### 2026-12-22 — Mở GĐ2; FAST-01: cổng mở lệnh mới

- **Nguồn:** ý tưởng và bảng xếp loại từ `gold_trading@72b7dd2` `ingestion/event_importance.py`, `risk/fast_lane.py`, thiết kế 17, 26; code viết lại. Người dùng chốt DEC-20..23.
- **Cách làm:** không lưu lệnh chặn mà tính lại từ lịch và trạng thái nguồn mỗi lần đọc → tin dời giờ thì khoảng chặn dời theo, hết nguyên nhân thì tự mở. Công tắc Safety không đổi.
- **`PAIR_UNUSABLE`:** áp quy tắc đã có ở ING-06 (bộ lọc không `HEALTHY` thì không đặt lệnh). Xét cả sàn đặt lệnh lẫn sàn thật.
- **Lỗi tìm được khi test:** cổng lỗi làm `/api/status` trả 503, mất luôn trạng thái Safety trên Dashboard → đổi thành lý do chặn `GATE_ERROR`.
- **Đột biến:** 33/33 (lần đầu 2 sống: log lộ thông điệp lỗi, nguồn khỏe mà chưa có dòng trạng thái → thêm test).
- **Đã xem:** Docker dev dựng lại, không cảnh báo trong log. Băng chặn xem trên bản chạy thử với một tin CPI giả lập, cả khổ điện thoại.
- **Giới hạn:**
  - Chưa có code gửi lệnh (GĐ9); cổng mới chỉ trả lời "được / không". Chưa lưu lịch sử chặn (FAST-07).
  - Mỗi lần khởi động bị chặn vài giây cho tới khi các nguồn tải xong.
  - Bảng BLS chép tay còn dưới 45 ngày (khoảng giữa 11/2027) → CPI, NFP thành "chưa biết" → **chặn mọi lệnh** tới khi chép bảng mới.
  - Số phút chưa hiệu chỉnh trên giá crypto (GĐ6).
- Kết quả: backend 1101 passed, gateway 107, frontend 83 + build, ruff sạch.

### 2026-12-22 — FAST-02, FAST-07: giá sống, nến, nhật ký chặn

- **Lỗi tìm được khi ngắt mạng thật (25 giây):** truy vấn DB treo tới khi mạng về thay vì báo lỗi → cổng không trả lời được, và nhật ký không ghi gì. **Sửa:** `PG_TIMEOUTS` cho kết nối DB (`tcp_user_timeout` 5 giây, `connect_timeout` 3 giây, keepalive) và `MAX_EVAL` 5 giây trong cổng. Ngắt lại: chặn sau 7 giây, ghi bù đúng giờ, tự mở 4 giây sau khi nối mạng.
- **Nhật ký chỉ để xem lại:** cổng không đọc từ đó; luồng ghi chết thì việc chặn không đổi. Mỗi lần khởi động có dòng `START`.
- **Khởi động (Docker dev):** bị chặn 7 giây rồi tự mở khi mọi nguồn tải xong.
- **Đột biến:** 36/36.
- **Giới hạn:**
  - Lần chặn ngắn hơn 2 giây có thể không được ghi.
  - Khi DB mất, lý do hiện ra là `GATE_ERROR`, không nêu được các lý do khác cùng lúc.
  - Sàn thiếu hẳn một cây nến trong 2 năm lịch sử thì cặp đó bị chặn tới khi xử lý tay (hiện không thiếu cây nào).
  - Giá đứng yên nhưng sàn vẫn gửi tin với giờ mới thì không coi là đóng băng.
- Kết quả: backend 1134 passed, gateway 107, frontend 85 + build, ruff sạch.

### 2026-12-22 — Đo biến động giá và funding để chọn ngưỡng (người dùng đã chốt cùng ngày: DEC-24, DEC-25)

**Dữ liệu:** nến 5 phút công khai MAINNET 730 ngày (210.240 nến mỗi cặp, không thiếu cây nào; tải vào thư mục tạm, không ghi DB) và 2.190 kỳ funding mỗi cặp trong `market_metrics`.

**Cách đo giá:** biên độ 15 phút = giá cao nhất / thấp nhất của 3 nến 5 phút đã đóng. Một "đợt" mới tính khi đã yên hơn 1 giờ. "Chạm 1 %" = trong 1 giờ kế tiếp giá đi ít nhất 1 % theo một trong hai chiều.

| Ngưỡng biên độ 15 phút | Số đợt/tháng | Thời gian bị chặn (giữ 30 phút) | Chạm 1 % trong 1 giờ kế tiếp |
| --- | --- | --- | --- |
| BTC, lúc bất kỳ | – | – | 10,5 % |
| BTC ≥ 1 % | 41,1 | 6,39 % | 41 % |
| **BTC ≥ 1,5 %** | 17,0 | 2,08 % | 62 % |
| BTC ≥ 2 % | 6,9 | 0,78 % | 72 % |
| BTC ≥ 5 lần trung vị 24 giờ | 20,0 | 2,30 % | 37 % |
| ETH, lúc bất kỳ | – | – | 23,2 % |
| ETH ≥ 1,5 % | 44,3 | 5,98 % | 63 % |
| **ETH ≥ 2 %** | 22,7 | 2,68 % | 79 % |
| ETH ≥ 3 % | 7,2 | 0,74 % | 92 % |
| ETH ≥ 5 lần trung vị 24 giờ | 24,5 | 2,64 % | 57 % |

- Thời gian giữ chặn: biên độ 15 phút kế tiếp (trung vị, tính từ đầu đợt) giảm từ 0,96 % xuống 0,68 % sau 30 phút và 0,63 % sau 60 phút (BTC ≥ 1,5 %); ETH ≥ 2 %: 1,24 → 0,89 → 0,77 %. Sau 30 phút vẫn chưa về mức thường (trung vị 0,24 % và 0,37 %). Giữ 60 phút thì bị chặn 3,36 % / 4,34 % thời gian.
- **Đề xuất FAST-04:** BTC ≥ 1,5 %, ETH ≥ 2 %, giữ tới khi 30 phút liền không còn vượt ngưỡng.
- **Funding đã chốt (trị tuyệt đối mỗi kỳ 8 giờ):** BTC trung vị 0,0047 %, lớn nhất 0,0152 %; ETH trung vị 0,0046 %, p99 0,0121 %, lớn nhất 0,0365 %. Các giá trị lớn đều âm (bên bán trả). Từ 0,03 % trở lên: BTC 0 kỳ, ETH 1 kỳ.
- **Đề xuất funding:** chặn cặp khi funding dự kiến ≥ 0,03 % mỗi kỳ, bất kể dấu (cổng chưa biết chiều lệnh). Với x30, 0,03 % giá trị lệnh = 0,9 % ký quỹ.

**Giới hạn:** ngưỡng chọn trên chính dữ liệu đã xem, chưa kiểm trên dữ liệu mới; chỉ cho thấy lúc nào giá dễ chạy mạnh, **không** chứng minh chặn thì lời hơn (kiểm ở GĐ6). Funding đo là số đã chốt, không phải số dự kiến giữa kỳ. Nến 5 phút không thấy cú giật dưới 5 phút cho tới khi nến đóng.

### 2026-12-22 — FAST-04, FAST-05: chặn khi giá chạy mạnh, funding cao

- **Đối chiếu với phép đo:** chạy chính hàm `last_burst` trên 2 năm nến 5 phút: BTC 409 đợt, chặn 2,08 % thời gian; ETH 544 đợt, 2,68 %. Trùng số đã đo khi chọn ngưỡng.
- **Có tính nến đang chạy** (chỉ để chặn, không lưu, không đưa vào phân tích): phát hiện trong khoảng 15 giây thay vì tới 5 phút. Biên độ của nến đang chạy chỉ tăng tới giá trị lúc đóng nên không sinh thêm đợt, chỉ chặn sớm hơn → thời gian bị chặn thật nhỉnh hơn số đo.
- **Mặc định an toàn (thêm khi code):** quá 60 giây không đọc được nến 5 phút → `VOLATILITY_UNKNOWN`, chặn.
- **Lỗi tìm được khi chạy Docker thật:** giờ máy có phần lẻ micro giây làm mọi lần đọc bị từ chối → chặn mãi vì "chưa biết". Test cũ chỉ dùng giờ tròn. Sửa bằng `floor_epoch_ms`, test đổi sang giờ lẻ.
- **Đột biến:** 45/45 (lần đầu 2 sống: chưa kiểm luồng nền bật / tắt cùng app → thêm test).
- **Đã xem:** Docker dev với ngưỡng thật: khởi động bị chặn 2 giây rồi mở. Băng chặn xem trên bản thử hạ ngưỡng thấp, dữ liệu sàn thật, cả khổ điện thoại.
- **Giới hạn:**
  - Cú giật ngắn hơn khoảng 15 giây có thể được thấy muộn chừng đó.
  - Funding dao động sát 0,03 % có thể chặn / mở nhiều lần, làm dài nhật ký chặn.
  - Ngưỡng funding tính theo **mỗi kỳ**; hai cặp hiện 8 giờ một kỳ. Sàn rút ngắn kỳ thì chi phí mỗi ngày cao hơn mà ngưỡng không tự đổi.
- Kết quả: backend 1174 passed, gateway 107, frontend 85 + build, ruff sạch.

### 2026-12-22 — FAST-06: thông cáo chính sách của Fed ngoài lịch

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `risk/fast_lane.py::decide_news`; code viết lại. Khác: giữ 60 phút từ **giờ đăng** (người dùng chốt, DEC-26), bot vàng 15 phút từ lúc nhận; khớp lịch trong 5 phút, bot vàng 60 phút.
- **"Ngoài lịch"** = bài trong mục thông cáo, giờ đăng lệch quá 5 phút so với mọi sự kiện Fed có giờ trên lịch. **Không lọc theo tiêu đề** (đoán sai có thể sót tin khẩn) → cả biên bản họp lãi suất chiết khấu, thông báo lịch họp cũng chặn. Tin thật 7/2026–12/2026: 6 bài như vậy, khoảng 1 lần mỗi tháng.
- **Mặc định an toàn (thêm khi code):** không đọc được tin Fed quá 1 giờ (`NEWS_STALE` của ING-11) → `FED_NEWS_UNKNOWN`, chặn mọi cặp.
- **Đột biến:** 24/24.
- **Đã xem:** Docker dev đọc tin Fed thật, bị chặn 2 giây lúc khởi động rồi mở, không chặn nhầm bài cũ. Băng chặn xem trên bản thử với một bài giả lập, cả khổ điện thoại.
- **Giới hạn:**
  - Tin Fed đọc mỗi 10 phút → biết muộn tối đa chừng đó; khi nguồn trục trặc có thể tới 1 giờ, lúc đó phần chặn còn lại rất ngắn.
  - Fed ghi giờ đăng sớm hơn giờ ra thật thì khoảng chặn ngắn đi tương ứng.
  - 60 phút là phán đoán, chưa có số đo (GĐ6).
- **Môi trường test:** `ct-test-db` còn 33 DB sót từ các lần test bị ngắt, chiếm hết 16 worker TimescaleDB → test khôi phục sao lưu hỏng ở đó; chạy trên DB tạm sạch thì đạt 21/21.
- Kết quả: backend 1190 passed (nhóm sao lưu chạy trên DB tạm sạch), frontend 85 + build, ruff sạch.

### 2026-12-22 — ORC-01: nhật ký sự kiện

- **Nguồn:** `gold_trading@72b7dd2` `orchestrator/model.py`, `scanner.py` (khóa băm, thứ tự nhân quả, chồng lấn khi quét); code viết lại. Khác: lịch sử nạp lần đầu không thành sự kiện; chồng lấn 1 ngày thay vì 15 phút; mốc không vượt giờ hiện tại.
- **Đột biến:** 36/37. Lần đầu 7 sống, 6 do test hổng (đã thêm test, đáng kể nhất: sự kiện cũ bị trả về như mới). Còn 1: bỏ xếp theo byte khi đọc. DB test hiện tại cho cùng thứ tự nên không phân biệt được; giữ vì DB khác ngôn ngữ có thể xếp khác.
- **Docker thật:** migration 0008 chạy trên dữ liệu đang có; 137 sự kiện, khớp đúng số dòng từng bảng gốc (13 nến, 30 số, 59 lịch, 30 tin Fed, 1 trạng thái sàn, 4 bộ lọc). Khởi động lại không sinh trùng.
- Không đổi API, không đổi giao diện.
- Kết quả: backend 1221 passed, ruff sạch.

### 2026-12-22 — ORC-02: job chạy theo sự kiện

- **Nguồn:** `gold_trading@72b7dd2` `orchestrator/dispatcher.py` (thử lại, hạn giờ, chỉ chạy cái mới nhất); code viết lại. Khác: việc đang chờ được tính lại từ DB mỗi nhịp thay vì giữ trong RAM; job quá hạn không treo cả vòng; kết quả nằm cùng dòng `SUCCEEDED`; loại job chưa có bộ xử lý thì không tạo dòng nào.
- **Đột biến:** 49/50, cái còn lại (dừng app mà vẫn nhận job mới) đã thêm test.
- **Giết tiến trình thật** (`kill -9`) trên bản sao nhật ký thật 137 sự kiện, bộ xử lý giả gây lỗi, treo và tự giết ngẫu nhiên: 7 lần bị giết, 17 lần lỗi, 4 lần quá hạn → đủ 137 kết quả, không trùng, không lẫn sự kiện.
- **Docker thật:** migration 0009 chạy trên dữ liệu đang có, không cảnh báo; `job_log` trống đúng như thiết kế.
- Không đổi API, không đổi giao diện.
- Kết quả: backend 1267 passed, ruff sạch.

### 2026-12-22 — ORC-03: chạy lại nhật ký

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `orchestrator/replay.py`; code viết lại. Khác: suy ra từ đầu một lần thay vì giả lập từng nhịp quét; job bất kỳ được tính lại qua danh sách bộ xử lý chung; kết nối bị DB cấm ghi.
- **Đột biến:** 30/30 (lần đầu 5 sống, đều do test hổng → thêm test).
- **Docker thật:** `ct-replay` báo ĐẠT, 137 sự kiện, 0 job, 0,4 giây. Các sự kiện này đều do một lần quét đầu tiên ghi, nên chưa chứng minh cho nhiều ngày chạy; Gate phải chạy lại lệnh trên máy thật.
- Không đổi API, không đổi giao diện, không đổi schema.
- Kết quả: backend 1294 passed, ruff sạch.

### 2026-12-22 — DSH-03: trang trạng thái bộ điều phối

- **Hiện:** bộ quét còn chạy không, loại việc nào bị treo, việc đang chờ (và chờ từ lúc nào), việc bị bỏ hẳn trong 7 ngày, 20 việc và 20 sự kiện gần nhất, số sự kiện 24 giờ. Chỉ xem, không có nút điều khiển. Không đưa kết quả job ra API.
- **Đột biến (API):** 23/23 (lần đầu 3 sống → thêm test).
- **Đã xem:** bản thử với bộ xử lý giả (xong, hỏng, treo) trên bản sao nhật ký thật, cả khổ điện thoại, không tràn ngang.
- **Giới hạn:** việc hỏng đang chờ giờ thử lại không tính vào "đang chờ" mà hiện ở "Việc gần đây". Việc quá 2 ngày bị bỏ thì biến khỏi "đang chờ", không có dòng nào ghi lại.
- Kết quả: backend 1303 passed, frontend 91 + build, ruff sạch.

### 2026-12-22 — FAST-03: đo chênh lệch lần đầu (chưa đủ để chốt ngưỡng)

- **Dữ liệu:** `spread_minutes`, sàn thật, 11:12–14:58 giờ Việt Nam, 186 phút (BTC) và 187 phút (ETH) trong 227 phút (thiếu các lúc dựng lại Docker). Không có lần ra tin hay giá chạy mạnh nào.

| Phần vạn của giá | BTC | ETH |
| --- | --- | --- |
| Bình thường (trung vị) | 0,022 | 0,068 |
| Trung vị của phút rộng nhất | 0,022 | 0,069 |
| Mẫu rộng nhất | 1,98 | 3,43 |
| Số phút có mẫu ≥ 1 | 1 | 3 |

- **Nhận xét:** bình thường chênh lệch bằng đúng một bước giá. Các lần giãn chỉ kéo dài cỡ 1–2 mẫu (khoảng 1 giây), chưa có phút nào giãn kéo dài. Chặn theo từng mẫu sẽ bật / tắt liên tục → nên xét trung vị của vài giây.
- **Chưa đề xuất chốt:** ngưỡng cần số đo lúc thị trường xấu, mà mẫu này không có.
- **Nguồn lịch sử tìm được** (sửa nhận định ở GĐ1 rằng chưa thấy nguồn nào): `data.binance.vision`, `futures/um/daily/bookTicker`, 320 file mỗi cặp, 16/05/2023 → 30/03/2024, khoảng 50–390 MB mỗi file. Mới xem danh mục, chưa tải. Dữ liệu cũ hơn 2 năm, chỉ dùng để tham khảo mức giãn lúc có tin.

### 2026-12-22 — FAST-03: đo trên lịch sử giá mua / bán, đề xuất ngưỡng (CHƯA chốt, chưa code)

- **Dữ liệu:** `data.binance.vision` `bookTicker`, 6 ngày × 2 cặp: 17/08/2023 và 05/03/2024 (sập), 11/01 và 13/02/2024 (CPI), 20/03/2024 (Fed), 30/03/2024 (cuối tuần). 12 file đúng checksum, đã xóa sau khi rút gọn thành báo giá cuối mỗi 0,5 giây. Mọi mẫu khớp nến 1 phút của sàn (lệch nhiều nhất 0,2 phần vạn), đủ 24 giờ.
- **Lỗi đã sửa khi đo:** hai file 13/02/2024 không xếp theo giờ, bản đọc đầu bỏ mất phần lớn mẫu; đã xếp lại theo `update_id` và đo lại từ đầu.
- **Cách đo:** trung vị 10 giây của chênh lệch. "Cổng khác" là mô phỏng gần đúng FAST-04 (biên độ 15 phút, giữ 30 phút) và khoảng ra tin CPI / Fed.

| Cộng 6 ngày, giữ 60 giây | BTC: đợt / phút chặn / phút chặn thêm ngoài cổng khác | ETH |
| --- | --- | --- |
| ≥ 0,5 phần vạn | 20 / 37,7 / 2,5 | 33 / 56,3 / 14,5 |
| **≥ 1 phần vạn (0,01 %)** | 8 / 16,9 / 0,2 | 19 / 30,5 / 8,3 |
| ≥ 1,5 phần vạn | 6 / 12,1 / 0,0 | 7 / 13,4 / 1,0 |
| ≥ 2 phần vạn | 5 / 7,9 / 0,0 | 4 / 8,6 / 0,0 |

- **Trung vị 10 giây cao nhất:** 7,9 (BTC) và 8,3 (ETH) phần vạn, ngày 17/08/2023; ngày cuối tuần 0,01 và 0,06. Mẫu đơn lẻ có lúc tới 58 và 73.
- **Không giữ thêm:** ở ngưỡng 1, BTC bật / tắt 25 lần và ETH 53 lần; giữ 60 giây còn 8 và 19.
- **Đề xuất:** trung vị 10 giây ≥ **0,01 %**, mở lại sau **60 giây** liền không vượt. Ở mức 2 phần vạn (nghiêng về lúc trước) cổng này không chặn thêm được gì so với các cổng đã có.
- **Giới hạn:** 6 ngày chọn sẵn, cũ hơn 2 năm, chưa có số đo sống lúc ra tin. Cổng không bắt được cú giãn 1–2 giây → lúc gửi lệnh (GĐ9) cần xét thêm chênh lệch tức thời.

### 2026-12-22 — FAST-03: chặn khi chênh lệch giãn (DEC-27)

- **Người dùng chốt:** trung vị 10 giây ≥ 0,01 %, giữ 60 giây, cho cả BTC và ETH.
- **Code:** `SpreadGuard` nằm trong `LivePrices`, chỉ nhận giá còn mới. Mất giá giữa lúc giữ chặn → đếm lại từ đầu.
- **Đối chiếu:** chạy code trên 6 ngày lịch sử: BTC 8 đợt / 16,9 phút, ETH 20 đợt / 30,3 phút (lúc đo là 19 đợt / 30,5 phút; chênh do mốc hết 60 giây, giữ 60,5 giây thì ra đúng 19).
- **Kiểm tra:** 1316 test backend, 91 frontend; đột biến 20/20 (một kiểu lọt ban đầu, đã thêm test). Docker dev đã dựng lại. Băng chặn xem trên bản chạy thử hạ ngưỡng, cả 375 px.
- **Giới hạn:** cú giãn 1–2 giây không bị bắt (để GĐ9 xét lúc gửi lệnh). Khởi động lại thì quên đợt đang giữ, tối đa 60 giây.
- **Phát hiện ngoài phạm vi, đã sửa ngay sau đó (nhật ký GĐ1, ING-04):** nến nạp ngay lúc đóng (0,3–2,4 giây) có thể chưa phải số cuối của sàn. Trong DB có 7 nến phải sửa lại; giá đóng BTC lệch nhiều nhất 5,1 USD (07:00 UTC, 44.938,10 → 44.933,00). Bản đúng chỉ vào khi nạp lại ở lượt sau (tới hết khung kế tiếp hoặc khi khởi động lại).
