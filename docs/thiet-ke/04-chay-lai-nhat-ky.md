# Chạy lại nhật ký (ORC-03)

> Code: `backend/src/crypto_trading/orchestrator/replay.py`. Lệnh **chỉ đọc** (kết nối bị DB cấm ghi), chạy được khi backend đang chạy:

```bash
docker exec ct-backend ct-replay
```

| Kết quả | Mã thoát | Nghĩa |
| --- | --- | --- |
| `ĐẠT` | 0 | Chạy lại giống hệt nhật ký thật |
| `KHÔNG ĐẠT` | 1 | Có chỗ sai khác, in tối đa 20 chỗ |
| `KHÔNG ĐỦ DỮ LIỆU`, `LỖI` | 2 | Không kiểm được; không được coi là đạt |

## So cái gì

- **Sự kiện:** suy ra lại từ dữ liệu gốc, từ đầu, bằng đúng hàm `derive` của bộ quét → cùng sự kiện, cùng nội dung, cùng thứ tự.
- **Job:** mỗi kết quả đã lưu được tính lại tại đúng giờ job từng chạy → cùng kết quả. Đồng thời kiểm: một job một kết quả, không chạy trước khi biết sự kiện.
- Bỏ 5 phút gần nhất vì bộ quét có thể chưa kịp ghi. Mọi truy vấn của lệnh dùng một ảnh chụp DB.
- Danh sách bộ xử lý lấy từ `orchestrator/handlers.py`, chung với backend.

## Không kiểm

- **Các lần chặn mở lệnh** (`entry_block_log`): phần lớn dựa trên giá sống và trạng thái nguồn lúc đó, không lưu đủ để tính lại. Gate GĐ2 kiểm phần này bằng một lần ra tin thật.
- Job của bộ xử lý đã đổi phiên bản hoặc đã bỏ: chỉ đếm.
- Vì dùng chung hàm `derive`, lệnh không phát hiện được lỗi nằm trong chính hàm đó. Phần này do `tests/test_event_log.py` lo.

## Khi KHÔNG ĐẠT

- "Chỉ có khi chạy lại": dữ liệu gốc có mà nhật ký thiếu. Thường do dòng ghi vào DB muộn hơn lúc biết quá 1 ngày, hoặc backend tắt ngay sau khi nhận dữ liệu (tự hết khi backend chạy lại).
- "Job ra kết quả khác": bộ xử lý đọc dữ liệu không theo `now`, đổi cách tính mà quên đổi `version`, hoặc có dữ liệu ghi vào DB sau khi job đã chạy dù mang giờ biết sớm hơn.
