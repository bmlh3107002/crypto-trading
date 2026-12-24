# Tiến độ dự án — Crypto Trading (Binance Futures)

> File này **ngắn** và được nạp tự động mỗi lượt (qua `CLAUDE.md`). Chỉ giữ trạng thái hiện tại. Chi tiết theo giai đoạn ở `docs/giai-doan/` — mỗi phiên chỉ mở **file của giai đoạn đang làm**.
> Kiến trúc tham khảo: bot vàng `../gold_trading` (commit `72b7dd2`, chỉ đọc). Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md` — chỉ đọc mục liên quan.

**Cập nhật lần cuối:** 2026-12-24 · **Nhánh làm việc:** `develop`

## Trạng thái hiện tại

- **GĐ0** — [`GD0-nen-mong.md`](docs/giai-doan/GD0-nen-mong.md): code xong; một phần: SEC-04 (còn khóa MAINNET thật). **Chạy trên máy Windows từ 23/12**, diễn tập Gate gần đủ. Còn: khóa thật, chạy cùng bot vàng (đang tắt), HALT trên web, 2 case một phần (0-C16 khóa thật, 0-C22 bật LIVE) → người dùng xác nhận.
- **GĐ1** — [`GD1-du-lieu-vao.md`](docs/giai-doan/GD1-du-lieu-vao.md) (DEC-13): code xong; một phần: ING-11 (cần khóa API, DEC-15). Còn: Gate 5 ngày, **đang đếm từ 20:48 ngày 24/12** (`b504830`, DEC-85), sớm nhất đủ 20:48 ngày 29/12. Trong lúc đó không cập nhật máy Windows trừ lỗi nặng.
- **GĐ2** — [`GD2-dieu-phoi-lan-nhanh.md`](docs/giai-doan/GD2-dieu-phoi-lan-nhanh.md) (DEC-19): code xong. Lần ra tin mạnh 23/12 trên máy Mac: **đạt** (DEC-62). Còn: Gate (`ct-replay`, chờ GĐ0, GĐ1).
- **GĐ3** — [`GD3-analyst.md`](docs/giai-doan/GD3-analyst.md) (DEC-28): code xong. Còn: Gate (≥ 3 ngày).
- **GĐ4** — [`GD4-nhan-dinh.md`](docs/giai-doan/GD4-nhan-dinh.md) (DEC-30): code xong. **Không nêu hướng mua/bán** (DEC-31); thiếu kỹ thuật, trạng thái hoặc sự kiện → không có nhận định → không có lệnh mới (DEC-32). Còn: Gate (`ct-views`).
- **GĐ5** — [`GD5-ke-hoach-giao-dich.md`](docs/giai-doan/GD5-ke-hoach-giao-dich.md) (DEC-33): code xong bước 1–6. [Sổ rủi ro](docs/thiet-ke/17-so-rui-ro.md) và [cổng duyệt](docs/thiet-ke/18-cong-duyet-lenh.md) chỉ duyệt được cho **bot tiền giả** (DEC-80); tiền thật chưa có chiến lược nào đạt. Còn: Gate (≥ 3 ngày).
- **GĐ6** — [`GD6-backtest.md`](docs/giai-doan/GD6-backtest.md) (DEC-45): bốn chiến lược đã kiểm, **cả bốn KHÔNG ĐẠT, đã bỏ**: phá vỡ giá v1 ([13](docs/thiet-ke/13-kiem-chien-luoc.md)), thu funding ([16](docs/thiet-ke/16-thu-funding-buoc-1.md)), bán đồng bị báo gỡ ([21](docs/thiet-ke/21-ban-dong-bi-bao-go.md)), xu hướng 20 đồng ([22](docs/thiet-ke/22-xu-huong-20-dong.md)). Đã dùng 4 / 5 lần thử. **Người dùng quyết định dừng tìm, giữ lại lần thứ 5 (DEC-70).**
- **Canh lệnh tự đánh** — [`CL-canh-lenh.md`](docs/giai-doan/CL-canh-lenh.md) (DEC-71..77, đã duyệt): **cả 5 bước code xong**. Người dùng tự đặt lệnh; bot tính, kiểm luật, cảnh báo; không gửi lệnh, không nêu hướng.
  - Chạy trên máy Windows từ 13:13 ngày 24/12 (nay là `b504830`, khóa thật chỉ có quyền đọc): thẻ **Kiểm lệnh** ([23](docs/thiet-ke/23-kiem-lenh.md)), trang **Lệnh & vị thế** ([24](docs/thiet-ke/24-doc-tai-khoan.md)), Telegram canh lệnh ([25](docs/thiet-ke/25-canh-lenh-dang-mo.md)), sổ lãi lỗ ([26](docs/thiet-ke/26-so-lai-lo.md)), trang **Nhật ký lệnh** và tin 07:00 ([27](docs/thiet-ke/27-nhin-lai.md)).
  - Còn người dùng: cho Windows tự chỉnh giờ mỗi giờ (`deploy/README.md` mục 1); đối chiếu SL, tổng ngày và tuần, vài lệnh với app Binance.
- **GĐ9** — [`GD9-testnet.md`](docs/giai-doan/GD9-testnet.md) (mở sớm phần Testnet, DEC-78..84, đã duyệt 24/12): bot tự đặt lệnh bằng **tiền giả**, [6 bước](docs/ke-hoach/GD9-ke-hoach.md). Bước 1 đã thử thật trên sàn demo; **bước 2–5 code xong**, chạy trên máy Windows từ 20:15 ngày 24/12 (đang 100 lệnh tập) ([29](docs/thiet-ke/29-giu-lenh-an-toan.md), [30](docs/thiet-ke/30-bot-tu-danh.md)): trang **Lệnh & vị thế** chọn Tiền thật / Tiền giả, năm số do người dùng nhập, 100 lệnh tập rồi tới phá vỡ giá, bảng lịch lãi lỗ, Telegram. Tiếp: bước 6, đủ 100 lệnh tập rồi chạy ≥ 14 ngày. Không có đường gửi lệnh tiền thật.
- **GĐ8** — [`GD8-chay-gia-lap.md`](docs/giai-doan/GD8-chay-gia-lap.md) (mở sớm riêng cảnh báo Telegram, DEC-46..50, 54..57): **code xong** (NTF-01..09), đang gửi từ **máy Windows** (tối 23/12); app trên máy Mac đã tắt, hai dòng Telegram trong `.env` ở đó bị khóa; app chết thì container `ct-canh-app` (nhóm riêng) nhắn, nhắc lại mỗi 15 phút; máy mất điện thì healthchecks.io nhắn (`CT_HEARTBEAT_URL`, đã thử thật). Báo tín hiệu vào lệnh đang tắt.
- Repo: https://github.com/bmlh3107002/crypto-trading (push bằng tài khoản collaborator). CI: GitHub Actions 4 job, có TimescaleDB thật và dựng cả hệ thống — **kiểm sau mỗi push**.
- Bản đồ giai đoạn, nguyên tắc, bất biến: [`docs/giai-doan/README.md`](docs/giai-doan/README.md).

## Quyết định đã chốt

| Chủ đề | Quyết định |
| --- | --- |
| Thị trường | Binance **Futures USDⓈ-M**, margin isolated (DEC-01) |
| Cặp / khung | BTCUSDT + ETHUSDT (DEC-02), khung chính H1 (DEC-03) |
| Đòn bẩy | Trần mặc định **x30**, chỉnh trên giao diện (DEC-04); SL rộng thì tự hạ đòn bẩy của lệnh (DEC-34) để giá thanh lý xa ≥ 1,5 lần khoảng SL (DEC-35); vị thế một chiều (DEC-37) |
| Rủi ro | **2 %/lệnh · lỗ ngày 5 % · tuần 10 %**, luật cứng; tính cả phí + trượt giá + funding (DEC-05); **hai cặp cộng lại ≤ 2 %** (DEC-36); mức phí, trượt giá: DEC-38. Ngày mới 7 giờ sáng VN, gần chạm mức thì thu nhỏ lệnh, tính trên vốn hiện tại, chạm mức hoặc hết chỗ cho lệnh nhỏ nhất thì khóa hết kỳ (DEC-58..61, 63) |
| Chiến lược v1 | `breakout-1` (phá vỡ 20 nến H4): **đã kiểm, không đạt, bỏ** (DEC-40..45). Không chỉnh số chạy lại trên cùng dữ liệu |
| Nơi chạy | Docker trên máy Windows, song song bot vàng: project `crypto-trading`, container `ct-*`, cổng `127.0.0.1:8090` (DEC-06) |
| Người dùng | Một người; **không Keycloak**, đăng nhập **một mật khẩu** (băm trong `.env`) + Tailscale (DEC-07) |
| Môi trường | Mặc định **TESTNET**; MAINNET + LIVE khóa mặc định (DEC-08) |
| Dữ liệu phân tích | Nến công khai từ **sàn thật** (MAINNET), kể cả khi đặt lệnh ở TESTNET (DEC-12) |
| Chặn lệnh theo tin (GĐ2) | Tin mạnh 15/15 phút, tin vừa 5/10; chưa rõ giờ → cả ngày; không biết → chặn; funding cao, chênh lệch giãn, Fed ngoài lịch → chặn. **Giá chạy mạnh: đã bỏ, không chặn** (DEC-53). Số cụ thể: DEC-16..27 ([`01-chan-lenh-theo-tin.md`](docs/thiet-ke/01-chan-lenh-theo-tin.md)) |
| Telegram | Một chiều; tin nặng luôn có chuông, đêm 23–7 giờ các tin khác không chuông; tóm tắt 07:00; báo vào lệnh **tắt** tới khi có chiến lược đạt (DEC-46..50); mọi tin một khung, không chữ kỹ thuật (DEC-55) |
| Khóa API | Một khóa: đọc + Futures, không quyền rút, có giới hạn IP, tự kiểm lúc khởi động (DEC-09); tắt cả quyền chuyển nội bộ (DEC-11) |
| Ngôn ngữ / stack | Python + `uv`, FastAPI/Pydantic, SQLAlchemy 2 Core + psycopg 3, Alembic, TimescaleDB; React 18 + TS + Vite, i18next tiếng Việt, theme CutlotDesk, `lightweight-charts@4.2.1` |
| Cấu trúc | Monorepo: `backend/`, `binance_gateway/`, `binance_orders/`, `frontend/`, `contracts/`, `ops/`, `deploy/` |
| Tiền tố | Package `crypto_trading`, biến môi trường `CT_` (DEC-10) |

## Lệnh kiểm tra nhanh

`backend/`, `binance_gateway/` và `binance_orders/`: `uv sync && uv run pytest -q && uv run ruff check .` · `frontend/`: `npm install && npm run check && npm run build`. Test trên TimescaleDB thật (bắt buộc trước push nếu sửa DB): `docs/ghi-chu-ky-thuat.md` mục "Test DB".

Kết quả lần cuối (2026-12-24): backend 4187 passed (TimescaleDB thật + `CT_TEST_DOCKER=1`), binance_gateway 210 passed, binance_orders 143 passed, frontend 441 passed + build đạt, ruff sạch.
