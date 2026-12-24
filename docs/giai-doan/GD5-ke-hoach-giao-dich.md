# GĐ5 — Kế hoạch giao dịch

> Làm song song khi Gate GĐ0–GĐ4 còn chờ máy Windows (DEC-33). **Năm Gate đó vẫn mở.** Kế hoạch: [`../ke-hoach/GD5-ke-hoach.md`](../ke-hoach/GD5-ke-hoach.md). Thiết kế: [`../thiet-ke/11-khoi-luong-don-bay.md`](../thiet-ke/11-khoi-luong-don-bay.md).
> GĐ5 chỉ ra **đề xuất lệnh và quyết định duyệt / từ chối**. Không gửi lệnh nào: giả lập là GĐ8, Testnet là GĐ9.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-33 | Bắt đầu GĐ5 khi GĐ0–GĐ4 còn chờ chạy trên máy Windows (người dùng 2026-12-23: *"Làm GĐ5 song song"*). Gate GĐ5 chỉ đóng sau khi năm Gate trước đóng | Đã chốt |
| DEC-34 | Đòn bẩy người dùng đặt (mặc định x30) là **mức trần**. SL rộng thì bot **tự hạ đòn bẩy của riêng lệnh đó** cho đủ khoảng đệm, không bao giờ tăng (người dùng 2026-12-23). **Sửa DEC-04**, vốn quy định từ chối lệnh. Mức lỗ khi chạm SL không đổi vì khối lượng tính từ rủi ro, không từ đòn bẩy | Đã chốt |
| DEC-35 | Khoảng cách tới giá thanh lý phải **≥ 1,5 lần** khoảng cách tới SL (người dùng 2026-12-23) | Đã chốt |
| DEC-36 | Tổng rủi ro đang mở của **cả BTC và ETH cộng lại ≤ 2 % vốn** (người dùng 2026-12-23). Lý do: tương quan 24 giờ 0,84; 76 ngày BTC chạy mạnh nhất thì ETH đi cùng chiều cả 76 ngày | Đã chốt, sổ rủi ro (LED-01) |
| DEC-37 | Tài khoản dùng chế độ vị thế **một chiều**: mỗi cặp chỉ mua hoặc chỉ bán (người dùng 2026-12-23) | Đã chốt |
| DEC-38 | Chi phí dùng để tính khối lượng, trên giá trị lệnh (người dùng 2026-12-23): phí **0,05 %** mỗi chiều (biểu phí tài khoản thường), trượt giá lúc vào **0,02 %**, trượt giá khi chạm SL **0,10 %** (cả hai là giả định), funding dự phòng ~~0,03 %~~ **0,10 %** (DEC-43). Nằm trong code, **không sửa được trên giao diện**: hạ một con số là lệnh lớn lên. Hiệu chỉnh khi có lệnh Testnet (GĐ9) | Đã chốt |
| DEC-39 | Trần đòn bẩy trên giao diện: từ x1 tới **x30**. DEC-04 cho người dùng chỉnh nhưng không nói có được quá x30 không; mọi số đo tới nay chỉ tới x30 nên mặc định chặn ở đó | Mặc định an toàn; người dùng muốn cao hơn thì xét lại |
| DEC-40 | Tín hiệu vào lệnh dùng nến **H4**; H1 vẫn là khung chính của các bản phân tích (DEC-03) | Đã chốt |
| DEC-41 | Chiến lược v1 `breakout-1`: vào khi phá đỉnh / đáy 20 nến H4, SL 2 ATR, dời SL theo 10 nến, không chốt lời cố định; đánh cả hai chiều | Đã chốt |
| DEC-42 | Một lệnh một lúc cho cả hai cặp; cùng lúc thì chọn ETH | Đã chốt, cổng duyệt (RSK-04) |
| DEC-43 | Funding dự phòng **0,10 %** thay cho 0,03 % của DEC-38, vì lệnh thường giữ 2 ngày, có khi 2 tuần. Áp dụng chung vì hiện chỉ có một chiến lược | Đã chốt (`risk-policy-2`) |
| DEC-44 | Năm điều kiện đạt ở GĐ6, viết trước khi xem lời lỗ. Không đạt thì bỏ v1, không chỉnh số chạy lại | Đã chốt |
| DEC-58 | Ngày mới bắt đầu 7 giờ sáng VN (00:00 UTC), tuần mới 7 giờ sáng thứ Hai | Đã chốt |
| DEC-59 | Gần chạm mức lỗ ngày / tuần thì thu nhỏ lệnh theo phần còn lại; nhỏ hơn mức tối thiểu của sàn thì bỏ lệnh | Đã chốt |
| DEC-60 | Các mức tính trên vốn hiện tại (vốn đã nhập + lãi lỗ đã chốt); mức ngày / tuần trên vốn đầu kỳ. Kỳ đã có lệnh thì nâng vốn không nới mức của kỳ đó | Đã chốt |
| DEC-61 | Chạm mức thì `PAUSED`, không mở lại được tới hết kỳ; hết kỳ vẫn phải bấm tay. Lệnh giữ chỗ không tự hết hạn | Mặc định an toàn, theo DEC-05 |
| DEC-63 | Phần còn được lỗ trong ngày / tuần không đủ cho lệnh nhỏ nhất của sàn thì coi như đã chạm mức: dừng tới hết kỳ, phải bấm Mở lại (người dùng 2026-12-23: *"Phải bấm Mở lại"*) | Đã chốt |
| DEC-64 | Luật của cổng duyệt: thiếu bất cứ dữ liệu nào cũng từ chối, nêu đủ mọi lý do, duyệt và giữ chỗ trong một lần ghi ([`18-cong-duyet-lenh.md`](../thiet-ke/18-cong-duyet-lenh.md), `risk-policy-4`) | Mặc định an toàn |

DEC-58..60: người dùng duyệt 2026-12-23 (*"Làm theo khuyên"*), chi tiết ở [`../thiet-ke/17-so-rui-ro.md`](../thiet-ke/17-so-rui-ro.md) (`risk-policy-3`).
DEC-40..44: người dùng duyệt 2026-12-23 (*"Duyệt, làm bước 4"*), chi tiết ở [`../thiet-ke/12-chien-luoc-v1.md`](../thiet-ke/12-chien-luoc-v1.md).

## Việc

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| RSK-01 | Giá thanh lý isolated theo bậc ký quỹ | `[x]` | `risk/liquidation.py`, `contracts/margin.py`, `config/margin_tables.py` (bảng chép từ web; bảng đọc bằng khóa API: GĐ9) |
| RSK-02 | Khối lượng từ số tiền được phép lỗ, gồm phí, trượt giá, funding; đủ bộ lọc sàn; làm tròn xuống | `[x]` | `risk/sizing.py` |
| RSK-03 | Chọn đòn bẩy (DEC-34, DEC-35), kiểm số dư | `[x]` | như trên |
| RPF-01 | Hồ sơ rủi ro có phiên bản: vốn giả lập, % rủi ro (≤ 2 %), trần đòn bẩy. Chi phí và ngưỡng cứng ở `risk/policy.py` | `[x]` | `contracts/risk_profile.py`, `storage/risk_profile.py`, bảng chỉ-thêm `risk_profiles` (migration 0012) |
| RPF-02 | API + trang Rủi ro (từ DEC-86: khối Năm số của bạn); **mọi** lần lưu phải nhập lại mật khẩu (DEC-07 chỉ bắt buộc với đòn bẩy) | `[x]` | `api/risk.py`, `components/money/NumbersForm.tsx` |
| RPF-03 | Tính thử một lệnh tự nhập trên trang Rủi ro: giá thanh lý, giá hòa vốn, lãi, lỗ, khối lượng. Chỉ để xem | Bỏ | Đã làm, **bỏ ngày 24/12** (DEC-86): trùng phần Tính lệnh ([23](../thiet-ke/23-kiem-lenh.md)). Case 5-C28..C31 bỏ theo |
| STR-01 | Văn bản chiến lược v1, người dùng duyệt | `[x]` | `docs/thiet-ke/12-chien-luoc-v1.md`, duyệt 2026-12-23. Mọi ngưỡng viết ra **trước** khi backtest ở GĐ6 |
| STR-02 | Contract đề xuất lệnh, sinh từ chiến lược, chống trùng | `[x]` | `contracts/strategy.py`, `strategy/breakout.py` (job `STRATEGY`), `api/strategy.py`, thẻ `StrategyCard.tsx` ở Tổng quan |
| LED-01 | Sổ rủi ro: giữ chỗ, trả lại, tổng ≤ 2 % (DEC-36), khôi phục sau khi máy sập | `[x]` | `risk/budget.py`, `storage/risk_ledger.py`, `contracts/risk_ledger.py`, bảng chỉ-thêm `risk_ledger` (migration 0014), thẻ Sổ rủi ro trên trang Rủi ro. Người gọi: cổng duyệt và GĐ8 |
| LED-02 | Dừng khi lỗ ngày 5 %, tuần 10 % (DEC-05) | `[x]` | như trên; Safety từ chối mở lại (`safety/supervisor.py`), nút Mở lại bị khóa kèm giờ mở được |
| RSK-04 | Cổng duyệt: Safety, cổng chặn, nhận định còn hạn, khối lượng, sổ rủi ro; lưu nguyên nhận định cùng quyết định | `[x]` | `risk/approval.py`, `orchestrator/approver.py`, `contracts/decision.py`, `storage/decisions.py`, bảng chỉ-thêm `trade_decisions` (migration 0015), cột Duyệt lệnh ở Tổng quan. Hiện từ chối mọi đề xuất: chưa có chiến lược đạt, chưa có phần đặt lệnh |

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
| 5-C11 | Sàn tạm dừng hoặc sắp gỡ cặp | Từ chối | `[x]` trạng thái cặp: `tests/test_sizing.py`; lịch gỡ: `tests/test_approval.py` |
| 5-C12 | Giá, tiền là số thực (float) | Ném lỗi | `[x]` như trên |
| 5-C13 | Nhập vốn, % rủi ro, đòn bẩy ngoài giới hạn, hoặc "1.000" (một nghìn hay một?) | Không lưu, báo rõ | `[x]` `tests/test_risk_profile.py`, `RiskPage.test.tsx` |
| 5-C14 | Hai nơi cùng sửa hồ sơ | Chỉ một bản được ghi; bên kia bị báo và phải xem lại số mới | `[x]` như trên |
| 5-C15 | Chưa có hồ sơ | Không dùng số mặc định thay thế; trang nói rõ chưa được duyệt lệnh | `[x]` như trên. Cổng duyệt từ chối: `tests/test_approval.py` |
| 5-C16 | Lưu mà không nhập lại mật khẩu, hoặc nhập đã quá 5 phút | Từ chối, ghi nhật ký | `[x]` như trên |
| 5-C17 | Lưu xong nhưng mất mạng hoặc không ghi được nhật ký chung | Không báo sai là "chưa lưu"; bảng phiên bản cho thấy sự thật | `[x]` như trên |
| 5-C18 | Vốn không đủ cho lệnh nhỏ nhất của sàn | Trang nêu số vốn cần, làm tròn lên | `[x]` như trên |
| 5-C19 | Không có giá mới hoặc bộ lọc sàn | Ví dụ ghi "chưa tính được", không có con số nào | `[x]` như trên |
| 5-C20 | Nến chạm đỉnh / đáy nhưng giá đóng không vượt, hoặc bằng đúng | Không phải tín hiệu | `[x]` `tests/test_strategy.py` |
| 5-C21 | Bot biết nến khi đã quá 60 phút (máy tắt, mất mạng) | Ghi là có tín hiệu nhưng **không** tạo đề xuất | `[x]` như trên |
| 5-C22 | Trong 60 phút, giá quay vào trong kênh hoặc chạy quá 0,5 ATR | Đề xuất trả lời "không được vào" kèm lý do | `[x]` như trên. Cổng duyệt: `tests/test_approval.py` |
| 5-C23 | Thiếu nến H4, nến đứng giá, chưa đủ 500 nến | Không có tín hiệu, không có con số; trang ghi "chưa xét được" | `[x]` như trên |
| 5-C24 | Đề xuất tự mâu thuẫn (SL sai chiều, giá đóng chưa vượt, sai mã) | Không tạo được | `[x]` như trên |
| 5-C25 | Job chạy lại, máy khởi động lại, hoặc sàn sửa nến | Một nến một mã đề xuất, giữ bản đầu tiên | `[x]` như trên |
| 5-C26 | Dời SL | Không bao giờ nới; thiếu nến thì giữ nguyên | `[x]` như trên. Người gọi: GĐ8 |
| 5-C27 | Đề xuất hết hạn, kết quả đã cũ, đồng hồ máy bị lùi, mất kết nối | Trang không hiện như tín hiệu còn dùng được | `[x]` như trên, `StrategyCard.test.tsx` |
| 5-C28 | Tính thử vượt luật của bot (quá 2 %, quá x30) | Vẫn tính, kèm cảnh báo; luật của bot và hồ sơ không đổi | Bỏ (DEC-86) |
| 5-C29 | Tính thử: giá thanh lý tới trước SL | Báo đỏ, không hiện "lỗ khi chạm SL" vì SL không bao giờ khớp | Bỏ (DEC-86) |
| 5-C30 | Tính thử: SL/TP sai phía, lệnh nhỏ hoặc lớn quá mức sàn, đòn bẩy quá mức sàn | Không hiện số nào, nói lý do và số cần có | Bỏ (DEC-86) |
| 5-C31 | Tính thử: số viết sai, đổi một ô khi đang tính, mất kết nối | Không tính; kết quả cũ biến mất ngay, không hiện nhầm | Bỏ (DEC-86) |
| 5-C32 | Thua, thắng nhiều lệnh | Vốn hiện tại và mức mỗi lệnh đổi theo, đúng số tính tay | `[x]` `tests/test_risk_ledger.py` |
| 5-C33 | Còn ít chỗ trước mức lỗ ngày / tuần | Lệnh tới chỉ được lỗ phần còn lại, thừa một phần trăm triệu USDT cũng từ chối | `[x]` như trên |
| 5-C34 | Nhiều lệnh mở, hai cặp, hai nơi xin chỗ cùng lúc | Tổng ≤ 2 % vốn; lệnh đang mở tính như đã thua | `[x]` như trên |
| 5-C35 | Lỗ chạm đúng mức ngày / tuần, hoặc máy sập đúng lúc đó | Ghi lỗ và `PAUSED` cùng một lần, hoặc không ghi gì | `[x]` như trên |
| 5-C36 | Bấm Mở lại khi chưa hết kỳ, kể cả có mật khẩu | Từ chối, ghi nhật ký, nói mở được từ lúc nào; hết kỳ vẫn chờ bấm tay | `[x]` như trên, `OverviewPage.test.tsx` |
| 5-C37 | Chạm mức rồi lệnh khác đóng lãi | Vẫn khóa tới hết kỳ | `[x]` như trên |
| 5-C38 | Đóng lệnh sát 7 giờ sáng, tuần vắt qua năm | Vào đúng ngày, đúng tuần | `[x]` như trên |
| 5-C39 | Đổi vốn giữa ngày, giữa tuần | Nâng thì không nới, không mở khóa; hạ thì siết ngay; chưa có lệnh thì sửa thoải mái | `[x]` như trên |
| 5-C40 | Máy sập khi đang giữ chỗ; gọi lại cùng một việc | Chỗ vẫn giữ, không giữ hai lần | `[x]` như trên |
| 5-C41 | Đóng lệnh lạ, đóng hai lần khác số, gửi lại lệnh đã xong | Từ chối, không ghi | `[x]` như trên |
| 5-C42 | Giá nhảy qua SL, lỗ hơn dự tính | Ghi đủ, khóa nếu chạm mức, trang ghi "lỗ hơn mức dự tính" | `[x]` như trên, `LedgerCard.test.tsx` |
| 5-C43 | Hết vốn | Mọi mức bằng 0, không lệnh nào | `[x]` như trên |
| 5-C44 | Đồng hồ máy lùi | Không quên khoản lỗ vừa ghi | `[x]` như trên |
| 5-C45 | Chưa có hồ sơ; số tiền âm, bằng 0, NaN, số thực | Từ chối hoặc ném lỗi, không ghi | `[x]` như trên |
| 5-C46 | Mọi điều kiện đều đạt | Duyệt, giữ chỗ, đúng số tính tay cho mua và bán | `[x]` `tests/test_approval.py` |
| 5-C47 | Thiếu hoặc hỏng từng thứ một (Safety, đồng hồ, tin, nhận định, giá, bộ lọc, hồ sơ…) | Từ chối, đúng lý do đó | `[x]` như trên |
| 5-C48 | Nhiều lý do cùng lúc | Nêu đủ; mọi lý do đều có câu tiếng Việt trên trang | `[x]` như trên, `StrategyCard.test.tsx` |
| 5-C49 | Xét lại nhiều lần, lý do không đổi / có đổi | Chỉ ghi khi đổi; đã duyệt thì không xét lại | `[x]` như trên |
| 5-C50 | BTC và ETH cùng có tín hiệu; ETH chưa xét xong hoặc dữ liệu hỏng | Chỉ ETH; chưa biết thì BTC chờ | `[x]` như trên |
| 5-C51 | Đang có lệnh mở, hoặc lệnh vừa đóng sau lúc có tín hiệu | Từ chối | `[x]` như trên |
| 5-C52 | Gần chạm mức lỗ ngày / tuần | Lệnh nhỏ lại, tổng không vượt mức | `[x]` như trên |
| 5-C53 | Còn chỗ nhưng không đủ lệnh nhỏ nhất; vốn nhỏ; vừa nâng vốn mà chưa lỗ | Chỉ khóa khi kỳ đang lỗ và đó là lý do duy nhất (DEC-63) | `[x]` như trên, `LedgerCard.test.tsx` |
| 5-C54 | Safety / hồ sơ đổi đúng lúc duyệt, nhiều nơi cùng duyệt, máy sập giữa chừng | Duyệt tối đa một lần, chỉ một nơi nhận "đã duyệt"; sập thì không ghi gì | `[x]` như trên |
| 5-C55 | Đọc dữ liệu quá chậm, đồng hồ lùi, đề xuất hoặc nhận định hết hạn trong lúc xét | Từ chối | `[x]` như trên |
| 5-C56 | Bản "đã duyệt" tự mâu thuẫn; trộn ngẫu nhiên các điều kiện | Không tạo được; kết quả đúng với từng điều kiện | `[x]` như trên |
| 5-C57 | DB lỗi, một đề xuất hỏng | Không duyệt; luồng vẫn chạy, đề xuất khác vẫn được xét | `[x]` như trên |
| 5-C58 | Bản đang chạy thật | Không duyệt gì; `breakout-1` luôn bị từ chối kể cả thêm nhầm vào `PASSED` | `[x]` như trên, `tests/test_app_startup.py` |

Case của các bước sau thêm khi làm tới.

## Gate GĐ5

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Người dùng duyệt hồ sơ rủi ro và văn bản chiến lược v1.
3. Trên máy chạy thật: mọi đề xuất trong ≥ 3 ngày đều có quyết định kèm lý do, tính lại ra y hệt.
4. Gate GĐ0–GĐ4 đã đóng; người dùng xác nhận.

## Nhật ký

### 2026-12-23 — Bước 6: cổng duyệt

- **Phạm vi:** luật duyệt, luồng xét mỗi 5 giây, lưu quyết định, cột Duyệt lệnh ở Tổng quan. Không gửi lệnh. Tin Telegram về lệnh chưa đọc quyết định của cổng.
- **Khớp với bài kiểm chiến lược:** cùng cách nhường ETH và cùng cách bỏ tín hiệu ra lúc đang có lệnh, dùng chung một danh sách ưu tiên.
- **Lỗi tìm ra khi test:** bốn nơi cùng duyệt một đề xuất thì DB chỉ ghi một, nhưng cả bốn đều nhận kết quả "đã duyệt"; tới GĐ8 sẽ thành bốn lệnh. Đã sửa, có test.
- **Đối chiếu:** chương trình viết riêng, đọc thẳng DB và tính bằng phân số, 48 lượt sống giả 8–20 ngày: 19.001 quyết định, 1.327 lần duyệt, 202 lần dừng vì hết chỗ. Không lần nào sai cỡ lệnh, vượt mức hay mở hai lệnh cùng lúc.
- **Kiểm:** 2.725 test backend đạt (TimescaleDB thật + `CT_TEST_DOCKER=1`), 248 test giao diện + build đạt. Đột biến 82/82 (lần đầu lọt 9, đã thêm test). Xem trên bản chạy thử ở khổ máy tính và 375×812; ở điện thoại cột mới bị khuất nên đã chuyển phần duyệt xuống dưới mỗi tín hiệu.

### 2026-12-23 — Bước 5: sổ rủi ro

- **Phạm vi:** sổ, mức còn được lỗ, khóa theo ngày / tuần, thẻ trên trang Rủi ro. Bot chưa duyệt lệnh nào nên sổ trống tới bước 6 và GĐ8.
- **Tham khảo** `risk/ledger.py` của bot vàng (`72b7dd2`): lấy ý giữ chỗ / trả chỗ; không chép code vì bên đó giữ trong bộ nhớ, dùng số thực, không có lỗ ngày / tuần.
- **Ví dụ trên trang Rủi ro** nay tính trên vốn hiện tại thay cho vốn đã nhập.
- **Đối chiếu:** chương trình viết riêng, đọc thẳng DB và tính bằng phân số, chạy 56 lượt ngẫu nhiên khoảng 14.500 bước (lãi, lỗ, đổi vốn, đồng hồ lùi). Số khớp hết; riêng khi hồ sơ được lưu lúc đồng hồ lùi thì sổ chặt bằng hoặc hơn, đúng ý muốn.
- **Kiểm:** 41 test backend (126 lượt, chạy trên cả SQLite và TimescaleDB thật), 8 test giao diện. Đột biến 60/60 (lần đầu lọt 4, đã thêm test). Xem trên bản chạy thử ở khổ máy tính và 375×812: số khớp tính tay, chạm mức thì nút Mở lại bị khóa kèm giờ mở được.

### 2026-12-23 — RPF-03: tính thử một lệnh

- Người dùng muốn nhập số tùy ý trên trang Rủi ro và thấy ngay giá thanh lý, giá hòa vốn. Làm thành thẻ riêng, **không nới** giới hạn 2 % và x30 của hồ sơ (DEC-04, DEC-05).
- Mọi con số do máy chủ tính bằng đúng hàm giá thanh lý và mức chi phí của bot; giao diện không có công thức nào. Cách tính: `docs/thiet-ke/11-khoi-luong-don-bay.md` mục "Tính thử".
- Kiểm: số tính tay cho mua và bán, 600 lệnh ngẫu nhiên, 41/41 đột biến bị bắt, xem trên trình duyệt ở khổ máy tính và 375×812 với giá thật.

### 2026-12-23 — Bước 4: đề xuất lệnh từ chiến lược v1

- **Phạm vi:** mỗi khi nến H4 đóng, bot xét luật và tạo đề xuất (chiều, SL, khoảng giá được vào, hạn 60 phút). Khối lượng, cổng chặn, nhận định, một lệnh một lúc: bước 5, 6. Không gửi lệnh nào.
- **Trang Tổng quan** có thẻ "Chiến lược v1 (đang thử)": tín hiệu hiện tại và 14 ngày qua, ghi rõ chưa kiểm chứng.
- **Trang Rủi ro:** ví dụ nay dùng nến H4 và SL như chiến lược v1 thay cho H1; funding dự phòng 0,10 %.
- **Nến thật:** 7.774 cửa sổ 500 nến H4 (hai cặp) khớp cách tính viết riêng, sai 0; đường dời SL của 265 lệnh nối tiếp cũng khớp. Chỉ in số đếm, **không tính lời lỗ**.
- **Sàn sửa nến:** đề xuất giữ cùng mã và giữ bản tạo đầu tiên. Quyết định duyệt ở bước 6 phải duy nhất theo mã này.
- **Mới cài máy:** chưa có kết quả cho tới khi một nến H4 đóng, chậm nhất 4 giờ; trang ghi "chưa xét được". Máy đã chạy từ trước thì xét ngay nến gần nhất lúc khởi động (thấy thật trên Docker dev lúc 09:26: BTC có tín hiệu mua ở nến 07:00, đã quá 60 phút nên không có đề xuất, đúng case 5-C21).
- **Kiểm:** 81 test backend, 13 test giao diện cho phần này. Đột biến: backend 83/83, giao diện 29/29 (lần đầu lọt 2 và 2, đã thêm test).

### 2026-12-23 — Bước 3: văn bản chiến lược v1 (duyệt cùng ngày)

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
