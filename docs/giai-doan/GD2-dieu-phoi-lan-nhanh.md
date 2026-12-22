# GĐ2 — Bộ điều phối sự kiện + làn nhanh

> Làm song song khi Gate GĐ0 và Gate GĐ1 còn chờ máy Windows (DEC-19). **Hai Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD2-ke-hoach.md`](../ke-hoach/GD2-ke-hoach.md).
> Chính sách chặn lệnh: [`../thiet-ke/01-chan-lenh-theo-tin.md`](../thiet-ke/01-chan-lenh-theo-tin.md) (DEC-16..18, DEC-20..23).

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-19 | Bắt đầu GĐ2 khi GĐ0, GĐ1 còn chờ chạy trên máy Windows (người dùng 2026-12-22: *"tối nay t dựng máy Windows, hãy đi tiếp phần sau"*). Gate GĐ2 chỉ đóng sau khi Gate GĐ0, GĐ1 đóng | Đã chốt |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| FAST-01 | Chặn mở lệnh mới theo lịch kinh tế, nguồn lịch chết, bảo trì sàn, lịch gỡ cặp | `[x]` | `safety/entry_gate.py::EntryGate` (tính lại mỗi lần đọc, theo từng cặp); `/api/status` có `entry_blocks`, `allowed_symbols`; băng "Đang chặn mở lệnh mới" ở Tổng quan. `tests/test_entry_gate.py` |
| FAST-02 | Chặn khi giá sống mất / đóng băng, nến cũ hoặc thiếu | `[x]` | `EntryGate`: `PRICE_STALE` (mua/bán hoặc mark price quá 10 giây không có tin mới), `CANDLES_BAD` (bất kỳ khung nào không `HEALTHY`), theo từng cặp. Ngưỡng dùng lại của ING-04, ING-07 |
| FAST-03 | Chặn khi chênh lệch mua/bán giãn mạnh | `[!]` | Ngưỡng hỏi người dùng sau khi có đủ số đo thật (ING-13) |
| FAST-04 | Chặn khi giá biến động mạnh bất thường | `[!]` | Ngưỡng hỏi người dùng |
| FAST-05 | Funding bất thường | `[!]` | Chặn hay chỉ cảnh báo, ngưỡng: hỏi người dùng |
| FAST-06 | Thông cáo chính sách tiền tệ Fed ngoài lịch | `[!]` | Chặn bao lâu: hỏi người dùng (bot vàng: 15 phút) |
| FAST-07 | Nhật ký chỉ-thêm các lần chặn / mở lại, để giải thích và kiểm lại sau | `[x]` | `safety/block_recorder.py` (luồng nền 2 giây, chỉ ghi khi đổi), bảng `entry_block_log`, `GET /api/blocks/history`, thẻ Lịch sử chặn. `tests/test_block_log.py` |
| ORC-01 | Nhật ký sự kiện suy ra từ dữ liệu đã lưu, theo lúc hệ thống biết; khóa chống trùng | `[ ]` | tham khảo `gold_trading@72b7dd2` `orchestrator/` |
| ORC-02 | Job bền vững: chống trùng, thử lại có giới hạn, quá hạn thì bỏ kết quả, khởi động lại không nhân đôi | `[ ]` | |
| ORC-03 | Chạy lại nhật ký (replay) cho kết quả giống hệt | `[ ]` | Gate |
| DSH-03 | Trang trạng thái bộ điều phối | `[ ]` | |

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

## Gate GĐ2

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật: qua ít nhất một lần công bố tin mạnh thật, chặn và mở lại đúng giờ.
3. Replay nhật ký thật cho kết quả giống hệt, không nhân đôi.
4. Gate GĐ0, GĐ1 đã đóng.
5. Người dùng xác nhận.

## Nhật ký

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

### 2026-12-22 — Đo biến động giá và funding để chọn ngưỡng (ĐỀ XUẤT, CHƯA CHỐT)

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
