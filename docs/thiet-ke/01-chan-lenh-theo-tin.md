# Chặn lệnh theo tin và thông báo sàn (cho GĐ2)

> **Trạng thái: chính sách đã chốt, CHƯA có trong code.** Tới khi làm GĐ2, lịch và tin chỉ để xem, không chặn lệnh.

## Đã chốt (người dùng, 2026-12-22)

| Mã | Quyết định | Lý do |
| --- | --- | --- |
| DEC-16 | Chặn mở lệnh mới quanh giờ ra tin. **Tin mạnh:** 15 phút trước → 15 phút sau. **Tin vừa:** 5 phút trước → 10 phút sau | Tránh vào lệnh lúc giá giật và chênh lệch giãn. Lấy theo bot vàng. Là **giá trị khởi đầu, chưa hiệu chỉnh** trên giá crypto; xem lại khi có dữ liệu giá quanh các lần công bố (GĐ6) |
| DEC-17 | Cặp có lịch gỡ khỏi sàn (`SymbolRules.delist_at` có giá trị) → **chặn mở lệnh mới** cho cặp đó, ngay khi thấy lịch | Cặp sắp gỡ dễ cạn thanh khoản và bị sàn tự đóng vị thế |
| DEC-18 | Khi có khóa API: thêm **kênh thông báo chính thức của Binance** (WebSocket có ký, `com_announcement_en`) | Biết trước giờ bảo trì; phần còn thiếu của ING-11 (DEC-15). Khóa chỉ trong `.env` |

DEC-16, DEC-17 chỉ nói về **mở lệnh mới**, không tự đóng hay sửa vị thế đang có.

## Chưa chốt — hỏi người dùng khi bắt đầu GĐ2

1. **Xếp loại tin.** Đề xuất theo bot vàng (`gold_trading@72b7dd2`, `ingestion/event_importance.py`):
   - Mạnh: quyết định lãi suất FOMC, họp báo FOMC, CPI, NFP, PCE, GDP ước tính lần 1, mọi loại chưa rõ.
   - Vừa: biên bản họp FOMC, GDP ước tính lần 2 và 3.
2. **Tin chưa có giờ, hoặc hai nguồn chính thức lệch giờ** (cờ `TIME_NOT_POSTED`, `SOURCES_DISAGREE`). Đề xuất: chặn cả ngày đó theo giờ New York.
3. **Nguồn lịch chết** (`unknown_events` khác rỗng). Không được coi là "không có tin" (đã chốt). Chưa chốt chặn rộng tới đâu: chặn hẳn tới khi nguồn sống lại, hay dùng lịch đã lưu trong một thời hạn.
4. **Vị thế đang mở** khi cặp có lịch gỡ, hoặc sàn hẹn giờ bảo trì: đóng trước bao lâu, hay chỉ cảnh báo.
5. **Không biết sàn có bảo trì hay không** (`maintenance = null`): có chặn lệnh mới không. Đề xuất: có.
