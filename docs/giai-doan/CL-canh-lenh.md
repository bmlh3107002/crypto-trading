# Nhánh canh lệnh tự đánh

> Người dùng tự quyết hướng và tự đặt lệnh trên Binance. Bot tính toán, kiểm luật, cảnh báo. Bot **không** gửi, sửa, hủy lệnh nào và **không** nêu hướng mua / bán.
> Kế hoạch 5 bước (duyệt 2026-12-23): [`../ke-hoach/canh-lenh-ke-hoach.md`](../ke-hoach/canh-lenh-ke-hoach.md). Nhánh này chạy riêng, không phải một giai đoạn trong lộ trình GĐ0–GĐ10.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-71 | Mở nhánh này khi các Gate GĐ0–GĐ6 còn mở. Các Gate đó **không** coi là đạt | Đã chốt |
| DEC-72 | Với lệnh tự đánh, quyết định cũ đổi như bảng "Quyết định cũ" trong kế hoạch: DEC-32, 42, 64 chỉ cho lệnh tự động; DEC-02, 36, 60, 61 đổi một phần; DEC-08, 09, 11 thêm khóa thứ hai chỉ để xem. Mức 2 %, 5 %, 10 %, x30 giữ nguyên | Đã chốt |
| DEC-73 | Bước 1 lấy vốn từ hồ sơ rủi ro; người dùng nhập đúng số tiền thật đang để ở ví Futures. Không rõ vốn nhập lúc nào thì tính theo cách ra lệnh **nhỏ nhất** | Đã chốt |
| DEC-74 | Bước 2 trở đi dùng khóa API riêng để xem, không làm sổ lãi lỗ nhập tay | Đã chốt |
| DEC-75 | Mốc cảnh báo: thiếu SL sau 1 phút, giá đi 2/3 đường tới giá thanh lý, đã dùng 80 % mức lỗ; nhắc lại mỗi 15 phút | Đã chốt |
| DEC-76 | Rủi ro của lệnh đang mở tính theo SL hiện có trên sàn | Đã chốt |

DEC-71..76: người dùng duyệt cả bảng ngày 2026-12-23, lý do ở kế hoạch.

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| MAN-01 | Kiểm lệnh trước khi vào: phép tính và luật | `[x]` | `risk/check.py`, `api/trade_check.py`, `EntryGate.coming`; thiết kế [23](../thiet-ke/23-kiem-lenh.md) |
| MAN-02 | Thẻ "Kiểm lệnh" trên trang Rủi ro | `[x]` | `TradeCheckCard.tsx` |
| MAN-03 | Đọc tài khoản bằng khóa chỉ để xem (bước 2) | `[ ]` | |
| MAN-04 | Canh lệnh đang mở, báo Telegram (bước 3) | `[ ]` | |
| MAN-05 | Sổ lãi lỗ ngày / tuần lấy từ sàn (bước 4) | `[ ]` | |
| MAN-06 | Nhìn lại: tin tóm tắt, thống kê (bước 5) | `[ ]` | |

## Bảng case (bước 1)

Test: `tests/test_trade_check.py`, `tests/test_entry_gate.py`, `TradeCheckCard.test.tsx`.

| Mã | Case | Hành vi |
| --- | --- | --- |
| CL-C01 | Lệnh mua và bán bình thường | Khớp số tính tay và chương trình viết riêng |
| CL-C02 | SL sai phía, bằng giá vào, lệch bước giá, quá xa; SL quá gần | Vướng luật, nói rõ sai gì. Quá gần: vẫn tính, cho thấy lỗ gần như toàn là phí |
| CL-C03 | Gõ nhầm giá; giá đang chạy đã qua SL | Vướng luật, hoặc "chưa kiểm đủ" nếu có thể là lệnh chờ |
| CL-C04 | Vốn không đủ lệnh nhỏ nhất hoặc không đủ ký quỹ | Vướng luật, nêu số cần |
| CL-C05 | Giá đứng, thiếu bộ lọc sàn, không đọc được lịch | "Chưa kiểm đủ", không so với số cũ |
| CL-C06 | Chưa có hồ sơ rủi ro | "Chưa kiểm đủ", không ra số nào |
| CL-C07 | Đang hoặc sắp ra tin mạnh | Đang chặn: vướng luật. Trong 4 giờ tới: báo trước |
| CL-C08 | Để trống ba ô | Số tính như 0 nhưng luôn ra "chưa kiểm đủ", nói rõ ô nào trống |
| CL-C09 | Gần hoặc chạm mức ngày / tuần; lệnh đang mở chiếm chỗ | Thu nhỏ lệnh; hết chỗ thì vướng luật |
| CL-C10 | Không rõ vốn nhập lúc nào | Tính cách ra lệnh nhỏ nhất |
| CL-C11 | Nhiều luật vướng cùng lúc | Nêu đủ, giá gõ nhầm nêu đầu tiên |
| CL-C12 | Kết quả cũ còn trên màn hình, máy ngủ dậy, trả lời về muộn | Mất sau 1 phút, mất khi đổi ô, không lẫn bộ số |
| CL-C13 | Chữ giống lời khuyên mua / bán, mã chưa có chữ | Test quét chữ và quét đủ mã |
| CL-C14 | Testnet hỏng, nến trễ, Safety `PAUSED` | Không làm lệnh tự đánh bị đỏ |
| CL-C15 | Mất kết nối | "Đây là chưa biết", bấm lại được |

## Việc tiếp theo

1. Người dùng dùng thử bước 1 trên máy Windows, báo chỗ nào khó hiểu hoặc sai.
2. Bước 2 (MAN-03): gọi thử các đường đọc tài khoản còn chưa rõ, cần người dùng tạo khóa riêng chỉ để xem. **Cài lên máy Windows sau 22:56 ngày 28/12**, để không cắt ngang 5 ngày của Gate GĐ1.

## Nhật ký

### 2026-12-23 — Bước 1: kiểm lệnh trước khi vào (MAN-01, MAN-02, DEC-71..76)

- **Đối chiếu:** 60.000 lệnh ngẫu nhiên so với chương trình viết riêng (`tests/check_oracle.py`, tính bằng phân số, không gọi hàm của hệ thống): không lệch lệnh nào.
- **Trên bản chạy thử, giá thật:** vốn 1.000, mua ETH 1.486,07, SL 1.440 → 0,394 ETH, x19, thanh lý 1.415,28, lỗ 20,00 USDT; chương trình riêng ra cùng số. Xem cả khổ 375 px, không tràn ngang.
- **Lỗi tự tìm ra:** cặp bị sàn ngừng thì ban đầu báo thêm "đang dùng bộ lọc cũ", sai lý do.
- **Đổi chữ:** ô vốn trong hồ sơ từ "Vốn giả lập" thành "Vốn ở ví Futures", vì giờ dùng cho lệnh thật.
- **Đột biến:** backend 101/101 (lần đầu lọt 9), giao diện 34/34 (lần đầu lọt 5). Chỗ lọt vì thừa code thì bỏ code thừa, còn lại thêm test.
- **Lên máy Windows 22:55 cùng tối**, bản `5a7a736` (có cả phần của GĐ0): 5 container chạy, đồng hồ lệch 99 ms, hai cặp `TRADING`. Người dùng chọn cập nhật ngay, 5 ngày của Gate GĐ1 đếm lại từ lúc này.
