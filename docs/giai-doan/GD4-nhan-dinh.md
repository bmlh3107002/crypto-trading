# GĐ4 — Nhận định thị trường

> Làm song song khi Gate GĐ0–GĐ3 còn chờ máy Windows (DEC-30). **Bốn Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD4-ke-hoach.md`](../ke-hoach/GD4-ke-hoach.md). Thiết kế: [`../thiet-ke/10-nhan-dinh-thi-truong.md`](../thiet-ke/10-nhan-dinh-thi-truong.md).
> Chỉ đọc kết quả GĐ3 rồi gộp: không ra tín hiệu mua/bán, không đụng cổng chặn mở lệnh.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-30 | Bắt đầu GĐ4 khi GĐ0–GĐ3 còn chờ chạy trên máy Windows (người dùng 2026-12-23: *"làm GĐ4 song song đi"*). Gate GĐ4 chỉ đóng sau khi bốn Gate trước đóng | Đã chốt |
| DEC-31 | Nhận định **không nêu hướng** mua / bán (người dùng 2026-12-23, sau khi xem số đo). Lý do: luật chọn hướng của bot vàng đo trên 22 tháng nến thật không tách được khỏi số 0. Hướng lệnh để chiến lược GĐ5 đề xuất, phải qua backtest GĐ6 | Đã chốt |
| DEC-32 | **Bắt buộc:** kỹ thuật, trạng thái, sự kiện; thiếu một → không có nhận định. **Tùy chọn:** vị thế, tin Fed; thiếu → vẫn có, ghi rõ và hạ `data_quality` (người dùng 2026-12-23) | Đã chốt |

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| SNP-01 | Lấy đúng kết quả đã biết tại một lúc, dựng lại được | `[x]` | `storage/job_log.py::results`, `fusion/market_view.py::view_at`. Không cần bảng riêng |
| DQG-01 | Bắt buộc / tùy chọn, hết hạn, trạng thái nguồn, hai bản khác nến | `[x]` | `fusion/market_view.py::build` (DEC-32) |
| FUS-01 | Gộp mô tả, cờ rủi ro, chất lượng dữ liệu | `[x]` | như trên (DEC-31) |
| MKV-01 | Contract `MarketView` | `[x]` | `contracts/market_view.py` |
| MKV-02 | API + thẻ ở Tổng quan | `[x]` | `api/market_view.py` (`GET /api/market-views`), `components/overview/MarketViewCard.tsx` |
| MKV-03 | Lệnh kiểm Gate: độ phủ, khoảng trống, tính lại | `[x]` | `fusion/coverage.py` (`ct-views`) |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 4-C01 | Thiếu, cũ, hỏng hoặc vừa hết hạn một bản bắt buộc | Không có nhận định, nêu đủ mọi lý do | `[x]` `tests/test_market_view.py` |
| 4-C02 | Như trên với bản tùy chọn | Vẫn có nhận định, ghi rõ bản thiếu, hạ `data_quality`; không nhắc lại cờ của bản đã hết hạn | `[x]` như trên |
| 4-C03 | Kỹ thuật và trạng thái nói về hai nến khác nhau | Không có nhận định | `[x]` như trên |
| 4-C04 | Đang trong khoảng chặn vì tin, biến động cao, Fed ngoài lịch | Cờ rủi ro đi theo nhận định | `[x]` như trên |
| 4-C05 | Nhận định hết hạn trong lúc đang dùng | `usable_at` trả sai; hạn là hạn của bản hết sớm nhất | `[x]` như trên |
| 4-C06 | Kết quả sai cặp, sai phiên bản, giờ ở tương lai | Ném lỗi, không ra nhận định | `[x]` như trên |
| 4-C07 | Hỏi lại một lúc trong quá khứ sau khi đã có kết quả mới | Ra đúng nhận định cũ | `[x]` như trên |
| 4-C08 | Kết quả mới nhất hỏng, kết quả trước còn hạn | Không quay về kết quả trước | `[x]` như trên |
| 4-C09 | Ai đó thêm trường mua / bán, xác suất vào nhận định | Test đỏ | `[x]` như trên |
| 4-C10 | Máy ngủ, job chạy trễ: có lúc không có nhận định | `ct-views` nêu từng khoảng, giờ đầu, giờ cuối và mọi lý do; từ 5 phút trở lên là KHÔNG ĐẠT | `[x]` `tests/test_coverage.py` |
| 4-C11 | Chưa chạy đủ số giờ cần kiểm | Không bao giờ báo ĐẠT | `[x]` như trên |
| 4-C12 | Mất kết nối, API lỗi, một cặp hỏng | Thẻ bỏ nhận định cũ, báo chưa có; cặp kia vẫn hiện | `[x]` `MarketViewCard.test.tsx` |

## Gate GĐ4

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật ≥ 3 ngày: `docker exec ct-backend ct-views` báo ĐẠT; nếu KHÔNG ĐẠT, mọi khoảng không có nhận định đều giải thích được.
3. Thẻ hiện đúng trên Tổng quan.
4. Gate GĐ0–GĐ3 đã đóng; người dùng xác nhận.

## Nhật ký

### 2026-12-23 — Bước 2 và 3: API, thẻ ở Tổng quan, lệnh kiểm Gate

- **Thẻ:** hai cặp, mỗi cặp có giá vừa qua, xu hướng H1, rủi ro, dữ liệu đầu vào. Không dùng màu xanh ở đâu: nhãn ban đầu "Dùng được" màu xanh dễ bị đọc thành "vào lệnh được", nay là "Có nhận định".
- **`ct-views`:** chỉ đọc; tính lại đúng tại từng mốc nhận định có thể đổi (có kết quả mới, hết hạn, quá một ngày), không lấy mẫu. So với `view_at` tại hơn 1.000 lúc trên nhật ký ngẫu nhiên: khớp.
- **Trên nhật ký thật (Docker dev):** một giờ gần nhất có nhận định 100 % thời gian. Tính từ lúc bản sự kiện chạy lần đầu có một khoảng trống 16 phút (23:44–00:00 giờ VN), lý do `EVENT:MISSING`: lần chạy đầu tiên diễn ra trước khi tải xong lịch.
- **Lỗi tìm thấy khi xem trên khổ điện thoại:** nhãn rủi ro dài đè lên ô bên cạnh; đã sửa.
- **Kiểm:** 24 test backend, 11 test giao diện. Đột biến backend 46/46 (lần đầu lọt 8: thêm test cho 7, viết gọn code để bỏ 1), giao diện 36/36 (lần đầu lọt 4: thêm test cho 3, một chỉ là dấu chấm trang trí).
- **Lỗi của khâu thử, không phải của code:** lượt đột biến đầu để lại 46 DB trong `ct-test-db`, chiếm hết worker TimescaleDB, làm test khôi phục sao lưu đỏ. Đã xóa đúng nhóm đó, chạy lại xanh.

### 2026-12-23 — Bước 1: gộp năm bản phân tích

- **Nguồn:** ý tưởng từ `gold_trading@72b7dd2` `intelligence/`, `docs/thiet-ke/33-snapshot-fusion-marketview.md`; không chép code. Khác: không nêu hướng, không có bảng riêng, không có hệ số 0,9 cho mỗi bản thiếu.
- **Đo trước khi chốt:** luật chọn hướng của bot vàng trên 16.090 giờ mỗi cặp: đúng hướng 49 % (BTC), 48 % (ETH) sau 24 giờ. Bảng số trong thiết kế.
- **Kiểm:** 74 test, có so với cách tính viết riêng ở 240 thời điểm trên nhật ký ngẫu nhiên. Đột biến 68/68 (lần đầu lọt 5, đã thêm test).
