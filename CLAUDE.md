# Hướng dẫn cho Claude

@PROGRESS.md

## ⚠️ NGUYÊN TẮC SỐ 1: THẬN TRỌNG TÀI CHÍNH

Hệ thống này giao dịch **Binance Futures USDⓈ-M có đòn bẩy** bằng **tiền thật của người dùng**. Mọi lỗi logic, dữ liệu sai hay giả định sai đều có thể gây **mất tiền**, kể cả bị **thanh lý**. Ưu tiên **đúng và an toàn** hơn nhanh hay nhiều tính năng.

- **Không bịa số liệu.** Thiếu dữ liệu thì trả về "không đủ dữ liệu", không đoán, không nội suy âm thầm. Không gọi một con số là "xác suất" hay "độ tin cậy dự báo" khi chưa hiệu chỉnh trên dữ liệu thật.
- **Không nhìn trước tương lai.** Chỉ dùng nến đã đóng (WebSocket `x = true`, REST `closeTime < as_of`) và dữ liệu có `available_at <= as_of`.
- **Mặc định an toàn.** Không chắc → chặn giao dịch hoặc hạ độ tin cậy.
- **Dữ liệu `SAMPLE` không bao giờ dẫn tới SHADOW/LIVE.**
- **Mỗi thay đổi đều phải có test**, gồm trường hợp xấu: thiếu nến, spike/wick bất thường, WebSocket đứt/đóng băng, lệch đồng hồ với server Binance, trùng dữ liệu, sàn bảo trì, 429/418, cặp bị delist/đổi bộ lọc, funding bất thường, giá thanh lý gần SL.
- Công thức tài chính (giá thanh lý, sizing, phí, funding, PnL) phải có test so với giá trị tính tay hoặc nguồn chuẩn của Binance.
- **Soát lại sau khi làm** bằng kịch bản kiểm tra riêng; báo cáo trung thực lỗi và giới hạn.
- **Không mở rộng phạm vi trong một lần làm.** Chia nhỏ, xong + kiểm chứng từng phần.
- Mọi thay đổi ảnh hưởng quyết định giao dịch (công thức, ngưỡng, chính sách rủi ro, đòn bẩy) ghi vào `docs/giai-doan/` hoặc `docs/thiet-ke/` kèm lý do.

## Binance — luật cứng

- Khóa API: chỉ đọc + Futures, **không quyền rút**, **có giới hạn IP**; hệ thống tự kiểm lúc khởi động. Khóa chỉ trong `.env` — không vào repo, log hay chat.
- Môi trường mặc định **TESTNET**; MAINNET và LIVE khóa mặc định.
- Tuân bộ lọc `exchangeInfo` (tickSize, stepSize, minQty, notional, percent price); làm tròn **xuống**; không đạt → không gửi, ghi lý do. Bộ lọc đổi → nạp lại.
- Lệnh có `newClientOrderId` tất định; timeout → truy vấn trạng thái, không gửi lại mù.
- SL phải nằm **trên sàn** ngay khi khớp lệnh vào; không có → Safety đóng vị thế + khóa.
- 429 → giảm tốc; **418 → dừng hẳn + HALT + cảnh báo**.
- Package `binance_gateway` chỉ có endpoint đọc. Gửi lệnh nằm ở `binance_orders`, **chỉ biết sàn demo** (DEC-79); thêm endpoint ghi phải review riêng.

## Quy ước làm việc

- **Đọc `PROGRESS.md` trước tiên** (đã nạp sẵn). Rồi mở **đúng một** file giai đoạn đang làm trong `docs/giai-doan/`. Không đọc các giai đoạn khác trừ khi tra một mã việc (`grep -rn "<mã>" docs/giai-doan/`).
- Kế hoạch + checklist từng giai đoạn ở `docs/ke-hoach/` (ví dụ `GD0-ke-hoach.md`): xong bước nào tick ở cả file kế hoạch và file giai đoạn.
- `docs/ghi-chu-ky-thuat.md`: bảng thành phần + quy ước kỹ thuật. Chỉ đọc **mục liên quan**.
- **Đi sạch từng giai đoạn** (`docs/giai-doan/README.md`): xong hết việc + case + Gate (và người dùng xác nhận) mới sang giai đoạn sau. Xong một việc: đổi trạng thái + nhật ký **trong file giai đoạn**, nhắc mã việc trong commit.
- **Bot vàng `../gold_trading` chỉ để đọc tham khảo** — không sửa, không commit/push vào đó. Chép code có chọn lọc: đổi tên package, bỏ phần MT5/vàng, chạy lại đủ test, ghi nguồn (file + commit) trong nhật ký giai đoạn.
- Push lên nhánh **`develop`**. Không tạo PR nếu người dùng chưa yêu cầu. **Xong phần nào (đã test) thì commit + push ngay.**
- **Sau mỗi lần push: kiểm CI.** Job `docker` dựng cả hệ thống với **TimescaleDB thật** — test SQLite/Postgres thường không thay được. CI đỏ → sửa trước.
- Trước khi push: `uv run pytest` + `uv run ruff check .` trong `backend/` (và `binance_gateway/`, `binance_orders/` nếu có sửa), `npm run build` trong `frontend/` nếu có sửa.
- Đổi schema DB: sửa `backend/src/crypto_trading/storage/schema.py` + thêm migration Alembic mới. Không sửa migration đã có.
- Đổi contract/API: `uv run python scripts/export_openapi.py` trong `backend/`, rồi `npm run gen:api` trong `frontend/`.
- Biến môi trường dùng tiền tố `CT_` (không đụng `GT_` của bot vàng).
- Giữ `PROGRESS.md` dưới ~5 KB.
- Trả lời người dùng bằng tiếng Việt.
