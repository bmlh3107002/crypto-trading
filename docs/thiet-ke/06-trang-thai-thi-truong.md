# Trạng thái thị trường bản luật (REG-01)

> Code: `backend/src/crypto_trading/analysts/regime.py`, ADX ở `analysts/indicators.py::adx`. Phiên bản `regime-2`. Khung chung, cổng chất lượng nến, cờ dữ liệu: [`05-phan-tich-ky-thuat.md`](05-phan-tich-ky-thuat.md). Nguồn ý tưởng: `gold_trading@72b7dd2` `analysts/regime.py`, `docs/thiet-ke/29-regime-analyst.md`.

Nói đoạn giá **vừa qua** (khoảng 1–2 ngày) thuộc loại nào: có xu hướng, đi ngang hay biến động cao. **Không dự báo**, không ra tín hiệu mua/bán, không đụng cổng chặn mở lệnh.

## Luật

Đầu vào: đúng **753 nến H1 đã đóng gần nhất** (khoảng 31 ngày) = 14 nến khởi động ATR + 500 ATR để lấy trung vị + 240 nến được gán nhãn lại. Thiếu một nến, nến cũ, giá đứng → không có kết quả, như phân tích kỹ thuật.

| Thứ tự | Nhãn | Vào khi | Ra khi |
| --- | --- | --- | --- |
| 1 | `HIGH_VOL` | ATR14 ≥ 2,0 lần trung vị 500 ATR gần nhất | xuống dưới 1,8 lần |
| 2 | `TREND` | ADX14 ≥ 25 | ADX14 ≤ 20 |
| 3 | `RANGE` | còn lại | |

- **Hướng** (chỉ khi `TREND`): bên lớn hơn giữa +DI và −DI, nhưng chỉ nói khi đủ rõ: `DX = 100 · \|+DI − −DI\| / (+DI + −DI) ≥ 20`. Đã rõ thì giữ tới khi hai đường cắt nhau. Còn lại là **chưa rõ** (`direction = null`, driver `DIRECTION_UNCLEAR`).
- `near_threshold`: ADX trong (20; 25) hoặc biến động trong [1,8; 2,2) → nhãn dễ đổi. Không hạ `data_quality`, vì đó là chuyện của thị trường chứ không phải dữ liệu xấu.
- `regime_since`, `direction_since`: giờ đóng của nến đầu tiên trong đoạn, tức lúc bot biết được. Hai mốc riêng vì hướng hay mới hơn nhãn. Quá 168 nến (7 ngày) → `null`, không đoán.
- `HIGH_VOL` gắn cờ rủi ro `HIGH_VOLATILITY`, cùng mã với phân tích kỹ thuật.

## Vì sao chọn như vậy (đo trên 2 năm nến H1 thật, 22/12/2024 – 22/12/2026)

**1. ADX không tách được xu hướng thật khỏi ngẫu nhiên.** Xáo trộn thứ tự nến (mất hết xu hướng thật) mà tỉ lệ vẫn gần như cũ:

| ADX ≥ 25 | Nến thật | Nến xáo trộn |
| --- | --- | --- |
| BTC | 49,7 % | 50,4 % |
| ETH | 49,5 % | 49,2 % |

Ngưỡng 30 cũng vậy; ngưỡng 40 chỉ hơn 1–2 điểm. Nên giữ 25 / 20 theo quy ước của Wilder, và **không có căn cứ dữ liệu** nào để nói số nào tốt hơn.

**2. Nhãn chỉ nói về quá khứ, trừ biến động.**

| Sau 24 giờ | BTC | ETH |
| --- | --- | --- |
| `TREND`: giá đi tiếp cùng hướng | 50,0 % | 47,2 % |
| Biến động sau `HIGH_VOL`, so với trung bình | 1,68 lần | 1,39 lần |
| Biến động sau `RANGE`, so với trung bình | 0,90 lần | 0,92 lần |

→ GĐ4 **không được** coi `TREND` là lý do vào lệnh theo hướng đó. `HIGH_VOL` thì có thông tin thật: biến động lớn thường còn kéo dài.

**3. Vùng đệm giảm nhấp nháy.** Một ngưỡng duy nhất: nhãn đổi 0,95 lần/ngày, 11 % số đoạn chỉ dài 1–2 nến. Có vùng đệm: 0,59 lần/ngày, không quá 1 %.

**4. Hướng chỉ nói khi đủ rõ** (lý do có `regime-2`). `regime-1` lấy thẳng dấu +DI / −DI; ngay kết quả thật đầu tiên của BTC đã ghi "đi lên" trong khi +DI 24,9 và −DI 23,8. Lúc hai bên sát nhau như vậy, dấu chỉ trùng chiều giá 24 giờ qua ở 55–58 % số lần, gần như tung đồng xu.

| Trong lúc `TREND` | Chỉ lấy dấu | Phải rõ (đang dùng) |
| --- | --- | --- |
| Trùng chiều giá 24 giờ qua | 87–88 % | 92 % |
| Đoạn cùng hướng chỉ dài 1–2 nến | 25–29 % | 3 % |
| Ghi "chưa rõ" | 0 % | 12–13 % |

**Tỉ lệ các nhãn:** BTC có xu hướng 57,5 %, đi ngang 38,1 %, biến động cao 4,5 %; ETH 58,0 % / 37,3 % / 4,7 %. Sát ngưỡng khoảng 23 % thời gian.

## Khác bot vàng

| Bot vàng | Ở đây | Lý do |
| --- | --- | --- |
| Nến M15, nền 960 nến | Nến H1, nền 500 ATR (~21 ngày) | Khung chính H1; cùng nền với phân tích kỹ thuật để hai thẻ không nói khác nhau về biến động |
| ADX 20–25: gán nhãn gần nhất | Giữ nhãn đang có | Mục 3 |
| Hướng theo dấu +DI / −DI | Phải đủ rõ, có mốc thời gian riêng | Mục 4 |
| Có `RISK_OFF`, bảng trọng số Fusion | Chưa có | Chưa có bản phân tích vĩ mô và Fusion (GĐ4). Không suy `RISK_OFF` từ giá |
| `confidence` | `data_quality` | Không phải xác suất |

## Giới hạn

- ADX là số trễ: giá đã quay đầu mà nhãn có thể vẫn là `TREND` thêm nhiều giờ.
- Có thể khác thẻ Phân tích kỹ thuật (EMA): khi cả hai nói được hướng thì hơn 90 % số lần cùng hướng. Không hòa giải, chỉ nêu cả hai.
- Hai năm này có 730 ngày và các mốc giờ liền nhau rất giống nhau, nên chênh vài điểm phần trăm ở bảng trên không có ý nghĩa thống kê.
