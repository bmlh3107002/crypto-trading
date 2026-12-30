# Kế hoạch GĐ1

Chi tiết việc và case: [`../giai-doan/GD1-du-lieu-vao.md`](../giai-doan/GD1-du-lieu-vao.md).

- [x] Bước 1 — Nến qua REST: BNG-03, ING-01, ING-02, ING-03
- [x] Bước 2 — Chạy trong backend + trang Thị trường: ING-04, DSH-02, ING-12 (phần nến; các nguồn khác thêm dần ở bước 3–6)
- [x] Bước 3 — WebSocket kline, bid/ask, mark price: ING-05, ING-07
- [x] Bước 4 — Bộ lọc sàn: ING-06; thêm ING-13 (chênh lệch mỗi phút)
- [x] Bước 5 — Funding, open interest, long/short: ING-08, ING-09
- [ ] Bước 6 — Lịch kinh tế, tin chính thức: ING-10 xong, ING-12 xong; ING-11 code xong, chờ cài lên máy Windows sau 29/12 và nhận được một thông báo thật
- [ ] Bước 7 — Chạy ≥ 5 ngày trên máy thật, Gate. Lệnh kiểm `ct-market verify` xong 28/12; chạy trên máy Windows 30/12: **ĐẠT**, khớp 100 %. Còn: xem `StartedAt` lần cuối, tắt máy vài giờ rồi bật lại, đóng Gate GĐ0, người dùng xác nhận
