# Bản đồ việc theo giai đoạn — Crypto Trading (Binance Futures)

> **Cách dùng (tiết kiệm token):** mỗi phiên chỉ đọc `PROGRESS.md` (ngắn, tự nạp qua `CLAUDE.md`) rồi mở **đúng một** file của giai đoạn đang làm. Không đọc các giai đoạn khác trừ khi cần tra một mã việc.
> Kiến trúc dựa trên bot vàng `gold_trading` (commit `72b7dd2`, chỉ đọc). Đặc tả gốc dùng chung tinh thần với `gold_trading/docs/huong-dan-chuc-nang/01–12`; bản riêng cho crypto viết dần ở `docs/thiet-ke/`.

Mỗi file giai đoạn chứa: quyết định (DEC), việc (mã), bảng case, Gate, việc tiếp theo và **nhật ký của chính giai đoạn đó**. Hai nơi mâu thuẫn thì kiểm tra code rồi sửa cả hai.

## Nguyên tắc "đi sạch từng giai đoạn"

1. Làm **hết** một giai đoạn rồi mới sang giai đoạn sau.
2. Mỗi giai đoạn làm đủ mọi nguồn / thành phần mà nó yêu cầu, không chỉ lấy một cái để thử.
3. Mỗi giai đoạn có **bảng case** (kể cả xấu). Mỗi case có **test** và **hành vi mặc định an toàn**.
4. Chỉ qua giai đoạn khi đạt hết **Gate**, có kiểm chứng trên máy người dùng nếu Gate yêu cầu, và người dùng xác nhận.
5. Việc người dùng **chủ động hoãn** ghi `(hoãn)` và không chặn Gate. Chỉ người dùng mới được hoãn.
6. Phát hiện case mới trong lúc làm → thêm vào bảng case của giai đoạn đó trước khi đóng.
7. Bảo mật (đăng nhập một mật khẩu, bí mật, kiểm quyền khóa API) làm ngay trong GĐ0.

## Cách đọc và cập nhật

**Trạng thái:** `[x]` xong (có test, đã kiểm chứng) · `[~]` có một phần · `[ ]` chưa làm · `[!]` chờ người dùng

**Mã việc:** `<KHỐI>-<số>` (ví dụ `ING-03`). **Mã case:** `<giai đoạn>-C<số>` (ví dụ `1-C07`). **Mã quyết định:** `DEC-<số>` (đánh số chung toàn dự án).
Mã **không bao giờ đổi hoặc dùng lại**. Việc bị bỏ giữ dòng, ghi `(bỏ: lý do)`.

**Khi làm một việc:** đọc `CLAUDE.md` + file giai đoạn → làm **một** mã việc, có test cho các case liên quan → kiểm chứng bằng kịch bản riêng → đổi trạng thái + nhật ký **trong file giai đoạn**, cập nhật `PROGRESS.md` (ngắn), commit có mã việc (`SEC-04: ...`), push `develop`, kiểm CI. Code chép từ bot vàng: ghi file + commit nguồn trong nhật ký.

## Bất biến toàn hệ thống

- **Point-in-time:** chỉ dùng dữ liệu có `available_at <= decisionAt`; chỉ nến **đã đóng** (WebSocket `x = true`, REST `closeTime < as_of`). `available_at` = lúc hệ thống thực nhận.
- **UTC** mọi thời gian lưu trữ.
- **Idempotent:** mọi lệnh có `newClientOrderId` sinh tất định từ quyết định; timeout → truy vấn lại trạng thái, không gửi mù lần hai.
- **Append-only:** bảng sự kiện/audit không UPDATE/DELETE; điều chỉnh bằng event bù trừ.
- **LIVE khóa mặc định**; môi trường Binance mặc định TESTNET.
- **Safety có quyền chặn cao nhất.**
- Không `MarketView` hợp lệ → không tín hiệu. Không phê duyệt Risk → không gửi lệnh.
- Dữ liệu `SAMPLE` không bao giờ dẫn tới SHADOW/LIVE.
- Thiếu dữ liệu → "không đủ dữ liệu" (không đoán, không nội suy). Không gọi là "xác suất" khi chưa hiệu chỉnh.
- **Không SL trên sàn → không giữ vị thế** (Safety đóng vị thế + khóa).
- **Giá thanh lý phải cách giá vào ≥ 1,5 lần khoảng SL** (DEC-35); không đủ thì hạ đòn bẩy của lệnh, x1 vẫn không đủ thì từ chối (DEC-34).
- Khóa API **không có quyền rút tiền** và **có giới hạn IP**; sai → không gửi lệnh (DEC-09).
- Ngưỡng lỗ ngày/tuần là luật cứng (DEC-05).

## Lộ trình giai đoạn

| GĐ | Tên | Trạng thái |
| --- | --- | --- |
| 0 | Nền móng: monorepo, contract, DB TimescaleDB + Alembic, Docker song song bot vàng, CI TimescaleDB thật, đăng nhập một mật khẩu, khóa API, Safety/Mode/kill switch, sao lưu | `[~]` (code xong 2026-12-17, còn Gate trên máy Windows) |
| 1 | Dữ liệu vào: kline REST + WS (BTCUSDT, ETHUSDT), mark price, order book/spread, funding, open interest, long/short ratio, `exchangeInfo` (bộ lọc), lịch kinh tế Mỹ, tin tức; trạng thái nguồn; point-in-time; bảo trì sàn | `[~]` |
| 2 | Event Orchestrator + làn nhanh (spread giãn, funding bất thường, sàn bảo trì, WS đóng băng); chặn lệnh theo tin: [DEC-16..23](../thiet-ke/01-chan-lenh-theo-tin.md) | `[~]` |
| 3 | Analyst bản luật: kỹ thuật, regime, sự kiện, vị thế (funding/OI/LS), tin tức | `[~]` (code xong 2026-12-23) |
| 4 | Nhận định thị trường: gộp các bản phân tích, không nêu hướng (DEC-31) | `[~]` (code xong 2026-12-23) |
| 5 | Kế hoạch giao dịch: hồ sơ rủi ro (DEC-05), chiến lược v1, Risk Engine (giá thanh lý, funding, phí, tổng rủi ro 2 cặp), Ledger, sizing theo bộ lọc sàn, chỉnh đòn bẩy | `[~]` |
| 6 | Backtest có phí / trượt giá / funding thật, DB backtest riêng, giao thức đánh giá đăng ký trước | `[~]` (kiểm sớm chiến lược v1, DEC-45) |
| 7 | Training + AI + kiểm soát mô hình | `[ ]` |
| 8 | Paper trading bằng giá sống, Safety tự động, quản lý vị thế, hiệu suất, cảnh báo Telegram | `[~]` (mở sớm riêng phần Telegram, DEC-46) |
| 9 | Lệnh trên **Binance Futures Testnet**: đặt lệnh, SL `STOP_MARKET closePosition` trên sàn, User Data Stream, đối soát, kill switch hủy lệnh + đóng vị thế | `[~]` (mở sớm, DEC-78) |
| 10 | SHADOW → LIVE mainnet (canary vốn nhỏ, người dùng duyệt) | `[ ]` |

## File theo giai đoạn

- [GD0-nen-mong.md](GD0-nen-mong.md)
- [GD1-du-lieu-vao.md](GD1-du-lieu-vao.md)
- [GD2-dieu-phoi-lan-nhanh.md](GD2-dieu-phoi-lan-nhanh.md)
- [GD3-analyst.md](GD3-analyst.md)
- [GD4-nhan-dinh.md](GD4-nhan-dinh.md)
- [GD5-ke-hoach-giao-dich.md](GD5-ke-hoach-giao-dich.md)
- [GD6-backtest.md](GD6-backtest.md)
- [GD8-chay-gia-lap.md](GD8-chay-gia-lap.md)
- [GD9-testnet.md](GD9-testnet.md)
- [CL-canh-lenh.md](CL-canh-lenh.md): nhánh canh lệnh người dùng tự đánh, ngoài lộ trình GĐ0–GĐ10 (DEC-71)

(File GĐ sau tạo khi bắt đầu giai đoạn đó.)
