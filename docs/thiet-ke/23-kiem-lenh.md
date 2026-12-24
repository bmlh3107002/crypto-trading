# Kiểm lệnh trước khi vào (MAN-01, MAN-02)

Code: `risk/check.py` (hàm thuần), `api/trade_check.py` (`POST /api/risk/check`), `EntryGate.coming`, `frontend/src/components/risk/TradeCheckCard.tsx`. Khối lượng, đòn bẩy, giá thanh lý: [11](11-khoi-luong-don-bay.md), gọi nguyên `size_order`.

Người dùng nhập cặp, hướng, giá vào, SL. Bot trả khối lượng **tối đa**, đòn bẩy **tối đa** và **mọi** luật đang vướng. Không gửi lệnh, không lưu, không nêu hướng, không khóa được gì. Không dùng cổng duyệt ([18](18-cong-duyet-lenh.md)) và sổ rủi ro ([17](17-so-rui-ro.md)) của phần tự động.

## Kết luận

| Mã | Chữ | Khi nào |
| --- | --- | --- |
| `BLOCKED` | Vướng luật | Có ít nhất một luật vướng, kể cả khi còn thứ chưa kiểm được |
| `INCOMPLETE` | Chưa kiểm đủ | Không luật nào vướng nhưng thiếu dữ liệu, hoặc để trống ô |
| `CLEAR` | Không vướng luật nào bot kiểm được | Mọi thứ đều đọc được, không vướng, và có khối lượng |

`CLEAR` không tô xanh và luôn kèm câu "Bot không biết lệnh này sẽ lãi hay lỗ". Kết quả hết hạn sau **1 phút tính từ lúc bấm**; đổi một ô hoặc lưu hồ sơ mới thì mất ngay.

## Vốn và bốn mức (DEC-73)

Không biết vốn trong hồ sơ nhập lúc đầu tuần, sáng nay hay vừa xong. Mọi mức đều tăng theo vốn đầu tuần, nên lấy vốn đầu tuần nhỏ nhất trong ba trường hợp là ra lệnh nhỏ nhất.

```
vốn đầu tuần = vốn hồ sơ − max(0, lỗ hôm nay − lỗ tuần)
vốn bây giờ  = vốn đầu tuần − lỗ tuần
vốn đầu ngày = vốn bây giờ + lỗ hôm nay
```

| Mức | Còn được lỗ |
| --- | --- |
| Mỗi lệnh | vốn bây giờ × % trong hồ sơ (≤ 2 %) |
| Tổng | vốn bây giờ × 2 % − lệnh đang mở |
| Ngày | vốn đầu ngày × 5 % − lỗ hôm nay − lệnh đang mở |
| Tuần | vốn đầu tuần × 10 % − lỗ tuần − lệnh đang mở |

Lệnh được lỗ tối đa số **nhỏ nhất** trong bốn số. Ví dụ vốn 1.000, đang mở 5, lỗ hôm nay 20, lỗ tuần 30: còn 19,40 / 14,40 / 24,50 / 65,00 → 14,40 USDT.

Ô để trống: tính như 0 (ô tuần trống thì lấy bằng lỗ hôm nay) và luôn ra "chưa kiểm đủ". Mức chỉ bị nêu khi hết chỗ cho lệnh nhỏ nhất của sàn; mức tổng, ngày, tuần chỉ bị nêu khi người dùng có khai số lớn hơn 0, vì lúc đó chúng mới là nguyên nhân.

## Lựa chọn khi làm

| Điều | Chọn | Lý do |
| --- | --- | --- |
| Bộ lọc sàn | Luôn của **sàn thật**, bất kể `CT_BINANCE_ENV` | Người dùng đặt lệnh ở sàn thật; Testnet hỏng không liên quan |
| Safety `PAUSED`, nến trễ (`CANDLES_BAD`) | Không tính | Lúc nào cũng đỏ thì người dùng quen bỏ qua; nến chỉ cần cho chiến lược |
| Giá vào lệch giá đang chạy quá 3 % (`PERCENT_PRICE` của sàn) | Mua cao hơn, bán thấp hơn: **vướng** (sàn không nhận). Phía kia: **chưa kiểm đủ** | Phía kia có thể là lệnh chờ hợp lệ, cũng có thể gõ nhầm số |
| Giá đang chạy đã qua SL | Vướng | Vào là SL khớp ngay |
| Giá đứng | Chưa kiểm đủ, không đem giá cũ ra so | Không kết luận từ số cũ |
| Không đọc được lịch, tin Fed, bảo trì | Chưa kiểm đủ | "Không biết" khác "đang vướng" |
| Bộ lọc sàn mâu thuẫn, lệnh lớn hơn bảng ký quỹ | Chưa kiểm đủ | Không tính được, không phải phạm luật |
| Lần chặn trong 4 giờ tới; nhận định thị trường | Chỉ để xem | Chưa xảy ra; DEC-72 |
| Lý do chặn lạ thêm sau này | Vướng | Mặc định an toàn |

## Giới hạn

- Ba ô đã lỗ và đang mở: đọc được tài khoản thật thì bot tự lấy, vốn là số nhỏ hơn giữa số dư ví và vốn trong hồ sơ ([26](26-so-lai-lo.md)). Chưa có khóa hoặc đọc chưa đủ thì người dùng tự khai; sai thì kết quả sai theo.
- Chưa trừ ký quỹ các lệnh đang mở, nên có thể ra lệnh mà ví không còn đủ ký quỹ.
- Số chỉ đúng với ký quỹ **isolated**. Bậc ký quỹ chép từ web, trượt giá là số giả định.
- Vốn trong hồ sơ dùng chung với phần giả lập: GĐ8 bật giả lập thì phải tách.
- Bộ lọc `PERCENT_PRICE` và giá đổi liên tục: sàn vẫn có thể từ chối lệnh vừa kiểm xong.
