# Vị thế thị trường Futures (POS-01)

> Code: `backend/src/crypto_trading/analysts/positioning.py`. Phiên bản `positioning-1`. Số liệu gốc: bảng `market_metrics` (ING-08, ING-09). Khung chung: [`05-phan-tich-ky-thuat.md`](05-phan-tich-ky-thuat.md). Ý tưởng: `gold_trading@72b7dd2` `analysts/positioning.py`.

Nói open interest (OI), tỷ lệ long/short và funding **đang khác thường ngày ra sao**, cho từng cặp. **Không** ra tín hiệu mua/bán, **không** đụng cổng chặn.

## Luật

| Số | So với | Nhãn |
| --- | --- | --- |
| OI (theo coin) | 24 giờ trước | tăng / giảm từ 3 % |
| Giá | 24 giờ trước | tăng / giảm từ 1,5 % |
| Phía mua: mọi tài khoản; vị thế tài khoản lớn | 672 giờ (28 ngày) gần nhất | cao hơn thường khi cao hơn từ 90 % số giờ; thấp hơn thường khi từ 10 % trở xuống |
| Funding, quy về 8 giờ | mức gốc 0,01 % | âm / bình thường (0 tới 0,01 %) / cao hơn mức gốc |

- **Vì sao so với chính nó, không so với 50 %:** phía mua của "mọi tài khoản" trên 50 % ở 76 % số giờ (BTC) và 99 % (ETH). Thấy 70 % tài khoản đang mua không có gì lạ.
- **28 ngày** vì sàn chỉ cho lấy lại 30 ngày. Cần ít nhất 638 giờ (95 %); thiếu vài giờ thì vẫn chạy, gắn cờ `HOURS_MISSING`, `data_quality = 0,5`.
- **Giá lấy từ chính OI** (giá trị USDT chia số coin), cùng mốc giờ với OI nên không phải ghép với nến. So 2 năm: lệch giá đóng nến trung vị dưới 0,1 bps, 99 % số giờ dưới 5,2 bps.
- **Chu kỳ funding** suy từ hai kỳ cuối, chỉ nhận 1, 2, 4, 8 giờ. Khác thì coi là thiếu kỳ.
- **Cờ rủi ro duy nhất `OI_UP_PRICE_DOWN`** (OI tăng trong khi giá giảm): xem số đo bên dưới.

## Khi nào không có kết quả

| Mã | Khi nào |
| --- | --- |
| `NO_METRICS` | chưa có một trong các số |
| `METRICS_STALE`, `FUNDING_STALE` | quá 30 phút sau giờ phải có mà chưa về |
| `DAY_AGO_MISSING` | thiếu OI của đúng 24 giờ trước |
| `METRICS_HISTORY_SHORT` | dưới 638 giờ |
| `FUNDING_GAP` | sót một kỳ funding |

## Nhịp chạy

- **Các nhóm không luôn về cùng lúc.** Đo thật 07:00 UTC 22/12/2026: long/short sau 3 giây, OI sau 64 giây. Kết quả luôn tính ở **giờ mới nhất mà mọi nhóm đều có**; nhóm cuối về thì chạy lại.
- Bộ điều phối thêm `Handler.group`: nhiều chủ thể nuôi một kết quả thì gộp lại, mỗi cặp thường chỉ chạy 1 lần mỗi giờ thay vì 4–5.
- Dữ liệu đọc tại **lúc biết sự kiện**, không phải lúc job chạy. Các nhóm được ghi lần lượt; đọc theo giờ job thì một dòng đang ghi dở có thể làm lần tính lại ra khác.

## Đo trên dữ liệu thật

Kho công khai của Binance (`data.binance.vision`), 22/12/2024 – 21/12/2026, 17.520 giờ mỗi cặp. Trùng số trong DB ở 703 giờ chung (OI trùng hẳn; tỷ lệ lệch dưới 0,01 % do làm tròn). Khoảng tin cậy 95 % lấy mẫu lại theo khối 7 ngày.

**Hướng giá: không số nào báo trước được.** Giá 24 giờ sau, chênh so với trung bình (điểm %):

| Lúc | BTC | ETH |
| --- | --- | --- |
| Mọi tài khoản: phía mua cao hơn thường | −0,24 [−0,68; 0,12] | −0,17 [−0,63; 0,26] |
| Mọi tài khoản: phía mua thấp hơn thường | −0,04 [−0,39; 0,30] | +0,02 [−0,49; 0,64] |
| Vị thế tài khoản lớn: phía mua cao hơn thường | −0,11 [−0,50; 0,27] | −0,27 [−0,84; 0,34] |
| Vị thế tài khoản lớn: phía mua thấp hơn thường | −0,14 [−0,41; 0,10] | −0,03 [−0,48; 0,40] |
| OI tăng từ 3 % | −0,16 [−0,60; 0,25] | −0,14 [−0,64; 0,38] |
| OI giảm từ 3 % | +0,07 [−0,25; 0,40] | +0,08 [−0,42; 0,57] |
| Funding âm | +0,28 [0,05; 0,55] | +0,30 [−0,05; 0,62] |

Funding âm trên BTC vừa đủ khác 0, nhưng ETH thì không, và đã thử hơn 20 tình huống mỗi cặp nên một kết quả như vậy có thể chỉ do may rủi. **GĐ4 không được dùng các nhãn này làm lý do chọn chiều lệnh.** Vì vậy không chép "giả thuyết đảo chiều khi quá đông" của bot vàng.

**Độ mạnh dao động: OI tăng trong khi giá giảm thì có.** Biến động 24 giờ sau, chia cho mức đoán từ biến động sẵn có (24 giờ, 7 ngày, giờ trong ngày, cuối tuần); 1,00 là không thêm gì:

| OI / giá, từ 3 % / 1,5 % | BTC | ETH |
| --- | --- | --- |
| **tăng / giảm** | **1,21** [1,06; 1,37] | **1,18** [1,03; 1,34] |
| tăng / tăng | 1,01 [0,93; 1,08] | 1,01 [0,94; 1,08] |
| giảm / giảm | 1,07 [0,94; 1,20] | 0,97 [0,90; 1,05] |
| giảm / tăng | 0,92 [0,84; 1,02] | 0,94 [0,85; 1,04] |

- Đúng ở cả hai nửa dữ liệu, và với cả bốn mức ngưỡng đã thử (2/1 tới 5/2,5) đều trên 1. Xảy ra khoảng 4 % số giờ, 123–124 đợt trong 2 năm.
- Nó nói biến động **mạnh hơn**, không nói hướng. Chưa dùng để chặn lệnh; muốn dùng ở GĐ4 / GĐ5 phải kiểm lại và hỏi người dùng.

**Funding không vượt 0,01 % lần nào trong 2 năm** (2.192 kỳ mỗi cặp); âm 18 % số kỳ (BTC), 22 % (ETH). Cao tới mức chặn lệnh thì đã có DEC-25.

**Đối chiếu:** 6.728 thời điểm thật khớp hoàn toàn cách tính độc lập bằng pandas. Hai giờ bị từ chối đúng: sàn từng ghi OI bằng 0.

## Giới hạn

- OI không cho biết bên nào mở mới: mỗi hợp đồng luôn có một bên mua và một bên bán.
- Tỷ lệ "mọi tài khoản" đếm **số tài khoản**, không phải số tiền.
- Phân phối có xu thế nên nhãn "cao / thấp hơn thường" xuất hiện khoảng 13–19 % số giờ, nhiều hơn mức 10 % trên lý thuyết.
- Kỳ funding 4 giờ mà sót đúng một kỳ thì trông như chu kỳ 8 giờ; BTC và ETH hiện là 8 giờ.
- Chưa có số liệu thanh lý.
