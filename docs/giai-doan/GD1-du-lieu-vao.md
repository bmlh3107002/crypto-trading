# GĐ1 — Dữ liệu vào (BTCUSDT, ETHUSDT)

**Mục tiêu:** có dữ liệu thị trường đúng, đủ, point-in-time để GĐ2–GĐ6 dùng: nến, giá sống, funding, open interest, tỷ lệ long/short, bộ lọc của sàn, lịch kinh tế Mỹ, tin chính thức. Chỉ đọc, **không có đường gửi lệnh**.

## Quyết định

| Mã | Nội dung | Trạng thái |
| --- | --- | --- |
| DEC-12 | **Nguồn dữ liệu thị trường.** Dữ liệu phân tích lấy từ endpoint công khai của **MAINNET** (không cần khóa, không liên quan lệnh), kể cả khi `CT_BINANCE_ENV=TESTNET`. Lý do: khối lượng testnet không thật (đo 2026-12-22, cùng một giờ BTCUSDT: testnet 155.884 BTC, mainnet 7.945 BTC). Mỗi bản ghi mang `env`, không bao giờ trộn. Giá testnet chỉ dùng cho khớp lệnh thử ở GĐ9 | Đã chốt (người dùng chọn 2026-12-22) |
| DEC-13 | Bắt đầu GĐ1 khi GĐ0 chỉ còn Gate trên máy Windows (người dùng 2026-12-22: *"t chưa có máy win ở đây, hãy code tiếp đi tối về t sẽ dựng"*). Gate GĐ0 **vẫn mở**, không coi là đã đạt | Đã chốt |
| DEC-14 | Giữ khung chính **H1** (người dùng xác nhận lại 2026-12-22). Nạp thêm H4, D1 làm bối cảnh; cả ba căn theo UTC | Đã chốt |
| DEC-15 | **Không dùng `/bapi/composite/…/cms/article`** (danh sách thông báo trên web Binance): API nội bộ, không có tài liệu, `robots.txt` chặn `/bapi/` với các bot tìm kiếm. Thay bằng endpoint có tài liệu: bảo trì từ `GET /sapi/v1/system/status`, lịch gỡ cặp từ `deliveryDate` trong `exchangeInfo`. Kênh thông báo chính thức (WebSocket `com_announcement_en`) cần khóa API → thêm khi có khóa (DEC-18) | Lựa chọn kỹ thuật, người dùng có thể đổi |

## Việc

Trạng thái: `[x]` xong · `[~]` một phần · `[ ]` chưa · `[!]` chờ người dùng.

### 1A — Nến

| Mã | Việc | TT | Ghi chú |
| --- | --- | --- | --- |
| BNG-03 | Gateway đọc `/fapi/v1/klines` (chỉ GET, weight theo `limit`) | `[x]` | `BinanceReadClient.klines`: symbol / khung / khoảng kiểm chặt, trả nguyên văn (chuỗi), weight theo `limit`; `binance_gateway/tests/test_gateway.py` |
| ING-01 | Contract `Candle`, bảng `candles` + `candle_quarantine` chỉ-thêm, giá `NUMERIC` (không float) | `[x]` | `contracts/candle.py`, `storage/schema.py`, migration `0002`. `env` trong khóa chính; CHECK OHLC ở DB; bảng thường (~23.000 dòng / năm, không cần hypertable) |
| ING-02 | Cửa nạp nến duy nhất: kiểm tra, khử trùng, revision, cách ly | `[x]` | `ingestion/candles.py::plan_ingest` (hàm thuần), `storage/candles.py::ingest` (một transaction, khóa theo chuỗi nến) |
| ING-03 | Nạp lịch sử, nạp tiếp, vá nến thiếu bằng REST; đọc point-in-time | `[x]` | `ingestion/candle_sync.py`, `CandleStore.read(as_of=…)` / `missing`; lệnh `ct-market sync --env MAINNET\|TESTNET [--days N]` |
| ING-04 | Vòng chạy trong backend: đồng bộ sau mỗi giờ đóng nến, trạng thái nguồn | `[x]` | `ingestion/candle_feed.py::CandleFeed`, nối vào `lifespan`; nguồn MAINNET cố định trong code (DEC-12). Chỉ gọi sàn khi đến hạn; lỗi → lùi 30 s nhân đôi, trần 15 phút; guard chung theo host. `/api/status` có `candle_sources`, Dashboard có thẻ Dữ liệu nến + banner. `tests/test_candle_feed.py` |
| ING-05 | WebSocket kline (`x = true`), tự nối lại, đổi kết nối trước 24 giờ, đối chiếu REST | `[x]` | `binance_gateway/stream.py::MarketStream` (chỉ nhận): theo dõi từng luồng, im > 30 s → nối lại; thay kết nối ở 23 giờ; 418 → HALT + dừng. Nến lưu DB **vẫn chỉ qua REST**; `x = true` đánh thức vòng nạp ngay. `binance_gateway/tests/test_stream.py` |

### 1B — Giá sống và thông tin sàn

| Mã | Việc | TT | Ghi chú |
| --- | --- | --- | --- |
| ING-06 | `exchangeInfo`: lưu bộ lọc có phiên bản, phát hiện đổi bộ lọc / đổi trạng thái cặp | `[x]` | `contracts/symbol_rules.py`, `ingestion/rules_feed.py`, bảng `symbol_rules` (chỉ thêm dòng khi đổi). Đọc mỗi giờ cho cả sàn đặt lệnh lẫn MAINNET; cặp ngừng / biến mất / thiếu `STOP_MARKET` / đọc hỏng → `INVALID` kèm lý do. GĐ5, GĐ9 chỉ dùng khi `HEALTHY`. `tests/test_market_facts.py` |
| ING-07 | Bid/ask + spread sống, mark price | `[x]` | `ingestion/live.py`: mua / bán (`depth5@500ms`), mark price, index, funding dự kiến, nến đang chạy; trạng thái theo giờ sự kiện của sàn (> 10 s → `STALE`); `GET /api/market/live`; dải giá trên trang Thị trường. Chỉ trong bộ nhớ. `tests/test_live.py` |
| ING-13 | Lưu chênh lệch mua / bán **mỗi phút** cho backtest (người dùng đồng ý 2026-12-22) | `[x]` | `ingestion/spread.py`, bảng `spread_minutes`: số mẫu, trung bình, trung vị, cao nhất, mua / bán cuối phút. DB lỗi → giữ 1 ngày rồi ghi bù; phút không có tin thì không có dòng. `tests/test_market_facts.py` |

### 1C — Vị thế và dòng tiền

| Mã | Việc | TT | Ghi chú |
| --- | --- | --- | --- |
| ING-08 | Funding rate: lịch sử + kỳ tới | `[x]` | `ingestion/positioning.py`, bảng `market_metrics`: 2 năm lịch sử + mark price lúc thu; chu kỳ đọc từ `fundingInfo` (không giả định 8 giờ). Kỳ tới: giá sống (ING-07). `tests/test_positioning.py` |
| ING-09 | Open interest, tỷ lệ long/short | `[x]` | Cùng chỗ: open interest (coin + USDT), tỷ lệ long của mọi tài khoản / tài khoản lớn / vị thế tài khoản lớn, mỗi giờ. Sàn chỉ cho lấy lại **30 ngày**. Mua / bán chủ động lấy từ nến, không lưu riêng |

### 1D — Lịch và tin

| Mã | Việc | TT | Ghi chú |
| --- | --- | --- | --- |
| ING-10 | Lịch kinh tế Mỹ (FOMC, CPI, NFP, PCE, GDP) | `[x]` | `ingestion/sources/` (Fed, BEA gọi thật; BLS bảng chép tay), `ingestion/official_feed.py`, bảng `calendar_events` có phiên bản, `GET /api/official/calendar`, thẻ trên Tổng quan. Nguồn hỏng → `unknown_events`. **Chưa** chặn lệnh (GĐ2). `tests/test_calendar.py` |
| ING-11 | Tin chính thức: thông báo Binance (bảo trì, delist), Fed | `[~]` | Xong: tin Fed (2 RSS), sàn **đang** bảo trì hay không (hỏi mỗi phút), lịch gỡ cặp (`SymbolRules.delist_at`); bảng `official_news`, `GET /api/official/news`, thẻ Tin chính thức. Thông báo của Binance (DEC-18): nghe suốt ngày bằng khóa chỉ để xem (`ingestion/announcement_feed.py`), lưu với nguồn `BINANCE_NEWS`, hiện cùng thẻ; chỉ để đọc, không chặn lệnh. **Còn:** chưa nhận được thông báo thật nào; có trên máy Windows từ lần cài sau 22:23 ngày 29/12. `tests/test_announcement_feed.py`, `tests/test_official_news.py` |

### 1E — Chung

| Mã | Việc | TT | Ghi chú |
| --- | --- | --- | --- |
| ING-12 | Trạng thái từng nguồn (HEALTHY / STALE / MISSING / INVALID) | `[x]` | Nến: xong (ING-04) — `STALE` khi trễ > 2 phút sau giờ đóng, `INVALID` khi có khoảng thiếu, `MISSING` khi chưa có. Giá sống: xong (ING-07). Bộ lọc sàn: xong (ING-06). Funding / OI / long-short: xong. Lịch, tin: xong (`official_sources`, thẻ Nguồn chính thức) |
| DSH-02 | Trang **Thị trường**: biểu đồ nến, trạng thái nguồn | `[x]` | `GET /api/market/candles` (nến đã đóng, giá là chuỗi đúng chữ số), `pages/MarketPage.tsx`, `components/chart/` (`lightweight-charts@4.2.1`): BTC / ETH × H1 / H4 / D1, khối lượng, nhãn + banner trạng thái. `tests/test_market_api.py`, `MarketPage.test.tsx`. Funding / OI / giá sống thêm khi có nguồn |

## Case

| Mã | Tình huống | Hành vi | TT |
| --- | --- | --- | --- |
| 1-C01 | Nến chưa đóng (Binance luôn trả kèm nến đang chạy) | Bỏ qua, không lưu; "đã đóng" xét theo **giờ server Binance**, không theo giờ máy | `[x]` `tests/test_candles.py` |
| 1-C02 | Nến trùng giống hệt | Bỏ qua (idempotent) | `[x]` `tests/test_candles.py` |
| 1-C03 | Nến đã lưu nay có giá trị khác | Revision mới, giữ bản cũ; đọc quá khứ vẫn thấy bản cũ | `[x]` `tests/test_candles.py` |
| 1-C04 | Một phản hồi có hai nến cùng giờ nhưng khác giá trị | Cách ly cả hai, không chọn bừa | `[x]` `tests/test_candles.py` |
| 1-C05 | OHLC sai, giá ≤ 0, NaN, khối lượng âm, lệch khung, `closeTime` sai, thiếu cột | Cách ly kèm lý do | `[x]` `tests/test_candles.py` |
| 1-C06 | Thiếu nến ở giữa | Tự lấy lại bằng REST; sàn không có → báo thiếu, **không nội suy** | `[x]` `tests/test_candles.py` |
| 1-C07 | Hệ thống tắt nhiều giờ rồi chạy lại | Nạp bù; `available_at` = lúc nhận thật, không giả là đã biết từ trước | `[x]` `tests/test_candles.py` |
| 1-C08 | Đứt giữa lúc nạp lịch sử lần đầu | Không ghi gì (một transaction), lần sau nạp lại từ đầu | `[x]` `tests/test_candles.py` |
| 1-C09 | Nến khối lượng 0 (bảo trì, không có giao dịch) | Lưu + cờ `ZERO_VOLUME` | `[x]` `tests/test_candles.py` |
| 1-C10 | 429 / 418 / timeout / JSON hỏng khi nạp nến | Dừng lần nạp, không ghi dữ liệu dở; 418 → HALT | `[x]` `tests/test_candles.py`, `tests/test_candle_feed.py` |
| 1-C11 | Giờ máy chạy nhanh hoặc chậm | Không nhận nhầm nến chưa đóng | `[x]` `tests/test_candles.py` |
| 1-C12 | Trộn nến testnet với mainnet | Không thể: `env` nằm trong khóa chính | `[x]` `tests/test_candles.py` |
| 1-C13 | Hai tiến trình cùng nạp một cặp | Không nhân đôi, không lỗi | `[x]` `tests/test_candles.py` |
| 1-C14 | WebSocket đứt / đóng băng / quá 24 giờ | Nối lại, vá bằng REST, nguồn báo STALE | `[x]` `binance_gateway/tests/test_stream.py`, `tests/test_live.py`; rút mạng thật 38 giây |
| 1-C15 | Sàn bảo trì, cặp bị ngừng giao dịch, bộ lọc đổi | Phát hiện, báo rõ, không coi là dữ liệu tốt | `[x]` `tests/test_market_facts.py` (bộ lọc, trạng thái cặp), `test_live.py` + `test_stream.py` (sàn im). Chậm nhất 1 giờ mới biết cặp đổi trạng thái; làn nhanh ở GĐ2 |
| 1-C16 | Funding bất thường, đổi chu kỳ funding | Lưu đúng giá trị + chu kỳ thật, gắn cờ | `[x]` `tests/test_positioning.py`: chu kỳ lạ / không có → không đoán; đổi chu kỳ → theo + log; ≥ 0,1 % một kỳ → nhãn trên giao diện (chưa phải luật giao dịch) |
| 1-C17 | WebSocket nối được nhưng một luồng im lặng (sai đường dẫn, sàn đổi luồng) | Không coi là khỏe: nối lại, báo lỗi, số của luồng đó thành cũ | `[x]` `binance_gateway/tests/test_stream.py` |
| 1-C18 | Tắt máy quá 30 ngày (sàn không cho lấy lại open interest, long/short) | Không hỏi quá giới hạn, nạp phần còn lấy được, chỗ mất để trống trong DB; không báo lỗi mãi | `[x]` `tests/test_positioning.py` |
| 1-C19 | Sàn / tài liệu ghi lẫn trường long và short, mốc đầu giờ và cuối giờ | Kiểm chéo long + short = 1 và long / short = tỷ lệ sàn trả; lệch → không nhận | `[x]` `tests/test_positioning.py` |
| 1-C20 | Nguồn lịch chết, trang đổi dạng, hoặc vừa khởi động chưa tải được | Báo "chưa biết" đúng loại sự kiện của nguồn đó, không bao giờ hiện như không có tin; trang đổi dạng → bỏ cả lần tải, giữ lịch cũ | `[x]` `tests/test_calendar.py`, `overview.test.tsx` |
| 1-C21 | Chưa có giờ công bố, hoặc hai trang chính thức lệch nhau | Cả ngày + cờ, không tự gán giờ quen thuộc | `[x]` `tests/test_calendar.py` |
| 1-C22 | Dời giờ, hoãn, biến mất khỏi lịch | Phiên bản mới / đánh dấu đã gỡ, đọc quá khứ vẫn thấy bản cũ; mất > 2 sự kiện một lần → nghi trang hỏng, không ghi gì | `[x]` `tests/test_calendar.py` |
| 1-C23 | Bảng BLS chép tay sắp hết (< 45 ngày) | Nguồn thành `INVALID`, CPI + NFP thành "chưa biết" cho tới khi chép bảng mới | `[x]` `tests/test_calendar.py` |
| 1-C24 | Không hỏi được trạng thái hệ thống Binance, hoặc giá trị trả về lạ | Quá 5 phút → "CHƯA BIẾT", không hiện "bình thường"; vừa khởi động cũng là chưa biết | `[x]` `tests/test_official_news.py`, `test_gateway.py`, `overview.test.tsx` |
| 1-C25 | Cặp có lịch gỡ (`deliveryDate` khác mốc năm 2100) | Hiện "SẼ BỊ GỠ lúc …" | `[x]` `tests/test_official_news.py` |
| 1-C26 | RSS Fed hỏng, chứa DTD / HTML / link lạ, bài bị sửa | Hỏng → bỏ cả lần tải, giữ tin cũ kèm cảnh báo; nội dung thành văn bản thuần, chỉ giữ link của Fed; bài sửa → phiên bản mới | `[x]` `tests/test_official_news.py`, `overview.test.tsx` |
| 1-C27 | Hỏi nến ngay sau giờ đóng, sàn còn trả số thiếu (có khi đúng rồi lại thiếu) | Chờ 15 giây, chỉ lưu khi hai lần hỏi liền nhau giống hệt; đang chờ thì không lưu và không báo thiếu | `[x]` `tests/test_candles.py`, `test_candle_feed.py` |
| 1-C28 | Kênh thông báo Binance đứt, máy ngủ, khóa có quyền thừa, 418 | Không bao giờ ghi "đang nghe" khi đã im quá 60 giây; nối lại sau 1 phút, lùi dần tới 1 giờ; khóa chưa kiểm hoặc có quyền thừa thì không nối; không chặn lệnh, không ảnh hưởng tin Fed | `[x]` `tests/test_announcement_feed.py`, `tests/test_account.py` |
| 1-C29 | Đang nhận thông báo thì DB hỏng, hoặc sàn gửi trùng | Giữ tối đa 200 thông báo trong bộ nhớ, 10 giây thử ghi lại một lần; gửi trùng chỉ lưu một dòng; nhật ký sự kiện chạy lại vẫn khớp | `[x]` `tests/test_announcement_feed.py` |

## Gate GĐ1

1. Mọi việc `[x]` (trừ việc người dùng hoãn), mọi case có test, CI xanh.
2. Trên máy chạy thật: ≥ 5 ngày liên tục, nến H1 của hai cặp không thiếu, đối chiếu REST khớp 100 % (kiểm bằng `ct-market verify --env MAINNET`, [`deploy/README.md`](../../deploy/README.md) mục 8). **ĐẠT ngày 30/12/2026** (nhật ký cùng ngày). Đếm từ 22:23 ngày 24/12/2026 (`StartedAt` của `ct-backend` là 15:23:20 UTC, bản `67636f0`: giao diện chung và năm số cho tiền thật, nhật ký ở [CL-canh-lenh.md](CL-canh-lenh.md)), đủ 5 ngày lúc 22:23 ngày 29/12. Các lượt đếm trên máy Windows từ 22:03, 22:55, 23:46 ngày 23/12, 13:13, 20:03 và 20:48 ngày 24/12/2026 đều bỏ vì cập nhật app. Lúc 22:03: đủ 17.520 nến H1, 4.380 nến H4, 730 nến D1 cho mỗi cặp.
3. Rút mạng / tắt máy vài giờ rồi bật lại: tự nạp bù đủ.
4. Gate GĐ0 đã đóng.
5. Người dùng xác nhận.

## Nhật ký

### 2026-12-22 — BNG-03, ING-01, ING-02, ING-03: nến qua REST

- **Nguồn:** `gold_trading@72b7dd2` `ingestion/candles.py`, `storage/candles.py` (khử trùng, revision, cách ly, `BACKFILL`). Viết lại theo Binance: `Decimal` / `NUMERIC` thay float; bỏ lịch phiên; H4 / D1 căn UTC.
- **"Đã đóng" theo giờ server Binance**, đo *trước* khi gọi klines. Dùng giờ máy thì máy chạy nhanh vài giây là nhận nhầm nến đang chạy.
- **`available_at`:** nến nạp bù sau khi hệ thống tắt = lúc nhận thật. Chỉ lần nạp lịch sử đầu tiên dùng giờ đóng nến (cờ `BACKFILL`), và lần đó ghi trọn trong một transaction để không có lịch sử nạp dở.
- Không gắn cờ thiếu nến vào từng nến như bot vàng: bảng chỉ-thêm, cờ sẽ sai sau khi vá → khoảng thiếu tính lúc đọc.
- Dòng cách ly lưu dạng chữ (JSONB không nhận NaN / ký tự NUL) và chỉ lưu một lần theo dấu vân tay.
- **Chạy thật (mainnet, DB tạm):** 730 ngày × 2 cặp × 3 khung = 45.260 nến, 0 thiếu, 0 cách ly; chạy lần 2 không thêm nến nào. Script riêng tải lại 2.376 nến ngẫu nhiên: lệch 0.
- **Đột biến:** 22/22 bị bắt.
- **Giới hạn:** chưa có vòng chạy tự động trong backend (ING-04), nên hiện phải gọi `ct-market sync` bằng tay; chưa hiện trên Dashboard (DSH-02).
- Kết quả: backend 831 passed (TimescaleDB thật + Docker), gateway 78, ruff sạch.

### 2026-12-22 — ING-04: backend tự nạp nến; DEC-12 chốt

- **Đến hạn mới gọi:** mỗi 15 giây xem chuỗi nào có nến vừa đóng (+5 s cho sàn chốt số); không có thì không gửi request nào. Khoảng thiếu thử vá lại mỗi giờ. Giờ máy nhanh hơn sàn → lần đầu chưa có nến thì lượt sau thử tiếp, không đợi cả giờ.
- **Trạng thái tính lúc đọc** theo giờ hiện tại, nên luồng nền chết thì chuỗi tự thành `STALE`, không đứng mãi ở "tốt".
- `market_data = BINANCE` chỉ khi **cả 6 chuỗi** đã có dữ liệu.
- Guard: `CT_BINANCE_ENV=MAINNET` → dùng chung guard với đồng hồ (cùng host); TESTNET → guard riêng cho host mainnet, 418 vẫn HALT.
- Lỗi hiện ra chỉ là mã ngắn (không câu SQL, không URL).
- **Chạy thật (Docker máy dev):** DB cũ `0001` tự nâng lên `0002`, lịch sử Safety còn nguyên; nạp 45.260 nến trong ~10 giây (11 MB); khởi động lại → đọc từ DB, không nạp lại. Dashboard hiện 6 chuỗi "Đủ, mới".
- **Đột biến:** 17/17 bị bắt (lần đầu "không thử vá lại" sống: với H1, sau 1 giờ luôn có nến mới nên test không phân biệt được → đổi test sang H4).
- **Giới hạn:** nến chỉ có sau khi đóng ~5–20 giây; chưa có giá sống (ING-05, ING-07). Runner CI ở Mỹ có thể bị Binance chặn theo vùng → e2e chỉ kiểm có đủ 6 chuỗi, không kiểm trạng thái.
- Kết quả: backend 851 passed, frontend 49 + build, gateway 78, ruff sạch.

### 2026-12-22 — DSH-02: trang Thị trường

- **Nguồn:** `gold_trading@72b7dd2` `PriceChart.tsx`, `chartTime.ts`. Bỏ EMA / RSI / hỗ trợ–kháng cự (là kết quả phân tích → GĐ3).
- **Không che chỗ thiếu:** thư viện vẽ các nến sát nhau → chèn ô trống đúng số nến thiếu và báo số lượng. Không bù giá.
- **Đổi cặp / khung dựng lại cả khung biểu đồ**, nên phản hồi BTC về trễ không thể hiện dưới tên ETH (có test).
- API trả giá dạng chuỗi; giao diện chỉ đổi sang số để vẽ.
- **Tìm ra khi xem thật, đã sửa:** nút chọn cặp đè chữ trên điện thoại; giá con trỏ thừa chữ số; đổi sang nền sáng thì biểu đồ vẫn đen (`useTheme` đổi nền sau effect của biểu đồ → chuyển sang layout effect, có test).
- **Đột biến giao diện:** 9/9 bị bắt.
- Kết quả: backend 858 passed, frontend 60 + build, gateway 78, ruff sạch.

### 2026-12-22 — ING-05, ING-07: giá sống qua WebSocket

- **Xác minh địa chỉ (việc còn treo từ SEC-05):** Binance tách `/public` (sổ lệnh) và `/market` (kline, mark price). Gọi thật: đường dẫn cũ `/stream` vẫn nối được nhưng **im lặng không gửi** kline / mark price; `/public` cũng vậy với hai luồng đó. Tài liệu "WebSocket Change Notice" nói đường dẫn cũ hết hạn 2026-04-23. Hệ quả thiết kế: không bao giờ coi "đã nối" là "có dữ liệu" (case mới 1-C17).
- **Nến lưu trữ vẫn chỉ đi qua REST** (một đường kiểm tra duy nhất). WebSocket chỉ báo "nến vừa đóng" để nạp ngay thay vì đợi 5–20 giây.
- `depth5@500ms` thay `bookTicker`: `bookTicker` đo được hơn 300 tin / giây mỗi cặp; bot H1 không cần. Cả 10 luồng tốn ~1 % CPU.
- Giá sống **không dùng để ra quyết định theo nến**; giao diện ghi rõ "đang chạy" và chỉ vẽ nến đó khi dữ liệu còn mới.
- **Chạy thật:** lần đóng nến 04:00 UTC (bản chỉ REST) lấy đủ H1 + H4 của hai cặp sau 7 giây. Rút mạng container 38 giây → phát hiện, lùi dần, nối lại 1 giây sau khi có mạng, không khởi động lại, Safety giữ nguyên. Giá tới API trễ ~0,1–0,3 giây.
- **Tìm ra khi xem thật, đã sửa:** báo "đang lỗi" thêm 1 phút sau khi đã thông → hết lỗi ngay khi mọi luồng có tin; dải giá một cột trên điện thoại.
- **Đột biến:** backend 15/15 (lần đầu "nhầm mua với bán" ở API sống → thêm test), gateway 9/9, giao diện 7/7.
- **Giới hạn:** không lưu lịch sử chênh lệch mua / bán. Backtest (GĐ6) cần số này để tính chi phí thật mà Binance không cho lấy lại quá khứ → nên quyết sớm có lưu mẫu mỗi phút không. Chưa thử kết nối sống quá 23 giờ thật (Gate 5 ngày sẽ kiểm).
- Kết quả: backend 888 passed, gateway 97, frontend 64 + build, ruff sạch.

### 2026-12-22 — ING-13 (chênh lệch mỗi phút), ING-06 (bộ lọc sàn)

- **ING-13 — lý do làm sớm:** chưa thấy nguồn Binance nào cho lấy lại đầy đủ lịch sử mua / bán, mà GĐ6 cần để tính chi phí thật. Ngay phút đầu đo thật: BTCUSDT trung vị 0,022 bps nhưng có lúc 1,98 bps (~90 lần) → backtest dùng một con số cố định sẽ sai đúng lúc biến động. Mẫu lấy 2 lần / giây nên có thể bỏ lỡ đỉnh rất ngắn.
- Luồng WebSocket chỉ thêm mẫu vào bộ nhớ, luồng riêng ghi DB: DB chậm không làm nghẽn giá sống. Chỉ tính giá còn mới (≤ 10 s).
- **ING-06:** không đoán giá trị mặc định nào — thiếu một bộ lọc là coi như không dùng được cặp đó.
- **Số thật cần nhớ cho GĐ5 / GĐ9 (đo 2026-12-22):**
  - Giá lệnh lệch tối đa so với giá thị trường: **mainnet ±3 %**, testnet ±5 % (cả hai cặp) → lệnh chạy được trên testnet chưa chắc được nhận trên mainnet.
  - Mainnet BTCUSDT: tối thiểu 0,001 BTC **và** 50 USDT → ở giá ~45.800 lệnh nhỏ nhất thực tế là 0,002 BTC (~92 USDT). Vốn nhỏ thì bước nhảy 0,001 BTC làm rủi ro thực lệch khỏi 2 %.
  - `triggerProtect`: mainnet 3 %, testnet 5 %.
- **Đột biến:** 22/22 (lần đầu "sàn này lỗi chặn sàn kia" sống vì sàn lỗi đứng cuối danh sách trong test → sửa test).
- Sửa test sao lưu "cắt đuôi file": cắt theo % lấn vào mục lục khi thêm bảng → cắt cố định 24 byte. Hành vi hệ thống không đổi.
- Kết quả: backend 929 passed, frontend 66 + build, gateway 97, ruff sạch.

### 2026-12-22 — ING-08, ING-09: funding, open interest, long/short

- **Đo thật trước khi viết:** `/futures/data/*` chỉ lấy lại được 30 ngày (xa hơn → HTTP 400, `-1130`); funding lấy được ≥ 2 năm, giờ thu lệch tối đa 16 ms so với giờ tròn.
- **Bẫy lệch một giờ:** mốc của open interest và long/short là **cuối** giờ, của `takerlongshortRatio` là **đầu** giờ. So 300 giờ mỗi cặp: số mua / bán chủ động trùng `taker_buy_volume` của nến, chỉ lệch nhỏ ở một phần số giờ → không lưu nguồn thứ hai.
- Tài liệu Binance mô tả lẫn `longAccount` / `shortAccount` → không tin tên trường, kiểm bằng phép tính (1-C19).
- **`available_at`:** số nhận trực tiếp = lúc nhận. Lịch sử nạp lần đầu = mốc + 1 giờ (không biết ngày xưa sàn công bố lúc nào; với bot H1, trễ 1 giờ chắc chắn không nhìn trước).
- **Chạy thật:** 15.840 số, không thiếu giờ nào; script riêng tải lại 4.300 số so từng chữ số: lệch 0.
- **Đột biến:** 20/20 (lần đầu 2 sống: tổng long + short, lùi khi lỗi → siết test).
- **Giới hạn:** chu kỳ funding rút ngắn (vd. 8 → 4 giờ) mà thiếu một kỳ thì không tự nhận ra là thiếu. Nhãn "cao bất thường" (0,1 %) chỉ để hiển thị; ngưỡng dùng cho phân tích quyết ở GĐ3.
- Kết quả: backend 965 passed, gateway 99, frontend 68 + build, ruff sạch.

### 2026-12-22 — ING-10: lịch kinh tế Mỹ

- **Nguồn code:** `gold_trading@72b7dd2` `ingestion/sources/fed_fomc.py`, `bea.py`, `bls.py`, `calendar_sync.py`, `economic_calendar.py`; thiết kế 12, 13, 17, 24. Chỉ lấy phần lịch, bỏ số liệu công bố (cần khóa API) và PPI, trợ cấp thất nghiệp.
- **Gọi thật 2026-12-22:** Fed và BEA trả 200, không cần khóa. BLS trả 403 cho chương trình (cả trang lịch lẫn file `.ics`) → dùng bảng chính thức người dùng đã chép ngày 2026-11-13, đủ tới 12/2027; không giả trình duyệt.
- **FOMC 2027 chưa có giờ:** Fed đã mở trang lịch tháng của cả năm 2027 nhưng chưa điền mục FOMC → ghi "cả ngày, chưa đăng giờ", không tự gán 2 giờ chiều. Tải lại mỗi 6 giờ nên có giờ là tự cập nhật.
- **"Chưa biết" ≠ "không có tin":** trạng thái chỉ `HEALTHY` khi đã tải được từ lúc khởi động và trong 26 giờ qua. API trả `unknown_events`; GĐ2 phải coi loại đó là đang có tin.
- **Khác bot vàng:** một dòng họp / dòng lịch không đọc được thì bỏ cả lần tải (trước đây dòng lệch mẫu có thể bị bỏ qua âm thầm); mỗi nguồn một luồng; giới hạn tổng thời gian tải.
- **Chạy thật (Docker máy dev):** DB `0004` tự nâng lên `0005`; ba nguồn nạp 59 sự kiện trong 5 giây; khớp kết quả bộ đọc của bot vàng.
- **Đột biến:** 48/48 (lần đầu 1 sống: BEA chỉ còn sự kiện vừa qua → thêm test).
- **Giới hạn:** BLS dời lịch giữa chừng (vd. chính phủ đóng cửa) thì bảng chép tay **không tự biết**. `available_at` = lúc hệ thống tải, nên backtest trước ngày này không có lịch.
- **Chưa chốt (GĐ2):** chặn lệnh bao nhiêu phút trước / sau mỗi loại tin.

### 2026-12-22 — ING-11 (một phần), ING-12: tin chính thức, trạng thái nguồn

- **Nguồn code:** tham khảo `gold_trading@72b7dd2` `ingestion/news.py`, thiết kế 10, 21.
- **Gọi thật 2026-12-22:** hai RSS của Fed (chính sách tiền tệ; phát biểu, điều trần) trả 30 bài; `system/status` trả bình thường. Tài liệu Binance: `deliveryDate` đổi thành giờ gỡ khi có thông báo delist; đã thấy thật ở PNUTUSDT (2026-12-16 11:30 UTC).
- **Trạng thái sàn** chỉ ghi DB khi đổi (`NORMAL` ↔ `MAINTENANCE`). Bộ hỏi dùng chung guard với mọi client `api.binance.com`.
- **Chạy thật (Docker máy dev):** DB tự nâng lên `0006`, nạp 30 bài Fed; xem trên trình duyệt cả khổ điện thoại, không tràn ngang.
- **Đột biến:** 29/29 (lần đầu 2 sống: thứ tự bài không ghi giờ, cờ "đã sửa" → thêm test).
- **Giới hạn:** không biết trước giờ bảo trì; `system/status` là trạng thái chung, có thể không phản ánh khi chỉ Futures bảo trì. Lịch gỡ cặp mới hiển thị, chưa chặn lệnh (người dùng quyết, GĐ2).
- Kết quả: backend 1066 passed, gateway 107, frontend 80 + build, ruff sạch.

### 2026-12-22 — Đo độ trễ công bố open interest, long/short (ING-09)

Đo **một mốc duy nhất**: 05:00 UTC, sàn thật.

| Cách đo | Kết quả |
| --- | --- |
| DB (`available_at − at`, không cờ `BACKFILL`), BTC + ETH, đủ 5 chỉ số (10 dòng) | 65,5–66,5 giây; lấy được ngay lần hỏi đầu |
| Script riêng, BTC, hỏi mỗi ~5 giây, `limit=1` không kèm thời gian | open interest 105 s · top position 106 s · global account 127 s · top account 132 s |

- **Hai cách đo lệch nhau 40–66 giây, chưa rõ vì sao.** Khác biệt đã biết: backend gọi kèm `startTime`/`endTime`, script thì không; có thể sàn trả bản mới nhất chậm hơn ở kiểu gọi đó (chưa kiểm chứng). Số trong DB là hệ thống thật nhận được.
- **Không phải số tạm:** hỏi lại lúc 05:03:46, 10/10 giá trị trùng với DB.
- **Đối chiếu:** `SETTLE` 1 phút: lần hỏi đầu đã có số (nên không biết sàn có sớm hơn 65 giây hay không). `POLL` 1 phút: nếu trễ như script đo thì thêm 1–2 lần hỏi là có. `GRACE` 30 phút: dư xa so với 132 giây. `STATS_LAG` 1 giờ (gán cho dữ liệu nạp bù): lớn hơn độ trễ đo được, không nhìn trước tương lai. → **Giữ nguyên cả bốn.**
- **Giới hạn:** một giờ chưa nói lên lúc sàn bận. Xem lại phân bố độ trễ trong DB sau 5 ngày chạy (Gate GĐ1).

### 2026-12-22 — Người dùng chốt DEC-16..18 (cho GĐ2)

Khoảng chặn quanh giờ ra tin, chặn cặp có lịch gỡ, thêm kênh thông báo Binance khi có khóa API: xem [`01-chan-lenh-theo-tin.md`](../thiet-ke/01-chan-lenh-theo-tin.md). Chưa có trong code. Thay cho các mục "Chưa chốt (GĐ2)" / "người dùng quyết, GĐ2" ở nhật ký ING-10, ING-11.

### 2026-12-30 — Gate điều kiện 2: nến trên máy Windows khớp Binance 100 %

- **Người dùng chạy** `candle_verify.py --env MAINNET` trong `ct-backend` của máy Windows (bản `67636f0`), sáng 30/12, sau mốc 22:23 ngày 29/12. Kết quả: **ĐẠT**.
- **Cả kho, mỗi cặp:** H1 khớp 17.675 / 17.675 nến (mở từ 21:00 23/12/2024 tới 07:00 30/12/2026), H4 4.419 / 4.419, D1 737 / 737. Hai cặp như nhau, không thiếu, không khác số.
- **5 ngày gần nhất:** mỗi cặp đủ 120 / 120 nến H1, chậm nhất 24 giây sau khi đóng. Không nến nào trễ quá 2 phút, nên không thấy dấu hiệu máy ngủ hay mất mạng lúc nến đóng.
- **Không có nến nào bị sàn sửa số sau khi lưu** trong 5 ngày đó, nên thời gian chờ 15 giây (nhật ký 22/12) giữ nguyên.
- **Chạy liên tục:** 09:05 ngày 30/12 `StartedAt` của `ct-backend` vẫn là 15:23:20 UTC ngày 24/12, tức 5 ngày 10 giờ không khởi động lại.
- **Chênh lệch mua / bán (ING-13):** 7.843 phút liền từ 22:23 ngày 24/12, không sót phút nào ở cả hai cặp. Số đọc được: [01](../thiet-ke/01-chan-lenh-theo-tin.md) mục "DEC-27 trên số đo sống".
- **Độ trễ open interest, long/short (ING-09), việc hẹn từ 22/12:** 131 mốc giờ × 2 cặp × 5 chỉ số và 17 kỳ funding, không sót mốc nào. Thường 1 phút 8 giây, 99 % dưới 1 phút 16 giây, chậm nhất 1 phút 16 giây. `SETTLE`, `POLL`, `GRACE`, `STATS_LAG` giữ nguyên.
- **Tiếp:** điều kiện 3, tắt máy qua đêm rồi bật lại (qua cả giờ đóng H1, H4 và D1 lúc 07:00), chạy lại lệnh đối chiếu.

### 2026-12-28 — ING-03: lệnh so mọi nến đã lưu với sàn, cho điều kiện 2 của Gate

- **Vì sao:** Gate đòi khớp 100 % mà `ct-market sync` chỉ hỏi lại 3 nến cuối; số cũ sai thì không ai biết.
- **`ct-market verify`** (`ingestion/candle_verify.py`): tải lại cả chuỗi, so đủ chín số của từng nến H1, H4, D1. Chỉ đọc, không tự vá. Cột của sàn đọc bằng bảng riêng, không dùng lại phần nạp nến, để lỗi nạp nhầm cột không tự khớp với chính nó.
- **ĐẠT chỉ khi** mọi nến khớp **và** 5 ngày gần nhất đủ 120 nến H1 mỗi cặp. Nến cả hai bên đều không có vẫn là không đạt. Lỗi mạng ghi "CHƯA KIỂM XONG", không ghi "KHÔNG ĐẠT". 418 → HALT.
- **Nêu nến tới trễ quá 2 phút** trong 5 ngày: dấu hiệu máy ngủ hoặc mất mạng lúc nến đóng. Chỉ để xem, không đổi kết quả; máy ngủ giữa giờ rồi dậy trước khi nến đóng thì không thấy ở đây.
- **Chạy thật (sàn thật, DB nháp):** nạp 45.260 nến rồi so, khớp hết, 9 giây. Cố ý sửa một giá đóng lệch 0,1 của năm 2025, xóa hai nến H1 và một nến D1: báo đúng cả bốn chỗ.
- **Chạy được trên máy Windows trước khi cài bản mới:** đã thử chép riêng file vào container chạy code của bản `67636f0`. Container thử dùng image cũ trên máy Mac gắn code bản đó vào, không phải đúng image của máy Windows.
- **Kiểm:** 57 test mới; phá thử 54 chỗ, lượt đầu lọt 4 (đã thêm test), lượt cuối bắt hết. Đủ bộ backend: chạy 4 nhóm thì Docker trên Mac ngắt kết nối (lỗi đã biết), chạy lại các file bị dính thì đạt hết. Chưa chạy nhóm test dựng image (`CT_TEST_DOCKER`) ở máy; CI có chạy.
- **Chưa biết:** kết quả trên kho thật của máy Windows.

### 2026-12-25 — ING-11: nghe thông báo Binance suốt ngày, lưu và hiện lên trang

- **Đã làm:** luồng nền riêng `AnnouncementFeed`, mỗi kết nối nghe 23 giờ rồi nối lại (sàn ngắt sau 24 giờ); migration 0021 thêm nguồn `BINANCE_NEWS` và cột `category`; `GET /api/official/news` thêm `binance` (20 thông báo mới nhất) và `binance_feed` (có đang nghe không, từ lúc nào); thẻ Tin chính thức hiện chữ gốc tiếng Anh, mục Delisting và Maintenance tô vàng.
- **Chỉ để đọc.** Không chặn lệnh, không báo Telegram: chưa thấy thông báo thật nào nên chưa biết sàn ghi giờ bảo trì ra sao. Muốn chặn theo thông báo thì phải người dùng duyệt.
- **Sàn chỉ gửi một lần, không hỏi lại được.** Thông báo ra lúc mất kết nối là mất hẳn, nên trang luôn ghi nghe từ lúc nào, và chỉ nói "chưa có thông báo nào" khi thật sự đang nghe. Đang nghe chỉ được tính khi sàn đã đáp PING.
- **Không bịa:** sàn không gửi địa chỉ trang thông báo → không có link; giờ đăng vô lý → để trống.
- **Lúc biết = lúc ghi được vào DB**, kể cả khi ghi muộn. Ghi lùi về lúc nhận thì bộ quét sự kiện đã đi qua, `ct-replay` sẽ báo lệch.
- **Dùng khóa xem tài khoản thật**, chỉ nối sau khi đã kiểm quyền; đang nghe mà khóa có quyền thừa thì ngắt. Bộ đếm 418 / 429 dùng chung với phần kiểm khóa.
- **Xem trên trình duyệt** với kênh giả, máy tính và điện thoại: sửa một lỗi, tiêu đề có chữ dài không khoảng trắng làm bảng tràn ngang trên điện thoại.
- **Kiểm:** 25 test mới cho phần nghe; thử đột biến 50 / 50 bị bắt (lượt đầu lọt 1: câu kiểm viết trong hàm sàn giả bị luồng nền nuốt mất, đã sửa để báo đỏ). **Chưa kiểm được:** nhận một thông báo thật.

### 2026-12-25 — ING-11: khóa thật nối được kênh thông báo Binance

- Người dùng chạy `ct-account news` trên máy Windows bằng khóa thật: nối được, sàn đáp 2 lần PING trong 40 giây, **không gửi lời xác nhận đăng ký**, chưa có thông báo nào.
- **Vì sao không có lời xác nhận:** tài liệu chỉ hứa `SUCCESS` cho lệnh `SUBSCRIBE` gửi sau khi nối; bot đăng ký bằng `topic` trong URL. Gửi lệnh đó phải nới luật "`binance_gateway` không gửi gì" (`test_source_uses_only_get`), trong khi package này đang cầm khóa tài khoản thật → **không làm**. Bằng chứng đã đăng ký sẽ là nhận được một thông báo thật.
- `ct-account news <số phút>` (tới 1380) để nghe lâu; thông báo in ra ngay khi nhận, mất kết nối giữa chừng thì nói rõ đã nhận bao nhiêu.

### 2026-12-25 — ING-11: phần nghe kênh thông báo Binance (DEC-18), chưa gắn vào bot

- **Theo tài liệu Binance** (đọc 25/12): WebSocket có ký `wss://api.binance.com/sapi/wss`, chủ đề `com_announcement_en`, phải tự gửi PING mỗi 30 giây; ngắt nối lại nhiều lần có thể bị cấm IP. Sàn thử nghiệm không có kênh này.
- **Đã viết:** `announcements.py` chỉ nhận, một lần gọi là một kết nối, hỏng thì không tự nối lại; 418 / 429 báo vào bộ đếm chung; lỗi chỉ mang mã ngắn, không lộ chữ ký. Lệnh `ct-account news` nối đúng một lần, nghe 40 giây, không đọc tài khoản.
- **Tài liệu nói hai cách xếp tham số để ký.** URL xếp sẵn theo tên nên hai cách ra cùng một chữ ký; ví dụ trong tài liệu có trong test.
- **Nối thử sàn thật bằng khóa bịa (25/12):** địa chỉ đúng, sàn nhận kết nối rồi gửi `Invalid Api-Key ID.` và đóng. Bản đầu bỏ mất câu này, đã sửa để lệnh thử in ra.
- **Kiểm:** 38 test, có một lượt với máy chủ WebSocket thật ở máy; thử đột biến cùng mẫu tin Telegram, bắt đủ sau khi thêm test. **Chưa thử bằng khóa thật.**
- **Bước sau, khi sàn trả lời đúng:** lưu vào `official_news`, hiện ở thẻ Tin chính thức, chạy tách khỏi luồng tin Fed để hỏng cũng không chặn lệnh.

### 2026-12-22 — ING-04 sửa lỗi: nến vừa đóng bị lưu khi sàn chưa chốt số

- **Lỗi:** từ ING-05, WebSocket báo nến đóng thì bot hỏi REST ngay (0,3–2,4 giây) và lưu luôn. 7 nến hôm nay phải sửa lại (`REVISED`); giá đóng BTC lệch nhiều nhất 5,1 USD. Bản đúng chỉ vào ở lần nạp sau, với H1 là gần một giờ.
- **Đo thật:** nến 1 phút, 9 lần đóng × 2 cặp, hỏi ở 0,1 đến 45 giây sau giờ đóng. Số còn thiếu muộn nhất ở **7 giây**; từ 10 giây trở đi 18/18 lần đều đúng. Kết quả xen kẽ: có lúc 5 giây đúng, 7 giây lại thiếu (có vẻ nhiều máy chủ, cái nhanh cái chậm).
- **Sửa (`candle_sync.py`, `candle_feed.py`):** nến đóng chưa đủ 15 giây (theo giờ sàn) thì không hỏi; từ 15 đến 60 giây chỉ lưu khi hai lần hỏi liền nhau, cách khoảng 5 giây, giống hệt mọi cột; sau 60 giây thì một lần là đủ. Áp dụng cả cho lần nạp đầu và `ct-market sync`. Vẫn tải lại 3 nến cuối ở mỗi lần nạp để phát hiện sàn sửa số.
- **Kiểm tra:** 1326 test backend, đột biến 18/18 (một kiểu lọt ban đầu, đã thêm test).
- **Giới hạn:** nến có trong DB khoảng 20 giây sau giờ đóng (trước là 1–2 giây). Mới đo trong 9 phút, trên nến 1 phút, chưa có lúc sàn quá tải; nếu còn dòng `REVISED` sau khi chạy 5 ngày (Gate) thì tăng thời gian chờ.
- **Kiểm trên nến 1 giờ thật (đóng 09:00 UTC, 16:00 giờ Việt Nam):** bot hỏi lần đầu ở giây 16, lần hai ở giây 21, lưu lúc 09:00:21,8 (BTC) và 09:00:22,0 (ETH). So với số của sàn lúc 09:03: khớp hoàn toàn, không có bản sửa (BTC đóng 45.519,90, 317.674 giao dịch; ETH đóng 1.474,60, 368.690 giao dịch). Trong lúc chờ không sinh đợt chặn mở lệnh nào. `ct-replay` ĐẠT.
- **Sàn chốt nến 1 giờ đó:** số còn thiếu muộn nhất ở giây 3 (BTC) và giây 5 (ETH), từ giây 7 đến 170 đều đúng. Khớp với phép đo trên nến 1 phút, 15 giây vẫn dư.
