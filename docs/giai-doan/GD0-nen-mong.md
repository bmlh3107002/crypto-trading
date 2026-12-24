# GĐ0 — Nền móng

> Một phần của bản đồ việc theo giai đoạn. Chỉ mục, nguyên tắc và bất biến: [`README.md`](README.md). Trạng thái chung: `PROGRESS.md`. Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md`.
>
> Tham khảo kiến trúc: repo `gold_trading` (bot vàng), commit `72b7dd2` — **chỉ đọc, không sửa**. Mỗi module chép sang phải ghi nguồn (file + commit) trong nhật ký bên dưới.

## Mục tiêu

Dựng khung chạy được và an toàn cho bot giao dịch Binance Futures USDⓈ-M: monorepo, contract, DB TimescaleDB + Alembic, Docker chạy song song bot vàng, CI có TimescaleDB thật, đăng nhập một mật khẩu, bí mật và khóa API Binance, Safety/Mode/kill switch, sao lưu.

**Ngoài phạm vi GĐ0:** nạp dữ liệu giá (GĐ1), mọi endpoint gửi/sửa/hủy lệnh (GĐ9), đòn bẩy và sizing (GĐ5), cảnh báo Telegram (GĐ8, có thể làm sớm nếu người dùng muốn).

## Quyết định đã chốt (2026-12-14)

| Mã | Quyết định | Lý do / ghi chú |
| --- | --- | --- |
| DEC-01 | Thị trường: **Binance Futures USDⓈ-M** ngay từ đầu (không qua Spot), margin **isolated** | Người dùng chọn. Hệ quả: GĐ1 phải có mark price, funding, OI; GĐ5 phải tính giá thanh lý + funding vào rủi ro |
| DEC-02 | Cặp: **BTCUSDT + ETHUSDT** | Người dùng chọn. Hai cặp tương quan cao → Risk giới hạn **tổng rủi ro đang mở** cho cả hai, không chỉ từng cặp (làm ở GĐ5) |
| DEC-03 | Khung chính: **H1** | Phí Futures tính theo % giá trị lệnh; khung lớn hơn → phí + trượt giá chiếm tỉ lệ nhỏ hơn biên độ mỗi lệnh. Chiến lược v1 chốt ở GĐ5 |
| DEC-04 | Đòn bẩy mặc định **x30**, người dùng chỉnh được trên giao diện | Người dùng chọn. **(Sửa bởi DEC-34, 2026-12-23: SL rộng thì tự hạ đòn bẩy của lệnh thay vì từ chối.)** **Luật cứng kèm theo (làm ở GĐ5):** Risk tự tính giá thanh lý theo bậc margin thật của sàn và **từ chối** lệnh nếu giá thanh lý không nằm xa hơn SL một khoảng đệm. Ở x30 isolated, giá ngược ~3 % là bị thanh lý (1/30 ≈ 3,3 %, trừ margin duy trì — con số ước lượng, phải tính bằng dữ liệu sàn) |
| DEC-05 | Rủi ro **2 %/lệnh · lỗ tối đa ngày 5 % · tuần 10 %**, là **luật cứng** | Người dùng chủ động chọn cao hơn bot vàng (0,25–0,5 %/lệnh) vì muốn lợi nhuận cao hơn. Đã báo: 10 lệnh thua liên tiếp ở 2 %/lệnh ≈ mất 18 % vốn. Rủi ro 2 % tính trên **khoảng SL + phí taker + trượt giá + funding** (bài học KN-02 bot vàng). Chạm ngưỡng ngày/tuần → chặn lệnh mới tới kỳ sau, mở lại phải bấm tay |
| DEC-06 | Chạy bằng **Docker trên máy Windows**, **song song bot vàng** | Tách hẳn: tên project compose `crypto-trading`, tiền tố container `ct-`, volume riêng, cổng Dashboard `127.0.0.1:8090` (bot vàng dùng 8080), DB riêng |
| DEC-07 | **Không Keycloak, không tài khoản, không phân quyền** — chỉ một người dùng; web bảo vệ bằng **một mật khẩu** + Tailscale | Người dùng chọn. Thao tác nguy hiểm (bật LIVE, đổi đòn bẩy, mở lại sau HALT) phải **nhập lại mật khẩu**. Kill switch HALT vẫn có lối CLI khi web hỏng |
| DEC-08 | Môi trường Binance **tường minh**, mặc định **TESTNET**; MAINNET khóa mặc định | Base URL cố định trong code theo môi trường, không cho nhập URL tùy ý. LIVE chỉ có thể bật khi môi trường = MAINNET và kiểm khóa đạt |
| DEC-09 | Một khóa API Binance duy nhất (một người dùng) | Khóa **chỉ bật đọc + Futures**, **không bật rút tiền**, **bật giới hạn IP**. Hệ thống tự kiểm lúc khởi động, sai → từ chối chạy chế độ gửi lệnh |
| DEC-10 | Tên gọi: package `crypto_trading`, tiền tố biến môi trường `CT_` | Không đụng biến `GT_` của bot vàng |

| DEC-11 | Khóa API phải **tắt** `enableInternalTransfer` và `permitsUniversalTransfer` (ngoài rút tiền); quyền khác bot không cần (spot/margin, options, portfolio margin) bật thì **cảnh báo** | Quyền tối thiểu: hai quyền chuyển nội bộ cho phép di chuyển tiền mà bot không cần. Claude đề xuất, **người dùng đồng ý 2026-12-15** |

**Chờ chốt (không chặn GĐ0):** ~~chế độ vị thế one-way hay hedge~~ (đã chốt một chiều, DEC-37); repo GitHub và tên repo (cần để bật CI — OPS-05).

## Việc

**Trạng thái:** `[x]` xong (có test, đã kiểm chứng) · `[~]` có một phần · `[ ]` chưa làm · `[!]` chờ người dùng

| Mã | Việc | TT | Vị trí / ghi chú |
| --- | --- | --- | --- |
| DOC-01 | `CLAUDE.md`, `PROGRESS.md`, `docs/giai-doan/README.md`, `docs/ghi-chu-ky-thuat.md` theo mẫu bot vàng | `[x]` | Commit đầu tiên |
| DOC-02 | Ghi nguồn gốc mọi module chép từ bot vàng (file + commit) trong nhật ký GĐ | `[ ]` | Làm cùng từng việc |
| CORE-01 | Contract Pydantic bất biến (`frozen`, `extra=forbid`, datetime có tz → UTC); `model_copy` **luôn kiểm lại** | `[x]` | `backend/src/crypto_trading/contracts/base.py`, `common/time.py` (`UtcDatetime`); 36 test `tests/test_contract_base.py` |
| CORE-02 | Contract → `contracts/openapi.json` → type TS; CI kiểm không lệch | `[x]` | `backend/scripts/export_openapi.py` (`--check`; test `test_openapi_json_in_sync_with_code`), `frontend` `npm run gen:api` → `src/api/schema.d.ts`. App thật tắt `/openapi.json` |
| CORE-03 | Enum chuẩn: `SourceStatus`, `SafetyState`, `TradingMode` (`BACKTEST/PAPER/SHADOW/LIVE`), `BinanceEnv` (`TESTNET/MAINNET`) | `[x]` | `common/enums.py` (+ `MODES_BLOCKED_ON_SAMPLE`); `tests/test_enums.py` |
| CORE-04 | Tiện ích thời gian (UTC, từ chối datetime không tz) / ID | `[x]` | `common/time.py` (`Clock`, `ensure_utc`, mốc mili-giây Binance bằng số nguyên), `common/ids.py`; `tests/test_time_ids.py` |
| DB-01 | PostgreSQL/TimescaleDB (ghim phiên bản) + Alembic; migration chạy tự động khi khởi động | `[x]` | `storage/schema.py`, `backend/migrations/` (0001), TimescaleDB `2.17.2-pg16`; `api/main.py::create_app_from_env` chạy migration tới `head` rồi quy tắc khởi động (test với DB rỗng) |
| DB-02 | Bảng chỉ-thêm `safety_transitions`, `mode_changes`, `audit_log`, `login_events`; trigger DB chặn UPDATE/DELETE | `[x]` | Migration `0001`: trigger chặn UPDATE/DELETE **và TRUNCATE**, CHECK giá trị enum, xích `prev_*_id` UNIQUE `NULLS NOT DISTINCT`; contract `contracts/records.py` |
| DB-03 | Repository + khôi phục khi khởi động: ACTIVE → PAUSED (`STARTUP_REQUIRES_REVIEW`), HALTED giữ, LIVE/SHADOW → PAPER | `[x]` | `storage/repository.py`, `storage/startup.py`: mode khởi động **luôn PAPER**; lịch sử Safety không đọc được → từ chối khởi động |
| DB-04 | Sao lưu tự động mỗi 24 giờ (chờ 5 phút sau khởi động), kiểm SHA-256 + `pg_restore --list`, giữ 14 bản; lệnh khôi phục từ chối file hỏng / backend còn chạy; **diễn tập khôi phục** | `[x]` | `ops/backup/` (service `ct-backup`, image TimescaleDB cùng phiên bản): bản tạm → `pg_restore --list` + phải có bảng `safety_transitions` → `.sha256` → đổi tên; giữ 14 bản (sắp theo **tên**, không theo giờ sửa file); `status.json` cho Dashboard. Khôi phục: tên file chặt (không đường dẫn), SHA-256, `--list`; khôi phục vào **DB tạm** rồi mới đổi tên (DB cũ giữ ở `crypto_trading_truoc_khoi_phuc`); từ chối khi còn kết nối — backend giữ **kết nối có mặt** + khóa advisory (`storage/presence.py`); bật lại worker nền TimescaleDB. **Diễn tập thật** trên máy dev đạt. `tests/test_backup_scripts.py` (chạy image thật), `test_presence.py`, `test_backup_status.py` |
| MOD-01 | Mode Manager: LIVE khóa mặc định; bật LIVE cần **nhập lại mật khẩu** + gõ xác nhận + đủ `LIVE_CHECKLIST` + `BinanceEnv=MAINNET` + kiểm khóa đạt | `[x]` | `modes/manager.py` (`LiveGates` mặc định chặn hết; câu xác nhận `BAT LIVE TIEN THAT`; từ chối ghi audit). Cờ `reauthenticated` do SEC-01 cung cấp; nối API ở SAF-02/DSH-01. | Bỏ luật "người duyệt khác người bật" (DEC-07), thay bằng xác nhận hai bước |
| MOD-02 | Dữ liệu `SAMPLE` chặn SHADOW/LIVE (cả khi khởi động) | `[x]` | `modes/manager.py`: SAMPLE **hoặc không xác định** → chặn; khởi động luôn PAPER (DB-03) |
| SAF-01 | Safety `ACTIVE/PAUSED/HALTED`, ghi DB **trước** khi đổi state, ghi lỗi → state giữ nguyên | `[x]` | `safety/supervisor.py`: trạng thái **đọc DB mỗi lần** (không bản sao bộ nhớ), DB lỗi → không cho lệnh mới |
| SAF-02 | Kill switch trên Dashboard (HALT), có xác nhận + audit; mở lại từ HALTED cần nhập lại mật khẩu | `[x]` | Dashboard: nút HALT + hộp xác nhận (focus nút Hủy), mở lại từ HALTED hỏi mật khẩu. API `api/safety.py`: `GET/POST /api/safety` (HALT / PAUSE / RESUME, mã lý do cố định, audit, 409 khi ghi đồng thời); HALT không cần nhập lại mật khẩu, thoát HALTED cần `/api/auth/reauth`. | Hủy lệnh chờ / đóng vị thế khi HALT làm ở GĐ9 |
| SAF-03 | Lối HALT khẩn bằng CLI trong container (`ct-break-glass halt`): chỉ HALT, không resume/đổi mode; audit `actor=break-glass` | `[x]` | `safety/break_glass.py`: `status`, `halt [--reason]` (lý do làm sạch thành `BREAK_GLASS_*`), thử lại khi ghi đồng thời; test quét AST | Test quét AST như bot vàng |
| SEC-01 | Đăng nhập **một mật khẩu**: lưu **băm** (scrypt) trong `.env`, không lưu mật khẩu thô; cookie phiên `HttpOnly; Secure; SameSite=Strict`, phiên trong bộ nhớ có hạn (idle + tối đa); sai nhiều lần → khóa tạm tăng dần; mọi lần đăng nhập ghi `login_events` | `[x]` | `security/password.py` (scrypt n=2^15, `ct-hash-password`), `config/auth.py`, `auth/sessions.py`, `auth/web.py` (`/api/auth/login|logout|me|reauth`); idle 30 phút, tối đa 8 giờ; sai 5 lần → khóa 1 phút, nhân đôi, trần 1 giờ; nhập lại mật khẩu hiệu lực 5 phút, dùng một lần | Lệnh sinh băm: `ct-hash-password` |
| SEC-02 | Mọi API cần đăng nhập trừ `/api/health`, `/api/auth/*`; test liệt kê đúng route công khai; chặn CSRF (Origin/Host), DNS rebinding | `[x]` | `api/app.py` (khung `create_app`, `/api/health`, `/api/status`), dependency toàn cục; công khai **chỉ** `/api/health` + `/api/auth/login`; Origin kiểm cả khi đăng nhập; `TrustedHostMiddleware` | Từ `auth/web.py` (phần không phụ thuộc Keycloak) |
| SEC-03 | Bí mật chỉ từ biến môi trường; log che theo giá trị + tên tham số (`apiKey`, `secret`, `signature`, `listenKey`, cookie, băm mật khẩu); lỗi gọi Binance chỉ ghi mã ngắn | `[x]` | `ops/logging.py`, `common/secrets.py` (`Secret`), `config/binance.py` (`load_credentials`); test quét file đã commit không có `.env` / giá trị khóa |
| SEC-04 | Kiểm khóa API lúc khởi động (MAINNET): `GET /sapi/v1/account/apiRestrictions` → bắt buộc `enableWithdrawals=false`, `ipRestrict=true`, `enableFutures=true`; sai / không đọc được → **không cho chế độ gửi lệnh**, Safety HALTED, báo rõ trên Dashboard | `[~]` | `security/api_key_check.py` + `ops/key_monitor.py`: chạy ở luồng nền khi backend lên; FAILED / 418 → HALT; UNKNOWN → thử lại 60 s nhân đôi (trần 15 phút); MAINNET thiếu / sai khóa → không khởi động; Dashboard hiện kết quả + lý do dễ hiểu. DEC-11 đã chốt. Còn: thử với khóa MAINNET thật (Gate). | TESTNET: Futures Testnet không có `/sapi` (phải kiểm lại khi làm) → ghi trạng thái "không áp dụng — TESTNET", LIVE vẫn khóa |
| SEC-05 | Môi trường Binance tường minh (DEC-08): base URL REST/WS cố định theo `CT_BINANCE_ENV`; thiếu / giá trị lạ → không khởi động | `[x]` | `config/binance.py`: URL theo tài liệu chính thức (đọc 2026-12-15), bảng URL chỉ đọc; không có mặc định ngầm trong code |
| BNG-01 | Khung `binance_gateway/` (package riêng, `uv.lock` riêng): client REST ký HMAC-SHA256, `recvWindow`, đo lệch giờ với `/fapi/v1/time`, đọc `X-MBX-USED-WEIGHT-*`, 429 → lùi, 418 → dừng hẳn + HALT; **chỉ endpoint đọc** ở GĐ0 | `[x]` | `binance_gateway/src/binance_gateway/` (`signing`, `clock`, `ratelimit`, `client`); chữ ký khớp ví dụ chính thức; 3 đường dẫn GET được phép; backend dùng qua phụ thuộc đường dẫn | Test quét mã nguồn: không có endpoint `order`/`batchOrders`/`leverage`/`marginType`/`listenKey` (mở ở GĐ9, review riêng) |
| BNG-02 | Lệnh `ct-gateway check`: in môi trường, lệch giờ server, weight, `exchangeInfo` có BTCUSDT/ETHUSDT ở trạng thái `TRADING`, kết quả SEC-04 | `[x]` | `ops/gateway_check.py`; mã thoát 0/1/2; **đã chạy thật với TESTNET 2026-12-15: đạt** (lệch 198 ms) | Dùng để kiểm trên máy người dùng |
| OPS-01 | Docker compose: `db` (TimescaleDB) + `backend` + `frontend` (nginx) + `backup`; tên project `crypto-trading`, container `ct-*`, volume riêng; migration tự chạy | `[x]` | `docker-compose.yml`: `ct-db` / `ct-backend` / `ct-backup` / `ct-frontend`, volume `ct_db_data`, thư mục sao lưu `CT_BACKUP_DIR` (backend mount **chỉ đọc**); `backend/Dockerfile` (context = gốc repo, user không phải root), `frontend/Dockerfile` + `nginx.conf`, `ops/backup/Dockerfile`; migration tự chạy. **Đã dựng thật** trên máy dev. |
| OPS-02 | Bản deploy build thẳng từ GitHub (`deploy/`) + hướng dẫn Windows | `[x]` | `deploy/docker-compose.yml` (giống hệt compose gốc trừ `build`: build từ GitHub theo **commit `CT_REF` bắt buộc**, không bao giờ theo đầu nhánh — test kiểm), `deploy/cap-nhat.ps1` (chỉ cài commit **CI xanh**; tạo `.env` TESTNET + mật khẩu DB ngẫu nhiên; sao lưu trước khi cập nhật; mật khẩu Dashboard qua stdin `ct-hash-password --stdin`; tạo thư mục sao lưu trên máy trước khi chạy; quay về bằng `-Ref`), `deploy/README.md` (cài, cập nhật, Tailscale `:8443`, dừng khẩn, sao lưu / khôi phục, bảng tách riêng với bot vàng, checklist Gate). Đã thử: compose build thật từ GitHub theo commit + e2e + sao lưu (Mac); script qua PowerShell 7 (cú pháp, `.env`, chọn commit). **Chưa chạy trên Windows PowerShell 5.1** (Gate) |
| OPS-03 | Dashboard mặc định `127.0.0.1:8090`; máy khác qua **Tailscale Serve** HTTPS; không dùng `0.0.0.0` | `[x]` | Chỉ `127.0.0.1:8090`; DB, backend không mở cổng ra máy host; test chặn `0.0.0.0`. Hướng dẫn Tailscale Serve trong compose. Tailscale thật trên máy Windows: người dùng mở được trên điện thoại (23/12/2026). |
| OPS-04 | `.env.example` đủ biến, thiếu bí mật bắt buộc → compose báo lỗi | `[x]` | `.env.example` ở gốc repo; biến bắt buộc `${VAR:?}` → compose dừng + báo tên biến (`tests/test_compose.py` chạy `docker compose config`). |
| OPS-05 | CI GitHub Actions: backend, gateway, frontend, lệch contract, job `docker` dựng cả hệ thống với **TimescaleDB thật** (đăng nhập, kill switch, sao lưu/khôi phục, log không lộ bí mật) | `[x]` | `.github/workflows/ci.yml`: `backend` (service TimescaleDB 2.17.2, `CT_REQUIRE_PG_TESTS=1`, `CT_TEST_DOCKER=1`, **có test bị bỏ qua → đỏ**, OpenAPI không lệch), `binance_gateway`, `frontend` (type TS không lệch contract), `docker` (`ops/scripts/ci_stack.sh` + `e2e_smoke.py`: build mọi image, e2e qua nginx, break-glass + khởi động lại, sao lưu → khôi phục bị từ chối khi backend chạy → khôi phục đúng, trigger còn, worker nền chạy, quét log tìm bí mật). CI xanh: run 50017943441 |
| OPS-06 | Log JSON một dòng, `correlation_id`, xoay vòng (5 × 10 MB mỗi service) | `[x]` | Log JSON (SEC-03); xoay vòng 5 × 10 MB mỗi service; access log uvicorn tắt hẳn, nginx chỉ ghi `$uri`. `ops/logging.py::CorrelationMiddleware`: id lấy `X-Request-ID` của nginx (kiểm dạng, lạ → tự sinh), gắn vào mọi dòng log trong request + header trả về; log truy cập riêng chỉ method + path (cắt 256 ký tự) + mã + thời gian, không query; không ghi `/api/health`. Nằm ngoài TrustedHost (request bị chặn vẫn có log). `tests/test_access_log.py` |
| OPS-07 | Đồng hồ: lệch máy (NTP, trung vị nhiều nguồn) > 2 s cảnh báo; lệch với server Binance > `CT_MAX_SERVER_SKEW_MS` (đề xuất 1.000 ms) → chặn ký request ghi (dùng ở GĐ9), cảnh báo trên Dashboard | `[x]` | `ops/clock.py::ClockMonitor` (luồng nền 5 phút / 1 phút khi lỗi): máy = trung vị header `Date` ≥ 3 nguồn HTTPS (+0,5 s), lỗi → `UNKNOWN`; Binance = `/fapi/v1/time` trừ nửa khứ hồi, `signing_allowed` chỉ khi `OK`. `CT_MAX_SERVER_SKEW_MS` mặc định 1.000, **chỉ được siết** (100–1.000; sai → không khởi động). `RateGuard` dùng chung với kiểm khóa theo host. Dashboard: thẻ Đồng hồ. `tests/test_clock_monitor.py` |
| OPS-08 | Theo dõi ổ đĩa: > 85 % cảnh báo; DB không ghi được → báo lỗi rõ, không mất dữ liệu đã ghi | `[x]` | `ops/disk.py`: ổ của container backend (trên Docker Desktop là ổ ảo chứa cả volume DB); > 85 % `WARN`, đọc lỗi / số vô lý → `UNKNOWN`. Lỗi DB (`SQLAlchemyError`) → **503** "thao tác CHƯA có hiệu lực" (không 500 chung chung), log chỉ loại lỗi; Dashboard báo rõ. Thử đĩa đầy thật trên TimescaleDB (trigger `disk_full` 53100): HALT trả 503, lịch sử cũ nguyên vẹn, hết đầy → ghi tiếp bình thường. `tests/test_disk_db_errors.py` |
| DSH-01 | Frontend khung: theme CutlotDesk, i18n tiếng Việt, trang Đăng nhập, Tổng quan (Safety, Mode, kill switch, môi trường Binance, kết quả kiểm khóa, đồng hồ, sao lưu); banner **TESTNET** / **Dữ liệu mẫu** luôn hiện | `[x]` | `frontend/`: Đăng nhập, Tổng quan (Safety, lệnh mới, Mode, kiểm khóa, nguồn giá, banner TESTNET/MAINNET + "chưa có dữ liệu giá", điều khiển an toàn, lịch sử Safety), responsive; **đã chạy thật trên trình duyệt**. Thẻ Đồng hồ + Ổ đĩa (OPS-07/08) + Sao lưu (DB-04) |

## Bảng case

| Mã | Tình huống | Hành vi bắt buộc (mặc định an toàn) | TT |
| --- | --- | --- | --- |
| 0-C01 | Backend khởi động lại khi đang ACTIVE | Về PAUSED, ghi `STARTUP_REQUIRES_REVIEW` | `[x]` `tests/test_startup.py` (SQLite + TimescaleDB) |
| 0-C02 | Khởi động lại khi đang LIVE / SHADOW (kể cả lưu dạng chuỗi) | Về PAPER, ghi audit | `[x]` `tests/test_startup.py` (LIVE, SHADOW, BACKTEST, chuỗi lạ, dòng không đọc được) |
| 0-C03 | UPDATE/DELETE trực tiếp vào bảng chỉ-thêm | DB chặn (trigger), test trên TimescaleDB thật | `[x]` `tests/test_db_postgres.py` (UPDATE, DELETE, TRUNCATE, TRUNCATE CASCADE × 4 bảng) |
| 0-C04 | Mất volume DB / ổ hỏng | Khôi phục bản gần nhất theo hướng dẫn; khởi động sau khôi phục về PAUSED | `[x]` Diễn tập: sao lưu → đổi trạng thái → khôi phục → khởi động: lịch sử về đúng bản sao lưu, ACTIVE → PAUSED, mode PAPER, worker nền TimescaleDB chạy lại: `tests/test_backup_scripts.py`; diễn tập thật trên Docker máy dev. Hướng dẫn: `docs/ghi-chu-ky-thuat.md` mục "Sao lưu và khôi phục". Còn: diễn tập trên máy Windows (Gate) |
| 0-C05 | Ổ đĩa đầy | Cảnh báo ở 85 %; khi đầy báo lỗi rõ, không mất dữ liệu đã ghi | `[x]` OPS-08 (ổ Docker + ổ chứa bản sao lưu) + 0-C34 |
| 0-C06 | `.env` thiếu bí mật bắt buộc / sai cú pháp / `CT_BINANCE_ENV` lạ | Không khởi động, báo lỗi rõ (không in giá trị bí mật) | `[x]` Backend: `tests/test_config_binance.py`, `tests/test_auth.py`, `tests/test_app_startup.py` (MAINNET thiếu / sai khóa). Compose: `tests/test_compose.py`. Dựng thật: MAINNET không khóa → backend không lên, log chỉ nêu tên biến. |
| 0-C07 | Gọi API không đăng nhập | 401 cho mọi route trừ danh sách công khai (test liệt kê) | `[x]` `tests/test_auth.py::test_every_non_public_route_requires_session` |
| 0-C08 | Sai mật khẩu nhiều lần | Khóa tạm tăng dần, ghi `login_events`; đúng mật khẩu trong lúc khóa vẫn bị từ chối | `[x]` `tests/test_auth.py` (khóa, nhân đôi, không kiểm mật khẩu khi khóa, đăng nhập đúng đặt lại) |
| 0-C09 | Request từ web khác (CSRF), Origin lạ, DNS rebinding | Từ chối + audit | `[x]` `tests/test_auth.py` (thiếu Origin, Origin lạ / giả tiền tố / http, `null`; Host lạ → 400) |
| 0-C10 | Phiên hết hạn (idle / tối đa) | 401, đăng nhập lại | `[x]` `tests/test_auth.py` (+ đăng xuất, cookie giả, chống cố định phiên) |
| 0-C11 | Mật khẩu, băm mật khẩu, API key/secret, chữ ký, cookie xuất hiện trong log | Không bao giờ — test quét log sau luồng đầy đủ; thử đột biến tắt che → test phải đỏ | `[x]` Bộ che + luồng log giả lập (`tests/test_logging_secrets.py`) + luồng ký request Binance thật qua log JSON (`tests/test_key_monitor.py::test_key_never_in_logs`); log `httpx` (có URL ký) và access log uvicorn tắt hẳn. Log thật của mọi container, kể cả `ct-canh-app`: `ops/scripts/scan_logs.py` chạy trong CI (`ci_stack.sh` bước 5), `tests/test_scan_logs.py`; tắt bộ che trong app thật thì CI đỏ (2026-12-23). |
| 0-C12 | Khóa API MAINNET **có quyền rút tiền** | Từ chối chế độ gửi lệnh, Safety HALTED, báo rõ "khóa có quyền rút — tắt quyền rút trên Binance" | `[x]` `tests/test_api_key_check.py` + `tests/test_key_monitor.py` (chạy khi app lên → HALT `API_KEY_UNSAFE`; `/api/status` trả lý do) + Dashboard hiện "Khóa có quyền RÚT TIỀN — tắt trên Binance". Thử khóa thật: Gate. |
| 0-C13 | Khóa MAINNET **không giới hạn IP** | Như 0-C12 | `[x]` Như 0-C12 (`IPRESTRICT_OFF`). |
| 0-C14 | Không đọc được quyền khóa (timeout, 401, 5xx, JSON lạ) | Coi như **không đạt** (không đoán), không cho gửi lệnh, thử lại có backoff | `[x]` UNKNOWN không đạt, không HALT; thử lại 60 s → 120 → 240 → 480 → 900 s (trần); lỗi bất ngờ → UNKNOWN `CHECK_ERROR` (không bao giờ đạt): `tests/test_key_monitor.py`. |
| 0-C15 | Khóa thiếu quyền Futures | Báo rõ, không cho gửi lệnh | `[x]` `ENABLEFUTURES_OFF` → FAILED: `tests/test_api_key_check.py` |
| 0-C16 | Trộn môi trường (khóa testnet với MAINNET hoặc ngược lại → `-2015`/401) | Báo "khóa không khớp môi trường", không cho gửi lệnh | `[~]` URL testnet/mainnet không trùng host: `tests/test_config_binance.py`. Còn: xử lý `-2015`/401 thật (BNG-01, SEC-04) |
| 0-C17 | Đồng hồ máy lệch (NTP) | > 2 s cảnh báo; không đo được → cảnh báo, không âm thầm coi là OK | `[x]` Trung vị ≥ 3 nguồn (một nguồn sai không kéo được), mẫu chậm > 5 s / giờ máy nhảy lùi bị bỏ, < 3 nguồn → `UNKNOWN`; Dashboard: "LỆCH GIỜ > 2 giây" / "Không đo được": `tests/test_clock_monitor.py`, `OverviewPage.test.tsx` |
| 0-C18 | Lệch giờ với server Binance vượt ngưỡng / không đo được | Cờ "không ký request ghi" bật; Dashboard báo | `[x]` Gateway: không ký khi chưa đo / lệch > ngưỡng / khứ hồi > 2 s / số đo > 10 phút. Backend đo định kỳ; lỗi mạng / 429 / 418 → xóa số đo cũ, `signing_allowed = False`; số đo quá 10 phút → `STALE` kể cả khi luồng nền chết; Dashboard: "Ký request gửi Binance: Đang chặn". Đã đo thật testnet: lệch 287 ms, khứ hồi 383 ms |
| 0-C19 | Binance trả 429 khi kiểm lúc khởi động | Lùi theo `Retry-After`, không dồn request | `[x]` Lùi `Retry-After` hoặc 60 s nhân đôi (trần 15 phút); request sau 429 không được gửi; gần 80 % weight → không gửi |
| 0-C20 | Binance trả **418** (IP bị cấm) | Dừng hẳn mọi request, Safety HALTED, báo rõ thời hạn cấm | `[x]` Gateway cấm vĩnh viễn trong tiến trình; backend nối `on_ban` → HALT `IP_BANNED` ngay lúc nhận 418 (cả ở bước đo giờ, cả ở luồng đồng hồ): `tests/test_key_monitor.py`, `tests/test_clock_monitor.py`. Trang Tổng quan hiện giờ hết cấm, hoặc nói không biết: `test_gateway.py::test_ban_end_is_read_or_unknown`, `test_clock_monitor.py::test_status_shows_ban_end`, `OverviewPage.test.tsx`. |
| 0-C21 | Chọn SHADOW/LIVE khi dữ liệu `SAMPLE` | Từ chối | `[x]` `tests/test_modes.py` (SAMPLE, lỗi, `None`, chuỗi) |
| 0-C22 | Bật LIVE: thiếu checklist, không nhập lại mật khẩu, nhập sai, `BinanceEnv=TESTNET`, kiểm khóa chưa đạt | Từ chối, audit lý do | `[~]` Logic + audit: `tests/test_modes.py` (13 kiểu từ chối). Còn: mật khẩu thật (SEC-01) + API |
| 0-C23 | Web/đăng nhập hỏng khi cần dừng khẩn | `ct-break-glass halt` vẫn HALT được; backend nhận trong vài giây | `[x]` `tests/test_kill_switch.py`: app đang ACTIVE thấy HALTED **ngay** request kế tiếp (Safety đọc DB) |
| 0-C24 | Mở lại từ HALTED không nhập lại mật khẩu | Từ chối; Safety không bao giờ tự sang ACTIVE | `[x]` API + mật khẩu thật: `tests/test_kill_switch.py` (thiếu reauth, reauth đã dùng, reauth quá hạn, body tự khai `reauthenticated` → 422) |
| 0-C25 | Khôi phục từ file sao lưu hỏng, hoặc khi backend còn chạy | Từ chối, không đụng DB | `[x]` Lật một byte, thiếu / sai `.sha256`, file cụt (SHA khớp), cụt đuôi qua được `--list` (lỗi giữa lúc khôi phục vào DB tạm → DB hiện tại nguyên, DB tạm được dọn), tên lạ, `../`, không có bản nào, backend đang chạy: `tests/test_backup_scripts.py` |
| 0-C26 | Chạy song song bot vàng: trùng cổng / tên container / volume / tên project | Không thể: test tĩnh kiểm compose không dùng `8080`, tiền tố `gt-`, volume hay biến `GT_` của bot vàng | `[x]` `tests/test_compose.py`: project / container / volume tiền tố `ct`, không chuỗi `gt-` / `GT_` / `gold` / `keycloak`, không cổng 8080 / 5432, chỉ frontend mở cổng. |
| 0-C27 | Mã nguồn `binance_gateway` chứa endpoint gửi lệnh trong GĐ0 | Test quét mã nguồn đỏ | `[x]` Quét chuỗi literal (trừ docstring) + quét lời gọi HTTP khác GET + tự kiểm bộ quét |
| 0-C29 | Hai tiến trình cùng ghi chuyển Safety / Mode nối vào cùng một sự kiện | Đúng một bên ghi được, bên kia `StaleStateError` (khóa advisory + UNIQUE xích); bỏ qua repository ghi SQL trực tiếp cũng không tạo nhánh được | `[x]` `tests/test_db_postgres.py` (8 luồng đồng thời, ghi thẳng SQL) |
| 0-C30 | Lịch sử Safety trong DB không đọc được (dòng sai định dạng) | **Từ chối khởi động** (`StartupError`) — không biết có đang HALTED hay không | `[x]` `tests/test_startup.py` |
| 0-C31 | Tiến trình khác (CLI break-glass) ghi HALT thẳng vào DB khi backend đang ACTIVE | Backend thấy ngay ở lần kiểm kế tiếp (đọc DB mỗi lần), không cần đồng bộ; resume sau đó vẫn cần nhập lại mật khẩu | `[x]` `tests/test_safety.py` |
| 0-C32 | DB không đọc được / lịch sử Safety hỏng khi đang chạy | `allows_new_orders()` = `False` | `[x]` `tests/test_safety.py` |
| 0-C33 | Một handler log lỗi (đĩa đầy, stream đóng) | Không in message / args gốc ra stderr (Python mặc định có in → đi vòng bộ che): `logging.raiseExceptions = False` | `[x]` `tests/test_logging_secrets.py` |
| 0-C34 | Đĩa đầy / DB không ghi được khi bấm HALT (hoặc thao tác ghi khác) | Báo rõ "CHƯA có hiệu lực" (503), không giả là đã HALT; dữ liệu đã ghi trước đó còn nguyên; hết lỗi → ghi tiếp bình thường | `[x]` `tests/test_disk_db_errors.py` (SQLite + TimescaleDB thật với lỗi `disk_full`), `OverviewPage.test.tsx` |
| 0-C35 | 418 ở một client (đồng hồ hoặc kiểm khóa) trong khi client khác cùng host vẫn chạy | Mọi client cùng host **ngừng gửi** ngay (gửi tiếp khi bị cấm làm Binance kéo dài lệnh cấm); HALT | `[x]` `RateGuard` dùng chung theo host: `tests/test_clock_monitor.py` |
| 0-C36 | Backend đang chạy nhưng pool kết nối đang trống (vd. ngay sau khi DB khởi động lại) khi chạy lệnh khôi phục | Vẫn bị phát hiện → từ chối; chỉ một backend chạy trên một DB | `[x]` Kết nối "có mặt" + khóa advisory, nối lại qua `/api/health`: `tests/test_presence.py`, `test_app_startup.py` |
| 0-C37 | Sau khôi phục, worker nền TimescaleDB của DB không tự chạy lại | Script bật lại; test kiểm scheduler chạy | `[x]` `tests/test_backup_scripts.py` (gặp khi diễn tập thật) |
| 0-C28 | Migration hỏng trên TimescaleDB (lỗi chỉ thấy ở DB thật) | CI job `docker` đỏ → sửa trước khi làm tiếp | `[x]` Test trên TimescaleDB thật (migration khớp `schema.py`, downgrade → upgrade) chạy trong CI job `backend` với DB bắt buộc; job `docker` chạy migration thật lúc backend khởi động |

## Gate GĐ0

1. Mọi việc ở bảng trên `[x]` (trừ việc người dùng chủ động hoãn), mọi case 0-C01..C28 có test.
2. `uv run pytest` + `uv run ruff check .` sạch ở `backend/` và `binance_gateway/`; `npm run build` + test frontend đạt; **CI xanh** gồm job `docker` với TimescaleDB thật.
3. Trên máy Windows của người dùng: chạy **song song bot vàng** mà bot vàng không bị ảnh hưởng (bot vàng vẫn mở được ở 8080, dữ liệu không đổi); đăng nhập bằng mật khẩu qua HTTPS Tailscale trên máy tính và điện thoại; diễn tập kill switch trên web + `ct-break-glass`; diễn tập khôi phục DB; `ct-gateway check` với khóa **Testnet** đạt.
4. Người dùng xác nhận đóng GĐ0.

## Việc tiếp theo của GĐ0

Thứ tự đề xuất: CORE-01..04 → DB-01..03 → SAF-01, MOD-01..02 → SEC-03, SEC-05 → BNG-01..02 + SEC-04 → SEC-01..02 → SAF-02..03 → OPS-01, 04, 06..08 → DB-04 → DSH-01 → OPS-05 (khi có repo GitHub) → OPS-02..03 → kiểm trên máy.

Kế hoạch chi tiết + checklist: `docs/ke-hoach/GD0-ke-hoach.md` (viết khi bắt đầu code).

## Nhật ký

### 2026-12-14 — Khởi động dự án

- Đọc bot vàng (commit `72b7dd2`, chỉ đọc): `CLAUDE.md`, `PROGRESS.md`, `docs/giai-doan/README.md`, đặc tả 01–12, `docs/ghi-chu-ky-thuat.md`, `docs/danh-gia/danh-gia-GD0-GD4.md`, lướt code backend theo khối.
- Lập bảng phân loại Dùng lại / Viết lại / Bỏ (ghi ở `docs/ghi-chu-ky-thuat.md` mục "Nguồn gốc từ bot vàng"); người dùng duyệt.
- Kiểm trong code bot vàng: **chưa có cảnh báo Telegram** (KN-17 chưa làm); Risk Engine / Ledger chỉ là khung (ledger trong bộ nhớ, `contract_size=100` gõ cứng); Strategy, Position, Performance rỗng; Execution chỉ có FSM. Hai lỗi phải tránh khi chép: F-02 (Risk không thấy lệnh cấm làn nhanh) và KN-02 (rủi ro chỉ tính khoảng SL).
- Người dùng chốt DEC-01..07; DEC-08..10 là quy ước an toàn đi kèm.
- Tạo repo, nhánh `develop`, DOC-01.

### 2026-12-15 — CORE-01: lớp gốc `Contract`

- **Nguồn:** `gold_trading@72b7dd2` `backend/src/gold_trading/contracts/base.py` + bản vá `model_copy` ở `contracts/market_view.py` đưa lên lớp gốc (KN-21 / F-10); `common/time.py` (chỉ kiểu `UtcDatetime`).
- Dựng khung `backend/` (uv, Python 3.12, Pydantic 2.14.4, ruff). Máy dev chưa có `uv` → cài qua Homebrew.
- Thêm so với bot vàng: `allow_inf_nan=False` (NaN/±Inf không bao giờ là giá hợp lệ), `validate_default=True`, `revalidate_instances="always"`, cấm `model_construct`.
- **Soát bằng kịch bản riêng** (thử mọi đường tạo contract sai): tìm ra `BaseModel.copy(update=...)` — API cũ của Pydantic v1 vẫn còn ở v2 — **lách được kiểm tra** → cấm hẳn, thêm test. `__replace__`, pickle, `model_validate(dict)` an toàn.
- **Thử đột biến** (gỡ từng lớp bảo vệ: `model_copy`, `model_construct`, `copy`, NaN, `forbid`, `revalidate_instances`, `validate_default`): ban đầu gỡ `revalidate_instances` mà test vẫn xanh vì test chỉ dùng luật chéo trường (Pydantic vẫn chạy lại validator `after`) → thêm test sai ở mức một trường; sau đó **mọi đột biến đều làm test đỏ**.
- **Giới hạn còn lại:** `object.__setattr__` vẫn sửa được instance tại chỗ (Python không chặn được); instance bị sửa sẽ bị từ chối ở lần `model_copy` / `model_validate` / lồng vào contract khác. Code dự án không được dùng cách này.
- Chuỗi số (Binance trả giá dạng chuỗi) → `Decimal` giữ chính xác; quy ước dùng `Decimal` hay `float` cho giá/tiền chốt khi làm contract nến (GĐ1).
- Kết quả: `uv run pytest` 36 passed; `uv run ruff check .` sạch.

### 2026-12-15 — CORE-03, CORE-04: enum, thời gian, ID

- **Nguồn:** `gold_trading@72b7dd2` `backend/src/gold_trading/common/enums.py` (chỉ `SourceStatus`, `SafetyState`, `TradingMode`; enum khác thêm ở giai đoạn dùng tới), `common/time.py` (`utcnow`), `common/ids.py` (`new_id`).
- Thêm mới: `BinanceEnv` (DEC-08), `MODES_BLOCKED_ON_SAMPLE`; `@unique` cho mọi enum; test khóa **đúng tập giá trị** (thêm/bớt trạng thái an toàn phải sửa cả test). Pydantic từ chối giá trị "gần đúng" (`"live"`, `" LIVE"`, `"mainnet"`).
- Thời gian: `Clock` (tiêm được cho test), `ensure_utc`, `from_epoch_ms` / `to_epoch_ms` / `floor_epoch_ms` cho mốc mili-giây Binance — hoàn toàn bằng số nguyên; `from_epoch_ms` chỉ nhận `int` không âm (từ chối `bool`, `float`, chuỗi); `to_epoch_ms` từ chối phần dưới mili-giây (không làm tròn âm thầm). Giá trị tham chiếu (1499040000000 = 2017-07-03, 1577836800000, 1704067200000) kiểm chéo bằng `calendar.timegm`.
- `new_id`: kiểm tiền tố (chữ thường/số, 1–16 ký tự). ID tất định (`jobKey`, `newClientOrderId`) **không** dùng hàm này — làm ở giai đoạn dùng tới.
- **Soát bằng kịch bản riêng:** (1) docstring ban đầu nói "float làm tròn sai" — thử 200.000 mốc thật thì float **chưa lệch lần nào** → sửa lời cho đúng (dùng số nguyên vì có bảo đảm, không phải vì đã thấy float sai); (2) mốc vượt năm 9999 ném `OverflowError` thay vì `ValueError` rõ → sửa + test; (3) Pydantic nhận `b"LIVE"` cho enum (bytes → str, đúng giá trị) — không nguy hiểm, giữ nguyên.
- **Thử đột biến** 8 kiểm tra (kiểu int, âm, dưới mili-giây, đổi sang float, trước epoch, tz, tiền tố, overflow): mọi đột biến đều làm test đỏ.
- Kết quả: `uv run pytest` 108 passed; ruff sạch.

### 2026-12-15 — DB-01 (một phần), DB-02, DB-03

- **Nguồn:** `gold_trading@72b7dd2` `storage/schema.py`, `migrations/versions/0001_initial.py`, `migrations/env.py`, `alembic.ini`, `storage/repository.py` (`SqlRepository`, `append_safety(expected_last=)`, khóa advisory, `restore_safety_state`, `restore_mode`), `accounts/runtime.py` (`_build`), `contracts/safety.py`. Bỏ tài khoản / người dùng / MT5 / `approver` (DEC-07).
- Thêm so với bot vàng (mỗi cái có test):
  - Trigger chặn cả **TRUNCATE** (bot vàng chỉ chặn UPDATE/DELETE).
  - **CHECK** giá trị enum ở DB (`ck_*`) — giá trị như `"RUNNING"`, `"TURBO"` không ghi được, kể cả bằng SQL trực tiếp.
  - **Xích sự kiện** `prev_transition_id` / `prev_change_id` UNIQUE `NULLS NOT DISTINCT`: mỗi sự kiện chỉ một sự kiện nối tiếp, chỉ một sự kiện đầu tiên → không tạo được nhánh kể cả khi bỏ qua repository. Thay cho `expected_last` của bot vàng (cùng mục đích, nay DB bảo đảm).
  - Repository kiểm `from_*` = trạng thái hiện tại; contract từ chối chuyển "không đổi" và chuỗi có ký tự điều khiển (chống chèn dòng giả vào log).
  - Khởi động: mode **luôn PAPER** (bot vàng giữ SHADOW); lịch sử Safety không đọc được → `StartupError` (case mới 0-C30).
  - Payload audit ghi dạng JSON thuần (datetime/Decimal → chuỗi) để đọc lại giống hệt.
- Test chạy trên **TimescaleDB thật** (container `ct-test-db`, `timescale/timescaledb:2.17.2-pg16`, cổng `127.0.0.1:55432`): mỗi test một DB mới tạo từ DB mẫu đã migrate. Lỗi gặp khi dựng: DB mẫu bị phiên khác giữ → `env.py` dùng `NullPool` + `dispose`, DB mẫu `ALLOW_CONNECTIONS false`.
- **Soát:** hai test "dữ liệu hỏng" ban đầu cố ghi enum lạ vào SQLite — thất bại vì SQLite cũng thực thi CHECK (tốt) → đổi sang hỏng thật có thể xảy ra (trường sai định dạng mà DB không kiểm) + test riêng DB từ chối enum lạ.
- **Thử đột biến** (10 đột biến, chạy cả test TimescaleDB): bỏ trigger TRUNCATE / UPDATE-DELETE, bỏ `NULLS NOT DISTINCT`, bỏ CHECK, bỏ kiểm xích safety / mode, ACTIVE giữ nguyên, SHADOW giữ nguyên, lỗi lịch sử coi như trống → **đều đỏ**. Bỏ riêng khóa advisory → vẫn xanh (đúng thiết kế: UNIQUE xích vẫn chặn); bỏ cả khóa lẫn UNIQUE → test 8 luồng đồng thời đỏ 2/3 lần (test dựa thời điểm, không bắt mọi lần — giới hạn đã biết).
- Lần đầu chạy đột biến bị sai: `ruff` lỗi làm `export CT_TEST_DATABASE_URL` không chạy → test Postgres bị bỏ qua, kết quả không tính; chạy lại đúng ở trên. Bài học: CI phải đặt `CT_REQUIRE_PG_TESTS=1` để thiếu DB là đỏ, không bỏ qua.
- Kết quả: `uv run pytest` **228 passed** (có TimescaleDB); không có DB → 180 passed, 48 skipped. Ruff sạch.

### 2026-12-15 — SAF-01, MOD-01, MOD-02

- **Nguồn:** `gold_trading@72b7dd2` `safety/supervisor.py`, `modes/manager.py`.
- Safety: **DB là nguồn sự thật duy nhất** — `state` / `allows_new_orders()` đọc DB mỗi lần thay vì giữ bản sao trong bộ nhớ + đồng bộ 2 giây như bot vàng → HALT từ tiến trình khác có hiệu lực ngay (case mới 0-C31); đọc lỗi / lịch sử hỏng → không cho lệnh mới (0-C32). Thoát HALTED cần `reauthenticated is True` (chỉ đúng `True`, không nhận giá trị "truthy"); lần bị từ chối ghi audit.
- Mode: bỏ "người duyệt thứ hai" (DEC-07). Bật LIVE cần đủ: `live_unlocked`, `BinanceEnv.MAINNET`, khóa API đạt (SEC-04), dữ liệu không SAMPLE, nhập lại mật khẩu, gõ đúng `BAT LIVE TIEN THAT`, đủ `LIVE_CHECKLIST` (thay `guardian_ea_tested` bằng `exchange_stop_loss_tested`). `LiveGates` mặc định **chặn tất cả**; hàm kiểm lỗi / trả giá trị không phải `bool` → hướng chặn. `BACKTEST` không chuyển tới được. Mọi lần từ chối ghi audit; audit lỗi không biến từ chối thành chấp nhận.
- **Thử 17 đột biến** (allows_new_orders khi lỗi, reauth, pause hạ HALTED, đọc bộ nhớ thay DB, chặn SAMPLE, SAMPLE lỗi, khóa LIVE, MAINNET, khóa API lỗi, nhận truthy, câu xác nhận, checklist truthy, BACKTEST, audit): **đều đỏ**.
- **Giới hạn đã biết:** `allows_new_orders()` là kiểm tại một thời điểm; giữa lúc kiểm và lúc gửi lệnh Safety có thể đổi → Execution (GĐ9) phải kiểm lại ngay trước gửi và dựa vào SL trên sàn.
- Kết quả: `uv run pytest` **325 passed** (có TimescaleDB), ruff sạch.

### 2026-12-15 — SEC-03, SEC-05

- **Nguồn:** `gold_trading@72b7dd2` `ops/logging.py` (`redact`, `register_secret`, `JsonFormatter`, `configure_logging`), `ingestion/api_keys.py` (`ApiKey` → `Secret`, `error_code_for_*`). Bỏ mẫu Keycloak / OIDC / token MT5; bỏ `code`/`state` khỏi tên tham số bí mật (`state=ACTIVE` ở đây là Safety). Chưa chép `CorrelationMiddleware` (làm cùng khung API — OPS-06).
- Thêm mẫu Binance: header `X-MBX-APIKEY`, `signature` / `apiKey` / `listenKey` / `secret`, listenKey trong đường dẫn `/ws/`, cookie `__Host-ct_session`, chuỗi băm `scrypt$…`. Che cả trường `extra` và stack. Có test "không che nhầm": `state=ACTIVE`, tham số thị trường, checksum SHA-256, tên stream `btcusdt@kline_1h`.
- `Secret`: in / f-string / JSON / pickle / deepcopy đều không lộ; tạo là tự đăng ký với bộ che. Khóa Binance sai định dạng (dán thừa dấu nháy / khoảng trắng) vẫn được đăng ký che trước khi báo lỗi; thông điệp lỗi chỉ nêu tên biến.
- SEC-05: `CT_BINANCE_ENV` bắt buộc, đúng `TESTNET`/`MAINNET`; **không có mặc định trong code** (TESTNET mặc định sẽ nằm ở `.env.example`). URL cố định, bảng chỉ đọc (`MappingProxyType`), module không đọc biến môi trường nào khác.
- **URL lấy từ tài liệu chính thức developers.binance.com (đọc 2026-12-15)**: MAINNET REST `https://fapi.binance.com`, WS `wss://fstream.binance.com`, SAPI `https://api.binance.com`; TESTNET REST `https://demo-fapi.binance.com`, WS `wss://demo-fstream.binance.com`. Trang kiểm quyền khóa (`/sapi/v1/account/apiRestrictions`) **không nói gì về testnet** → TESTNET coi là không có. **Chưa thống nhất:** trang WebSocket Market Streams liệt kê thêm `wss://stream.binancefuture.com` (không ghi môi trường) và đường dẫn `/public/ws/...` → kiểm lại khi làm WebSocket ở GĐ1.
- **Soát tìm ra lỗ thật:** khi một handler log lỗi (đĩa đầy...), Python mặc định (`logging.raiseExceptions = True`) in **message và args gốc** ra stderr qua `Handler.handleError` — đi vòng qua bộ che → khóa lộ. Sửa: `configure_logging` đặt `raiseExceptions = False`; test với handler hỏng; đột biến bật lại → test đỏ (case mới 0-C33).
- **Thử 14 đột biến** (giá trị đã đăng ký, X-MBX-APIKEY, signature, listenKey /ws/, scrypt, extra, exc, Secret tự đăng ký, pickle, env chữ thường, thiếu env → TESTNET, khóa sai định dạng không che, bảng URL sửa được, testnet trỏ mainnet): **đều đỏ**.
- Kết quả: `uv run pytest` **395 passed** (có TimescaleDB), ruff sạch.

### 2026-12-15 — BNG-01, BNG-02, SEC-04 (một phần)

- **Nguồn:** `gold_trading@72b7dd2` chỉ tham khảo cách làm của `mt5_gateway` (package riêng, chỉ đọc, test quét mã nguồn tìm hàm giao dịch); code Binance viết mới.
- **Kiểm từ nguồn chính thức (developers.binance.com, 2026-12-15):** ví dụ ký HMAC (secret `2b5e…b4d9`, chữ ký `3c66…af9`) — test so khớp; `signature` đặt cuối, khóa ở header `X-MBX-APIKEY`; mã -1021 / -1022 / -2015; 418 cấm "from 2 minutes to 3 days"; tài liệu **không** nói về `Retry-After`. Phần tài liệu không nêu rõ (`/fapi/v1/time`, cấu trúc `exchangeInfo`, weight) → **gọi thử endpoint công khai** testnet + mainnet, lưu mẫu BTCUSDT/ETHUSDT vào `binance_gateway/tests/fixtures/`.
- **Phát hiện từ dữ liệu thật:** testnet ≠ mainnet — BTCUSDT `stepSize` 0.0001 (testnet) vs 0.001 (mainnet), `MAX_NUM_ORDERS` 10000 vs 200, giới hạn weight 6000 vs 2400, `marketTakeBound`, `liquidationFee` khác → **bộ lọc / giới hạn luôn đọc từ sàn đang dùng**, không chép từ testnet sang mainnet (GĐ5, GĐ9). `serverTime` trong `exchangeInfo` là giá trị cũ (đệm) → không dùng để đo giờ.
- Gateway: chỉ GET, 3 đường dẫn; giới hạn weight chưa biết → 1200 (thấp hơn cả hai môi trường); ≥ 80 % → không gửi; 429 → lùi; 418 → cấm cả tiến trình + `on_ban`; không theo redirect; base URL phải https; lỗi chỉ mã ngắn (`__cause__` bị cắt để không mang URL có chữ ký). Đồng hồ: lệch = `serverTime − điểm giữa khứ hồi`; không ký khi chưa đo / lệch > 1 s / khứ hồi > 2 s / số đo > 10 phút; một lần đo hỏng xóa số đo cũ.
- SEC-04: thêm bắt buộc tắt hai quyền chuyển nội bộ (**DEC-11, chờ người dùng xác nhận**); trường thiếu / sai kiểu không bao giờ đạt; 418 → FAILED → HALT `IP_BANNED`; không đọc được → UNKNOWN (không HALT). TESTNET: NOT_APPLICABLE.
- `ct-gateway check` **chạy thật với TESTNET**: lệch giờ 198 ms (khứ hồi 373 ms), weight 2/6000, BTCUSDT + ETHUSDT `TRADING`/`PERPETUAL` → mã thoát 0. MAINNET thiếu khóa → mã 2, không gọi mạng.
- **Thử 21 đột biến** (kiểu bool, quyền chuyển nội bộ, giới hạn IP, 418, HALT khi UNKNOWN, TESTNET → OK, thiếu trường → OK, MAINNET không cần khóa, exit code, lệch giờ, symbol, 418/429 gateway, reset phút, giới hạn mặc định, điểm giữa, số đo cũ, kiểm lệch, redirect, https, vị trí chữ ký): **đều đỏ**. Bộ quét "chỉ đọc": thêm `/fapi/v1/order` hoặc đổi sang `.post` → đỏ.
- **Chưa làm:** gọi kiểm khóa + nối `on_ban` → HALT lúc backend khởi động (OPS-01); hiện trên Dashboard (DSH-01); thử với khóa MAINNET thật (Gate); lỗi -1021 khi đang chạy nên đo lại giờ (ghi cho GĐ1/GĐ9).
- Kết quả: backend **448 passed** (có TimescaleDB), gateway **54 passed**, ruff sạch cả hai.

### 2026-12-15 — DEC-11 chốt

- Người dùng đồng ý DEC-11: khóa API bắt buộc tắt `enableInternalTransfer` và `permitsUniversalTransfer`; code SEC-04 giữ nguyên (đã áp dụng).

### 2026-12-15 — SEC-01, SEC-02

- **Nguồn:** `gold_trading@72b7dd2` `auth/sessions.py` (id ngẫu nhiên trong cookie, bộ nhớ lưu băm SHA-256, hết hạn idle + tối đa), `auth/web.py` (`PUBLIC_PATHS`, `check_origin`, dependency toàn cục, cookie `__Host-`), `auth/config.py` (kiểm `PUBLIC_URL`), `api/app.py` (`TrustedHostMiddleware`). Bỏ Keycloak / OIDC / vai trò (DEC-07).
- Mật khẩu: scrypt (thư viện chuẩn) n = 2^15, r = 8, p = 1, muối 16 byte (~0,06 s / lần); chuỗi băm sai định dạng / tham số yếu → không khởi động; kiểm thời gian hằng; lệnh `ct-hash-password` hỏi 2 lần, không in mật khẩu. Test so với `hashlib.scrypt` gọi độc lập.
- Khác bot vàng: Origin kiểm **cả khi đăng nhập** (chống login CSRF); trong lúc khóa tạm **không kiểm** mật khẩu (không thành "máy thử mật khẩu"); đăng nhập hủy phiên cũ trong cookie (chống cố định phiên); `/api/auth/reauth` cho thao tác nguy hiểm (5 phút, một lần, sai cũng tính vào khóa tạm). Khóa tạm tính **toàn cục** (một người dùng) — chấp nhận rủi ro người trong mạng Tailscale làm khóa tạm chủ tài khoản.
- **Thử 20 đột biến** (route công khai thêm, bỏ / nới kiểm Origin, login không kiểm Origin, kiểm mật khẩu khi khóa, không hủy phiên cũ, cookie không HttpOnly / SameSite=lax, không ghi login_events, reauth nhiều lần, bỏ hết hạn idle / tối đa, khóa không nhân đôi, không đặt lại bộ đếm, so sánh luôn đúng, n yếu, http mọi host, bỏ TrustedHost): lần đầu **"đăng nhập đúng không đặt lại bộ đếm" còn sống** → thêm test; sau đó **đều đỏ**.
- Giới hạn / ghi chú: lỗi 422 của FastAPI trả lại giá trị đã gửi **cho chính người gửi** (không ghi log, không lộ cho bên thứ ba); Starlette cảnh báo `TestClient` nên dùng gói `httpx2` — chưa kiểm được gói này nên **chưa cài**, chỉ là cảnh báo lỗi thời. Nối `require_reauth` vào bật LIVE / mở HALTED ở SAF-02.
- Kết quả: backend **522 passed** (có TimescaleDB), gateway 54 passed, ruff sạch.

### 2026-12-15 — SAF-02 (API), SAF-03

- **Nguồn:** `gold_trading@72b7dd2` `safety/break_glass.py`, `api/accounts.py` (`POST .../safety`). Bỏ tài khoản.
- API: `GET/POST /api/safety`; hành động `HALT` / `PAUSE` / `RESUME`, mã lý do **cố định** theo hành động (`KILL_SWITCH`, `USER_PAUSE`, `USER_RESUME`), body không nhận trường lạ (không tự khai `reauthenticated`, không tự đặt lý do). HALT không cần nhập lại mật khẩu; chỉ tiêu thụ lần nhập lại khi thật sự thoát HALTED. Ghi đồng thời → 409.
- CLI: `ct-break-glass status|halt [--reason]`; lý do gõ tự do được làm sạch thành `BREAK_GLASS_<CHỮ_HOA_SỐ>` (chống chèn dòng giả); ghi qua `SafetySupervisor` (xích sự kiện), thử lại tối đa 5 lần khi ghi đồng thời; lỗi DB chỉ in loại lỗi (không in URL / thông điệp). Test quét AST: không `resume`, `pause`, `set_mode`, `ACTIVE`, `LIVE`, `ModeManager`, `append_mode`.
- Khác bot vàng: HALT từ CLI có hiệu lực **ngay** request kế tiếp (bot vàng chờ đồng bộ ~2 giây) nhờ SAF-01 đọc DB mỗi lần.
- **Thử 10 đột biến** (RESUME luôn coi như đã reauth, tiêu thụ reauth khi không HALTED, body nhận trường lạ, không audit, 409 → 200, CLI không thử lại, CLI in thông điệp gốc, lý do không làm sạch, HALT lần hai ghi thêm): **đều đỏ** (một đột biến viết sai cú pháp lần đầu → viết lại rồi chạy).
- Kết quả: backend **574 passed** (có TimescaleDB), ruff sạch.

### 2026-12-15 — DSH-01 (một phần), CORE-02, DB-01 xong, SAF-02 xong

- Người dùng chọn làm giao diện **trước** OPS (vẫn trong GĐ0).
- **Nguồn:** `gold_trading@72b7dd2` `frontend/` — chép `styles/*.css`, `components/ui/{Badge,Button,Card,Dialog,Field,StateView,InfoTip}`, `lib/{format,connection}`, `hooks/{usePolling,useTheme}`, `i18n/index.ts`, `tsconfig`, `eslint`, `vitest`; viết mới `App`, `api/client`, `useAuth`, `Sidebar`, `Header`, `Logo`, `LoginPage` (ô mật khẩu thay cho Keycloak), `OverviewPage`, `i18n/vi.ts`. Bỏ biểu đồ (`lightweight-charts` thêm ở GĐ1), Admin, Account, MT5.
- Backend: `/api/status` thêm `binance_env`, `api_key_check` (`NOT_RUN` tới khi nối OPS-01), `market_data` (`NONE` — không bao giờ giả là có giá); `api/main.py::create_app_from_env` (đọc cấu hình → log JSON → migration → quy tắc khởi động); `scripts/export_openapi.py` (+ `--check`).
- **Chạy thật** (backend `uvicorn` + Vite dev, DB `ct_dev` trên container `ct-test-db`, mật khẩu tạm sinh ngẫu nhiên, file `backend/.env.dev.local` git bỏ qua): sai mật khẩu → "Sai mật khẩu."; đăng nhập; Tổng quan hiện đúng TESTNET / chưa có dữ liệu giá / PAUSED / Paper; Mở lại → HALT (hộp xác nhận) → Mở lại hỏi mật khẩu → ACTIVE; lịch sử ghi đủ 3 bước; khổ điện thoại hiển thị tốt; tải lại trang giữ phiên.
- **Lỗi tìm ra khi chạy thật:** chuỗi băm `scrypt$…$…` bị shell cắt vì `$` là biến — **file `.env` của Docker Compose cũng nội suy `$`** → người dùng dán vào `.env` sẽ hỏng âm thầm. Sửa: định dạng `scrypt:n:r:p:muối:băm` (chỉ chữ, số, `+/=:`), test "dán vào .env an toàn", định dạng `$` cũ bị từ chối; bộ che log đổi theo.
- **Ghi cho OPS-06:** access log mặc định của uvicorn ghi cả query string → phải thay bằng middleware riêng không ghi query (như bot vàng) khi làm log.
- Test: frontend **38** (client, đăng nhập, Tổng quan: xác nhận HALT, reauth trước RESUME, sai mật khẩu không gửi RESUME, 409); 5 đột biến frontend đều đỏ. Backend **583 passed** (có TimescaleDB). eslint, ruff sạch; `npm run build` đạt.
- Không dùng được nút "xem trước" của app (macOS chặn chạy script trong Documents) → chạy server bằng shell. Chạy dev: xem `docs/ghi-chu-ky-thuat.md` mục "Chạy dev".

### 2026-12-16 — OPS-01 (một phần), OPS-03 (một phần), OPS-04, OPS-06 (một phần); SEC-04 nối khởi động

- **Nguồn:** `gold_trading@72b7dd2` `docker-compose.yml` (x-logging, healthcheck, depends_on), `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf` (log không query, cùng origin). Bỏ Keycloak + DB Keycloak; DB **không** mở cổng ra máy host (bot vàng mở `5432`); mật khẩu DB **bắt buộc** (bot vàng có mặc định); container đặt tên `ct-*`.
- `ops/key_monitor.py`: kiểm quyền khóa ở luồng nền khi app lên (`lifespan`). Không chặn khởi động — an toàn vì GĐ0 chưa có lệnh và Safety không bao giờ ACTIVE sau khởi động (DB-03). `/api/status` thêm `api_key_reasons`, `api_key_warnings`, trạng thái `RUNNING`; Dashboard dịch mã lý do sang câu dễ hiểu (mã lạ hiện nguyên văn).
- MAINNET: thiếu / sai khóa → **không khởi động** (trước khi đụng DB).
- **Soát tìm ra 2 chỗ thật:**
  1. `httpx` log INFO cả URL đã ký (`signature=...`). Bộ che đã che (log JSON chỉ thấy `signature=***`), nhưng thêm lớp hai: hạ `httpx` / `httpcore` xuống WARNING.
  2. Dựng Docker thật: `--no-access-log` của uvicorn **không có tác dụng** vì `configure_logging` (chạy sau uvicorn) đặt lại `propagate = True` → access log (có query) vẫn ra. Sửa: chặn hẳn logger `uvicorn.access`; test + đột biến.
- **Vòng lặp hướng dẫn:** compose đòi `CT_DASHBOARD_PASSWORD_HASH` trước mọi lệnh, nên không dùng `docker compose run ... ct-hash-password` được → hướng dẫn `docker build` + `docker run --rm -it ... ct-hash-password`.
- **Dựng thật trên máy dev (Docker 29.0.1):** 3 container healthy; `/api/health` 200, `/api/status` chưa đăng nhập 401, Host lạ 400; đăng nhập qua `http://localhost:8090` (cookie `__Host-` Secure chạy trên localhost); `ct-break-glass halt` trong container → khởi động lại / `down` + `up` vẫn HALTED (volume giữ dữ liệu), Dashboard hiện đúng; `CT_BINANCE_ENV=MAINNET` không khóa → backend không lên, log nêu tên biến; image backend / frontend không chứa `.env` hay test; backend chạy user `app` (uid 10001).
- **Đột biến:** 18/18 bị bắt (bỏ enforce, lỗi → OK, không thử lại, backoff phẳng, bỏ `on_ban`, ký khi chưa đo giờ, MAINNET không cần khóa, monitor không chạy, status bỏ lý do, bật lại access log / log httpx, compose có mật khẩu mặc định / `CT_BINANCE_ENV` mặc định MAINNET / mở `0.0.0.0` / mở cổng DB, `.dockerignore` cho `.env` vào image, entrypoint bỏ `--no-access-log`, nginx ghi query). Lần đầu 2 đột biến sống (status bỏ lý do; `.dockerignore` — test so chuỗi con nên `**/.env.*` che mất `**/.env`) → siết test.
- **Giới hạn:** phiên đăng nhập nằm trong bộ nhớ → khởi động lại backend phải đăng nhập lại (chấp nhận, an toàn hơn). `on_ban` hiện trùng với đường FAILED → HALT của kiểm khóa; giữ vì các client GĐ1 sẽ dùng chung. Chưa thử trên máy Windows + Tailscale (Gate).
- Kết quả: backend 619 passed (TimescaleDB thật), gateway 54, frontend 40 + build, ruff sạch.

### 2026-12-17 — OPS-06, OPS-07, OPS-08 xong; DSH-01 thêm thẻ Đồng hồ + Ổ đĩa

- **Nguồn:** `gold_trading@72b7dd2` `ops/logging.py` (`CorrelationMiddleware`), `ops/clock.py` (`measure_offset`: trung vị ≥ 3 nguồn `Date`, +0,5 s), `ops/storage_health.py` (`disk`). Khác: cắt đường dẫn dài trong log, không trùng header `X-Request-ID`; bỏ trạng thái `BLOCKED` (> 30 s ngừng nhận nến — GĐ1 quyết khi làm ingest); thêm đo lệch với server Binance; ổ đĩa có `UNKNOWN` tường minh.
- **Quyết định nhỏ (ghi lý do):** `CT_MAX_SERVER_SKEW_MS` **chỉ được siết** (100–1.000 ms, mặc định 1.000): nới ngưỡng lệch giờ làm sai point-in-time và tăng rủi ro lỗi -1021 ở GĐ9; giá trị sai → không khởi động.
- **Sửa thiết kế:** trước đây kiểm khóa tạo `RateGuard` mới mỗi lần chạy. Khi có thêm luồng đồng hồ gọi cùng host, một 418 ở luồng này sẽ không chặn luồng kia → vẫn gửi request khi đang bị cấm (Binance kéo dài lệnh cấm khi vi phạm lặp lại). Giờ backend tạo **một guard mỗi host** và dùng chung (`api/main.py::build_monitors`, case mới 0-C35). Guard tách theo host vì weight của `fapi` và `api` (sapi) tính riêng.
- Đọc số đo Binance **một lần** rồi tự tính trạng thái (không gọi `ServerClock.status()` từ luồng request: hàm đó đọc `sample` hai lần, luồng nền có thể thay giữa chừng).
- Lỗi DB bất kỳ → 503 "CHƯA có hiệu lực" thay vì 500 chung chung; Dashboard có thông báo riêng (`unavailable`). Thử đĩa đầy thật trên TimescaleDB (case mới 0-C34).
- **Dựng thật trên máy dev:** đồng hồ máy lệch −0,09 s (5 nguồn); lệch với Binance testnet 287 ms, khứ hồi 383 ms → ký được; ổ Docker 13,2 %. Log truy cập backend có `correlation_id` **trùng** `request_id` của nginx; query `?listenKey=...` gửi kèm không xuất hiện ở log nào.
- **Đột biến:** backend 34/34 bị bắt, frontend 6/6. Lần đầu 3 đột biến backend sống (không reset correlation id — TestClient chạy mỗi request trong context riêng nên không thấy; đồng hồ dùng guard riêng; đồng hồ không chạy khi app lên) và 1 ở frontend (ổ "không rõ" tô xanh như "ổn") → thêm test.
- **Giới hạn:** ổ đĩa đo được là ổ của container (trên Docker Desktop chứa cả volume DB), không phải ổ C: của Windows; Postgres không cho đọc dung lượng trống mà không cần quyền thêm. Đồng hồ máy dùng header `Date` (sai số ~±1 s) — đủ để cảnh báo, không đủ để thay số đo Binance. Đo đồng hồ gửi HEAD tới 5 trang lớn (Google, Cloudflare, Microsoft, Apple, Amazon) mỗi 5 phút.
- Kết quả: backend 696 passed (TimescaleDB thật), gateway 54, frontend 47 + build, ruff sạch.

### 2026-12-17 — DB-04 xong; OPS-01, DSH-01 xong

- **Nguồn:** `gold_trading@72b7dd2` `ops/backup/` (`Dockerfile`, `common.sh`, `backup.sh`, `restore.sh`), `ops/storage_health.py` (`backup_info`). Bỏ DB Keycloak.
- **Khác bot vàng (sửa điểm yếu):**
  1. Khôi phục vào **DB tạm** rồi đổi tên; bot vàng `DROP DATABASE` trước rồi mới `pg_restore` → lỗi giữa chừng là mất DB. DB cũ giữ ở `crypto_trading_truoc_khoi_phuc` (bản khôi phục sau thay bản trước).
  2. Bot vàng chỉ đếm kết nối để biết backend còn chạy; pool có thể trống (sau khi DB khởi động lại) → khôi phục chạy dưới chân backend, backend dùng trạng thái Safety / Mode cũ mà không qua quy tắc khởi động. Thêm **kết nối có mặt** + khóa advisory (`storage/presence.py`): backend giữ suốt thời gian chạy, nối lại qua `/api/health`; bonus: backend thứ hai trên cùng DB không khởi động (case mới 0-C36).
  3. `CT_BACKUP_KEEP=0` ở bot vàng sẽ xóa sạch mọi bản → kiểm số trong khoảng 1–365.
  4. Sắp bản sao lưu theo **tên** (giờ UTC trong tên) thay vì giờ sửa file — chép / đồng bộ OneDrive làm đổi giờ sửa.
  5. Tên file khi khôi phục kiểm chặt (không đường dẫn); bản sao lưu phải có bảng `safety_transitions` (chặn nhầm DB).
- **Tìm ra khi chạy thật:**
  1. Image TimescaleDB là **Alpine (BusyBox)**: `find -printf` không có → danh sách bản sao lưu luôn rỗng (xoay vòng không bao giờ xóa, `restore latest` báo không có bản). Sửa bằng vòng lặp bash; test chạy image thật bắt được.
  2. Sau khôi phục, worker nền TimescaleDB của DB **không tự chạy lại** (bot vàng có cảnh báo này nhưng chưa xử lý). GĐ0 chưa có tác vụ nền nên chưa hại; từ GĐ1 sẽ có. Script bật lại bằng `_timescaledb_functions.start_background_workers()`; test + đột biến (case mới 0-C37).
  3. Test "đĩa đầy" của OPS-08 yếu: `pause` lúc chuẩn bị là NOOP (trạng thái đầu đã PAUSED) nên "lịch sử cũ" rỗng và assertion `after[1:] == before` luôn đúng. Sửa: tạo lịch sử 2 sự kiện thật, so `after[:-1] == before`.
- `pg_dump` in cảnh báo "circular foreign-key constraints" cho bảng nội bộ TimescaleDB (`hypertable`, `chunk`, `continuous_agg`): cảnh báo đã biết của TimescaleDB, khôi phục đã kiểm chạy đúng.
- **Diễn tập thật (Docker máy dev):** sao lưu (Safety HALTED) → mở lại thành ACTIVE → `restore latest` khi backend chạy: **từ chối** ("Còn 2 kết nối") → `docker compose stop backend` → khôi phục → `up -d`: Safety HALTED như bản sao lưu, DB cũ giữ lại, worker nền chạy; Dashboard hiện "Đã sao lưu" + ổ chứa bản sao lưu.
- **Đột biến:** script + backend 24/24 (lần đầu 2 sống: bỏ `pg_restore --list` và không dọn DB tạm — chưa có file nào qua `--list` mà lỗi khi khôi phục → thêm ca cắt đuôi 3 %), bật lại worker 1/1, frontend 4/4.
- **Giới hạn:** bản sao lưu mặc định ở `./backups` **cùng ổ** với DB (bài học bot vàng KN-16) → `.env.example` khuyên đặt `CT_BACKUP_DIR` ra ổ khác / thư mục đồng bộ đám mây; chưa có cảnh báo ra ngoài khi sao lưu lỗi (GĐ8). Test chạy image cần `CT_TEST_DOCKER=1` (bật trong CI ở OPS-05). Chưa diễn tập trên máy Windows (Gate).
- Kết quả: backend 750 passed (TimescaleDB thật + Docker), 603 passed / 147 skipped khi không có DB; gateway 54; frontend 48 + build; ruff sạch.

### 2026-12-17 — OPS-05 xong (CI)

- **Nguồn:** `gold_trading@72b7dd2` `.github/workflows/ci.yml`, `ops/scripts/ci_stack.sh`. Bỏ Keycloak / MT5 / nến mẫu / e2e phân quyền; e2e viết mới (`ops/scripts/e2e_smoke.py`, chỉ thư viện chuẩn, mật khẩu qua biến môi trường, tự quản cookie `__Host-` Secure vì thư viện chuẩn không gửi lại qua http).
- **Khác bot vàng:** test backend trong CI chạy với TimescaleDB thật **bắt buộc** (bot vàng job backend chỉ SQLite) và **có test nào bị bỏ qua là đỏ** (bài học DB-01: thiếu DB lặng lẽ skip); chạy cả test image sao lưu thật (`CT_TEST_DOCKER=1`).
- `ci_stack.sh`: bí mật ngẫu nhiên mỗi lần; kiểm khôi phục khi backend chạy **bị từ chối** và không đổi DB; so số dòng 3 bảng chỉ-thêm trước / sau khôi phục; trigger chỉ-thêm còn; worker nền TimescaleDB chạy; quét log (mật khẩu DB, mật khẩu Dashboard, chuỗi băm, cookie phiên). Chạy tay được (cần gỡ container `ct-*` trước vì tên cố định).
- Chạy thử trên máy dev: đạt trong 34 giây. CI: run 50017943441 xanh (~2 phút 10 giây, 4 job song song).
- **Giới hạn:** runner GitHub ở Mỹ — gọi Binance có thể bị chặn theo vùng; e2e không phụ thuộc Binance (đồng hồ Binance chỉ in ra, không kiểm).

### 2026-12-17 — OPS-02 xong (deploy Windows)

- **Nguồn:** `gold_trading@72b7dd2` `deploy/README.md`, `deploy/docker-compose.yml` (build từ GitHub). Bỏ Keycloak / MT5 / CSV / nhiều người dùng.
- **Khác bot vàng:** bot vàng build theo **đầu nhánh** (`#${GT_BRANCH:-develop}`) → commit vừa push (CI chưa xong / đỏ) cũng lên máy thật. Ở đây build theo **commit cố định** `CT_REF` (bắt buộc, không mặc định); `cap-nhat.ps1` chỉ chọn commit mà workflow CI báo `success`, tải `docker-compose.yml` của đúng commit đó, sao lưu trước khi cập nhật, in lệnh quay về.
- `ct-hash-password --stdin`: script băm mật khẩu trong container, mật khẩu qua stdin (không qua tham số dòng lệnh / biến môi trường); test cả mật khẩu có dấu, CRLF, quá ngắn, không phải UTF-8.
- **Tìm ra khi thử thật:** nếu thư mục sao lưu (`CT_BACKUP_DIR`) **chưa có** trên máy, Docker Desktop tạo nó **trong máy ảo Docker** → bản sao lưu báo "xong" nhưng không nằm trong thư mục người dùng thấy. Script tạo thư mục trước khi chạy compose (test kiểm thứ tự); hướng dẫn + Gate yêu cầu mở thư mục xem có file `.dump`.
- PowerShell 5.1 (bản có sẵn trên Windows): file `.ps1` lưu UTF-8 **có BOM** + CRLF (`.gitattributes`: `*.ps1 -text`), `.env` ghi **không BOM** bằng .NET (không `Set-Content` / `Out-File`), lệnh `docker` có chuyển hướng stderr đi qua hàm riêng (5.1 + `ErrorActionPreference=Stop` dừng nhầm), `$OutputEncoding` UTF-8 khi đưa mật khẩu vào stdin.
- **Đã thử:** compose của `deploy/` build thật từ GitHub theo commit `8b585d6` (CI xanh), dựng với project riêng → e2e đạt + sao lưu đạt; script qua PowerShell 7 (container chính thức của Microsoft): cú pháp, đọc / ghi `.env`, chọn commit CI xanh qua API thật, SHA không có CI xanh → không chọn, tải file theo commit, chữ tiếng Việt.
- **Giới hạn:** chưa chạy trên Windows PowerShell 5.1 và Docker Desktop Windows thật — các điểm riêng của 5.1 ở trên mới kiểm bằng đọc code + test tĩnh; thuộc Gate (checklist ở `deploy/README.md` mục 9). Tailscale Serve cổng `8443` song song cổng 443 của bot vàng: chưa thử thật.
- Kết quả: backend 763 passed (TimescaleDB thật + Docker), ruff sạch.

### 2026-12-23 — OPS-02: sửa lỗi không cài được trên Windows

- **Người dùng gặp khi cài lần đầu:** `LỖI: Không băm được mật khẩu.` Lệnh băm chạy đúng, nhưng `cap-nhat.ps1` chỉ nhận chữ, số, `_`, `-`, trong khi chuỗi băm là base64 thường (`+`, `/`, luôn có `=`). **Mọi lần cài mới đều hỏng**, có từ bản đầu 2026-12-17.
- **Vì sao lọt:** test chỉ soát chữ trong script; lần thử bằng PowerShell 7 hôm 17/12 không có bước mật khẩu. Nay test lấy đúng biểu thức trong script đối chiếu với chuỗi băm thật.
- **Sửa thêm:** `ct-hash-password --stdin` bỏ BOM ở đầu. PowerShell 5.1 có thể chèn BOM; để lọt thì băm vẫn "thành công" nhưng không bao giờ đăng nhập được.
- **Đã thử:** chạy cả script trong container PowerShell 7 với lệnh `docker` giả: bản cũ ra đúng lỗi của người dùng, bản mới chạy tới "XONG", `.env` đúng. Trả lại từng lỗi cũ thì test đỏ.
- **Người dùng cài lại cùng tối 23/12: được**, trên máy Windows thật. Tailscale Serve cổng 8443: người dùng báo mở được trên điện thoại.
- Diễn tập trên máy này: mục "Diễn tập Gate trên máy Windows" ngay dưới.
- **Bổ sung hướng dẫn mục 4:** app chỉ nhận đúng một địa chỉ (`CT_PUBLIC_URL`), nên đổi sang địa chỉ Tailscale rồi thì `http://localhost:8090` không đăng nhập hay bấm HALT được nữa.

### 2026-12-23 — Diễn tập Gate trên máy Windows

Theo `deploy/README.md` mục 9. "Có số liệu" là đọc từ kết quả lệnh người dùng gửi, giờ Việt Nam.

| Mục | Kết quả |
| --- | --- |
| 1. Cài, đăng nhập | Đạt (người dùng báo) sau khi sửa `cap-nhat.ps1` |
| 2. Bot vàng không bị ảnh hưởng | **Chưa kiểm được:** người dùng tắt bot vàng từ trước khi cài. Kiểm khi bật lại |
| 3. Tailscale, điện thoại | Đạt (người dùng báo); địa chỉ HTTPS của bot vàng chưa kiểm |
| 4. HALT / mở lại trên web | Đạt, có số liệu (24/12, đọc lịch sử Safety trên trang): 20:14:36 bấm HALT trên web (`PAUSED → HALTED`, `KILL_SWITCH`), 20:15:18 mở lại (`HALTED → ACTIVE`) |
| 5. `ct-break-glass` | Đạt, có số liệu: 21:50:59 `PAUSED → HALTED` |
| 6. Khởi động lại máy | Đạt, có số liệu: Windows lên 22:03:25, 5 container tự chạy, Safety vẫn HALTED |
| 7. Sao lưu, khôi phục | Đạt, có số liệu: DB cũ được giữ ở `crypto_trading_truoc_khoi_phuc`; backend đang chạy thì bị từ chối (22:19:54, "Còn 6 kết nối") |
| 8. `ct-gateway check` TESTNET | Đạt, có số liệu: lệch 84 ms, BTCUSDT và ETHUSDT `TRADING` |
| 9. Khóa MAINNET thật | Chưa làm (SEC-04) |

- **Gặp thật:** sau khi khởi động lại, đồng hồ Windows nhanh hơn Binance 1.205 ms, quá mức 1.000 ms (`SKEW_TOO_HIGH`). Bấm *Sync now* thì còn 84 ms. Đã thêm bước này vào `deploy/README.md` mục 1. Windows thưa đồng bộ giờ nên **có thể lệch lại**; theo dõi qua tin "ĐỒNG HỒ MÁY SAI GIỜ".
- **Người dùng chọn** để bản sao lưu ở `C:\crypto-trading\backups`, cùng ổ với DB: hỏng ổ C thì mất cả hai. Xét lại trước khi có dữ liệu không tải lại được (lệnh thật, GĐ9).
- **Còn lại để đóng Gate:** mục 2, 9; các case một phần 0-C16 (khóa thật), 0-C22 (chưa có API bật LIVE); người dùng xác nhận. (0-C11 và 0-C20 xong cùng tối, xem ngay dưới.)

### 2026-12-23 — 0-C11, 0-C20 xong

**0-C11, quét log container.** CI đã có bước quét từ 17/12, nhưng hở:

- `.env` của CI không có token Telegram, chat ID, khóa Binance, địa chỉ healthchecks.io, nên có lộ cũng không thấy. Nay điền giá trị **giả, ngẫu nhiên**, đúng dạng thật.
- Không chạy `ct-canh-app`. Nay chạy và quét cả nó.
- Log rỗng vẫn báo sạch. Nay log rỗng hoặc danh sách bí mật hỏng → đỏ.
- Bộ quét (`ops/scripts/scan_logs.py`) tìm nguyên văn, dạng trong URL, dạng trong JSON, 16 ký tự đầu / cuối của bí mật dài, và dạng chung (cookie, scrypt, token Telegram, chữ ký). Chỉ in tên bí mật + số dòng. CI cấy thử từng bí mật vào log thật, phải bị phát hiện.
- **Thử trong app thật:** tắt `redact` và mở log `httpx` → đỏ: token Telegram trong log `ct-backend`, địa chỉ healthchecks.io trong log `ct-canh-app`.
- **Mỗi lần CI chạy** có vài yêu cầu tới Telegram và healthchecks.io bằng giá trị giả (bị từ chối): đó là đường dễ lộ nhất, vì bí mật nằm trong URL.
- **Giới hạn:** CI ở TESTNET nên không ký request nào; phần đó vẫn do `test_key_never_in_logs` kiểm.

**0-C20, thời hạn cấm IP.** `GET /api/status` có thêm `ip_ban`; trang Tổng quan có ô đỏ.

- **Nguồn** (tài liệu Binance, đọc 2026-12-23): câu báo lỗi -1003 "IP banned until %s" (Futures, **không nói đơn vị**); header `Retry-After` tính bằng giây (chỉ tài liệu Spot nói); cấm từ 2 phút đến 3 ngày.
- **Cách đọc:** chỉ nhận số 13 chữ số mà hiểu là mili giây thì rơi vào 3 ngày tới. Có cả hai nguồn thì lấy giờ muộn hơn. Không đọc được, hoặc còn một máy chủ chưa rõ giờ → ghi "không cho biết", không đoán.
- **Chỉ để hiện:** qua giờ đó bot vẫn không tự gửi lại, vẫn HALTED; người dùng khởi động lại app rồi mở lại.
- Câu báo lỗi có thể chứa địa chỉ IP: không giữ lại, không ghi log (có test).
- **Giới hạn:** chưa gặp 418 thật (không cố tình gây ra). 418 lúc bắt tay WebSocket không đọc giờ → "không cho biết". Khởi động lại app thì mất giờ hết cấm, chỉ còn lý do `IP_BANNED` trong lịch sử an toàn. Tin Telegram chưa có giờ này.

**Kiểm tra:** đột biến 29/29 bị bắt (lần đầu lọt 2, đã thêm test). Chạy `ci_stack.sh` thật trên máy Mac: đạt.
