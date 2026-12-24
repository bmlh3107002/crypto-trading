# 32. Rà các nhóm chiến lược và thử trên sàn demo

> 2026-12-24. **Người dùng đã duyệt cả năm điều** (*"Duyệt cả năm điều"*), thành DEC-88..92 ở [GD9](../giai-doan/GD9-testnet.md). Code xong (EXE-08), **chưa cài** lên máy Windows (DEC-92).
> Người dùng: *"hãy tìm hiểu tất cả các chiến lược và thử chạy demo đi"*.
> Đã kiểm trước đó, cả bốn không đạt: [13](13-kiem-chien-luoc.md), [16](16-thu-funding-buoc-1.md), [21](21-ban-dong-bi-bao-go.md), [22](22-xu-huong-20-dong.md). Ý tưởng đã xét: [15](15-y-tuong-v2.md), [19](19-y-tuong-v3.md).

## Kết luận trước

- **Không tìm được nhóm nào có bằng chứng đủ chắc là còn lãi sau phí** cho bot chỉ đánh BTC và ETH.
- **Vẫn chạy demo được**, để thử máy móc với nhiều kiểu vào và ra lệnh. Đề xuất ba luật: phá vỡ giá (đã có), đảo chiều, phá khung đầu ngày.
- **Phải chạy luân phiên, mỗi tuần một luật.** Bot chỉ giữ một lệnh một lúc, chạy chung thì chúng giành chỗ nhau.
- **Lãi hay lỗ trên demo không chọn được chiến lược cho tiền thật.** Số lệnh quá ít, và giá khớp ở demo không giống sàn thật.

## Các nhóm chiến lược

| Nhóm | Bằng chứng tìm được | Chạy demo? |
| --- | --- | --- |
| **Theo xu hướng:** phá đỉnh đáy, cắt đường trung bình, MACD | Đã kiểm hai lần, không đạt (13, 22). Một bài kiểm khác trên 14 hợp đồng Binance, khóa tham số từ 2024: Sharpe 0,44, khoảng tin cậy −0,80 tới 1,78 ([ABouns](https://github.com/ABouns/crypto-systematic-backtest)) | **Có**, `breakout-1` |
| **Đảo chiều:** RSI, Bollinger, mua đáy ngắn hạn | Yếu. Quantpedia: mua BTC ở đáy 10 ngày chạy không tốt từ 2/2022 tới 8/2024, trang không nói gì về phí ([Quantpedia](https://quantpedia.com/revisiting-trend-following-and-mean-reversion-strategies-in-bitcoin/)) | **Có**, `reversal-1` |
| **Phá khung đầu phiên** (opening range) | Không tìm được bài kiểm nào sau phí, chỉ có bài hướng dẫn | **Có**, `range-1` |
| **Theo giờ trong ngày** | Mua BTC lúc 22:00 UTC, giữ 2 giờ: 33 %/năm trong 2015–2021, nguồn ghi "chưa báo cáo phí" ([Quantpedia](https://quantpedia.com/strategies/intraday-seasonality-in-bitcoin/)). Mỗi ngày một vòng thì riêng phí 0,10 % đã khoảng 36 %/năm | Không, phí ăn hết |
| **Quán tính trong ngày** | Nửa giờ đầu báo trước nửa giờ cuối, có bài đăng tạp chí ([Shen và cộng sự, 2022](https://centaur.reading.ac.uk/100181)); mới đọc tóm tắt, không thấy nói về phí | Không, chưa đủ rõ để viết luật |
| **Thu funding hai chân** | Đã kiểm, không đạt (16) | Không, cần Spot |
| **Xếp hạng nhiều đồng** theo funding hoặc đà tăng | Theo funding, cùng bài của ABouns: Sharpe 0,27, sụt 39 %; phí gấp bốn thì −1,05 | Không, cần hàng chục đồng |
| **Đánh cặp ETH / BTC** | Kết quả các bài trái ngược nhau, nhạy với phí; không tìm được bài nào cho đúng cặp này trên Futures | Không, cần hai vị thế cùng lúc |
| **Bắt cú thanh lý dây chuyền** | Yếu, nghiêng về sai (15, ý C) | Không |
| **Theo sự kiện:** gỡ, niêm yết, mở khóa token | Gỡ: không đạt (21). Hai loại kia: funding ăn hết hoặc thiếu dữ liệu (19) | Không, demo chỉ dùng BTC, ETH |
| **SMC / ICT:** order block, FVG, quét thanh khoản | Chỉ có số do người bán chỉ báo hoặc người viết blog tự báo. Một người nói đã thử 50 bản rồi mới chọn | Không, luật vẽ tay, mỗi người hiểu một kiểu |
| **Học máy** | Một bài 2026: luật đoán dấu mất lãi khi tính phí 0,10 %, chỉ vài cấu hình có lọc còn lãi ([Bysik và Ślepaczuk](https://ideas.repec.org/p/arx/papers/2606.00060.html), mới đọc tóm tắt) | Không, dễ tự khớp vào quá khứ |
| **Lưới, DCA, nhân đôi lệnh** | Không có nghiên cứu độc lập. Gồng lỗ thì giá thanh lý bị kéo lại gần | **Không bao giờ:** trái luật SL và mức lỗ mỗi lệnh |
| **Lướt sóng rất ngắn, tạo thanh khoản** | Cần nhanh cỡ mili giây và phí thấp | Không, bot đọc nến sau 27–46 giây |

**Bằng chứng ngược lại, phải nói:** một bài đăng tạp chí thử 75.360 luật kỹ thuật và báo có luật hơn mua giữ sau phí, ngoài mẫu ([Deprez và Frömmel, 2024](https://ideas.repec.org/a/eee/reveco/v93y2024ipbp858-874.html)). Mới đọc được tóm tắt: không biết luật nào, dữ liệu tới năm nào. Hơn mua giữ cũng chưa phải là có lãi.

## Ba luật đề xuất

Số lấy theo mặc định phổ biến, **không dò từ dữ liệu**. Cả ba dùng nến H4 đã đóng của sàn thật, vào trong 60 phút, theo mọi cổng chặn và năm số tiền giả đang có.

| | `breakout-1` (đã có) | `reversal-1` (mới) | `range-1` (mới) |
| --- | --- | --- | --- |
| **Mua** | Đóng trên đỉnh 20 nến | Đóng dưới dải Bollinger dưới (20, 2) **và** RSI(14) dưới 30 | Nến 7–11 giờ sáng VN là khung; nến H4 đầu tiên sau đó đóng **trên** khung |
| **Bán** | Đóng dưới đáy 20 nến | Đóng trên dải trên **và** RSI trên 70 | Nến đầu tiên đóng **dưới** khung |
| **SL** | 2 ATR, dời theo 10 nến | 2 ATR, đứng yên | Đầu kia của khung |
| **Thoát** | Chạm SL | Nến đóng về tới đường trung bình 20, hoặc sau 5 ngày | 7 giờ sáng hôm sau |
| **Giá được chạy xa** | 0,5 ATR | 0,5 ATR | 0,5 ATR hoặc nửa khoảng SL, lấy số nhỏ |
| **Thử được gì của máy** | Dời SL | Thoát theo điều kiện | Thoát theo giờ, lệnh dày hơn |

`range-1` xét các nến đóng lúc 15, 19, 23 và 3 giờ VN; mỗi cặp tối đa một lệnh mỗi ngày.

## Đã đếm, chưa tính lãi lỗ

Đếm trên nến H4 của sàn thật, 12/2024 – 11/2026. **Cố ý không tính lãi lỗ**: xem lãi lỗ quá khứ là dùng lượt thử thứ năm (DEC-70).

| | BTC, lệnh / năm | ETH, lệnh / năm | Giữ, trung vị | SL trung vị BTC / ETH | Chi phí khi chạm SL, BTC / ETH |
| --- | --- | --- | --- | --- | --- |
| `breakout-1` | 75 | 72 | 48 giờ | 2,4 % / 3,8 % | 0,09 R / 0,06 R |
| `reversal-1` | 60 | 62 | 28–32 giờ | 2,6 % / 4,0 % | 0,09 R / 0,06 R |
| `range-1` | 318 | 316 | 12 giờ | 1,5 % / 2,3 % | 0,15 R / 0,09 R |

- **Chạy chung thì hỏng:** `range-1` chiếm gần hết chỗ, `reversal-1` chỉ còn khoảng 11 trên 122 lệnh mỗi năm.
- **`reversal-1` luôn có tín hiệu đúng lúc `breakout-1` đang giữ cùng cặp** (244 / 244 lần). Tài khoản một chiều (DEC-37) không giữ được hai lệnh ngược nhau trên một cặp.
- **Luân phiên theo tuần:** khoảng 28, 20 và 119 lệnh mỗi năm. Đếm thô, chưa tính cổng chặn.

## Demo nói lên được gì

- **Được:** bot vào, đặt SL, thoát và ghi sổ đúng với ba kiểu lệnh khác nhau.
- **Không:** luật nào có lãi. Lãi mỗi lệnh dao động khoảng 1,9 R (suy từ 538 lệnh của `breakout-1`). Muốn nhận ra lợi thế 0,1 R cần khoảng 2.200 lệnh; 0,3 R cần khoảng 240 lệnh.
- **Rất dễ ăn may:** ba luật đều không có lợi thế, mỗi luật 25 lệnh, vẫn có 88 % khả năng ít nhất một luật đang lãi, và 51 % khả năng một luật lãi trên 0,3 R mỗi lệnh.
- **Dữ liệu từ 12/2026 đang để dành làm bài kiểm cuối** (15, 19). Nhìn lãi lỗ demo rồi chọn luật là làm hỏng phần để dành đó.

## Quyết định (đã duyệt)

| DEC | Nội dung | Vì sao |
| --- | --- | --- |
| 88 | `reversal-1`, `range-1` được ra lệnh **chỉ trên sàn demo** như DEC-80. `PASSED` vẫn rỗng | Chưa luật nào qua bài kiểm |
| 89 | Luân phiên mỗi tuần một luật, đổi lúc 7 giờ sáng thứ Hai. Lệnh đang giữ thì giữ tới khi đóng theo luật của nó | Không giành chỗ, sổ rõ lệnh nào của luật nào |
| 90 | Vẫn đủ 100 lệnh tập trước. Vòng đầu **ba tuần** thay cho 14 ngày chỉ có phá vỡ giá | Mỗi luật chạy ít nhất một tuần |
| 91 | Lãi lỗ demo **không** dùng để chọn luật cho tiền thật. Không tính là lượt thử thứ năm, vì không kiểm trên quá khứ | Tránh ăn may |
| 92 | Cài lên máy Windows **sau 22:23 ngày 29/12** | Cài sớm thì 5 ngày của Gate GĐ1 đếm lại từ đầu |

## Đã làm

| Phần | Vị trí |
| --- | --- |
| Hai luật, hàm thuần của nến đã đóng | `strategy/reversal.py`, `strategy/day_range.py`; phần chung `strategy/h4.py` |
| Lịch luân phiên, giờ tự đóng của từng luật | `strategy/rotation.py` |
| Chỉ duyệt luật tới lượt (`NOT_TURN`) | `risk/approval.py`, `orchestrator/approver.py` |
| Thoát khi về đường trung bình | `execution/auto.py` (`_follow_rule`) |
| Lượt của tuần, lãi lỗ từng luật | `GET /api/bot`, trang Tiền giả, Telegram |

**Chi tiết của luật mà văn bản duyệt chưa nói hết**

- **Bollinger:** độ lệch chuẩn chia cho 20 (cả tập, không phải mẫu), 20 nến gồm cả nến tín hiệu. RSI kiểu Wilder. Đóng **đúng bằng** dải, hoặc RSI đúng 30 / 70, thì chưa phải tín hiệu.
- **Thoát của `reversal-1`:** xét mọi nến H4 đóng sau lúc vào, đóng bằng hoặc qua trung bình 20 nến của chính lúc đó là đóng lệnh. Bot tắt vài nến thì khi bật lại vẫn xét đủ các nến đó.
- **Khung của `range-1`:** đóng đúng bằng mép khung thì chưa phải phá khung. Đã có một nến đóng ngoài khung thì trong ngày không còn tín hiệu nào nữa, kể cả phía ngược lại.
- **7 giờ sáng là giờ thu funding** (0 giờ UTC). `range-1` luôn đóng ngay **sau** giờ đó vài giây nên lần nào cũng trả hoặc nhận một lần funding, và sổ ghi xong chậm khoảng một phút vì đợi sàn chốt số.
- **Lượt tính theo giờ nến đóng**, tính thẳng từ mốc thứ Hai 04/01/2027 nên không lưu ở đâu, sập máy vẫn đúng.

| Tuần bắt đầu 7 giờ sáng | Luật |
| --- | --- |
| 28/12/2026 | `range-1` (trước vòng đầu; bot còn lệnh tập hoặc chưa cài bản này) |
| **04/01/2027** | `breakout-1` |
| 11/01 | `reversal-1` |
| 18/01 | `range-1`, hết vòng đầu lúc 7 giờ sáng 25/01 |

**Khác với danh sách việc lúc đề xuất:** không thêm trường vào khuôn đề xuất lệnh. Kết quả cũ của `breakout-1` đã lưu, đổi khuôn thì `ct-replay` tính lại sẽ không khớp. Thay vào đó `level` của `reversal-1` là chính SL (giá qua đó thì đề xuất hết đúng), còn giờ thoát suy từ tên luật và giờ nến đóng.

**Mỗi luật một loại job riêng** (`STRATEGY`, `STRATEGY_REVERSAL`, `STRATEGY_RANGE`): chung một loại thì lỗi của luật này bị lần chạy tốt của luật kia che mất trong cảnh báo.

## Giới hạn

- Phần lớn nguồn là bài tự công bố, chưa phản biện. Hai bài không mở được: Hudson và Urquhart, và một bài SSRN về SOL. Một bài Zenodo tải được nhưng không đọc được chữ.
- Danh sách nhóm là các nhóm thường gặp, không phải mọi chiến lược từng có.
- Khoảng 1,9 R là của `breakout-1`; hai luật mới có thể khác. Phép tính ăn may coi các lệnh độc lập.
