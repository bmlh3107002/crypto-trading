# Đọc tài khoản (MAN-03)

Bước 2 của [kế hoạch canh lệnh](../ke-hoach/canh-lenh-ke-hoach.md). Code: `binance_gateway/client.py` (đường đọc), `config/account.py`, `account/` (đọc hiểu, luồng nền), `api/account.py`, `ops/account_check.py` (lệnh `ct-account check`), trang **Lệnh & vị thế**, phần **Tiền thật**.

Bot đọc số dư, vị thế, SL đang có trên sàn rồi hiện lên. **Chỉ GET**. Số dư, vị thế, SL không lưu DB; riêng lịch sử lãi lỗ có cất lại ([26](26-so-lai-lo.md)). Cảnh báo ở [25](25-canh-lenh-dang-mo.md). Không đụng phần tự động: khóa riêng, không đổi `CT_BINANCE_ENV`.

## Cấu hình

| Biến | Giá trị |
| --- | --- |
| `CT_ACCOUNT_ENV` | `TESTNET` hoặc `MAINNET`. Có khóa thì bắt buộc ghi rõ, không có mặc định |
| `CT_ACCOUNT_API_KEY`, `CT_ACCOUNT_API_SECRET` | Khóa chỉ để xem. Trùng khóa của phần tự động thì không nhận |

Để trống cả ba: phần này tắt. Điền thiếu hoặc sai: backend vẫn chạy, Dashboard nói sai ở đâu (như Telegram).

Thẻ luôn ghi **Tài khoản thật** hoặc **Testnet, tiền thử**. Nhãn `TESTNET` ở đầu trang là của phần tự động; hai bên khác nhau thì thẻ nói rõ.

## Các đường đọc

Đối chiếu 2026-12-23: gọi thử không khóa thì cả hai sàn đều có các đường này (đòi khóa, còn đường không tồn tại thì báo 404). Trường và mức tốn lượt lấy từ thư viện Python chính thức của Binance.

| Đường | Lấy gì | Lượt |
| --- | --- | --- |
| `/fapi/v3/account` | Số dư, tài sản, vị thế | 5 |
| `/fapi/v3/positionRisk` | Giá vào, giá thanh lý, mark price | 5 |
| `/fapi/v1/accountConfig` | Hai chiều, nhiều loại tài sản ký quỹ | 5 |
| `/fapi/v1/symbolConfig` | Isolated hay cross, đòn bẩy (`positionRisk` không có) | 5 mỗi cặp |
| `/fapi/v1/openAlgoOrders` | SL, TP, trailing | 1 mỗi cặp |
| `/fapi/v1/openOrders` | Lệnh chờ thường | 1 mỗi cặp |
| `/fapi/v1/income` | Lịch sử lãi lỗ, phí, funding, nạp rút ([26](26-so-lai-lo.md)) | 30, thường 5 phút một lần |
| `/fapi/v1/userTrades`, `/fapi/v1/allAlgoOrders` | Từng lần khớp, SL đã chạm ([27](27-nhin-lai.md)) | 5 mỗi lần, chỉ khi có lần khớp mới |

Đọc mỗi **10 giây**. Nhiều cặp thì tự giãn ra để không quá 330 lượt mỗi phút (giới hạn của sàn là 2.400, dùng chung với phần lấy giá); quá 30 cặp thì báo không đọc kịp. Dùng chung bộ chống gọi quá nhiều của cùng địa chỉ: 429 thì cùng lùi, 418 thì cùng dừng và HALT.

Hỏng thì thử lại sau 10, 20, 40 rồi 60 giây. Khóa bị từ chối thì 5 phút một lần, vì gửi mãi khóa sai có thể bị cấm IP.

## Khi nào coi là đã đọc được

| Trạng thái | Khi nào |
| --- | --- |
| `OFF`, `BAD_CONFIG` | Chưa điền, điền sai |
| `PENDING` | Chưa đọc xong lần đầu |
| `KEY_UNSAFE` | Khóa rút tiền được, chuyển nội bộ được, không giới hạn IP, hoặc không có quyền đọc. **Không đọc gì** |
| `OK` | Lần đọc trọn vẹn gần nhất trong vòng 60 giây |
| `EMPTY` | Đọc được nhưng số dư 0 và không có vị thế |
| `UNREADABLE` | Quá 60 giây chưa đọc trọn vẹn được lần nào. Nêu lý do, **không hiện số cũ** |

- **Bẫy danh sách rỗng:** có người báo khóa thiếu quyền nhận về danh sách rỗng, không báo lỗi. Vì vậy `EMPTY` không bao giờ được hiểu là "không có lệnh", và vị thế ở `account` phải khớp `positionRisk` (cặp, chiều, khối lượng). Lệch thì đọc lại một lần; vẫn lệch là lỗi.
- **Trọn vẹn hoặc không:** một đường lỗi, một trường thiếu hay sai kiểu thì bỏ cả lần đọc. Thiếu mỗi danh sách SL mà vẫn hiện vị thế thì trông như "không có SL".
- **Danh sách rỗng mà tổng ký quỹ khác 0** cũng là lỗi. Chiều ngược lại không xét: số tổng chỉ tính USDT, vị thế USDC có thể có tổng bằng 0.
- **Quyền khóa (sàn thật):** kiểm trước lần đọc đầu và mỗi giờ. Khóa có quyền Futures thì cảnh báo "khóa này đặt được lệnh". Không kiểm được ở lần đầu thì chưa đọc; đã từng đạt thì dùng kết quả cũ và hỏi lại sau 5 phút. Testnet không có đường kiểm. Khóa sai quyền **không** làm HALT phần tự động (DEC-72).

## Nhận biết SL

Chỉ tính là SL khi **đủ cả**: loại `STOP_MARKET` hoặc `STOP`; đúng chiều đóng và đúng `positionSide`; trạng thái `NEW`; giá kích hoạt tới **trước** giá thanh lý.

| Trường hợp | Cách tính |
| --- | --- |
| `closePosition` | Che hết vị thế |
| Có khối lượng | Cộng dồn. Đủ: "che hết"; thiếu: "chỉ che một phần" |
| `STOP` (lệnh giới hạn) | Có tính, kèm ghi chú có thể không khớp |
| Trailing | Không tính: tài liệu không có giá kích hoạt. Dữ liệu thật có thêm trường `isActivated`, chưa thử với lệnh trailing nên chưa dùng |
| Giá kích hoạt nằm sau giá thanh lý | Không tính: bị thanh lý trước |
| Không phải chỉ-giảm (chế độ một chiều) | Có tính, kèm ghi chú: hết vị thế thì lệnh này mở lệnh mới |
| Bật bảo vệ giá (`priceProtect`) | Có tính, kèm ghi chú có thể không kích hoạt lúc giá giật |
| Loại hoặc trạng thái lạ | Không tính, hiện là "lệnh lạ" |

## Cách hiện trên trang

Người dùng chọn mẫu "thước giá" trong ba mẫu (24/12/2026). Code: `components/money/PositionTile.tsx`, `lib/priceRuler.ts`. Từ DEC-86 lệnh của bot tiền giả vẽ bằng cùng ô này ([31](31-giao-dien-chung.md)).

- **Mỗi vị thế một ô**, màn hình rộng xếp ba ô một hàng, điện thoại một ô một hàng. Tài khoản là khối đầu trang.
- **Thước giá:** giá thấp bên trái. Đoạn xanh từ giá đang chạy tới SL xa nhất. Đoạn đỏ là phần không có SL che, tới giá thanh lý; sàn không nêu giá thanh lý thì đỏ chạy hết thanh. Thước chỉ để nhìn, không tính ra số nào mới.
- **Một SL** thì giá nằm ở ô số, ghi chú nằm cạnh tình trạng SL. **Nhiều SL** thì ô số ghi "2 mức" và kể từng mức. Chốt lời và lệnh chờ khác kể bên dưới.
- **Giá làm tròn cho gọn:** từ 1.000 trở lên lấy 2 số lẻ, dưới đó lấy 6 chữ số. Riêng giá SL hiện đúng như đã đặt.
- Thiếu SL, SL che một phần, ký quỹ chung: dải màu ở đáy ô, không phải bấm mới thấy.
- Telegram đang canh thì một dòng chữ nhỏ dưới các ô; **chưa** canh thì khung cảnh báo phía trên.

## Giới hạn

- Biết trễ khoảng 10 giây. Vị thế và SL đọc ở hai lần gọi khác nhau, nên lúc vừa đặt hay đóng lệnh có thể lệch một nhịp.
- Chưa tính lệnh chờ của cặp không có vị thế, Spot, COIN-M, tài khoản phụ.
- Số dư chỉ tính USDT; tài sản khác chỉ liệt kê.
- Giá thanh lý là số của sàn. Lệnh `ct-account check` so với công thức của bot cho BTC, ETH isolated.
- Bảng bậc ký quỹ vẫn là bản chép từ web, chưa đọc từ sàn. Trên Testnet (24/12) lệnh BTC khoảng 73.000 USDT có giá thanh lý lệch 0,031 % so với công thức: khớp đúng nếu bậc đầu của Testnet dừng ở 50.000 USDT thay vì 300.000. Chưa kiểm được sàn thật có như vậy không. Cảnh báo dùng giá thanh lý của sàn nên không bị ảnh hưởng; phần Tính lệnh dùng bảng của bot, lệnh dưới 50.000 USDT thì hai bên như nhau.

## Đã xem trên Testnet (23/12/2026)

Lệnh bán BTCUSDT 0,8306, x10, isolated, đặt từ trang demo của Binance:

- SL và TP đặt từ trang nằm ở `openAlgoOrders`, có `quantity` bằng khối lượng vị thế, `reduceOnly=true`, `closePosition=false`, `timeInForce=GTE_GTC`. Danh sách lệnh thường rỗng.
- Vì `quantity` cố định, **vào thêm lệnh thì phần thêm không có SL**. Bot báo "chỉ che một phần".
- Giá thanh lý: sàn 51.305,42385741, công thức của bot 51.305,42.
- Khối lượng ở hai đường đọc giống nhau; không gặp lần lệch nào.
- Trang Binance hiện lãi lỗ +6,85 khi tính theo giá đánh dấu là +32,87: trang dùng giá khác, nhiều khả năng là giá khớp gần nhất. Dashboard ghi rõ bot dùng giá đánh dấu.

## Đã xem trên tài khoản thật (23/12/2026)

- Khóa chỉ có quyền đọc, **tắt quyền Futures**, vẫn đọc đủ số dư và vị thế. Không cần bật Futures.
- Khóa không giới hạn IP bị từ chối đúng như thiết kế.

## Chưa biết

- SL đặt từ **app điện thoại** có cùng dạng như đặt từ trang không.
- `quantity` là gì khi `closePosition=true` (chưa gặp; bot coi là đóng hết).
- Lệnh trailing thật trả gì.
