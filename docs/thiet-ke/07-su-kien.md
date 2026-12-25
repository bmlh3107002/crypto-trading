# Sự kiện kinh tế Mỹ (EVT-01)

> Code: `backend/src/crypto_trading/analysts/event.py`, `storage/official.py::CheckStore`, bảng `source_checks` (migration 0010). Phiên bản `event-2` (`event-1`: họp báo Fed chỉ chặn 15 phút sau, trước DEC-93). Khung chung: [`05-phan-tich-ky-thuat.md`](05-phan-tich-ky-thuat.md). Mức quan trọng và khoảng chặn: [`01-chan-lenh-theo-tin.md`](01-chan-lenh-theo-tin.md). Ý tưởng: `gold_trading@72b7dd2` `analysts/event.py`.

Nói tin nào **sắp ra** (7 ngày tới), tin nào **vừa ra** (24 giờ qua), mạnh hay vừa, và khoảng không mở lệnh mới quanh từng tin. Một kết quả chung cho mọi cặp. **Không** đoán số liệu hay chiều giá, **không** phải cổng chặn.

## Luật

- **Mức quan trọng và khoảng chặn** gọi thẳng hàm của cổng chặn (`importance`, `block_window` trong `safety/entry_gate.py`: DEC-16, DEC-20, DEC-21, DEC-93), không chép lại. Test quét từng phút để chắc hai bên trùng nhau.
- **Chỉ ghi giờ tuyệt đối** (`event_at`, `block_from`, `block_until`), không ghi "còn bao lâu". Nơi đọc tự so với giờ lúc đọc; API trả thêm `phase`: `AHEAD`, `BLOCKING`, `DONE`. Nhờ vậy kết quả không sai dần trong một giờ chờ lần chạy sau.
- **Chưa rõ giờ:** `time_known = false`, `event_at` chỉ là 0:00 giờ New York. Hết ngày New York mới coi là đã ra. Cờ `EVENT_TIME_UNKNOWN`, `data_quality = 0,5`.
- **Cờ `EVENT_WINDOW`:** trong lúc kết quả còn hạn có lúc nằm trong khoảng chặn.
- Sự kiện đã bị gỡ khỏi lịch: không nêu ở đây, vẫn hiện ở thẻ Lịch kinh tế trang Tổng quan.

## Không biết khác với không có tin

Một trong ba nguồn (Fed, BEA, BLS) không dùng được → **không có danh sách nào**, chỉ nêu lý do:

| Mã | Khi nào |
| --- | --- |
| `…_CALENDAR_UNKNOWN` | chưa tải được lần nào, quá 26 giờ không tải được, hoặc trang trả nội dung lạ |
| `…_CALENDAR_SHORT` | tải được nhưng lịch không kéo tới hết 7 ngày tới |

**Bảng `source_checks`:** một dòng cho mỗi lần tải lịch, xong hay hỏng (khoảng 12 dòng/ngày; từ NWS-01 ghi cả các lần tải tin Fed). Trước đây trạng thái nguồn chỉ nằm trong bộ nhớ, nên về sau không biết được "không có tin" lúc đó là thật hay do nguồn chết, và `ct-replay` không tính lại được. Cổng chặn lệnh **vẫn dùng trạng thái trong bộ nhớ**, không đổi: sau khi khởi động lại phải tải được mới hết "chưa biết" (DEC-22).

**Lúc biết lịch = lúc tải xong.** Trước đây `available_at` của lịch là lúc *bắt đầu* tải, sớm hơn thật vài giây tới một phút. Job chạy đúng khoảng đó sẽ cho kết quả khác khi tính lại. Đã sửa ở `calendar_jobs`. Còn một khe rất hẹp (vài mili giây giữa lúc lấy giờ và lúc ghi xong DB).

## Nhịp chạy

Bộ điều phối không có đồng hồ hẹn giờ, nên job `EVENT` chạy khi nến H1 của **BTCUSDT** đóng, hết hạn 2 phút sau giờ đóng của nến kế tiếp. Hệ quả:

- Lịch đổi giữa chừng → tối đa một giờ sau thẻ mới đổi. Cổng chặn thì biết ngay.
- Nến BTC không về → kết quả tự thành "CŨ".

## Đo trên dữ liệu thật

Biên độ nến H1 chứa giờ ra tin, so với trung vị cùng giờ New York ở các ngày thường trong ±14 ngày. Ngày công bố lấy từ trang lịch họp Fed và file ngày của BEA; nến 22/12/2024 – 22/12/2026.

| Tin | Số lần | BTC | ETH |
| --- | --- | --- | --- |
| Quyết định lãi suất FOMC | 17 | 2,84 lần | 2,83 lần |
| PCE (không trùng GDP) | 11 | 1,47 | 1,69 |
| PCE (trùng giờ GDP) | 11 | 1,13 | 0,98 |
| Biên bản họp Fed (lấy gần đúng: họp + 21 ngày) | 16 | 1,05 | 1,05 |
| CPI, NFP | 2 mỗi loại | không đủ để kết luận | |
| GDP từng lần ước tính | 3–4 mỗi loại | không đủ để kết luận | |

- FOMC tách hẳn các tin khác; biên bản họp gần như giờ thường. Khớp với việc DEC-20 xếp FOMC là tin mạnh, biên bản là tin vừa.
- Số đo theo **nến 1 giờ**, nên **không nói được** khoảng chặn 15 phút là đủ hay thừa. DEC-16 và DEC-20 giữ nguyên. Đo lại bằng nến 1 phút ngày 25/12/2026 ở [`01`](01-chan-lenh-theo-tin.md): họp báo Fed đổi thành 60 phút (DEC-93).

## Giới hạn

- BLS là bảng chép tay: BLS dời lịch giữa chừng thì không tự biết.
- Fed ra thông cáo **ngoài lịch** không có ở đây (cổng chặn vẫn chặn theo DEC-26); xem [`09-tin-tuc.md`](09-tin-tuc.md).
- Máy tắt quá 26 giờ rồi bật lại: job có thể chạy trước lần tải lịch đầu tiên, thẻ ghi "chưa biết" tới giờ sau (tin Fed đã có `SOURCE_RECOVERED`, lịch thì chưa).
- Chưa có số dự báo của thị trường nên không nói được tin ra "bất ngờ" hay không.
