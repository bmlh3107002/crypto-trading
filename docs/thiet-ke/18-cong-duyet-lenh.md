# Cổng duyệt lệnh (RSK-04)

Code: `risk/approval.py` (luật), `orchestrator/approver.py` (luồng chạy), `contracts/decision.py`, `storage/decisions.py`, bảng chỉ-thêm `trade_decisions` (migration 0015).

Chiến lược chỉ **đề xuất** lệnh. Cổng duyệt quyết có vào hay không, ghi lại quyết định kèm mọi thứ đã dựa vào. Cổng **không gửi lệnh**.

## Quyết định

| Mã | Nội dung | Lý do |
| --- | --- | --- |
| DEC-63 | Hôm nay (hoặc tuần này) đã lỗ, phần còn được lỗ không đủ cho lệnh nhỏ nhất của sàn → **coi như đã chạm mức**: Safety `PAUSED`, khóa tới hết kỳ, hết kỳ phải bấm Mở lại (người dùng 2026-12-23: *"Phải bấm Mở lại"*) | Ngày lỗ gần hết mức thì người dùng xem lại trước khi chạy tiếp |
| DEC-64 | Cổng duyệt theo đúng các luật ở mục dưới. Thiếu bất cứ dữ liệu nào cũng là từ chối | Mặc định an toàn; ghép các quyết định đã có (DEC-05, 32, 36, 42, 59) |

## Luật

Đề xuất chỉ được duyệt khi **không có lý do nào** dưới đây. Cổng nêu đủ mọi lý do, không dừng ở lý do đầu.

| Mã | Từ chối khi |
| --- | --- |
| `NOT_TURN` | Chỉ có ở bot tiền giả: tuần của nến tín hiệu là lượt của luật khác (DEC-89) |
| `STRATEGY_NOT_PASSED` | Chiến lược chưa qua bài kiểm (`strategy/registry.py`: `PASSED` đang rỗng, `breakout-1` nằm trong `FAILED`) |
| `NO_EXECUTOR` | Bot chưa có phần đặt lệnh (tới GĐ8) |
| `MODE_NOT_PAPER` | Không ở chế độ chạy giả lập; sổ rủi ro chỉ dùng cho vốn giả lập |
| `SAFETY:…` | Safety không `ACTIVE` |
| `LOSS_LOCK` | Đang khóa vì chạm mức lỗ ngày / tuần |
| `CLOCK_BAD` | Đồng hồ máy lệch quá mức hoặc chưa biết |
| `BLOCKED:…` | Cổng chặn đang chặn cặp này hoặc mọi cặp (tin, funding, chênh lệch giá, sắp gỡ cặp…) |
| `NO_VIEW` | Không có nhận định, hoặc nhận định hết hạn lúc quyết (DEC-32) |
| `SIGNAL_CHANGED` | Sàn sửa nến và tín hiệu không còn |
| `OTHER_PAIR` | Cùng nến ETH cũng có tín hiệu → bỏ BTC, kể cả khi ETH không vào được (DEC-42) |
| `OTHER_PAIR_UNKNOWN` | ETH chưa xét xong nến đó → BTC chờ |
| `TRADE_OPEN` | Lúc có tín hiệu hoặc sau đó có lệnh đang mở (DEC-42). Lệnh cũ đóng rồi vẫn không vào theo tín hiệu cũ |
| `NO_PRICE`, `PRICE:…` | Không có giá mới; giá đã quay vào kênh, chạy quá xa, hoặc đề xuất hết hạn |
| `NO_RULES`, `NO_MARGIN_TABLE`, `NO_PROFILE` | Thiếu bộ lọc sàn, bảng ký quỹ, hồ sơ rủi ro |
| `SIZE:…` | Không ra được khối lượng hợp lệ (vốn nhỏ, SL sai, giá thanh lý quá gần…) |
| `NO_ROOM` | DEC-63 |
| `TOO_SLOW` | Đọc dữ liệu lâu hơn 5 giây, hoặc đồng hồ lùi giữa chừng |

`OTHER_PAIR` và `TRADE_OPEN` giống hệt cách bài kiểm chiến lược vào lệnh (`backtest/engine.py`), để kết quả kiểm nói đúng về bot thật.

## Cách chạy

- Mỗi 5 giây xét các đề xuất **còn hạn**. Chỉ ghi khi kết quả hoặc lý do đổi, nên bảng không phình.
- Mua dùng giá bán ra (ask), bán dùng giá mua vào (bid). Khối lượng tính từ số nhỏ nhất trong bốn mức của sổ rủi ro.
- **Duyệt và giữ chỗ trong sổ nằm trong một lần ghi.** Ngay trong lần ghi đó Safety và phiên bản hồ sơ được đọc lại; vừa đổi thì bỏ cả hai, nhịp sau xét lại.
- Mỗi đề xuất được duyệt **tối đa một lần** (DB chặn). Nhiều nơi xét cùng lúc thì chỉ nơi ghi được mới nhận kết quả "đã duyệt".
- Quyết định lưu nguyên đề xuất, nhận định, giá, bộ lọc sàn, mức rủi ro và lệnh đã tính. Hợp đồng dữ liệu tự kiểm lại: bản "đã duyệt" mà sai một điều kiện thì không tạo được.
- Trang Tổng quan, bảng tín hiệu 14 ngày có cột **Duyệt lệnh**: đã duyệt, hoặc không duyệt kèm mọi lý do bằng lời.

## DEC-63: khi nào tính là hết chỗ

Cả ba điều phải đúng: (1) kỳ đó **đang lỗ**; (2) số cần cho lệnh nhỏ nhất lớn hơn phần còn được lỗ của kỳ; (3) nếu không vướng mức ngày / tuần thì vốn đủ cho lệnh đó. Vốn quá nhỏ (điều 3 sai) chỉ là `SIZE:BUDGET_TOO_SMALL`, không khóa.

Chỉ khóa khi `NO_ROOM` là lý do **duy nhất**: đề xuất đằng nào cũng không vào được (đang có tin, giá chạy xa…) thì không dừng bot vì nó. Sổ ghi một dòng `STOP`, không có lãi lỗ, và Safety chuyển `PAUSED` cùng lần ghi đó.

Ví dụ vốn 1.000 USDT, hôm nay đã lỗ 48,5: còn được lỗ 1,5; lệnh ETH nhỏ nhất có thể lỗ khoảng 2,6 → khóa tới 7 giờ sáng.

## Giới hạn

- **Hiện không đề xuất nào được duyệt**: chưa có chiến lược đạt và chưa có phần đặt lệnh. Cả hai phải đổi trong code, có quyết định kèm theo.
- **Cổng chỉ xét các chiến lược trong `RUNNING`** và dạng `TradeProposal` một chân.
- Lệnh đã duyệt mà máy sập trước khi gửi: chỗ vẫn giữ trong sổ. GĐ8 phải hỏi lại trạng thái rồi trả chỗ hoặc đóng.
- Giá có thể đổi từ lúc duyệt tới lúc gửi (tối đa vài giây). GĐ8 phải kiểm lại trước khi gửi.
- Tin Telegram về lệnh (NTF-05) đang đọc thẳng đề xuất, **chưa đọc quyết định của cổng**. Phải nối trước khi bật.
- Bảng ký quỹ chép từ web (RSK-01); bảng thật cần khóa API.
