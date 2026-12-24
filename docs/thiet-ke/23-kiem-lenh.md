# Tính lệnh trước khi vào (MAN-01, MAN-02)

> Sửa 2026-12-24 theo **DEC-87**: khối lượng tính đúng theo năm số người dùng nhập; mức ngày, tuần và tổng các lệnh đang mở chỉ còn cảnh báo. Trước đó bốn mức cùng thu nhỏ lệnh và khóa ở 2 % / x30. Tên cũ của phần này: "Kiểm lệnh", nằm ở trang Rủi ro (đã bỏ, DEC-86).

Code: `risk/check.py` (hàm thuần), `api/trade_check.py` (`POST /api/risk/check`), `EntryGate.coming`, `frontend/src/components/money/TradeCheck.tsx` (nút "Tính lệnh trước khi vào", trang Lệnh & vị thế, phần Tiền thật). Khối lượng, đòn bẩy, giá thanh lý: [11](11-khoi-luong-don-bay.md), gọi nguyên `size_order`.

Người dùng nhập cặp, hướng, giá vào, SL. Bot trả khối lượng để chạm SL thì mất đúng mức mỗi lệnh đã đặt, đòn bẩy, ký quỹ, giá thanh lý và **mọi** điều đang vướng. Không gửi lệnh, không lưu, không nêu hướng, không khóa được gì. Không dùng cổng duyệt ([18](18-cong-duyet-lenh.md)) và sổ rủi ro ([17](17-so-rui-ro.md)) của phần tự động.

## Kết luận

| Mã | Chữ | Khi nào |
| --- | --- | --- |
| `BLOCKED` | Đang vướng | Có ít nhất một điều vướng, kể cả khi còn thứ chưa kiểm được: SL sai phía, giá thanh lý tới trước SL ở mọi đòn bẩy, sắp ra tin mạnh, vốn không đủ lệnh nhỏ nhất |
| `INCOMPLETE` | Chưa kiểm đủ | Không điều nào vướng nhưng thiếu dữ liệu, hoặc để trống ô |
| `WARNED` | Tính được, có cảnh báo | Thua lệnh này là vượt mức ngày, mức tuần hoặc mức cho mọi lệnh đang mở. Vẫn ra đủ số |
| `CLEAR` | Không vướng gì trong những điều bot kiểm được | Mọi thứ đều đọc được, không vướng, không vượt mức nào, và có khối lượng |

`CLEAR` không tô xanh và luôn kèm câu "Bot không biết lệnh này sẽ lãi hay lỗ". Kết quả hết hạn sau **1 phút tính từ lúc bấm**; đổi một ô hoặc lưu hồ sơ mới thì mất ngay.

## Vốn và các mức (DEC-73, DEC-87)

Không biết vốn trong hồ sơ nhập lúc đầu tuần, sáng nay hay vừa xong. Mọi mức đều tăng theo vốn đầu tuần, nên lấy vốn đầu tuần nhỏ nhất trong ba trường hợp là ra lệnh nhỏ nhất.

```
vốn đầu tuần = vốn hồ sơ − max(0, lỗ hôm nay − lỗ tuần)
vốn bây giờ  = vốn đầu tuần − lỗ tuần
vốn đầu ngày = vốn bây giờ + lỗ hôm nay
```

| Mức | Còn được lỗ | Dùng để |
| --- | --- | --- |
| Mỗi lệnh | vốn bây giờ × % mỗi lệnh | **Tính khối lượng** |
| Mọi lệnh đang mở | vốn bây giờ × % mỗi lệnh − lệnh đang mở | Cảnh báo |
| Ngày | vốn đầu ngày × % ngày − lỗ hôm nay − lệnh đang mở | Cảnh báo |
| Tuần | vốn đầu tuần × % tuần − lỗ tuần − lệnh đang mở | Cảnh báo |

Mọi phần trăm là số người dùng nhập, tới 100 %. Lệnh **không bị thu nhỏ** vì ba mức sau: người dùng muốn bot tính theo đúng số mình nhập, và bot cũng không khóa được tài khoản của họ. Chạm SL mà vượt mức nào thì kết luận là "có cảnh báo", nêu còn bao nhiêu và lệnh này mất bao nhiêu; mức đã hết sạch thì nêu cả khi không tính ra lệnh.

**Đòn bẩy vẫn là mức tối đa** (DEC-34, DEC-35): SL xa thì bot nêu mức thấp hơn để giá thanh lý cách giá vào ít nhất 1,5 lần khoảng SL, và trang ghi rõ "Bạn đặt tối đa x50. Với SL này bot tính x24". Khối lượng và số tiền mất khi chạm SL không đổi theo đòn bẩy; giữ nguyên x50 thì chỉ có thêm khả năng bị thanh lý trước khi tới SL. Phần này **khác** bảng tôi đưa lúc hỏi ý ("giữ đòn bẩy bạn nhập, cảnh báo"), chọn cách an toàn hơn và nói lại với người dùng.

Ô để trống: tính như 0 (ô tuần trống thì lấy bằng lỗ hôm nay) và luôn ra "chưa kiểm đủ".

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

- Ba ô đã lỗ và đang mở: đọc được tài khoản thật thì bot tự lấy, vốn là số nhỏ hơn giữa số dư ví và vốn người dùng nhập ([26](26-so-lai-lo.md)). Chưa có khóa hoặc đọc chưa đủ thì người dùng tự khai; sai thì kết quả sai theo.
- Chưa trừ ký quỹ các lệnh đang mở, nên có thể ra lệnh mà ví không còn đủ ký quỹ. Mức lỗ mỗi lệnh càng cao thì càng dễ gặp.
- Không còn thẻ "Tính thử" (RPF-03): phần này không hiện giá hòa vốn và lãi ở mức chốt lời.
- Số chỉ đúng với ký quỹ **isolated**. Bậc ký quỹ chép từ web, trượt giá là số giả định.
- Bộ lọc `PERCENT_PRICE` và giá đổi liên tục: sàn vẫn có thể từ chối lệnh vừa kiểm xong.
