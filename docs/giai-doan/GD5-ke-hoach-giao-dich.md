# GĐ5 — Kế hoạch giao dịch

> Làm song song khi Gate GĐ0–GĐ4 còn chờ máy Windows (DEC-33). **Năm Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD5-ke-hoach.md`](../ke-hoach/GD5-ke-hoach.md). Thiết kế: [`../thiet-ke/11-khoi-luong-don-bay.md`](../thiet-ke/11-khoi-luong-don-bay.md).
> GĐ5 chỉ ra **đề xuất lệnh và quyết định duyệt / từ chối**. Không gửi lệnh nào: giả lập là GĐ8, Testnet là GĐ9.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-33 | Bắt đầu GĐ5 khi GĐ0–GĐ4 còn chờ chạy trên máy Windows (người dùng 2026-12-23: *"Làm GĐ5 song song"*). Gate GĐ5 chỉ đóng sau khi năm Gate trước đóng | Đã chốt |
| DEC-34 | Đòn bẩy người dùng đặt (mặc định x30) là **mức trần**. SL rộng thì bot **tự hạ đòn bẩy của riêng lệnh đó** cho đủ khoảng đệm, không bao giờ tăng (người dùng 2026-12-23). **Sửa DEC-04**, vốn quy định từ chối lệnh. Mức lỗ khi chạm SL không đổi vì khối lượng tính từ rủi ro, không từ đòn bẩy | Đã chốt |
| DEC-35 | Khoảng cách tới giá thanh lý phải **≥ 1,5 lần** khoảng cách tới SL (người dùng 2026-12-23) | Đã chốt |
| DEC-36 | Tổng rủi ro đang mở của **cả BTC và ETH cộng lại ≤ 2 % vốn** (người dùng 2026-12-23). Lý do: tương quan 24 giờ 0,84; 76 ngày BTC chạy mạnh nhất thì ETH đi cùng chiều cả 76 ngày | Đã chốt, làm ở bước 5 |
| DEC-37 | Tài khoản dùng chế độ vị thế **một chiều**: mỗi cặp chỉ mua hoặc chỉ bán (người dùng 2026-12-23) | Đã chốt |
| DEC-38 | Chi phí dùng để tính khối lượng, trên giá trị lệnh (người dùng 2026-12-23): phí **0,05 %** mỗi chiều (biểu phí tài khoản thường), trượt giá lúc vào **0,02 %**, trượt giá khi chạm SL **0,10 %** (cả hai là giả định), funding dự phòng **0,03 %** (ba kỳ ở mức 0,01 %). Nằm trong code, **không sửa được trên giao diện**: hạ một con số là lệnh lớn lên. Hiệu chỉnh khi có lệnh Testnet (GĐ9) | Đã chốt |
| DEC-39 | Trần đòn bẩy trên giao diện: từ x1 tới **x30**. DEC-04 cho người dùng chỉnh nhưng không nói có được quá x30 không; mọi số đo tới nay chỉ tới x30 nên mặc định chặn ở đó | Mặc định an toàn; người dùng muốn cao hơn thì xét lại |
| DEC-40 | Tín hiệu vào lệnh dùng nến **H4**; H1 vẫn là khung chính của các bản phân tích (DEC-03) | **Đề xuất, chờ duyệt** |
| DEC-41 | Chiến lược v1 `breakout-1`: vào khi phá đỉnh / đáy 20 nến H4, SL 2 ATR, dời SL theo 10 nến, không chốt lời cố định | **Đề xuất, chờ duyệt** |
| DEC-42 | Một lệnh một lúc cho cả hai cặp; cùng lúc thì chọn ETH | **Đề xuất, chờ duyệt** |
| DEC-43 | Funding dự phòng 0,10 % cho chiến lược v1 (DEC-38 đang là 0,03 %) | **Đề xuất, chờ duyệt** |
| DEC-44 | Năm điều kiện đạt ở GĐ6, viết trước khi xem lời lỗ | **Đề xuất, chờ duyệt** |

**Chờ chốt:** DEC-40..44, chi tiết ở [`../thiet-ke/12-chien-luoc-v1.md`](../thiet-ke/12-chien-luoc-v1.md).

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| RSK-01 | Giá thanh lý isolated theo bậc ký quỹ | `[x]` | `risk/liquidation.py`, `contracts/margin.py`, `config/margin_tables.py` (bảng chép từ web; bảng đọc bằng khóa API: GĐ9) |
| RSK-02 | Khối lượng từ số tiền được phép lỗ, gồm phí, trượt giá, funding; đủ bộ lọc sàn; làm tròn xuống | `[x]` | `risk/sizing.py` |
| RSK-03 | Chọn đòn bẩy (DEC-34, DEC-35), kiểm số dư | `[x]` | như trên |
| RPF-01 | Hồ sơ rủi ro có phiên bản: vốn giả lập, % rủi ro (≤ 2 %), trần đòn bẩy. Chi phí và ngưỡng cứng ở `risk/policy.py` | `[x]` | `contracts/risk_profile.py`, `storage/risk_profile.py`, bảng chỉ-thêm `risk_profiles` (migration 0012) |
| RPF-02 | API + trang Rủi ro; **mọi** lần lưu phải nhập lại mật khẩu (DEC-07 chỉ bắt buộc với đòn bẩy) | `[x]` | `api/risk.py`, `pages/RiskPage.tsx` |
| STR-01 | Văn bản chiến lược v1, người dùng duyệt | `[!]` | Bản nháp: `docs/thiet-ke/12-chien-luoc-v1.md`. Mọi ngưỡng viết ra **trước** khi backtest ở GĐ6 |
| STR-02 | Contract đề xuất lệnh, sinh từ chiến lược, chống trùng | `[ ]` | |
| LED-01 | Sổ rủi ro: giữ chỗ, trả lại, tổng ≤ 2 % (DEC-36), khôi phục sau khi máy sập | `[ ]` | |
| LED-02 | Dừng khi lỗ ngày 5 %, tuần 10 % (DEC-05) | `[ ]` | |
| RSK-04 | Cổng duyệt: Safety, cổng chặn, nhận định còn hạn, khối lượng, sổ rủi ro; lưu nguyên nhận định cùng quyết định | `[ ]` | |

## Case

| Mã | Tình huống | Hành vi bắt buộc | TT |
| --- | --- | --- | --- |
| 5-C01 | Vốn nhỏ: lệnh nhỏ nhất của sàn vẫn lỗ quá mức cho phép | Từ chối, nêu số tiền cần; không làm tròn lên | `[x]` `tests/test_sizing.py` |
| 5-C02 | SL rộng, giá thanh lý x30 quá gần | Hạ đòn bẩy vừa đủ; x1 vẫn không đủ thì từ chối | `[x]` như trên |
| 5-C03 | Vị thế đổi bậc ký quỹ trên đường tới giá thanh lý | Dùng đúng bậc lúc bị thanh lý | `[x]` như trên |
| 5-C04 | Vượt bảng bậc ký quỹ | Từ chối, không ngoại suy | `[x]` như trên |
| 5-C05 | Bảng bậc chép sai một số | Không nạp được | `[x]` như trên |
| 5-C06 | SL sai chiều, sai bước giá, ngoài khoảng giá của sàn | Từ chối | `[x]` như trên |
| 5-C07 | Phí, trượt giá, funding làm lỗ thật vượt mức cho phép | Đã tính vào khối lượng | `[x]` như trên |
| 5-C08 | Funding ăn hết ký quỹ isolated | Trừ khỏi ký quỹ khi tính giá thanh lý | `[x]` như trên |
| 5-C09 | Số dư không đủ ký quỹ và phí vào | Từ chối, nêu số cần | `[x]` như trên |
| 5-C10 | Hai bộ lọc khối lượng của sàn khác nhau hoặc mâu thuẫn | Lấy cái chặt hơn; mâu thuẫn thì từ chối | `[x]` như trên |
| 5-C11 | Sàn tạm dừng hoặc sắp gỡ cặp | Từ chối | `[~]` trạng thái cặp: có; lịch gỡ: bước 6 |
| 5-C12 | Giá, tiền là số thực (float) | Ném lỗi | `[x]` như trên |
| 5-C13 | Nhập vốn, % rủi ro, đòn bẩy ngoài giới hạn, hoặc "1.000" (một nghìn hay một?) | Không lưu, báo rõ | `[x]` `tests/test_risk_profile.py`, `RiskPage.test.tsx` |
| 5-C14 | Hai nơi cùng sửa hồ sơ | Chỉ một bản được ghi; bên kia bị báo và phải xem lại số mới | `[x]` như trên |
| 5-C15 | Chưa có hồ sơ | Không dùng số mặc định thay thế; trang nói rõ chưa được duyệt lệnh | `[x]` như trên. Cổng duyệt từ chối: bước 6 |
| 5-C16 | Lưu mà không nhập lại mật khẩu, hoặc nhập đã quá 5 phút | Từ chối, ghi nhật ký | `[x]` như trên |
| 5-C17 | Lưu xong nhưng mất mạng hoặc không ghi được nhật ký chung | Không báo sai là "chưa lưu"; bảng phiên bản cho thấy sự thật | `[x]` như trên |
| 5-C18 | Vốn không đủ cho lệnh nhỏ nhất của sàn | Trang nêu số vốn cần, làm tròn lên | `[x]` như trên |
| 5-C19 | Không có giá mới hoặc bộ lọc sàn | Ví dụ ghi "chưa tính được", không có con số nào | `[x]` như trên |

Case của các bước sau thêm khi làm tới.

## Gate GĐ5

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Người dùng duyệt hồ sơ rủi ro và văn bản chiến lược v1.
3. Trên máy chạy thật: mọi đề xuất trong ≥ 3 ngày đều có quyết định kèm lý do, tính lại ra y hệt.
4. Gate GĐ0–GĐ4 đã đóng; người dùng xác nhận.

## Nhật ký

### 2026-12-23 — Bước 3: bản nháp chiến lược v1, chờ duyệt

- **Chưa có code.** Khi đo chỉ xem số tín hiệu, thời gian giữ, chi phí; **không tính lời lỗ của luật**, để GĐ6 còn là lần kiểm đầu tiên.
- **H1 tốn phí gần gấp đôi H4** cho cùng mức rủi ro (BTC 0,21 R so với 0,12 R mỗi lệnh), nên đề xuất H4.
- **Funding dự phòng 0,03 % không đủ** cho lệnh giữ nhiều ngày: 13–23 % số lệnh trả quá mức đó trước khi SL dời qua giá vào.
- **Rủi ro 2 % mỗi lệnh làm vốn sụt sâu:** mô phỏng với lợi thế giả định +0,2 R thì sụt sâu nhất thường gặp là 38 % trong 5 năm; ở mức 1 % là 21 %.
- **Soát:** đếm lại bằng script viết riêng trên nến H4 trong DB, khớp. DB có hai bản của nến H4 04:00 ngày 22/12 (sàn sửa nến); phải lấy bản sửa mới nhất.

### 2026-12-23 — Bước 2: hồ sơ rủi ro và trang Rủi ro

- **Trang Rủi ro:** nhập vốn giả lập, % rủi ro, trần đòn bẩy; xem luật cứng, chi phí và các phiên bản. Chưa nối vào việc duyệt lệnh (bước 6).
- **Ví dụ với giá hiện tại:** chạy phép tính của bước 1 trên giá, ATR và bộ lọc sàn thật, để người dùng thấy vốn có đủ không. SL 2 ATR chỉ là số minh họa, không phải luật chiến lược.
- **Kiểm trên bản chạy thử (giá thật 09:00):** cả bốn dòng ví dụ khớp cách tính viết riêng. Vốn 100 USDT: BTC không đặt được, trang báo cần 144 USDT; lưu đúng 144 thì đặt được.
- **Sửa khi xem giao diện:** câu từ chối bị cắt ở mép bảng; giá thanh lý hiện 5 số lẻ.
- **Kiểm:** 74 test backend, 41 test giao diện cho phần này. Đột biến: backend 48/49 (cái còn lại không đổi kết quả vì khóa chính của DB vẫn chặn), giao diện 49/49 (lần đầu lọt 5, đã thêm test).

### 2026-12-23 — Bước 1: giá thanh lý, khối lượng, đòn bẩy

- **Nguồn:** công thức, bậc ký quỹ, biểu phí đọc trên trang chính thức của Binance ngày 2026-12-23 (link trong thiết kế). Không chép code từ bot vàng: bên đó tính theo lot và không có giá thanh lý.
- **Khớp chuẩn:** hai ví dụ có đáp số của Binance (ETH 1.153,26; BTC 26.316,89).
- **Trên nến thật:** 69.768 tình huống trong 2 năm (hai cặp, hai chiều, vốn 100 / 1.000 / 20.000 USDT, SL 2 ATR), kiểm lại bằng cách tính viết riêng: sai 0.
- **Lỗi tự tìm ra:** funding dự phòng lớn hơn ký quỹ thì ném lỗi thay vì hạ đòn bẩy; số dư kiểu số thực lọt qua; mới dùng một trong hai bộ lọc khối lượng. Đã sửa cả ba.
- **Bẫy bước giá:** `quantize` với bước giá `0.10` của BTC cho ra SL hai số lẻ, sàn sẽ từ chối → thêm `stop_on_tick`.
- **Kiểm:** 67 test. Đột biến 82/82 (lần đầu lọt 4, đã thêm test).
