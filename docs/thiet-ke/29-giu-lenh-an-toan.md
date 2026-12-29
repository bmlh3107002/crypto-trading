# 29. Giữ một lệnh cho an toàn (EXE-03)

> 2026-12-24. Bước 2 của [kế hoạch GĐ9](../ke-hoach/GD9-ke-hoach.md). Nối vào app ở bước 3, xem [30](30-bot-tu-danh.md); dời SL, thoát theo giờ, dừng khẩn cũng ở đó. Dựa trên câu trả lời thật của sàn demo, [thiết kế 28](28-gui-lenh-demo.md).

## Ý chính

Mỗi nhịp đọc sổ, đọc sàn, rồi làm **việc kế tiếp**. Bật lại sau khi sập máy cũng chỉ là một nhịp như mọi nhịp khác, không có đường xử lý riêng nên không có đường nào ít được thử.

- **Ghi trước, gửi sau.** `SEND` ghi xong trong DB rồi mới gửi lệnh vào, và không bao giờ gửi lần hai. Sàn demo **không** chống gửi trùng: gửi lại lệnh đã khớp cùng mã thì vị thế gấp đôi.
- **Bảo vệ trước, ghi sau.** Đã có vị thế thì đặt SL và đóng lệnh không chờ DB. Việc chưa ghi được giữ trong bộ nhớ, ghi lại ở nhịp sau đúng thứ tự. DB hỏng rồi máy cũng sập thì nhận lại vị thế và SL từ sàn, nhờ mã lệnh suy ra được từ mã trong `SEND`.
- **Không biết thì không kết luận.** Chưa rõ lệnh vào thì hỏi tiếp. Vị thế trống mà sàn chưa có lần khớp nào giải thích thì đợi.

## Các phần

| File | Việc |
| --- | --- |
| `contracts/execution.py` | `OrderPlan` (mọi số để vào và giữ một lệnh), `TradeEvent` (một việc đã xảy ra) |
| `storage/execution.py`, bảng `demo_trade_log` | Sổ chỉ-thêm. DB chặn: hai `SEND` cho một lệnh, hai lệnh chưa xong cùng lúc, `env` khác `TESTNET` |
| `execution/trade.py` | Trạng thái suy ra từ sổ; đếm phần của bot từ từng lần khớp |
| `execution/desk.py` | Mọi lần đọc và gửi, trên cùng sàn demo |
| `execution/keeper.py` | `open(plan)`, `keep()` mỗi nhịp, `close(lý do)`, luồng chạy nền |

Mã trên sàn: `ctb<24 ký tự>-e` lệnh vào, `-s1`, `-s2`… SL, `-c1`… lệnh đóng.

## Vào lệnh

Kiểm theo thứ tự, vướng cái nào thì dừng, **chưa gửi gì**: còn lệnh chưa xong · việc chưa ghi được · đồng hồ lệch quá 1 giây · cặp · bộ lọc sàn vừa đọc · một chiều và chỉ ký quỹ USDT · không có vị thế, lệnh chờ hay SL nào trên cả hai cặp · đặt isolated và đòn bẩy rồi **đọc lại** · giá đánh dấu nằm giữa SL và giá xấu nhất · kế hoạch còn hạn · mọi cổng chặn (`may_open`). Ghi `SEND` xong thì hỏi hạn và cổng **lần nữa** rồi gửi ngay.

## Lúc đang giữ

- Nhịp 10 giây; 1 giây khi chưa có SL, đang đóng hoặc có gì chưa rõ.
- **SL phải đọc lại thấy trên sàn** trong 5 giây (DEC-82), không thì đóng và tạm dừng bot. Mất câu trả lời lúc đặt SL thì đặt cái mới ngay, không chờ: thừa SL không hại gì, thiếu mới hại.
- SL chỉ được tính khi đúng chiều, đúng giá, che đủ khối lượng. Người khác đã đặt SL đóng-hết (sàn chỉ cho một) thì bot đặt SL theo khối lượng.
- **Lịch sử khớp là sự thật**, danh sách vị thế chỉ để so. Cả hai cùng nói hết thì mới ghi `CLOSED`.
- **Ai đóng** thì xem lệnh khớp cuối cùng. Sàn có thể báo khớp trước khi ghi số lệnh do SL sinh ra, nên chưa chắc thì hỏi lại ở nhịp sau, tối đa 60 giây. Hết hạn: SL đã chạm mà không rõ lệnh nào → `EXEC_UNKNOWN`; SL chưa chạm → người dùng đóng.
- Đóng luôn là lệnh chỉ-giảm, chỉ phần của bot, SL giữ nguyên tới khi sàn xác nhận. Sàn từ chối mãi thì thử thưa dần (5 giây một lần).

## Khi nào bot tự dừng

| Mã | Chuyện | Bot làm |
| --- | --- | --- |
| `EXEC_NO_STOP` | Không có SL trong 5 giây | Đóng, tạm dừng |
| `EXEC_STOP_LOST` | SL từng có nay mất | Đặt lại, tạm dừng |
| `EXEC_STOP_STUCK` | SL đã chạm quá 5 giây mà vị thế còn | Đóng, tạm dừng |
| `EXEC_FOREIGN` | Vị thế không khớp với phần của bot hai nhịp liền | Tạm dừng, không đụng phần người khác |
| `EXEC_LATE_ENTRY` | Đã kết luận "không khớp" mà lệnh vẫn khớp (trong 10 phút) | Nhận lại, đóng ngay, tạm dừng |
| `EXEC_UNEXPLAINED` | Vị thế biến mất 2 phút mà không có lần khớp nào (sàn xóa số dư demo) | Khép lệnh **không** ghi lãi lỗ, tạm dừng |
| `EXEC_LIQUIDATED` | Sàn thanh lý hoặc tự giảm vị thế (mã `autoclose-`, `adl_autoclose`) | **Dừng khẩn** |
| `IP_BANNED` | 418 | **Dừng khẩn**; SL trên sàn vẫn còn |

Không dừng bot: giá đã qua SL trước khi đặt được (`EXEC_STOP_PASSED`, đóng luôn), SL chạm, người dùng tự đóng.

## Khác với phần đọc tài khoản

Đồng hồ máy lệch quá 1 giây: không vào lệnh mới, nhưng SL và lệnh đóng **vẫn gửi được**. Chữ ký dùng giờ máy cộng độ lệch vừa đo, nên máy lệch không phải lý do để bỏ mặc vị thế. Lệch quá 1 giờ thì dừng ký.

## Giới hạn

- Khoảng hở từ lúc khớp tới lúc có SL: đo được 0,17 giây trên sàn demo. Sàn không cho đặt SL trước khi có vị thế nên không bỏ được khoảng này.
- Mất mạng ngay sau khi gửi lệnh vào thì vị thế có thể không có SL cho tới khi có mạng lại.
- 429 hoặc 418 đúng lúc chưa có SL thì bot không gửi được gì cho tới khi hết hạn chặn.
- SL đóng-hết khi chạm sẽ đóng **cả** phần người khác thêm vào cùng cặp. Tài khoản demo chỉ để bot dùng (DEC-84).
- Nút dừng khẩn chưa đóng vị thế (DEC-83 làm ở bước 4); mất mạng quá 2 phút chưa báo Telegram (bước 5).
- `realized` trong sổ **chưa** trừ phí và funding; bước 3 và 4 làm phần đó.
- Quá 1.000 lần khớp trong 7 ngày của một cặp kể từ lúc vào lệnh thì không đếm được, lệnh treo ở trạng thái chưa xong.
- Chưa thử với sàn demo thật; mọi test dùng sàn giả chỉnh theo câu trả lời thật ngày 24/12.
