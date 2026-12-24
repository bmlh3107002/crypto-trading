# Ghi chú kỹ thuật — Crypto Trading

> **Chỉ đọc mục liên quan tới phần đang sửa.** Cập nhật khi đổi kiến trúc, quy ước hoặc thêm thành phần.

## Trạng thái theo thành phần

Chú thích: ✅ xong khung có test · 🟡 có một phần · ⬜ chưa làm

| Thành phần | Trạng thái | Vị trí | Ghi chú |
| --- | --- | --- | --- |
| Data contract gốc | ✅ | `backend/src/crypto_trading/contracts/base.py` | CORE-01: `frozen`, `extra=forbid`, không NaN/Inf, kiểm mặc định, kiểm lại instance; `model_copy` kiểm lại; cấm `model_construct` và `copy` |
| Lưu trữ vận hành | ✅ | `storage/schema.py`, `storage/repository.py`, `storage/startup.py`, `backend/migrations/` | DB-01..03: 4 bảng chỉ-thêm (trigger UPDATE/DELETE/TRUNCATE, CHECK enum, xích `prev_*_id`), khởi động: ACTIVE→PAUSED, HALTED giữ, mode luôn PAPER |
| Safety / Mode | ✅ | `safety/supervisor.py`, `modes/manager.py` | SAF-01, MOD-01..02: đọc DB mỗi lần; LIVE cần `LiveGates` (mặc định chặn) + mật khẩu + câu xác nhận + checklist |
| Bí mật / log / môi trường Binance | ✅ | `ops/logging.py`, `common/secrets.py`, `config/binance.py` | SEC-03, SEC-05: che log theo giá trị + mẫu Binance; `Secret`; URL cố định theo `CT_BINANCE_ENV` |
| Binance gateway (chỉ đọc) + kiểm khóa | ✅ | `binance_gateway/`, `security/api_key_check.py`, `ops/gateway_check.py` | BNG-01/02, SEC-04: ký HMAC, đồng hồ server, weight/429/418, 3 GET; `ct-gateway check` |
| Gửi lệnh (chỉ sàn demo) | 🟡 | `binance_orders/`, `ops/order_try.py`, `config/demo_trade.py` | EXE-01/02, thiết kế `thiet-ke/28`. Khóa riêng `CT_DEMO_TRADE_*`. App chưa dùng, chỉ `ct-order thu`. Sàn giả có trạng thái, chỉnh theo sàn thật: `tests/demo_exchange.py` |
| Giữ một lệnh an toàn | 🟡 | `execution/`, `storage/execution.py`, `contracts/execution.py` | EXE-03, thiết kế `thiet-ke/29`. App chưa dùng. Bàn thử giết chương trình ở từng điểm: `tests/keeper_rig.py` |
| Đăng nhập + khung API | ✅ | `security/password.py`, `config/auth.py`, `auth/`, `api/app.py` | SEC-01/02: một mật khẩu (scrypt), phiên bộ nhớ, khóa tạm, reauth một lần; mọi route cần đăng nhập trừ `/api/health`, `/api/auth/login` |
| Kill switch | ✅ | `api/safety.py`, `safety/break_glass.py` | SAF-02 (API), SAF-03: HALT không cần reauth; thoát HALTED cần reauth; `ct-break-glass` chỉ HALT |
| Frontend | 🟡 | `frontend/` | DSH-01: Đăng nhập, Tổng quan, kill switch; theme CutlotDesk; type TS sinh từ `contracts/openapi.json` |
| Sổ rủi ro + cổng duyệt | ✅ | `risk/budget.py`, `risk/approval.py`, `orchestrator/approver.py`, `storage/risk_ledger.py`, `storage/decisions.py`, `strategy/registry.py` | LED-01/02, RSK-04, thiết kế `thiet-ke/17`, `18`. Duyệt + giữ chỗ trong một transaction; hiện từ chối mọi đề xuất |
| Tính lệnh tự đánh | ✅ | `risk/check.py`, `api/trade_check.py`, `components/money/TradeCheck.tsx` | MAN-01/02, thiết kế `thiet-ke/23`. Không lưu, không gửi lệnh, tách khỏi cổng duyệt. Mã lý do mới phải thêm chữ ở `vi.ts` (test quét `openapi.json` và `check.py`). Đối chiếu: `tests/check_oracle.py` |
| Xem tài khoản người dùng | 🟡 | `account/`, `config/account.py`, `api/account.py`, `ops/account_check.py`, `AccountPage.tsx` | MAN-03. Thiết kế `thiet-ke/24`. Khóa riêng `CT_ACCOUNT_*`, không phụ thuộc `CT_BINANCE_ENV`. Chỉ GET. Mã lỗi, kiểu lệnh, ghi chú mới phải thêm chữ ở `vi.ts` (test quét `openapi.json`). Sàn giả dùng chung: `tests/account_exchange.py`. Thử khóa: `ct-account check` |
| Sổ lãi lỗ của tài khoản | 🟡 | `account/income.py`, `account/ledger.py`, `account/books.py`, `storage/account_income.py`, `components/money/LossLimits.tsx` | MAN-05, thiết kế `thiet-ke/26`. Số tính từ bộ nhớ, DB chỉ để cất cho bước 5. `số dư − tổng dòng` không đổi, lệch thì `unexplained`. Không trộn với `risk/budget.py` (sổ phần tự động). Loại dòng mới của sàn: thêm vào `TRADING` hoặc `MOVES`. Test đổi số dư phải dùng `Exchange.pay()` |
| Nhìn lại lệnh tự đánh | 🟡 | `account/trades.py`, `account/fills.py`, `account/entries.py`, `account/review.py`, `storage/account_trades.py`, `notify/my_day.py`, `components/money/ClosedTrades.tsx` | MAN-06, thiết kế `thiet-ke/27`. Số tính từ DB mỗi lần xem, không lưu kết quả. `group()` tự kiểm từng lần đóng bằng lãi lỗ sàn tính, lệch thì lệnh không vào thống kê. Luật mới xét lúc vào: thêm mã ở `entries.py` + chữ `review.rule` / `review.unknown` ở `vi.ts` (test quét file nguồn). `allAlgoOrders` trả mới trước, `userTrades` trả cũ trước. Đối chiếu: `tests/trades_oracle.py` |
| Canh lệnh đang mở | 🟡 | `notify/held.py`, `notify/incident.py`, `risk/open_risk.py` | MAN-04, thiết kế `thiet-ke/25`. Đọc `AccountFeed.view()`, trả `Seen` cho `AlertWatcher`; không gửi lệnh, không đụng Safety. Số cũ hoặc không đọc được → `UNKNOWN` (giữ nguyên), không bao giờ `FINE`. Loại cảnh báo mới: `HELD_RULES` + `TITLES` + chữ trong `texts.py` |
| Cảnh báo Telegram | ✅ | `notify/`, `storage/notices.py`, `storage/alerts.py`, `config/telegram.py` | NTF-01..09, thiết kế `thiet-ke/14`. Canh app: `notify/watchdog.py`, chạy ở `docker-compose.canh-app.yml`. Luồng `ct-alerts` (chỉ đọc, 10 giây một nhịp) → bảng `notices` → luồng `ct-telegram`; không ai chờ hai luồng này. Loại sự cố mới: thêm vào `RULES` (`watch.py`) + `TITLES` (`texts.py`). Mọi tin đi qua `texts.message` (khung trên / giữa / dưới, DEC-55), không chữ kỹ thuật: `tests/wording.py` quét; mã mới phải thêm chữ vào bảng ở `texts.py`. Báo ra dịch vụ ngoài: `notify/heartbeat.py`. Báo vào lệnh tắt bằng `PASSED` rỗng (`orders.py`). Test dùng máy chủ giả `tests/telegram_server.py`, không gọi Telegram thật |
| Enum / thời gian / ID | ✅ | `backend/src/crypto_trading/common/` | CORE-03/04: `BinanceEnv`; mốc mili-giây Binance bằng số nguyên; `Clock` tiêm được |

## Nguồn gốc từ bot vàng (`gold_trading` @ `72b7dd2`, chỉ đọc)

Người dùng duyệt 2026-12-14. Chép có chọn lọc: đổi package `gold_trading` → `crypto_trading`, bỏ phần MT5/vàng, chạy lại đủ test, ghi nguồn trong nhật ký giai đoạn.

**Dùng lại gần nguyên**

| Khối | Nguồn bot vàng | Ghi chú |
| --- | --- | --- |
| Contract | `contracts/base.py`, `analyst`, `snapshot`, `market_view`, `safety`, `records` | Thêm KN-21 (`model_copy` kiểm lại) |
| Tiện ích | `common/` | |
| Point-in-time nguồn ngoài | `ingestion/point_in_time.py`, `source_status.py`, `api_keys.py`, `source_terms.py`, `revisions.py` | |
| Lịch kinh tế Mỹ | `ingestion/sources/fed_fomc, bea, bls, census, dol, fed_h15`, `calendar_sync.py`, `economic_calendar.py`, `market/federal_holidays.py` | |
| Khung tin | `ingestion/news.py`, `analysts/news_llm.py` | Đổi đối tượng sang BTC/ETH |
| Event Orchestrator | `orchestrator/` | |
| Làn nhanh | `risk/blocks.py`, `fast_lane.py`, `fast_lane_loop.py` | |
| Analyst | `framework.py`, `indicators.py`, `technical.py`, `regime.py`, `event.py`, `patterns.py` | Ngưỡng cho H1, 24/7 |
| Intelligence | `snapshot_builder`, `quality_gate`, `fusion`, `fusion_runner`, `audit` | |
| Safety / Mode / Order FSM | `safety/`, `modes/manager.py`, `execution/order_fsm.py` | Mode: bỏ "người duyệt khác người bật" (DEC-07) |
| Vận hành | `ops/logging.py`, `clock.py`, `storage_report.py`, `ops/backup/` | Bỏ DB Keycloak; thêm mẫu che khóa Binance |
| Frontend | `styles/`, `components/ui/`, `i18n`, `lib/format`, `lib/connection` | |
| CI / Docker | `.github/workflows/ci.yml`, `ops/scripts/ci_stack.sh` (thêm container hay bí mật mới vào compose thì thêm cả ở đây), `ops/scripts/scan_logs.py`, Dockerfile | |

**Viết lại theo Binance:** `mt5_gateway/` → `binance_gateway/`; Guardian EA → SL `STOP_MARKET closePosition` trên sàn + Safety; lịch phiên → phát hiện bảo trì / nến khối lượng 0 / WS đóng băng; spread lane → order book; `ingestion/candles.py` (giữ lõi, bỏ định danh MT5); Risk Engine / Ledger (viết mới, tránh F-02 + KN-02); `storage/schema.py`, `repository.py`; analyst vị thế → funding/OI/LS; analyst vĩ mô → quyết ở GĐ3.

**Bỏ:** Keycloak / BFF / `auth/` / `accounts/` / đa người dùng (DEC-07); COT CFTC, GLD/IAU; `market/hours.py`, `holidays.py`, `usd_index.py`; CSV MT5.

**Lưu ý:** bot vàng **chưa có** cảnh báo Telegram (KN-17 chưa làm) → đã viết mới ở đây (NTF-01..09).

## Quy ước

- Biến môi trường `CT_*`; container `ct-*`; project compose `crypto-trading`; Dashboard `127.0.0.1:8090`.
- Mọi thời gian UTC, datetime bắt buộc có tz.
- Bảng sự kiện/audit chỉ-thêm, trigger DB chặn UPDATE/DELETE.
- TimescaleDB: không dùng `ALTER TABLE … DISABLE/ENABLE TRIGGER` trên hypertable (bài học bot vàng).
- Postgres + psycopg 3: `INSERT … ON CONFLICT DO NOTHING` trả `rowcount = -1` → dùng `RETURNING` (bài học bot vàng).
- Contract mới **luôn kế thừa `Contract`**; không dùng `object.__setattr__`, `model_construct`, `copy` để tạo/sửa contract.
- Mốc thời gian Binance (ms) **chỉ** đổi qua `from_epoch_ms` / `to_epoch_ms` / `floor_epoch_ms` (`common/time.py`), không tự viết `timestamp() * 1000`.
- Code phụ thuộc thời gian nhận `clock: Clock` thay vì gọi thẳng `datetime.now`.
- Bảng mới: thêm vào `schema.py` **và** migration mới (không sửa migration đã có); bảng chỉ-thêm thêm vào `APPEND_ONLY_TABLES` (test kiểm mọi bảng có trigger). Bảng có trạng thái đổi được phải ghi rõ ngoại lệ.
- Bí mật mới: giữ trong `Secret` (tự đăng ký che log); loại bí mật mới có dạng riêng → thêm mẫu vào `ops/logging.py::_PATTERNS` + test. Lỗi gọi dịch vụ ngoài → `error_code_for_http` / `error_code_for_exception`, không ghi thông điệp gốc.
- URL Binance chỉ lấy từ `config/binance.py::endpoints_for`; đổi URL phải ghi nguồn tài liệu + ngày đọc.
- `binance_gateway` **chỉ GET** tới `READ_ONLY_PATHS`. Gửi lệnh ở `binance_orders`, chỉ sàn demo (DEC-79): thêm đường = sửa `ALLOWED` + test. Backend dùng cả hai qua phụ thuộc đường dẫn (`[tool.uv.sources]`), Docker phải chép cả ba thư mục.
- Gửi lệnh mà gặp `OutcomeUnknownError` thì gọi `binance_orders.confirm`, **không gửi lại**. Riêng SL thì đặt cái mới ngay (thừa không hại). Phần nào dùng `binance_orders` phải thêm vào test `test_the_running_app_cannot_reach_the_order_package`.
- Lệnh vào chỉ đi qua `execution.Keeper.open`: sổ ghi `SEND` trước, sàn **không** chống gửi trùng.
- Bộ lọc sàn / giới hạn weight **khác nhau giữa testnet và mainnet** (đo 2026-12-15) → luôn đọc từ `exchangeInfo` của môi trường đang dùng.
- Route mới mặc định cần đăng nhập. Thêm route công khai = sửa `auth/web.py::PUBLIC_PATHS` **và** test `test_public_paths_are_exactly_the_allowed_ones`. Thao tác nguy hiểm gọi `app.state.auth.require_reauth(request)`.
- Test API: `TestClient(app, base_url=CT_PUBLIC_URL, headers={"Origin": CT_PUBLIC_URL})`; băm mật khẩu test dùng `n=2**14` cho nhanh.
- Code gửi lệnh vào (GĐ9) phải gọi `EntryGate.allows_new_orders(symbol)` (`app.state.entry_gate`, đã gồm công tắc Safety) **ngay trước** khi gửi; không cache kết quả. `SafetySupervisor.allows_new_orders()` một mình là **chưa đủ**. Lý do chặn mới → thêm vào `EntryGate._blocks` + nhãn tiếng Việt `entryBlock.reason` (không cần migration).
- Kết nối DB dùng `PG_TIMEOUTS` (`storage/repository.py`): mất mạng thành lỗi sau vài giây, không treo.
- Ghi chuyển Safety / Mode: luôn đặt `prev_*_id` = sự kiện cuối đã đọc; `StaleStateError` → đọc lại, không ghi đè.
- Nến: chỉ ghi qua `CandleStore.ingest`, đọc qua `CandleStore.read(as_of=…)`; giá là `Decimal`, không đổi sang float khi tính tiền. "Đã đóng" xét theo giờ server Binance.
- WebSocket Binance: `/public` cho sổ lệnh, `/market` cho kline / mark price; sai đường dẫn thì **nối được nhưng không có tin**. Luồng mới thêm vào `_STREAM` của `binance_gateway/stream.py`.
- Client Binance mới trong backend dùng **guard chung theo host** (`build_monitors` trong `api/main.py`), không tự tạo `RateGuard` (418 ở một client phải chặn mọi client cùng host).
- Nguồn chính thức mới (web): module trong `ingestion/sources/`, tải qua `base.Fetcher` (danh sách host cho phép), đọc hỏng một mục thì bỏ cả lần tải; thêm `Job` vào `ingestion/official_feed.py`. Nguồn không `HEALTHY` → API trả "chưa biết", không trả "không có tin".
- Bảng lịch BLS chép tay (`sources/bls.py`) đủ tới 12/2027; BLS dời lịch thì phải sửa tay.
- Luồng nền mới (monitor) nối vào `lifespan` của `create_app`; test khởi động không được gọi mạng thật (patch `check`).
- Lỗi DB ở route → để `SQLAlchemyError` nổi lên: handler chung trả 503 "CHƯA có hiệu lực", log chỉ loại lỗi.

## Test giao diện và múi giờ

Trang hiện giờ theo múi giờ của trình duyệt; CI chạy ở UTC. Test không viết cứng giờ như "07:00" mà gọi `formatShort` / `formatTime`. Kiểm trước khi push: `TZ=UTC npm run check` trong `frontend/` (2026-12-24: test đạt trên máy Mac nhưng CI đỏ vì chuyện này).

## Test DB

Test Postgres chạy khi có `CT_TEST_DATABASE_URL`; CI đặt thêm `CT_REQUIRE_PG_TESTS=1` (thiếu DB → đỏ, không bỏ qua). Trên máy dev:

```bash
docker run -d --name ct-test-db -e POSTGRES_USER=ct -e POSTGRES_PASSWORD=ct_test_only -e POSTGRES_DB=ct -p 127.0.0.1:55432:5432 timescale/timescaledb:2.17.2-pg16
```

```bash
cd backend && CT_TEST_DATABASE_URL=postgresql+psycopg://ct:ct_test_only@127.0.0.1:55432/ct CT_REQUIRE_PG_TESTS=1 uv run pytest -q
```

Test bị ngắt giữa chừng để lại DB `ct_t_*`, `ct_test_template_*` trong `ct-test-db`; nhiều quá thì hết worker TimescaleDB (16) → test khôi phục sao lưu báo "worker nền không chạy". Cách phân biệt với lỗi code: chạy trên một container DB tạm sạch.

**Docker Desktop trên Mac ngắt kết nối khi quá khoảng 10.500 kết nối mới trong một phút** (đo 2026-12-23, không cần code dự án cũng bị): test hỏng hàng loạt với `server closed the connection unexpectedly`, log DB không có gì. Chạy song song thì chia **4 nhóm** (khoảng 100 giây), không chia 6. CI chạy trên Linux không bị.

Mỗi test một DB mới tạo từ DB mẫu `ct_test_template_<pid>` (đã migrate, `ALLOW_CONNECTIONS false`). Mật khẩu `ct_test_only` chỉ dùng cho container test cục bộ.

## Chạy dev (máy Mac)

1. Container DB test (mục "Test DB") + database `ct_dev`.
2. `backend/.env.dev.local` theo mẫu `backend/.env.example` (git bỏ qua `.env.*`); mật khẩu: `cd backend && uv run ct-hash-password`.
3. Backend: `bash ops/scripts/dev_backend.sh` (127.0.0.1:8000, tự chạy migration). Frontend: `cd frontend && npm run dev` (5173, proxy `/api`). Mở `http://localhost:5173` (`CT_PUBLIC_URL` phải đúng địa chỉ này).

- Chuỗi băm mật khẩu dạng `scrypt:n:r:p:muối:băm` — **không dùng `$`** (shell và `.env` của Docker Compose nội suy `$`).
- Test API bằng `TestClient` phải dùng base URL `https://` (httpx không gửi cookie `Secure` qua http, trình duyệt thì có với localhost).
- Đổi contract / API: `cd backend && uv run python scripts/export_openapi.py` rồi `cd frontend && npm run gen:api`.

## Chạy bằng Docker (máy chạy thật)

```bash
cp .env.example .env            # điền CT_DB_PASSWORD (openssl rand -hex 24)
docker build -f backend/Dockerfile -t crypto-trading/backend:latest .
docker run --rm -it crypto-trading/backend:latest ct-hash-password   # dán kết quả vào .env
docker compose up -d --build    # mở http://localhost:8090
docker exec ct-backend ct-break-glass halt --reason web_hong          # dừng khẩn khi web hỏng
```

- Context image backend = **gốc repo** (cần `binance_gateway/`); `.dockerignore` ở gốc loại `.env*`, `tests`, `.git`.
- DB không mở cổng ra máy host; muốn xem DB: `docker exec -it ct-db psql -U ct crypto_trading`.
- Phiên đăng nhập nằm trong bộ nhớ: khởi động lại backend → đăng nhập lại.
- Access log: uvicorn tắt hẳn (`ops/logging.py` chặn `uvicorn.access` — `--no-access-log` một mình không đủ); nginx chỉ ghi `$uri`.

## Máy chạy thật (Windows)

Hướng dẫn đầy đủ: [`deploy/README.md`](../deploy/README.md). `deploy/docker-compose.yml` phải **giống hệt** `docker-compose.yml` gốc trừ phần `build` (test kiểm) — sửa compose gốc thì sửa cả bản `deploy/`. `deploy/cap-nhat.ps1` lưu UTF-8 có BOM + CRLF (Windows PowerShell 5.1); chỉ cài commit CI xanh.

## Sao lưu và khôi phục

Service `ct-backup` tự sao lưu mỗi `CT_BACKUP_INTERVAL_HOURS` giờ (mặc định 24, lần đầu sau 5 phút), giữ `CT_BACKUP_KEEP` bản (14) ở `CT_BACKUP_DIR/db/` — **nên đặt ra ổ khác hoặc thư mục đồng bộ đám mây**. Dashboard (Tổng quan → Sao lưu) hiện lần chạy gần nhất.

```bash
docker compose run --rm backup once                 # sao lưu ngay
docker compose stop backend                         # BẮT BUỘC trước khi khôi phục
docker compose run --rm backup restore latest       # hoặc: restore crypto_trading-<giờ UTC>.dump
docker compose up -d                                # backend: ACTIVE → PAUSED, mode → PAPER
```

- Khôi phục từ chối nếu: file hỏng / thiếu `.sha256` / tên lạ, hoặc backend còn chạy. Khôi phục vào DB tạm rồi mới đổi tên; DB trước đó giữ ở `crypto_trading_truoc_khoi_phuc` — xóa khi chắc chắn: `docker exec ct-db psql -U ct -d postgres -c 'DROP DATABASE crypto_trading_truoc_khoi_phuc'`.
- Quay về DB trước khôi phục: dừng backend, rồi trong `psql -U ct -d postgres`: `ALTER DATABASE crypto_trading RENAME TO crypto_trading_bo; ALTER DATABASE crypto_trading_truoc_khoi_phuc RENAME TO crypto_trading;`.
- `pg_dump` in cảnh báo "circular foreign-key constraints" (bảng nội bộ TimescaleDB): bình thường.
- Test chạy image thật: `CT_TEST_DOCKER=1` + biến DB test (mục "Test DB").
- Thư mục `CT_BACKUP_DIR` phải **có sẵn trên máy** trước khi chạy compose (Docker Desktop có thể tạo nó trong máy ảo → không thấy bản sao lưu).
