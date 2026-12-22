# DNSE — REST market data (OpenAPI V2)

> **Kiểm chứng ngày**: 2026-10-14. Nguồn chính là spec chính thức [dnse-openapi-2026-09-15.yaml](https://github.com/dnse-tech/openapi-sdk/blob/main/spec/dnse-openapi-2026-09-15.yaml), đã parse toàn bộ `paths`. Thêm vào đó là các trang reference `https://developers.dnse.com.vn/docs/dnse/<slug>`. **Chưa có API key**, nên response mẫu là `example` trong spec, không phải dữ liệu gọi thật.
> **Liên quan**: [README](README.md) · [01-auth.md](01-auth.md) (cách ký request, rate limit) · [03-realtime-websocket.md](03-realtime-websocket.md)

---

## 1. Endpoint market data

Tất cả đều là `GET https://openapi.dnse.com.vn<path>` và đều phải ký HMAC ([01 §3](01-auth.md)). Doc của từng endpoint nằm ở `https://developers.dnse.com.vn/docs/dnse/<slug>`.

| Dữ liệu | Path | Params chính (`*` = bắt buộc) | Slug |
|---|---|---|---|
| **Lịch sử nến OHLC** (stock / phái sinh / index) | `/price/ohlc` | `symbol`*, `type`=STOCK\|DERIVATIVE\|INDEX, `resolution`*=1,3,5,15,30,1h,1D,1W, `from`*/`to`* (unix giây) | [get-ohlc-history](https://developers.dnse.com.vn/docs/dnse/get-ohlc-history) |
| **Danh mục mã** | `/market/instruments` | `symbol` (list phân cách dấu phẩy), `marketId`=STO\|STX\|UPX\|DVX\|HCX, `securityGroupId`=ST\|EF\|EW\|FU\|BS, `indexName`=VN30\|VN100\|HNX30, `limit`, `page` | [get-instruments](https://developers.dnse.com.vn/docs/dnse/get-instruments) |
| Tham chiếu / trần / sàn / trạng thái | `/price/{symbol}/secdef` | `boardId` | [get-symbol-secdef](https://developers.dnse.com.vn/docs/dnse/get-symbol-secdef) |
| Giá đóng cửa | `/price/{symbol}/close` | `boardId` | [get-price-symbol-close](https://developers.dnse.com.vn/docs/dnse/get-price-symbol-close) |
| Khớp lệnh gần nhất | `/price/{symbol}/trades/latest` | `boardId` | [get-latest-trades](https://developers.dnse.com.vn/docs/dnse/get-latest-trades) |
| Lịch sử khớp lệnh (tick) | `/price/{symbol}/trades` | `from`*/`to`* (**≤ 1 ngày**), `limit`, `boardId` | [get-history-trades](https://developers.dnse.com.vn/docs/dnse/get-history-trades) |
| Sổ lệnh gần nhất | `/price/{symbol}/quotes/latest` | `boardId` | [get-latest-quotes](https://developers.dnse.com.vn/docs/dnse/get-latest-quotes) |
| Lịch sử sổ lệnh | `/price/{symbol}/quotes` | `boardId`*, `from`*/`to`* (≤ 1 ngày), `limit` | [get-quotes](https://developers.dnse.com.vn/docs/dnse/get-quotes) |
| Khối ngoại + room | `/price/{symbol}/foreign-trading` | `from`*/`to`* (≤ 1 ngày), `limit`, `order`, `boardId` | [get-foreign-trading](https://developers.dnse.com.vn/docs/dnse/get-foreign-trading) |
| KL theo bước giá | `/price/{symbol}/trades/volume-profile` | `time`=YYYY-MM-DD, `boardId` | [get-volume-profile](https://developers.dnse.com.vn/docs/dnse/get-volume-profile) |
| Giá dự khớp ATO/ATC | `/price/{symbol}/expected-price` | `from`*/`to`*, `limit`, `nextPageToken` | [get-expected-price](https://developers.dnse.com.vn/docs/dnse/get-expected-price) |
| Chỉ số (snapshot trong ngày) | `/price/{indexName}/market-index` | `from`/`to` (≤ 1 ngày), `limit`, `nextPageToken` | [get-market-index](https://developers.dnse.com.vn/docs/dnse/get-market-index) |
| Lịch ngày giao dịch | `/market/working-dates` | — | [get-market-working-dates](https://developers.dnse.com.vn/docs/dnse/get-market-working-dates) |
| Trạng thái phiên | `/market/trading-session` | `boardId`, `tscProdGrpId` | [get-session](https://developers.dnse.com.vn/docs/dnse/get-session) |

Ngoài bảng trên, spec chỉ còn các endpoint account/trading. **Không có** endpoint nào cho news, BCTC, ratio, hồ sơ doanh nghiệp, hay lịch sự kiện quyền toàn thị trường. `GET /accounts/{accountNo}/corporate-action-history` chỉ trả sự kiện quyền trên **danh mục của chính tài khoản** gọi API ([get-corporate-action-history](https://developers.dnse.com.vn/docs/dnse/get-corporate-action-history)).

---

## 2. Pull historical: `/price/ohlc`

```http
GET /price/ohlc?symbol=FPT&type=STOCK&resolution=1D&from=1759968000&to=1760400000
```
```json
{"t": [1773715500], "o": [23.8], "h": [23.9], "l": [23.7], "c": [23.75], "v": [2530900], "nextTime": 0}
```
- Response dạng **mảng theo cột** (kiểu TradingView). `t` là unix giây, giá tính bằng **nghìn VND**.
- `nextTime ≠ 0` nghĩa là response bị cắt. Gọi lại với `from=nextTime` cho tới khi nhận `nextTime = 0`.
- **Mỗi call 1 mã.** Quota OHLC là 50k/giờ và 100k/ngày, nên pull lịch sử ~1,600 mã chỉ tốn vài nghìn call.
- Index dùng cùng endpoint với `type=INDEX&symbol=VNINDEX`.
- ❓ **Docs không ghi**: lịch sử có từ năm nào, mỗi call được lấy tối đa bao xa, giá đã **điều chỉnh** cổ tức/chia tách hay chưa. Cần kiểm khi có key.
- Chart-api công khai của DNSE trả response cùng shape và đã được đo thật: ngày từ 2012, 1 phút chỉ khoảng 92 ngày, **giá đã điều chỉnh** ([04 §1](04-unofficial-endpoints.md)). OpenAPI rất có thể dùng chung backend, nhưng ❓ chưa chứng minh.

---

## 3. Batch data: không có bảng giá nhiều mã

| Nhu cầu | V2 REST | Ghi chú |
|---|---|---|
| Danh mục toàn thị trường | ✅ `/market/instruments` có phân trang, lọc theo `marketId`, `indexName` | Thay `Listing.all_symbols` + `symbols_by_group`. Có thêm `marketId` (sàn), là thứ catalog KBS đang thiếu ([vnstock §5.6](../vnstock/README.md)) |
| Nhiều mã trong 1 call | Chỉ `instruments` nhận list | `secdef`, `trades/latest`, `quotes/latest`, `foreign-trading` đều theo **path `/{symbol}`** |
| Bảng giá N mã | ❌ phải gọi N × (`secdef` + `trades/latest` [+ `quotes/latest`]) | Quota 1k/giờ của `secdef` sẽ hết trước. Với toàn thị trường, nên dùng **WebSocket** ([03](03-realtime-websocket.md)). API nội bộ GraphQL lấy được toàn sàn trong 1 call, nhưng không chính thức ([04 §3](04-unofficial-endpoints.md)) |
| Intraday nhiều ngày | `trades`, `quotes`, `foreign-trading`, `market-index`: `from`/`to` **≤ 1 ngày** | Phải lặp theo ngày |

Đối chiếu với vnstock `Trading.price_board(symbols_list)`: 50 mã/call ([vnstock §4](../vnstock/README.md)). Watchlist ~50 mã trên DNSE REST tốn khoảng 100–150 call cho mỗi lần quét. Mức này vẫn nằm trong quota nếu chạy cron hằng giờ.

---

## 4. Response mẫu (lấy từ `example` trong spec)

**`/market/instruments`**
```json
{"data": [{"symbol": "ACB", "marketId": "STO", "securityGroupId": "ST", "symbolType": "", "listedDate": "2020-12-09",
           "shortName": "Ngân hàng Á Châu", "name": "Ngân hàng TMCP Á Châu", "indexName": ["VN100", "VN30"]}],
 "total": 1, "page": 1, "pageSize": 100}
```

**`/price/{symbol}/secdef`**
```json
[{"marketId": "STO", "boardId": "G1", "symbol": "HPG", "basicPrice": 94.1, "ceilingPrice": 100.6, "floorPrice": 87.6,
  "securityStatus": "NO_HALT", "symbolAdminStatusCode": "NRM", "listingDate": "2007-11-15T00:00:00Z", "time": "2026-08-04 08:00:24.008"}]
```

**`/price/{symbol}/trades/latest`**
```json
{"trades": [{"symbol": "ACB", "matchPrice": 23.35, "matchQtty": 20, "side": "SELL", "avgPrice": 23.435,
             "totalVolumeTraded": 427980, "grossTradeAmount": 100.295515, "highestPrice": 23.55, "lowestPrice": 23.35,
             "openPrice": 23.5, "time": "2026-05-27 09:43:32.706"}]}
```

**`/price/{symbol}/quotes/latest`**: HOSE 3 bước giá, HNX/UPCOM 10 bước
```json
{"quotes": [{"symbol": "ACB", "bid": [{"price": 24.55, "quantity": 60590}, {"price": 24.5, "quantity": 30250}],
             "offer": [{"price": 24.6, "quantity": 10450}, {"price": 24.65, "quantity": 8450}],
             "totalBidQtty": 0, "totalOfferQtty": 0, "time": "2026-05-27 09:49:01.001"}]}
```

**`/price/{symbol}/foreign-trading`**
```json
{"foreigners": [{"symbol": "ACB", "buyVolume": 500, "buyTradedAmount": 49350000, "sellVolume": 200, "sellTradedAmount": 19800000,
                 "totalBuyVolume": 500, "totalSellVolume": 200, "foreignerOrderLimitQuantity": 62397864,
                 "foreignerBuyPossibleQuantity": 265119351, "time": "2026-08-03 11:30:00.091"}]}
```
Kactus đang **tắt** `foreign_trade` vì vnstock 4.0.4 trả `None` ([vnstock §3.2](../vnstock/README.md)). DNSE có dữ liệu này, kèm room.

**`/price/VNINDEX/market-index`** (trích)
```json
{"marketIndices": [{"indexName": "VNINDEX", "valueIndexes": 2735.41, "changedValue": 1003.39, "changedRatio": 57.93,
                    "totalVolumeTraded": 2059678, "fluctuationUpIssueCount": 19, "fluctuationDownIssueCount": 7,
                    "transactionTime": "2026-08-19 15:05:00.108"}],
 "nextPageToken": "eyJ0cmFuc2FjdGlvblRpbWUiOiIyMDI2LTA4LTE5VDA4OjA1OjAwLjEwOFoi..."}
```

---

## 5. Gotchas

1. **Chuỗi `time` của REST là giờ VN, không kèm offset.** Bằng chứng: trong mẫu market-index, `transactionTime` là `"2026-08-19 15:05:00.108"`, còn `nextPageToken` base64-decode ra `{"transactionTime":"2026-08-19T08:05:00.108Z",...}`, tức lệch đúng +7h. Vì vậy phải giữ native và tính `event_dt` bằng `to_event_dt` ([timezone rule](../../.claude/rules/timezone.md)). Ngược lại, `t` của OHLC và `time.Seconds` của WebSocket là unix, tức đã là UTC.
2. **Giá tính bằng nghìn VND** ở mọi nơi (OHLC, secdef, trades, quotes). Riêng `foreign-trading.*TradedAmount` tính bằng **VND**. Docs không ghi đơn vị `grossTradeAmount` (❓).
3. **GET hay POST `/market/instruments`?** Changelog 2026-09-15 viết *"Bổ sung Endpoint mới POST /market/instruments"*, còn spec và SDK dùng GET.
4. Docs có `type=INDEX` cho `/price/ohlc` nhưng `/market/instruments` không liệt kê mã index. Danh sách index lấy từ [enum](https://developers.dnse.com.vn/docs/guide/enum/market_data): VNINDEX, VN30, VN100, VNXALLSHARE, HNX, HNX30, UPCOM…
5. **Header `version`**: dùng `2026-07-23` hay mặc định `2026-05-07` thì shape market data cũng không đổi. Breaking change chỉ nằm ở phần orders ([versioning](https://developers.dnse.com.vn/docs/guide/versioning/api/)).

---

## 6. Endpoint không chính thức

Có các API nội bộ không cần auth, gồm chart-api, bảng giá GraphQL toàn sàn, và news/events trong senses-api. Chúng phủ được những phần OpenAPI thiếu, nhưng không có tài liệu và không có license. Xem [04-unofficial-endpoints.md](04-unofficial-endpoints.md).
