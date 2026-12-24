# 27. Nhìn lại lệnh tự đánh (MAN-06)

> Bước 5 của [kế hoạch canh lệnh tự đánh](../ke-hoach/canh-lenh-ke-hoach.md). Dựa trên [24](24-doc-tai-khoan.md) (đọc tài khoản), [25](25-canh-lenh-dang-mo.md) (rủi ro của lệnh đang mở) và [26](26-so-lai-lo.md) (sổ lãi lỗ).

Hai chỗ xem: khối **Lệnh đã đóng** ở trang Lệnh & vị thế, phần Tiền thật (trước DEC-86 là trang Nhật ký lệnh), và vài dòng trong tin Telegram 07:00. Chỉ kể chuyện đã xảy ra: không có tỉ lệ thắng, không dự báo lệnh sau, không khuyên vào hay ra.

## Lấy số từ đâu

| Đường (chỉ xem) | Lấy gì | Lượt |
| --- | --- | --- |
| `/fapi/v1/userTrades` | Từng lần khớp: giá, khối lượng, lãi lỗ sàn tính | 5 |
| `/fapi/v1/allAlgoOrders` | SL đã chạm: giá đặt và mã lệnh thật | 5 |

Gọi thử trên demo ngày 24/12: mỗi lần hỏi một cặp, tối đa 7 ngày và 1.000 dòng; `userTrades` trả cũ trước, `allAlgoOrders` trả **mới trước** và lọc theo lần đổi cuối, không theo lúc tạo.

- Sổ lãi lỗ đã cất (`account_income`) cho biết lần khớp nào tồn tại. Bot chỉ đi lấp chỗ thiếu: mỗi phút tìm trong DB, mỗi nhịp hỏi tối đa 2 khoảng, mỗi khoảng tối đa 3 trang. Không có lệnh mới thì không hỏi gì.
- Tắt máy nhiều ngày thì bật lại tự lấp, cũ trước. Hỏi mà sàn không trả thì một giờ sau hỏi lại và trang nói rõ còn thiếu bao nhiêu.
- Phần này hỏng không ảnh hưởng số dư, vị thế, cảnh báo thiếu SL.
- Cất vào ba bảng chỉ thêm (migration 0017): `account_fills`, `account_stops`, `account_entries`.

## Thế nào là một lệnh

Từ lúc mở vị thế tới lúc khối lượng về 0, dù vào ra bao nhiêu lần. Một lần khớp làm đảo chiều thì tách làm hai lệnh, phí chia theo khối lượng.

**Tự kiểm ở mỗi lần đóng:** bot tính lãi lỗ từ giá vào trung bình của mình, so với số sàn tính. Lệch quá 0,01 USDT hoặc một phần triệu giá trị (lấy số lớn hơn) nghĩa là thiếu lần khớp ở trước. Lệnh đó **không vào thống kê nào**, chỉ được đếm là "thiếu".

Lãi lỗ của lệnh = lãi lỗ đóng + phí + funding, lấy từ chính các dòng của sổ bước 4. Phí và lãi lỗ gắn theo mã lần khớp; funding và phí thanh lý gắn theo cặp và thời gian (trễ tối đa 1 phút sau khi đóng). Không gắn được thì để riêng, không đoán. Trang luôn ghi tổng của sổ bên cạnh tổng các lệnh và nói lệch bao nhiêu.

Lệnh tính vào ngày nó **đóng**; ngày bắt đầu 7 giờ sáng VN (DEC-58).

## Trượt giá thật

So giá SL đặt với giá khớp trung bình của lệnh SL đó, tính theo phần trăm giá đặt; dương là xấu hơn. Đặt cạnh mức **0,10 %** mà mọi phép tính đang dùng (DEC-38). Lần thử trên demo: đặt 46.818, xấu hơn 0,0066 %.

Chỉ đo ở SL đã chạm. Lệnh vào không có giá tham chiếu nên không đo; trailing không tính vì giá kích hoạt chạy theo giá. Chưa có SL nào chạm thì để trống, không ghi 0. **Không tự đổi mức 0,10 %**: muốn đổi thì hỏi người dùng.

## Vướng luật lúc vào

Xét khi bot **thấy lúc mở**: lần đọc trước chưa có vị thế, lần này có, hai lần cách nhau không quá 60 giây.

| Lúc xét | Luật |
| --- | --- |
| Ngay lúc thấy | Tin mạnh, tin vừa, bảo trì, funding cao, chênh lệch giãn (cổng chặn tin của GĐ2); đã chạm mức lỗ ngày, tuần. Dùng sổ của lần đọc **trước** khi vào, nên lệnh này lỗ làm chạm mức thì không bị tính là vướng |
| Sau 1 phút (DEC-75) | SL che hết chưa; lệnh có thể lỗ quá mức mỗi lệnh người dùng nhập, các lệnh cộng lại quá mức đó (chưa nhập thì 2 %); giá thanh lý gần hơn 1,5 lần khoảng SL (DEC-35); đòn bẩy quá mức |

- Vừa đúng mức thì không vướng. Vốn là số nhỏ hơn giữa số dư ví và vốn người dùng nhập (DEC-60).
- Không đọc được thứ gì thì ghi "chưa kiểm được", không ghi "không vướng".
- App tắt hoặc mất kết nối lúc vào: "không biết", đứng riêng, không tính vào mẫu số.
- Phần tổng kết gập sẵn dưới danh sách lệnh. Lệnh đang mở không nằm ở đây, vì khối Vị thế đang mở đã có.
- Trang có tổng lãi lỗ của các lệnh vướng từng luật, kèm câu nói rõ đó không phải là do luật.

## Bao nhiêu thì đủ

Dưới **30 lệnh** đã đóng thì trang ghi "chưa đủ để kết luận". 30 là mức quy ước tối thiểu để khỏi đọc quá nhiều vào vài lệnh; đủ 30 cũng không chứng minh cách đánh có lãi.

## Tin 07:00

```
💰 Lệnh bạn tự đánh, tài khoản thật:
• 24 giờ qua: đóng 3 lệnh, lỗ 5,21 USDT (đã tính phí 0,41 USDT, funding nhận 0,05 USDT).
• Còn được lỗ: hôm nay 31,63 USDT, tuần này 80 USDT.
📌 Bạn đang giữ: BTC (LONG).
```

Sáng thứ Hai thêm dòng "Tuần vừa hết". Tiền lỗ làm tròn lên, tiền lãi và phần còn được lỗ làm tròn xuống. Tin chờ tối đa 10 phút cho lịch sử của ngày vừa hết đọc xong; quá thì vẫn gửi và nói là chưa đọc đủ. Phần này hỏng chỉ mất dòng của nó, vì tin 07:00 là dấu hiệu bot còn sống.

## Bảng lịch lãi lỗ

Khối **Lãi lỗ theo ngày** có lịch theo tháng, mỗi ngày một ô, kèm tổng 7 / 30 / 90 ngày. Tiền lấy từ sổ thu chi nên đủ cả phí vào lệnh và funding của lệnh đang mở; vì vậy tổng có thể khác tổng "các lệnh đã đóng" bên dưới. Chi tiết: [30](30-bot-tu-danh.md).

## Đối chiếu

- `tests/trades_oracle.py`, viết riêng, tính bằng phân số: 250 tài khoản ngẫu nhiên (nhồi, đóng từng phần, đảo chiều, hai chiều, funding) khớp từng lệnh.
- 300 lượt bỏ mất một lần khớp bất kỳ: lệnh nào còn được tính vẫn đúng.
- Lịch sử demo thật: 9 lần khớp gộp thành 2 lệnh, tổng bằng sổ bước 4 tới từng số lẻ.

## Giới hạn

- Luật chỉ xét lần vào đầu; nhồi thêm, dời SL sau đó không xét lại (cảnh báo Telegram vẫn canh).
- Vào rồi thoát giữa hai lần đọc (khoảng 10 giây) thì bot không thấy lúc vào.
- Phí bằng BNB hoặc đồng khác quy theo giá **bây giờ**, nên là số gần đúng.
- Hai chiều cùng mở trên một cặp thì funding không biết của chiều nào, để riêng.
- Vị thế không mất phí, mở hơn một ngày trước khi bật app, có thể thiếu lần khớp; trang sẽ nêu tên cặp.
- Sàn chỉ giữ lịch sử số dư 3 tháng: bot đọc bù 89 ngày, trang xem tối đa 90 ngày.
- Chưa so với file lịch sử người dùng tải từ Binance.
