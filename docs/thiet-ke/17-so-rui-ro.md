# Sổ rủi ro và dừng lỗ theo ngày, tuần (LED-01, LED-02)

Người dùng duyệt 2026-12-23 (*"Làm theo khuyên"*). Code: `risk/budget.py` (tính mức), `storage/risk_ledger.py` (ghi sổ), `contracts/risk_ledger.py`.

**Hồ sơ rủi ro** là luật bạn đặt. **Sổ rủi ro** là thứ bot ghi lại và dựa vào để tự chặn: lệnh đang mở có thể lỗ bao nhiêu, hôm nay và tuần này đã lỗ bao nhiêu, lệnh tới còn được lỗ bao nhiêu.

> **Từ DEC-87 (2026-12-24)** hồ sơ tiền thật nhận mọi con số người dùng nhập. Phần tự động **không** đọc thẳng hồ sơ đó mà đọc bản đã kẹp (`RiskProfile.capped()`): cao hơn 2 % / x30 / 5 % / 10 % thì hạ xuống đúng luật, thấp hơn thì giữ. Bảng trống của sổ này không còn hiện trên web; sổ của bot tiền giả hiện ở khối Lãi lỗ theo ngày.

## Quyết định

| Mã | Nội dung | Lý do |
| --- | --- | --- |
| DEC-58 | Ngày mới bắt đầu **7 giờ sáng VN** (00:00 UTC), tuần mới 7 giờ sáng thứ Hai. Lãi lỗ tính vào ngày mà sổ ghi lệnh đã đóng | Trùng lúc Binance đóng nến ngày; cùng cách tính với phần kiểm chiến lược |
| DEC-59 | Gần chạm mức lỗ ngày / tuần thì **thu nhỏ lệnh** theo phần còn lại; nhỏ hơn mức tối thiểu của sàn thì bỏ lệnh | Tổng lỗ dự tính không vượt 5 % ngày, 10 % tuần, mà vẫn dùng được phần còn lại |
| DEC-60 | Các mức tính trên **vốn hiện tại** = vốn đã nhập + lãi lỗ đã chốt. Mức ngày / tuần tính trên vốn đầu ngày / đầu tuần. Kỳ đã có lệnh thì nâng vốn **không nới** mức của kỳ đó; hạ vốn siết ngay | Thua thì lệnh nhỏ dần. Không chặn việc nâng vốn thì lỗ chạm mức rồi vẫn gỡ được bằng cách gõ lại vốn |
| DEC-61 | Chạm mức thì Safety chuyển `PAUSED` và **không mở lại được tới hết kỳ**, kể cả có mật khẩu, kể cả lệnh khác đóng lãi sau đó. Hết kỳ vẫn phải bấm Mở lại. Lệnh đang giữ chỗ không tự hết hạn | DEC-05: chặn tới kỳ sau, mở lại bằng tay. Vị thế có thể vẫn đang ở trên sàn dù máy đã sập |

DEC-63 (bước 6): phần còn lại của ngày / tuần không đủ cho lệnh nhỏ nhất của sàn thì cũng coi là chạm mức. Chi tiết ở [`18-cong-duyet-lenh.md`](18-cong-duyet-lenh.md).

## Lệnh tới được lỗ bao nhiêu

Lấy số **nhỏ nhất** trong bốn mức, làm tròn xuống:

1. Mỗi lệnh: vốn hiện tại × % rủi ro trong hồ sơ (tối đa 2 %).
2. Lệnh đang mở (DEC-36): vốn hiện tại × 2 % − tổng số tiền các lệnh đang mở có thể lỗ.
3. Ngày: vốn đầu ngày × 5 % + lãi lỗ đã chốt trong ngày − tổng số tiền các lệnh đang mở có thể lỗ.
4. Tuần: như trên với 10 % và vốn đầu tuần.

Ví dụ vốn 1.000 USDT, hồ sơ 2 %:

| Việc | Vốn | Lỗ trong ngày | Lệnh tới được lỗ | Vì |
| --- | --- | --- | --- | --- |
| Bắt đầu ngày | 1.000 | 0 | 20 | 2 % vốn |
| Thua 20 | 980 | 20 | 19,6 | 2 % vốn |
| Thua 19,6 | 960,4 | 39,6 | 10,4 | mức ngày 50 − 39,6 |
| Thua 10,4 | 950 | 50 | 0 | chạm mức, khóa tới 7 giờ sáng mai |

## Vòng đời một lệnh trong sổ

- **Giữ chỗ** (`reserve`) trước khi gửi lệnh, với số tiền lỗ khi chạm SL đã gồm phí, trượt giá, funding. Quá mức thì từ chối.
- **Trả chỗ** (`release`): lệnh chưa từng khớp, không lãi không lỗ.
- **Đóng** (`close`): vị thế đã đóng hết, ghi lãi lỗ **ròng**. Luôn ghi, kể cả khi lỗ hơn mức dự tính.
- **Dừng** (`stop_if_no_room`, DEC-63): không phải lệnh, chỉ ghi rằng kỳ này hết chỗ; không có lãi lỗ, không hiện trong danh sách lệnh.

Bảng `risk_ledger` chỉ thêm, mỗi lệnh một dòng giữ chỗ và một dòng kết thúc (DB chặn dòng thứ hai). Mọi con số tính lại từ sổ mỗi lần nên máy sập rồi mở lại vẫn ra đúng. Mã lệnh tất định: gọi lại sau khi máy sập không giữ chỗ hai lần; cùng mã mà khác số thì từ chối. Hai lệnh xin chỗ cùng lúc phải xếp hàng (khóa trong DB).

Khoản lỗ chạm mức và việc chuyển `PAUSED` nằm trong **một** lần ghi: không có trường hợp đã ghi lỗ mà chưa dừng.

## Giới hạn

- **Sổ còn trống.** Cổng duyệt ([`18-cong-duyet-lenh.md`](18-cong-duyet-lenh.md)) xin chỗ, GĐ8 (chạy giả lập) đóng lệnh; hiện chưa đề xuất nào được duyệt.
- **Vẫn có thể lỗ quá 5 %** khi giá nhảy qua SL. Sổ ghi đủ và khóa, không ngăn được khoản lỗ đó.
- Phần rủi ro của lệnh đang mở giữ nguyên từ lúc vào tới lúc đóng, kể cả khi SL đã dời qua giá vào (chặt hơn cần thiết). Đóng từng phần: chưa có.
- Lệnh đóng lúc bot tắt được tính vào ngày bot ghi lại, không phải ngày nó đóng thật.
- Đồng hồ máy lùi: sổ dùng giờ của dòng cuối nên không quên khoản lỗ vừa ghi. Đồng hồ nhảy tới tương lai rồi ghi sổ thì kỳ đó kéo dài tới khi giờ thật đuổi kịp; việc chặn lệnh khi lệch giờ là của phần canh đồng hồ.
- Chỉ dùng cho vốn giả lập. Testnet và lệnh thật lấy số dư của sàn, sổ riêng (GĐ9).
