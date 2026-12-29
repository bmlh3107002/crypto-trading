# Kế hoạch: bot tự đặt lệnh bằng tiền giả (Testnet)

> 2026-12-24. **Người dùng đã duyệt cả kế hoạch và DEC-78..84** (*"Duyệt, làm bước 1"*). Tiến độ: [`../giai-doan/GD9-testnet.md`](../giai-doan/GD9-testnet.md). Bước 1: **xong**, đã thử thật trên sàn demo. Bước 2, 3, 4, 5: **code xong** 24/12, chưa chạy với sàn demo thật. Bước 6 bắt đầu tối 24/12 thay vì 29/12 (DEC-85).
> Người dùng: *"t là muốn bot tự đặt lệnh đó chứ không phải t đặt đâu"*, sau đó *"Viết kế hoạch"*.
> Bot tự vào lệnh, tự đặt SL, tự dời SL, tự thoát, báo Telegram. Người dùng chỉ nhập vốn, mức lỗ, đòn bẩy và bấm bật / tắt. Chỉ chạy trên sàn thử của Binance, **không có đường nào gửi lệnh tiền thật**.

## Tóm tắt

| Bước | Bạn được gì | Cần bạn làm |
| --- | --- | --- |
| **1. Tay gửi lệnh** | Một câu lệnh: vào một lệnh nhỏ, đặt SL, đóng lại, in từng bước | Tạo khóa demo có quyền giao dịch, tự chạy câu lệnh |
| **2. Giữ một lệnh cho an toàn** | Rớt mạng, sập máy giữa chừng thì lệnh vẫn có SL hoặc được đóng | Không |
| **3. Bot tự quyết theo số bạn nhập** | Nhập vốn, lỗ, đòn bẩy → bot tự tính và tự vào | Nhập số, bật bot |
| **4. Dời SL, thoát, nút dừng khẩn** | Bot theo lệnh tới lúc đóng, ghi lãi lỗ từ sàn | Không |
| **5. Trang web và Telegram** | Trang "Bot tự đánh", tin vào lệnh / dời SL / đóng lệnh | Xem và góp ý |
| **6. Chạy thật trên máy Windows** | Bot tự chạy hai tuần bằng tiền giả | Cài tối 24/12 (DEC-85) |

**Khuyên làm bước 1 trước:** nhỏ, thấy ngay lệnh trên sàn demo, và trả lời các điều tài liệu Binance không nói rõ.

## Kế hoạch này chứng minh được gì và không chứng minh được gì

- **Được:** bot gửi lệnh đúng, luôn có SL, sập máy vẫn an toàn, sổ khớp với sàn.
- **Không:** bot có lãi hay không. Cách vào lệnh dùng để thử là cách **đã kiểm và không đạt**. Lãi trên Testnet cũng không nói lên gì, vì giá khớp ở đó không giống sàn thật (số đo bên dưới).

## Số bạn nhập được dùng thế nào

Hồ sơ riêng cho bot tiền giả, tách khỏi hồ sơ lệnh tự đánh. Năm ô: **vốn, lỗ mỗi lệnh, trần đòn bẩy, lỗ ngày, lỗ tuần**. Trên Testnet không chặn ở 2 % và x30; chỉ chặn ở mức sàn cho phép. Mỗi lần lưu vẫn phải nhập mật khẩu.

Ví dụ vốn 100, lỗ 15 %, trần x50 (tính bằng công thức của bot, giá ngày 24/12):

| Lệnh | Giá trị lệnh | Ký quỹ | Đòn bẩy bot dùng | Chạm SL thì mất |
| --- | --- | --- | --- | --- |
| BTC, SL cách 0,5 % | 1.810 | 36,2 | **x50** | 14,8 |
| BTC, SL cách 2,43 % (thường gặp ở cách phá vỡ giá) | 524 | 21,8 | **x24** | 14,4 |
| ETH, SL cách 3,80 % (thường gặp ở cách phá vỡ giá) | 364 | 22,7 | **x16** | 15,0 |

- **x50 là mức trần, không phải mức luôn dùng.** Ở x50, giá đi ngược khoảng 1,6 % là bị thanh lý, tức là trước cả SL 2,43 %. Bot giữ luật giá thanh lý phải xa hơn SL ít nhất 1,5 lần (DEC-35) nên tự hạ đòn bẩy. Số tiền mất khi chạm SL không đổi.
- **Lỗ ngày, lỗ tuần phải đi cùng lỗ mỗi lệnh.** Bot luôn thu nhỏ lệnh cho vừa mức nhỏ nhất (DEC-59), nên để lỗ ngày 5 % thì lệnh chỉ lỗ tối đa 5 % dù ô kia ghi 15 %. Để cả ba ô là 15 % thì thua một lệnh là bot dừng tới tuần sau. Màn hình nói trước các điều này ngay lúc nhập, không cấm lưu.
- Mức tổng các lệnh đang mở lấy bằng lỗ mỗi lệnh, vì bot chỉ giữ một lệnh một lúc (DEC-42).
- Lệnh vẫn tính trên vốn hiện tại: thua thì lệnh nhỏ dần (DEC-60).

## Bot vào lệnh theo tín hiệu nào

Hai nguồn, cả hai **chỉ chạy được trên Testnet**:

| | Lệnh tập (`drill-1`) | Phá vỡ giá (`breakout-1`) |
| --- | --- | --- |
| Để làm gì | Chạy thật nhiều vòng để lộ lỗi | Chạy đúng nhịp của một chiến lược thật |
| Vào khi | Mỗi giờ một lệnh, mua và bán xen kẽ | Nến H4 phá đỉnh / đáy 20 nến |
| Thoát khi | Sau 30 phút, hoặc chạm SL cách 0,5 % | Chạm SL, SL dời theo giá |
| Khối lượng | Nhỏ nhất sàn cho phép, không theo năm ô của bạn | Theo năm ô của bạn |
| Tính vào mức lỗ ngày / tuần | Không | Có |
| Số lệnh | Khoảng 24 mỗi ngày | Khoảng 87 mỗi năm |

**Từ DEC-88, 89 (24/12):** sau lệnh tập có thêm hai luật nữa, mỗi tuần chạy một luật; xem [32](../thiet-ke/32-thu-nhieu-chien-luoc-demo.md).

Hai nguồn chạy **lần lượt**, không cùng lúc: đủ 100 lệnh tập mới chuyển sang phá vỡ giá. Ở nhịp 87 lệnh mỗi năm, hai tuần chỉ có khoảng 3 lệnh, nên phải có lệnh tập mới lộ được lỗi.

Cách vào lệnh **đáng tin để dùng tiền thật** là việc riêng, còn một lượt thử (DEC-70). Muốn làm thì cần bạn kể: nhìn gì thì vào, SL đặt đâu, khi nào thoát, khung thời gian nào, vài lệnh cũ làm ví dụ.

## Một lệnh đi qua những bước nào

1. **Tín hiệu** → cổng duyệt đã có xét đủ luật → giữ chỗ trong sổ rủi ro.
2. **Kiểm lại ngay trước khi gửi:** đúng sàn demo, giờ máy không lệch, isolated, một chiều, chưa có vị thế nào, giá chưa chạy xa.
3. **Ghi ý định vào DB trước**, rồi mới gửi lệnh thị trường với mã lệnh tính sẵn.
4. **Khớp → gửi SL ngay**, rồi đọc lại từ sàn để chắc SL có thật.
5. **Quá 5 giây chưa có SL → đóng vị thế ngay**, dừng bot, Telegram có chuông.
6. **Đang giữ:** cứ 10 giây so sổ với sàn. Nến H4 đóng thì xét dời SL, chỉ dời theo hướng có lợi.
7. **Đóng:** lấy giá khớp, phí, funding, lãi lỗ **từ sàn**, ghi sổ, báo Telegram.

**Khoảng hở không xóa được:** Binance nhận lệnh vào và SL ở hai đường khác nhau (`/fapi/v1/order` và `/fapi/v1/algoOrder`), nên luôn có một khoảng ngắn đã khớp mà chưa có SL. Máy mất điện đúng lúc đó thì lệnh không có SL tới khi máy bật lại. Bước 1 đo khoảng này dài bao nhiêu và thử xem có đặt SL trước được không.

## Quyết định (đã duyệt)

| Mã | Đề xuất | Vì sao |
| --- | --- | --- |
| DEC-78 | Mở sớm phần Testnet của GĐ9 khi các Gate GĐ0–GĐ8 còn mở. Bỏ phần tự mô phỏng khớp lệnh của GĐ8, dùng thẳng sàn demo | Người dùng muốn bot tự đánh. Sàn demo thử được cả đường gửi lệnh, tự mô phỏng thì không |
| DEC-79 | Phần gửi lệnh nằm ở package riêng `binance_orders`, **chỉ biết địa chỉ sàn demo**. `binance_gateway` vẫn chỉ đọc. Muốn dùng tiền thật phải sửa code và có quyết định mới | Điền nhầm khóa hay nhầm cấu hình cũng không ra được lệnh tiền thật |
| DEC-80 | `breakout-1` và `drill-1` được phép ra lệnh **chỉ trên Testnet**, bằng danh sách riêng. Danh sách "đã qua bài kiểm" vẫn rỗng | Cần tín hiệu để thử máy; không nới luật cho tiền thật |
| DEC-81 | Hồ sơ riêng cho bot tiền giả, năm số do bạn nhập, không chặn ở 2 % / x30 / 5 % / 10 %. **Tiền thật giữ nguyên** DEC-05, DEC-36, DEC-39 | Đúng yêu cầu của bạn mà không đụng luật tiền thật |
| DEC-82 | SL kích hoạt theo **giá đánh dấu**, không bật bảo vệ giá. Quá 5 giây không có SL thì đóng vị thế | Râu giá ảo trên demo (bảng dưới); bảo vệ giá có thể làm SL không chạy lúc giá giật |
| DEC-83 | **Tạm dừng** = không vào lệnh mới, lệnh đang giữ vẫn được canh. **Dừng khẩn** = hủy lệnh chờ và đóng vị thế ngay | Hai nút khác nhau cho hai tình huống |
| DEC-84 | Tài khoản demo này chỉ để bot dùng. Thấy vị thế không phải của bot thì không đụng vào, không vào lệnh mới, báo Telegram | Bot và người cùng đánh một chỗ thì SL và sổ sai cả hai |

**Quyết định cũ giữ nguyên:** giá thanh lý xa hơn 1,5 lần SL (DEC-35), một lệnh một lúc (DEC-42), vốn hiện tại (DEC-60), chạm mức thì dừng tới hết kỳ (DEC-61), phân tích bằng nến sàn thật (DEC-12), khóa không có quyền rút (DEC-09), chặn lệnh theo tin (DEC-16..27; lệnh tập cũng theo).

## Sàn demo khác sàn thật ra sao (đo 24/12/2026)

| | BTC | ETH |
| --- | --- | --- |
| Giá đánh dấu lệch lúc đo | dưới 0,01 % | khoảng 0,02 % |
| 30 ngày, đỉnh / đáy nến H1 theo **giá khớp** lệch nhiều nhất | **21,3 %** (9 nến lệch quá 2 %) | **12,2 %** (6 nến) |
| 30 ngày, đỉnh / đáy nến H1 theo **giá đánh dấu** lệch nhiều nhất | 3,6 % (2 nến lệch quá 2 %) | 5,5 % (2 nến) |

Vì vậy tín hiệu lấy từ nến sàn thật, SL theo giá đánh dấu. Vẫn có lúc SL trên demo bị quét bởi giá không có thật; trang web ghi rõ những lệnh đó (**chưa làm**, 24/12).

## Từng bước

Mỗi bước theo đúng quy trình: code → test cả trường hợp xấu → thử đột biến trên bản sao → xem trên trình duyệt cả khổ điện thoại → tài liệu → commit, push, CI. Phép tính tiền có chương trình viết riêng để đối chiếu.

**Cách thử trên sàn demo:** câu lệnh nào gửi lệnh thì **bạn tự chạy**, tôi đọc kết quả. Thử trên máy Mac bằng câu lệnh riêng, không bật app, không đụng Telegram và healthchecks.io.

### Bước 1. Tay gửi lệnh ✅

- **Làm:** package `binance_orders` với đúng các việc: đặt đòn bẩy, đặt isolated, gửi lệnh thị trường, gửi SL, hủy SL, hỏi trạng thái. Câu lệnh `ct-order thu` vào lệnh nhỏ nhất, đặt SL, đọc lại, đóng.
- **Trả lời bằng lần gọi thật:** đặt SL trước khi có vị thế được không; đặt SL mới trước rồi hủy SL cũ được không; từ lúc khớp tới lúc có SL mất bao lâu; gửi trùng mã lệnh thì sàn làm gì.
- **Kiểm:** quét code không có địa chỉ sàn thật; khóa sàn thật bị từ chối; số lệnh, giá, phí khớp với trang demo.
- **Xấu:** hết giờ chờ, 429, 418, 5xx, sai chữ ký, lệch giờ, bộ lọc sàn vừa đổi, SL bị từ chối vì giá đã vượt qua.

### Bước 2. Giữ một lệnh cho an toàn ✅

- **Làm:** vòng đời lệnh lưu trong DB (bảng chỉ-thêm), đối soát lúc khởi động và mỗi 10 giây.
- **Kiểm:** giết chương trình ở **từng** điểm giữa hai bước rồi chạy lại; sàn giả trả kết quả trễ, trùng, thiếu.
- **Xấu:** xem bảng dưới.

### Bước 3. Bot tự quyết theo số bạn nhập

- **Làm:** hồ sơ năm ô, nối cổng duyệt với phần gửi lệnh, sổ rủi ro riêng cho Testnet, hai nguồn tín hiệu.
- **Kiểm:** khối lượng, đòn bẩy, giá thanh lý khớp chương trình đối chiếu và số sàn trả; `breakout-1` không ra lệnh được khi không phải Testnet.
- **Xấu:** vốn nhập lớn hơn ví demo, vốn quá nhỏ, lỗ mỗi lệnh lớn hơn lỗ ngày, đổi hồ sơ lúc đang giữ lệnh.

### Bước 4. Dời SL, thoát, dừng khẩn

- **Làm:** dời SL, thoát theo giờ cho lệnh tập, ghi lãi lỗ, hai nút dừng.
- **Kiểm:** không lúc nào mất SL khi đang dời; tổng lãi lỗ khớp lịch sử của sàn tới 0,01 USDT.
- **Xấu:** SL chạm đúng lúc đang dời; dừng khẩn lúc mất mạng; giá nhảy qua SL.

### Bước 5. Trang web và Telegram

- **Làm:** trang "Bot tự đánh" (bật / tắt, lệnh đang giữ, lịch sử, năm ô hồ sơ), chữ **TIỀN GIẢ** luôn hiện; các mẫu tin đã duyệt ở tài liệu 14, đọc quyết định của cổng duyệt.
- **Kiểm:** xem trên trình duyệt, khổ 375 px, nền sáng và tối.
- **Xấu:** mất kết nối khi đang bấm; bấm bật hai lần; tin tới trễ.

### Bước 6. Chạy trên máy Windows

- **Làm:** cài tối 24/12 theo yêu cầu của người dùng (DEC-85); 5 ngày của Gate GĐ1 đếm lại từ lúc cài.
- **Đạt khi đủ cả:**
  1. Ít nhất **100 lệnh tập**, lệnh nào cũng có SL trên sàn trong 5 giây hoặc đã được đóng. ✅ 29/12: 100/100, chậm nhất 1,69 giây.
  2. Rút mạng và tắt máy khi đang giữ lệnh, mỗi thứ ít nhất ba lần: bật lại thì sổ khớp sàn.
  3. **Một vòng ba tuần**, mỗi tuần một luật (DEC-90, thay cho 14 ngày chỉ có phá vỡ giá), không lần nào sổ lệch sàn mà bot không tự phát hiện.
  4. Tổng lãi lỗ, phí, funding khớp lịch sử của Binance.
  5. Bạn xác nhận.

## Trường hợp xấu và cách bot xử lý

| Chuyện xảy ra | Bot làm gì |
| --- | --- |
| Gửi lệnh mà không thấy trả lời | Hỏi sàn theo mã lệnh. Lệnh có hạn vài giây, hết hạn mà sàn vẫn nói không có thì mới coi là chưa gửi. Không gửi lại mù |
| Trùng lệnh | Mã lệnh của Binance chỉ chống trùng với lệnh **đang chờ**, không chống trùng với lệnh đã khớp. Nên chống bằng DB, và kiểm chưa có vị thế trước khi gửi |
| Sập máy giữa lúc khớp và đặt SL | Bật lại: thấy vị thế không SL thì đặt SL; giá đã vượt mức SL thì đóng |
| Sập máy sau khi duyệt, trước khi gửi | Không vào nữa, trả chỗ trong sổ |
| SL bị từ chối | Đóng vị thế ngay, tạm dừng, báo Telegram |
| SL chạm lúc bot tắt | Bật lại thì đọc lịch sử, ghi lãi lỗ, báo |
| Khớp một phần | Đặt SL cho đúng phần đã khớp |
| Bị thanh lý | Ghi lỗ, dừng khẩn, báo |
| Bạn tự đóng hoặc thêm lệnh trên cùng tài khoản | Tự đóng: ghi sổ, báo. Thêm: tạm dừng, không sửa phần của bạn |
| Mất mạng, sàn bảo trì, 429 | Không vào lệnh mới; SL trên sàn vẫn còn; quá 2 phút thì báo |
| 418 (bị cấm IP) | Dừng khẩn nhưng **không đóng được lệnh** tới khi hết cấm; SL trên sàn vẫn còn; báo ngay |
| Đồng hồ lệch quá 1 giây | Không ký được lệnh nên không vào lệnh mới |
| Hai máy cùng chạy bot | Chỉ một máy có khóa giao dịch; máy thứ hai thấy vị thế lạ thì đứng yên |
| Binance xóa số dư demo | Dừng, báo, không coi là lỗ |

## Dùng lại và làm mới

- **Dùng lại:** khối lượng, đòn bẩy, giá thanh lý, sổ rủi ro, cổng duyệt, chặn theo tin, Safety, đọc tài khoản, gộp lần khớp thành lệnh, tính lãi lỗ, Telegram.
- **Làm mới:** package gửi lệnh, vòng đời lệnh, đối soát, hồ sơ và sổ cho Testnet, lệnh tập, trang "Bot tự đánh".

## Khi nào được nói tới tiền thật

Cần đủ cả năm, và là một kế hoạch khác:

1. Bước 6 đạt.
2. Có một cách vào lệnh **qua bài kiểm viết trước**, không phải `breakout-1`.
3. Các Gate GĐ0–GĐ6 đã đóng.
4. Chạy thử song song trên giá thật, không gửi lệnh.
5. Bạn tự tạo khóa có quyền giao dịch, tự chốt mức lỗ và đòn bẩy cho tiền thật, tự bật.

## Bot không bảo vệ được bạn khỏi

- Giá nhảy qua SL: lỗ hơn mức đã nhập.
- Máy mất điện đúng khoảng ngắn giữa lúc khớp và lúc có SL.
- Cách vào lệnh không có lợi thế: chạy đúng máy móc vẫn thua dần vì phí. Vốn 100, lỗ 15 %, SL 0,5 % thì mỗi lệnh khoảng 1,8 USDT tiền phí.
- Sàn Binance ngừng hoạt động khi đang giữ lệnh.
