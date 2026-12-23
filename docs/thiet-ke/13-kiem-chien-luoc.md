# Kiểm chiến lược v1 trên dữ liệu 2020 – 2026

> **Phần "Quy ước" viết và commit trước khi tải dữ liệu đoạn A, B** (2026-12-23). Điều kiện đạt: DEC-44, ở [`12-chien-luoc-v1.md`](12-chien-luoc-v1.md). Code: `backend/src/crypto_trading/backtest/`, lệnh `ct-backtest`.
> Chạy chính thức **một lần**. Sửa code sau khi đã xem kết quả thì phải ghi lại ở đây: sửa gì, vì sao, số trước và sau.

## Quy ước

**Dữ liệu.** Nến 1 phút và funding theo tháng của hợp đồng USDⓈ-M, BTCUSDT và ETHUSDT, từ kho công khai data.binance.vision, 01/2020 – 11/2026 (332 file). Đoạn C dừng ở 30/11/2026 thay vì tới tháng 12, vì kho chưa có funding tháng 12.

- Nến H4 ghép từ nến 1 phút. Phút thiếu thì để thiếu, không nội suy; khung 4 giờ không có phút nào thì không có nến, và chiến lược đứng ngoài tới khi lại đủ 500 nến liền nhau.
- File thiếu, dòng trùng, giá vô lý → dừng, không tự sửa.

**Vào lệnh**

- Tín hiệu do đúng hàm `evaluate` đang chạy thật, trên từng nến H4.
- Bot biết nến sau **1 phút** (đo thật: 27–46 giây). Từ phút đó tới hết phút thứ 59, mỗi phút xét lại một lần; đủ điều kiện thì vào ở **giá mở của phút đó** cộng trượt giá. Quyết định chỉ dùng giá của các phút trước.
- Phút không có giao dịch thì không vào.
- Cổng chặn dùng lại được: giá chạy mạnh (DEC-24, cùng hàm với bản chạy thật) và funding (DEC-25).
- Funding dự kiến của quá khứ không có. Thay bằng **mức vừa thu gần nhất**, là số đã biết lúc đó.
- Hai cặp cùng có tín hiệu ở một nến thì chọn ETH và bỏ hẳn BTC của nến đó, kể cả khi ETH rồi không vào được.
- Lúc bot biết nến mà lệnh cũ chưa ra thì bỏ hẳn tín hiệu của nến đó.

**Ra lệnh**

- Giá chạm SL trong một phút nào thì khớp ở mức SL cộng trượt giá. Phút đó mở cửa đã vượt SL thì khớp ở giá mở, xấu hơn. Tính cả phút vừa vào lệnh.
- SL mới có hiệu lực 1 phút sau khi nến H4 đóng.
- Lệnh còn mở ở cuối dữ liệu thì đóng ở giá cuối.

**Tiền**

- Chi phí theo DEC-38: phí 0,05 % mỗi chiều, trượt giá 0,02 % lúc vào, 0,10 % lúc ra. Funding là số thật, trả hoặc nhận ở mỗi kỳ thu trong lúc giữ.
- **1 R** = khoảng giá từ lúc quyết định vào tới SL ban đầu. Lãi mỗi lệnh = lãi sau mọi chi phí, chia cho 1 R.
- Vốn chạy bằng đúng `size_order`, bắt đầu 10.000 USDT, trần x30, lãi gộp vào vốn. Sụt vốn tính cả lãi / lỗ chưa chốt mỗi khi nến H4 đóng.
- Bộ lọc của sàn và bậc ký quỹ dùng bản 12/2026 cho cả 7 năm.

**Xét năm điều kiện**

| Điều kiện (DEC-44) | Cách tính |
| --- | --- |
| 1. Đủ lệnh | ≥ 400 lệnh trên cả ba đoạn |
| 2. Lãi rõ ràng | Cận dưới 95 % trên 0 ở **cả hai** cách: trung bình ± 1,96 sai số chuẩn, và bốc lại theo tháng 10.000 lần (các lệnh gần nhau không độc lập). Chặt hơn văn bản đã duyệt một chút, theo hướng an toàn |
| 3. Lãi ở B và C | Trung bình của riêng từng đoạn > 0, chia theo giờ vào lệnh |
| 4. Trượt giá gấp đôi | Trung bình vẫn > 0 với 0,04 % và 0,20 % |
| 5. Sụt vốn ≤ 30 % | Có ít nhất một mức trong 2 %, 1 %, 0,5 % không vượt 30 %; nêu mức nào |

**Chỉ để đọc, không dùng để xét hay chọn số:** bốn bộ số lân cận (10/5, 55/20, SL 1,5 và 3 ATR); bỏ hết cổng chặn; SL khớp ở giá xấu nhất của phút; 300 lần vào lệnh ngẫu nhiên cùng tần suất, cùng tỉ lệ mua / bán, cùng cách ra; lệnh ra trong 15 phút sau giờ công bố tin.

**Không mô phỏng được**

- Cổng chặn theo lịch tin trước 2024, chênh lệch mua / bán, bảo trì sàn, nguồn dữ liệu chết. Cổng tin gần như không đụng tới vào lệnh: nến H4 đóng lúc 12:00 hoặc 16:00 UTC, bot vào lúc 12:01, 16:01, còn khoảng chặn sớm nhất bắt đầu 12:15.
- SL thật kích hoạt theo giá mark; ở đây dùng giá khớp, thường chạm sớm hơn khi giá giật.
- Ngưỡng dừng ngày 5 % và tuần 10 % chưa có trong code (bước 5). Báo cáo đếm số lệnh lẽ ra bị chặn.

## Tự kiểm trước khi có dữ liệu thật

- **Giá ngẫu nhiên 7 năm** (không thể có lãi): lãi trước chi phí +0,058 R và −0,070 R, sai số ±0,09 → không thấy dấu hiệu nhìn trước tương lai.
- **Giá có xu hướng dựng sẵn:** đạt cả năm điều kiện → bài kiểm nhận ra được khi có lợi thế thật.
- **Chương trình thứ hai**, viết khác hẳn và không dùng code của dự án, ra đúng từng lệnh trên ba bộ giá giả, gồm một bộ có thiếu phút, giá giật, funding cao.
- **Lỗi tự tìm ra:** giá `nan` lọt qua bước kiểm nến; funding thiếu một kỳ vẫn được dùng. Đã sửa cả hai.

## Kết quả

Chưa chạy.
