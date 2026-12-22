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
| FAST-02 | Chặn khi giá sống mất / đóng băng, nến cũ hoặc thiếu | `[ ]` | |
| FAST-03 | Chặn khi chênh lệch mua/bán giãn mạnh | `[!]` | Ngưỡng hỏi người dùng sau khi có đủ số đo thật (ING-13) |
| FAST-04 | Chặn khi giá biến động mạnh bất thường | `[!]` | Ngưỡng hỏi người dùng |
| FAST-05 | Funding bất thường | `[!]` | Chặn hay chỉ cảnh báo, ngưỡng: hỏi người dùng |
| FAST-06 | Thông cáo chính sách tiền tệ Fed ngoài lịch | `[!]` | Chặn bao lâu: hỏi người dùng (bot vàng: 15 phút) |
| FAST-07 | Nhật ký chỉ-thêm các lần chặn / mở lại, để giải thích và kiểm lại sau | `[ ]` | |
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
