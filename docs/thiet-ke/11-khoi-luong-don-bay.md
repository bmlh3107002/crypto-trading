# Khối lượng, đòn bẩy, giá thanh lý (GĐ5 bước 1)

> Code: `backend/src/crypto_trading/risk/liquidation.py`, `risk/sizing.py`, `contracts/margin.py`, `config/margin_tables.py`. Hàm thuần: không đọc DB, không gọi sàn, không biết thị trường đang thế nào.

## Thứ tự tính

1. **Lỗ của 1 coin khi SL khớp**, mọi thứ đều bất lợi: khoảng giá + trượt giá hai đầu + phí taker hai đầu + funding dự phòng.
2. **Khối lượng** = số tiền được phép lỗ ÷ số trên, làm tròn **xuống** theo bước của sàn. Dưới mức tối thiểu của sàn → từ chối, nêu số tiền cần. Không bao giờ làm tròn lên.
3. **Đòn bẩy** = mức cao nhất, không quá trần người dùng đặt và trần của bậc ký quỹ, mà giá thanh lý còn cách giá vào ≥ 1,5 lần khoảng SL (DEC-34, DEC-35).
4. **Số dư** phải đủ ký quỹ và phí vào.

Đòn bẩy không ảnh hưởng số tiền lỗ khi chạm SL. Nó chỉ quyết định ký quỹ bị giữ và giá thanh lý.

## Giá thanh lý

Công thức isolated, một chiều, của Binance ([trang hướng dẫn](https://www.binance.com/en/support/faq/detail/b3c689c1f50a44cabb3a84e663b81d93), đọc 2026-12-23):

`giá thanh lý = (ký quỹ + cum − chiều × khối lượng × giá vào) ÷ (khối lượng × (mmr − chiều))`, chiều = 1 nếu mua, −1 nếu bán.

- Đây là giá **mark**. Bậc phải là bậc của giá trị vị thế **lúc bị thanh lý**, không phải lúc vào.
- Ký quỹ duy trì liền mạch và dốc dần qua các bậc, nên chỉ cần tính theo từng bậc rồi lấy giá gặp trước tiên (cao nhất nếu mua, thấp nhất nếu bán).
- Funding trừ thẳng vào ký quỹ isolated, nên funding dự phòng được trừ trước khi tính.

## Bậc ký quỹ và phí

Bậc 1 của cả hai cặp (dưới 300.000 USDT): duy trì 0,40 %, tối đa x150. Chép từ [trang công khai](https://www.binance.com/en/futures/trading-parameters/perpetual/leverage-margin) ngày 2026-12-23 (trang ghi cập nhật 2025-08-19). API đọc bảng này cần khóa, nên bảng chép tay chỉ dùng cho giả lập và backtest; gửi lệnh thật phải đọc từ sàn (GĐ9). Khi nạp, bảng tự kiểm `cum` có liền mạch không để bắt số chép sai.

Phí tài khoản thường ([biểu phí](https://www.binance.com/en/fee/futureFee), cùng ngày): maker 0,02 %, taker 0,05 %. `Costs` **không có số mặc định**; mức đang dùng ở `risk/policy.py` (DEC-38), hồ sơ người dùng đặt ở `contracts/risk_profile.py`.

## Số đo dẫn tới quyết định

17.442 giờ mỗi cặp, 26/12/2024 – 23/12/2026. Ở x30 giá thanh lý cách giá vào 2,95 % (mua) và 2,92 % (bán).

| SL | Đệm | BTC: phải hạ đòn bẩy (hoặc bỏ lệnh) | ETH |
| --- | --- | --- | --- |
| 1,5 ATR | 25 % / 50 % | 1,9 % / 3,9 % số giờ | 8,0 % / 17,3 % |
| 2 ATR | 25 % / 50 % | 6,5 % / 12,2 % | 25,7 % / 43,1 % |
| 3 ATR | 25 % / 50 % | 25,4 % / 41,3 % | 66,2 % / 81,2 % |

- Khi giá chạm SL 2 ATR, ngay trong giờ đó giá đi quá 1,5 lần khoảng SL ở 23 % (BTC) và 26 % (ETH) số lần. Bình thường SL đã khớp trước; khoảng đệm phòng lúc khớp chậm.
- Tự hạ đòn bẩy gần như không tốn thêm: ký quỹ mỗi lệnh thường 3–5 % vốn, cao nhất khoảng 15 %.
- Vốn 100 USDT: 9,9 % số lệnh BTC bị từ chối vì lệnh nhỏ nhất đã quá 2 %, và lệnh còn lại chỉ dùng trung vị 1,47 %. ETH gần như không bị. Từ 1.000 USDT thì cả hai cặp dùng được gần đủ 2 %.

## Tính thử (RPF-03)

`risk/calculator.py`, chỉ để xem. Khác cách tính của bot ở ba điểm: giá vào coi như **đã khớp** nên không cộng trượt giá lúc vào; đòn bẩy giữ đúng số nhập, không tự hạ; vượt luật thì cảnh báo chứ không từ chối.

- **Khối lượng:** theo ký quỹ (`ký quỹ × đòn bẩy ÷ giá vào`) hoặc theo số tiền chịu lỗ (`vốn × % ÷ lỗ của 1 coin`), làm tròn **xuống** theo bước của sàn.
- **Giá thanh lý:** đủ ký quỹ, giống máy tính của Binance. Kèm giá sau khi trả hết funding dự phòng; giá này mới dùng để xét luật 1,5 lần (DEC-35), như bot.
- **Giá hòa vốn:** mua `giá vào × (1 + phí) ÷ (1 − phí − funding)`, bán `giá vào × (1 − phí − funding) ÷ (1 + phí)`. Số chính lấy funding = 0, số kèm theo lấy funding dự phòng.
- **Lãi, lỗ:** cùng một công thức chi phí: phí hai đầu, trượt giá lúc đóng, funding dự phòng.
- Giá hiện ra làm tròn theo bước giá về phía **bất lợi**: hòa vốn xa hơn, thanh lý gần hơn.

## Giới hạn

- SL trên sàn là lệnh thị trường: giá nhảy quá mức trượt dự phòng thì lỗ **hơn** số đã tính. Không công thức nào chặn được điều đó.
- Trượt giá thật chưa đo được (mới có chênh lệch mua / bán mỗi phút từ 22/12/2026); hiệu chỉnh khi có lệnh Testnet (GĐ9).
- Binance có thể đổi bậc ký quỹ, trần đòn bẩy bất cứ lúc nào, nhất là khi giá biến động mạnh.
- Bước này giả định lệnh khớp trọn một lần bằng lệnh thị trường.
