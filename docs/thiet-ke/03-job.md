# Job chạy theo sự kiện (ORC-02)

> Code: `backend/src/crypto_trading/orchestrator/jobs.py`, `storage/job_log.py`. Migration 0009. Ý tưởng từ `gold_trading@72b7dd2` `orchestrator/dispatcher.py`.
> Bộ xử lý đăng ký ở `orchestrator/handlers.py::build_handlers` (backend và `ct-replay` dùng chung). Đang có: `TECHNICAL` ([`05-phan-tich-ky-thuat.md`](05-phan-tich-ky-thuat.md)).

## Cách chạy

- Job = một sự kiện + một bộ xử lý đúng phiên bản. `job_id = sha256(event_id | loại job | phiên bản)[:40]`.
- Không lưu dòng "đang chờ": việc cần chạy được **tính** mỗi nhịp từ nhật ký sự kiện (2 ngày gần nhất) và `job_log`, bằng hàm thuần `plan`. Khởi động lại không có gì để khôi phục.
- Chạy lần lượt, theo thứ tự hệ thống biết sự kiện, trong luồng `ct-events` (nhịp 10 giây, quét sự kiện trước rồi chạy job).
- `latest_only`: mỗi nhóm chỉ chạy cho sự kiện **biết sau cùng** (nạp bù 20 nến → chạy 1 lần). Mặc định mỗi chủ thể là một nhóm; `group` gộp nhiều chủ thể nuôi chung một kết quả (POS-01). Tính theo lúc biết, không theo lúc xảy ra: sàn sửa nến cũ thì vẫn chạy lại.

## Trạng thái (`job_log`, chỉ-thêm)

| `state` | Nghĩa |
| --- | --- |
| `RUNNING` | bắt đầu một lần thử |
| `SUCCEEDED` | xong; **kết quả nằm cùng dòng này** |
| `FAILED` | lần thử hỏng, còn được thử lại |
| `DEAD` | hết lượt hoặc lỗi không thử lại; không chạy nữa |

DB bắt buộc: mỗi lần thử bắt đầu một lần, kết thúc một lần; mỗi job chỉ có một `SUCCEEDED` hoặc `DEAD`.

## Khi hỏng

- Mặc định: hạn 30 giây, tối đa 3 lần, chờ 10 → 20 → 40 giây (trần 5 phút).
- **Quá hạn:** ghi `DEADLINE_EXCEEDED`, bỏ kết quả dù sau đó nó có về. Python không giết được luồng đang treo, nên loại job đó **dừng** tới khi luồng cũ xong; loại khác vẫn chạy.
- **Backend tắt giữa chừng:** lần đó tính là hỏng (`INTERRUPTED`) rồi thử lại. Job cứ làm sập backend thì hết lượt là `DEAD`, không lặp mãi.
- Chỉ ghi tên loại lỗi, không ghi thông điệp.

## Quy tắc cho người viết bộ xử lý

- `run(event, now)` chỉ tính và trả về dict JSON (tối đa 16 KB), **không tự ghi, không gửi lệnh**: nó có thể chạy hơn một lần cho cùng sự kiện. Chỉ **kết quả được lưu** là duy nhất.
- Chỉ đọc dữ liệu đã biết tại `now`.
- Đổi cách tính → đổi `version`; các sự kiện trong 2 ngày gần nhất sẽ chạy lại.

## Giới hạn

- Sự kiện quá 2 ngày mà chưa chạy thì bị bỏ, không có dòng nào báo.
- Job chạy lần lượt: một job treo làm các job khác và việc quét sự kiện chờ tối đa bằng hạn của nó. Cổng chặn mở lệnh không phụ thuộc vòng này.
- Bộ xử lý treo vĩnh viễn thì loại job đó đứng tới khi khởi động lại backend. Trang "Bộ điều phối" hiện "BỊ TREO".
- An toàn khi chỉ có một backend (khóa có mặt DB-04).
