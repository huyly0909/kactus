# DNSE API: có thay được vnstock không?

> **Kiểm chứng ngày**: 2026-10-14. Đọc trực tiếp docs, spec và SDK chính thức của DNSE, kèm khoảng 150 call thật không auth. **Chưa có API key DNSE**, nên API chính thức (OpenAPI V2) mới kiểm chứng ở mức docs/spec; riêng việc bắt buộc auth đã probe thật.
> **Liên quan**: [vnstock/README.md](../vnstock/README.md) (cách Kactus đang dùng vnstock; số thứ tự #1–#10 bên dưới khớp §4 của doc đó)

| Doc | Nội dung |
|---|---|
| [01-auth.md](01-auth.md) | Đăng ký, **điều khoản dữ liệu**, cách ký HMAC, rate limit |
| [02-rest-market-data.md](02-rest-market-data.md) | REST chính thức: OHLC, danh mục mã, secdef, trades, quotes, khối ngoại, index |
| [03-realtime-websocket.md](03-realtime-websocket.md) | WebSocket chính thức: channels, giới hạn kết nối, payload |
| [04-unofficial-endpoints.md](04-unofficial-endpoints.md) | API nội bộ không auth: chart-api, bảng giá GraphQL, news/events (senses-api) |

---

## 1. Kết luận

**Không thay được toàn bộ.** DNSE mạnh về **giá** và yếu (hoặc không có) về **dữ liệu doanh nghiệp**.

| Nhóm | Chính thức (OpenAPI V2) | Không chính thức | So với vnstock |
|---|---|---|---|
| Lịch sử giá (OHLC) | ✅ | ✅ ngày từ 2012, đã điều chỉnh | Ngang hoặc tốt hơn |
| Batch / bảng giá | ⚠️ REST mỗi call 1 mã, ✅ WebSocket | ✅ toàn sàn 1 call | Tốt hơn |
| **Realtime stream** | ✅ WebSocket 12 channel | — | **vnstock 4.0.4 không có** |
| Khối ngoại + room | ✅ | chỉ hôm nay | **vnstock trả `None`** |
| News | ❌ | ✅ | vnstock VCI có (không có link bài) |
| Sự kiện quyền | ❌ (chỉ của tài khoản mình) | ✅ | vnstock VCI có |
| Hồ sơ doanh nghiệp | ⚠️ chỉ tên, ngày niêm yết | ✅ | vnstock VCI có |
| **BCTC** | ❌ | ❌ | **Phải giữ vnstock KBS hoặc nguồn khác** |
| **Ratio theo kỳ** | ❌ | chỉ snapshot | vnstock VCI tier free cũng đứng ở 2018 |

**Ba blocker**:
1. **Điều khoản**: dữ liệu từ API chỉ được dùng cho *giao dịch của chính chủ tài khoản*. Phân phối lại cho bên thứ ba, kể cả dữ liệu đã xử lý, cần **văn bản chấp thuận của DNSE** và có thể cả thủ tục với Sở GDCK ([01 §2.1](01-auth.md)). Kactus hiển thị giá cho user nên thuộc diện này.
2. **Phải có tài khoản chứng khoán DNSE** để lấy API key. Phí ❓ chưa công bố.
3. News, events và hồ sơ doanh nghiệp **chỉ có qua API nội bộ**: không tài liệu, không license, có thể bị chặn bất cứ lúc nào ([04 §0](04-unofficial-endpoints.md)).

---

## 2. Đối chiếu với từng vnstock call của Kactus

| # | vnstock (nguồn) | DNSE chính thức | DNSE không chính thức | Thay được? |
|---|---|---|---|---|
| 1 | `Quote.history` (KBS) | `GET /price/ohlc`, 1 mã/call, quota 100k/ngày ([02 §2](02-rest-market-data.md)) | chart-api: FPT `1D` có 3,635 nến từ 2012 trong 1 call; `1` phút chỉ ~92 ngày ([04 §1](04-unofficial-endpoints.md)) | ✅ |
| 2 | `Trading.price_board` (KBS, 50 mã/call) | REST theo từng mã (`secdef` + `trades/latest` + `quotes/latest`), hoặc WS `tick`/`top_price` ([03](03-realtime-websocket.md)) | GraphQL `GetKrxStockInfoBySymbols`, hoặc toàn sàn HOSE (1,351 mã) trong 1.2 s ([04 §3](04-unofficial-endpoints.md)) | ✅ |
| 3 | `Company.news` (VCI) | ❌ | `senses-api/news`: full HTML, có link, mới nhất là hôm nay | ⚠️ chỉ không chính thức |
| 4 | `Company.events` (VCI) | ❌ (`corporate-action-history` chỉ theo tài khoản) | `senses-api/corporate-actions[/history]` | ⚠️ chỉ không chính thức |
| 5 | `Finance.ratio` (VCI) | ❌ | `financial-index`: snapshot, không có lịch sử | ❌ (Kactus đã tự tính P/E từ giá + BCTC) |
| 6 | `Finance.*_statement` (KBS) | ❌ | ❌ (`financial-report/details` trả 400) | ❌ **giữ vnstock** |
| 7 | `Listing.all_symbols` (KBS) | `GET /market/instruments`, **có `marketId`** (catalog KBS thiếu sàn) | `market-api/tickers`: sàn, loại mã, ngành, GICS | ✅ |
| 8 | `Listing.symbols_by_group` (KBS) | `/market/instruments?indexName=VN30` | `chart-api/symbols?type=VN30` | ✅ |
| 9 | `company.overview` (VCI, deprecated) | ⚠️ chỉ `name`, `shortName`, `listedDate` | `senses-api/company-information` (~50 field) | ⚠️ chỉ không chính thức |
| 10 | `Trading.foreign_trade` (đang tắt) | `GET /price/{sym}/foreign-trading` (≤ 1 ngày/call) + WS `foreign` | GraphQL, chỉ hôm nay | ✅ **mở lại được** |

**Rate limit**:
- vnstock free: 60 req/phút, tối đa 10k/ngày, **chung cho mọi call**; vượt thì `sys.exit()`.
- DNSE: quota tính **riêng từng endpoint** (OHLC 50k/giờ, 100k/ngày); vượt thì trả HTTP 429/403 bình thường ([01 §5](01-auth.md)).

---

## 3. Đề xuất

1. **Hỏi DNSE trước khi viết code** (hello@dnse.com.vn hoặc [Discord](https://discord.gg/N7vtABhYqT)):
   - (a) Có chấp thuận cho Kactus hiển thị dữ liệu cho user không?
   - (b) Phí là bao nhiêu?
   - (c) `/price/ohlc` có lịch sử bao xa, giá đã điều chỉnh chưa?
2. **Nếu DNSE chấp thuận**, thay phần giá bằng OpenAPI V2 và giữ vnstock cho phần doanh nghiệp:
   - Quotes, OHLC, catalog, khối ngoại: chuyển sang OpenAPI V2.
   - Realtime: thêm 1 WS client trong `kactus-data-plane` (1 worker sẵn có), đẩy nudge qua Redis → SSE ([03 §4](03-realtime-websocket.md)).
   - Giữ vnstock (KBS/VCI) cho BCTC, news, events.
   - Seam để thay: `_raw_*` trong `sources/stock/market.py` và việc chọn nguồn trong `portfolio/provider.py` ([vnstock §1](../vnstock/README.md)).
3. **Không đưa API nội bộ (doc 04) vào production** khi chưa có văn bản của DNSE. Chỉ dùng cho research hoặc backfill một lần (giống `labenry-lab/gold/`).
4. Việc này **gấp hơn** bình thường vì vnstock và vnai đang bị PyPI quarantine: cài mới đang fail ([vnstock §0](../vnstock/README.md)).

---

## 4. Link chính thức để review

| Chủ đề | Link |
|---|---|
| Portal OpenAPI V2 | https://developers.dnse.com.vn/docs/guide/intro/api_platform/ |
| Đăng ký API key | https://developers.dnse.com.vn/docs/guide/intro/register_guide/ |
| Xác thực (HMAC, trading token) | https://developers.dnse.com.vn/docs/guide/intro/authentication/ |
| Rate limits | https://developers.dnse.com.vn/docs/guide/ratelimits/ |
| WebSocket market data | https://developers.dnse.com.vn/docs/guide/market-data/connect/ · https://developers.dnse.com.vn/docs/sdk/build_websocket/ |
| Enum (board, index, sàn) | https://developers.dnse.com.vn/docs/guide/enum/market_data |
| Changelog | https://developers.dnse.com.vn/docs/changelog/ |
| Sandbox | https://developers.dnse.com.vn/docs/guide/sandbox/ |
| **Điều khoản LightSpeed API** | https://hdsd.dnse.com.vn/die-u-khoa-n-di-ch-vu-dnse/dieu-khoan-san-pham-dich-vu/dieu-khoan-san-pham-lightspeed-api.md |
| Spec YAML | https://cdn.entrade.com.vn/dnse-openapi/doc/dnse-openapi-2026-07-23.yaml · [2026-09-15 (GitHub)](https://github.com/dnse-tech/openapi-sdk/blob/main/spec/dnse-openapi-2026-09-15.yaml) |
| SDK chính thức (Python/JS) | https://github.com/dnse-tech/openapi-sdk |
| Docs V1 (legacy, MQTT) | https://hdsd.dnse.com.vn/san-pham-dich-vu/dnse-lightspeed-api/tai-lieu-lightspeed-api-v1.md |
