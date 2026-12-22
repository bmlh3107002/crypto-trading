# Phân tích kỹ thuật bản luật (ANA-01, TEC-01..04)

> Code: `backend/src/crypto_trading/analysts/`, `contracts/analyst.py`. Phiên bản `technical-2` (`technical-1` chưa có khung lớn). Nguồn ý tưởng: `gold_trading@72b7dd2` `analysts/indicators.py`, `analysts/technical.py`, `analysts/technical_ext.py`, `market/quality.py`, `contracts/analyst.py`.

**Chỉ mô tả giá đang thế nào.** Không dự báo, không ra tín hiệu mua/bán, không đụng cổng chặn mở lệnh. Mọi ngưỡng là quy ước khởi đầu lấy từ bot vàng, **chưa hiệu chỉnh trên crypto**; có ích hay không thì kiểm ở GĐ6.

## Khung chung cho mọi bản phân tích

- Chạy như một job của bộ điều phối, kết quả là `AnalystOutput` lưu nguyên JSON trong `job_log.result`. Không có bảng mới; `ct-replay` tính lại và so được ngay.
- `data_quality` (0–1) chỉ nói **dữ liệu đầu vào** tốt tới đâu, **không phải** xác suất hay độ tin cậy dự báo.
- Dữ liệu hỏng → `status` khác `HEALTHY`, `data_quality = 0`, **không có đặc trưng nào** (contract cấm), `drivers` ghi lý do.
- Hết hạn: `usable_at(now)` sai khi quá `expires_at`. Bản dùng kết quả (GĐ4) phải gọi hàm này.
- `input` ghi số nến, nến đầu/cuối, số nến từng bị sàn sửa và mã băm, để truy lại.
- Đổi công thức hay ngưỡng → tăng `VERSION`. Kết quả cũ giữ nguyên.

## Đầu vào

Đúng **500 nến H1 đã đóng gần nhất** (khoảng 21 ngày), đã biết tại lúc tính, từ sàn thật (DEC-12). Số nến cố định vì EMA, RSI, ATR phụ thuộc điểm bắt đầu.

| Mã | Khi nào | `status` |
| --- | --- | --- |
| `NO_CANDLES` | Không có nến | `MISSING` |
| `STALE_INPUT` | Thiếu nến vừa đóng quá 2 phút | `STALE` |
| `INSUFFICIENT_HISTORY` | Dưới 500 nến | `INVALID` |
| `MISSING_CANDLES` | Thiếu dù chỉ một nến ở giữa (crypto chạy 24/7) | `INVALID` |
| `FROZEN_PRICE` | 4 nến liền giống hệt nhau | `INVALID` |

Cờ chất lượng, hạ `data_quality` xuống 0,5 nhưng vẫn có kết quả: `EXTREME_BAR` (một trong 24 nến cuối có biên độ ≥ 8 lần trung vị), `ZERO_VOLUME`. Nến cực đoan ở crypto thường là giao dịch thật (thanh lý dây chuyền), nên không bỏ ra khỏi phép tính.

## Kết quả

| Đặc trưng | Cách tính |
| --- | --- |
| `ema20`, `ema50`, `rsi14`, `atr14` | EMA khởi tạo bằng trung bình cộng; RSI và ATR làm mượt Wilder |
| `trend` | `UP`: EMA20 > EMA50, giá > EMA50, và EMA50 dốc lên > 0,1 ATR trong 10 nến. `DOWN` ngược lại. Còn lại `FLAT` |
| `swings` | Đỉnh/đáy cao/thấp hơn hẳn 3 nến mỗi bên. 3 nến cuối không bao giờ là đỉnh/đáy, nên không nhìn trước |
| `structure` | Hai đỉnh và hai đáy cuối cùng cao dần: `BULLISH`; thấp dần: `BEARISH`; lẫn lộn: `MIXED`; chưa đủ: `UNKNOWN` |
| `support`, `resistance` | Vùng gần giá nhất, gom đỉnh/đáy cách nhau ≤ 0,5 ATR, rộng tối đa 1 ATR, chạm ≥ 2 lần. Không có → `null`. Vùng đang chứa giá thì không tính là bên nào |
| `vol_ratio` | ATR hiện tại / trung vị ATR của cửa sổ. ≥ 2 → cờ rủi ro `HIGH_VOLATILITY` |

`drivers` còn có `RSI_OVERBOUGHT` (≥ 70), `RSI_OVERSOLD` (≤ 30).

## Khung lớn H4, D1 (TEC-04)

- Mỗi khung lấy đúng 500 nến đã đóng **tại hoặc trước `as_of`** của H1, tính `trend` bằng đúng luật ở bảng trên và qua đúng cổng chất lượng ở trên.
- Phải có **đúng nến khung lớn vừa đóng gần nhất**. Chưa có thì khung đó là "chưa biết", không dùng tạm nến trước. Lúc 0h, 4h, 8h… (UTC) nến H4 có thể về sau nến H1 vài giây, nên nến H4 và D1 về cũng làm bản phân tích chạy lại; kết quả cuối có đủ cả ba khung.
- Một khung lớn chưa biết → phần H1 vẫn dùng được, thêm cờ `HIGHER_TF_UNKNOWN`, `data_quality` còn 0,5.

| `alignment` | Nghĩa |
| --- | --- |
| `ALIGNED` | H1 cùng chiều cả H4 và D1 |
| `AGAINST` | H1 ngược chiều ít nhất một khung (kể cả khi khung còn lại chưa biết) |
| `PARTIAL` | Không khung nào ngược, nhưng có khung đi ngang |
| `UNKNOWN` | Không thấy khung nào ngược, nhưng có khung chưa biết. Không bao giờ gọi là thuận |
| `NO_TREND` | H1 không rõ hướng |

Đo trên nến thật, từ lúc đủ 500 nến ngày (khoảng 230 ngày gần nhất, 790 thời điểm mỗi cặp):

| | BTC | ETH |
| --- | --- | --- |
| `ALIGNED` / `AGAINST` | 30 % / 34 % | 33 % / 30 % |
| `PARTIAL` / `NO_TREND` | 15 % / 21 % | 14 % / 23 % |

Xu hướng H4 và D1 khớp cách tính độc lập bằng pandas ở mọi thời điểm. Giai đoạn này giá giảm nhiều hơn tăng (D1 đi xuống khoảng 49 % thời gian), nên tỉ lệ trên không đại diện cho mọi thị trường.

## Đo trên 2 năm nến thật (8.514 cửa sổ, cứ 4 giờ một lần)

| | BTC | ETH |
| --- | --- | --- |
| Lên / xuống / đi ngang | 37 % / 41 % / 22 % | 37 % / 41 % / 23 % |
| Có vùng hỗ trợ / kháng cự | 91 % / 93 % | 91 % / 94 % |
| `HIGH_VOLATILITY` | 3,7 % | 4,1 % |
| `EXTREME_BAR` | 3,0 % | 3,2 % |

EMA, RSI, ATR, độ dốc và `vol_ratio` khớp cách tính độc lập bằng pandas ở 1/8 số cửa sổ (chỉ lệch do làm tròn).

## Giới hạn

- `alignment` chỉ nói các khung có cùng chiều hay không. Chưa biết thuận khung lớn có tốt hơn hay không; việc đó kiểm ở GĐ6.
- `trend` và `structure` có thể trái nhau. Bản này không hòa giải, chỉ nêu cả hai.
- Vùng hỗ trợ/kháng cự lấy từ 21 ngày nên khá dày: hơn 90 % thời gian có vùng ở mỗi phía. Chưa biết vùng nào thật sự có tác dụng.
- Tính bằng số thực (float): không dùng các số này làm giá đặt lệnh.
