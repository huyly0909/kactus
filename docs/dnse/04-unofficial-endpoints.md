# DNSE — Endpoint công khai KHÔNG chính thức (API nội bộ của web app)

> **Kiểm chứng ngày**: 2026-10-14, khoảng 12:20–14:50 giờ VN, trong phiên giao dịch. Gọi bằng `curl` không auth, khoảng 150 call; tôi đã gọi lại từng endpoint chính trong doc này. Endpoint được tìm bằng cách đọc JS bundle của `banggia.dnse.com.vn` và `entradex.dnse.com.vn`. Bằng chứng có người dùng trước: vnstock nhánh `legacy` từng có `source='DNSE'` gọi chart-api ([technical.py](https://github.com/thinh-vu/vnstock/blob/legacy/vnstock/technical.py)).
> **Liên quan**: [README](README.md) · [02-rest-market-data.md](02-rest-market-data.md) (API chính thức tương ứng)

---

## 0. ⚠️ Đọc trước khi dùng

- **Không có tài liệu, không có SLA, không có điều khoản cho phép dùng.** DNSE có thể đổi hoặc chặn bất cứ lúc nào. Mọi đơn vị và ý nghĩa field trong doc này đều **suy ra từ quan sát**.
- **Pháp lý**: không có license nào cho phép dùng các API này trong app phục vụ người dùng khác. Điều khoản website DNSE ❓ chưa đọc. News là **bài crawl từ báo khác** (`"type": "crawled_news"`, `"domain": "mekongasean.vn"`), nên còn thêm rủi ro bản quyền nội dung.
- Response không có header rate-limit. Load test nhỏ (60 call, 6 song song) vẫn trả 200, nhưng ❓ chưa biết ngưỡng bị chặn.
- **Không dùng** credential WebSocket hardcode trong bundle banggia: đó là credential, không phải API công khai.

---

## 1. chart-api: OHLC lịch sử

```
GET https://services.entrade.com.vn/chart-api/v2/ohlcs/{stock|index|derivative}?symbol=FPT&resolution=1D&from=<unix>&to=<unix>
    (host thay thế, cùng dữ liệu: https://api.dnse.com.vn/chart-api/v2/ohlcs/...)
```
```json
{"t":[1791770400,1791856800],"o":[58.1,57.1],"h":[58.8,57.4],"l":[57.1,56.1],"c":[57.1,56.3],"v":[5930000,6775400],"nextTime":0}
```
Shape **giống hệt** `/price/ohlc` của OpenAPI ([02 §2](02-rest-market-data.md)), nên rất có thể hai bên dùng chung backend. ❓ Điều này chưa được chứng minh.

| Đo được | Kết quả |
|---|---|
| FPT `1D` với `from` = năm 2000 | **3,635 nến, bắt đầu 2012-03-20**, 1 call, 148 KB, 1.8 s, `nextTime: 0`. Không giới hạn khoảng thời gian mỗi call |
| FPT `1` (1 phút) với `from` = 200 ngày trước | 14,230 nến, **chỉ từ 2026-07-14** (khoảng 92 ngày). vnstock legacy cũng ghi giới hạn 90 ngày |
| Độ sâu theo resolution (agent đo) | `1H` từ 2023-10 · `1W` từ 2021-02 · VNINDEX `1D` từ **2000-07-28**, `1` từ 2020-05 · VN30/HNX/HNX30/UPCOM từ 2020-05 · VN100 chỉ từ 2025-08 · VN30F1M từ 2018-08 |
| Resolution hợp lệ | `1, 3, 5, 15, 30, 1H, 1D, 1W`. `60/D/W/M` trả mảng null, `2H/4H/1M` trả rỗng |
| Nhiều mã | `symbol=FPT,VNM` → `400 {"code":"BAD_REQUEST","message":"invalid symbol"}`. Mỗi call **1 mã** |
| Đơn vị | Giá tính bằng **nghìn VND**, volume tính bằng **cổ phiếu** |
| **Điều chỉnh giá** | **Đã điều chỉnh lùi** (cả cổ tức tiền và cổ phiếu), không có tùy chọn lấy giá gốc. Bằng chứng: FPT thưởng cổ phiếu 10:1, GDKHQ 21/09/2026. Các nến trước đó lệch bước giá: `2026-09-18 c=65.18`, `09-10 o=65.73 c=67.73`. Từ 21/09 trở đi giá về đúng bước 0.1 |

Quirks (agent đo):
- Timestamp nến ngày lúc thì `00:00Z`, lúc thì `02:00Z`, nên phải chuẩn hoá về ngày.
- Ngày 2022-12-27 có **2 nến** cho FPT và VNM, cần dedupe.
- Nến ngày của hôm nay chưa có trong phiên.
- Mã đã huỷ niêm yết (FLC, ROS) trả 400, gây survivorship bias.

---

## 2. Danh mục mã

| Endpoint | Kết quả |
|---|---|
| `GET https://api.dnse.com.vn/chart-api/symbols?type=VN30` | `{"symbols":["ACB","BID",…,"VRE"],"total":30}` ✅. Các `type` khác: `stock` (1,884), `HOSE`/`HNX`/`UPCOM`, `VN100`, `HNX30`, `index`, `derivative` |
| `GET https://api.dnse.com.vn/market-api/tickers?_start=0&_end=10000` (lọc được theo `floor=HOSE`, `symbol=FPT`, `include_delisted_stock=true`) | ~2,000 mã/call, có **sàn**, loại (STOCK/ETF/CW/FU/INDEX/BOND), `indexCodes`, ngành và GICS |

```json
{"data":[{"symbol":"FPT","floor":"HOSE","type":"STOCK","isListed":true,"listedDate":"2006-12-13",
  "companyName":"CTCP FPT","companyNameEng":"FPT Corporation","indexCodes":["VN100","VN30"],
  "industry":"Công nghệ và thông tin","sector":"Sản xuất phần mềm","gicsSector":"Công nghệ thông tin", "...": "..."}]}
```

---

## 3. Bảng giá batch: GraphQL `price-api`

```
GET https://api.dnse.com.vn/price-api/query?query=<GraphQL url-encoded>      # web app gửi POST; GET cũng chạy
```
Đã bật schema introspection: có 41 query.

| Query | Đo được |
|---|---|
| `GetKrxStockInfoBySymbols(symbols:[...], board:2){si{...}}` | **Nhiều mã trong 1 call** ✅ |
| `GetKrxStockInfosByProductGroupId(productGroupId:7, board:2)` | **Toàn sàn trong 1 call**: HOSE=7 trả 1,351 dòng (gồm CW và ETF) trong 1.2 s. HNX=8, UPCOM=9 |
| `GetKrxTicksBySymbols`, `GetLatestKrxMarketIndexByIndexName`, `GetAllTradingResultOfForeignInvestor` (khối ngoại **chỉ hôm nay**), `PriceNormalizedDateRange` (hệ số điều chỉnh giá từ 2020-03) | agent gọi 200 |

```bash
Q='{GetKrxStockInfoBySymbols(symbols:["FPT","VCB","HPG"],board:2){si{symbol referencePrice matchPrice changedRatio totalVolumeTraded productGrpId}}}'
curl -s -G --data-urlencode "query=$Q" https://api.dnse.com.vn/price-api/query
```
```json
{"data":{"GetKrxStockInfoBySymbols":{"si":[
  {"symbol":"FPT","referencePrice":56.3,"matchPrice":57,"changedRatio":1.24,"totalVolumeTraded":518070,"productGrpId":"7"},
  {"symbol":"HPG","referencePrice":20.45,"matchPrice":20.5,"changedRatio":0.24,"totalVolumeTraded":576300,"productGrpId":"7"}]}}}
```
Mỗi `si` có khoảng 60 field: tham chiếu/trần/sàn, OHLC, giá khớp, khối ngoại mua/bán, room, KL niêm yết…

⚠️ **Đơn vị khác chart-api**: theo agent đo, `totalVolumeTraded` tính theo **lô 10 cổ phiếu** (bảng giá 395,950 so với chart-api 3,959,500), còn `grossTradeAmount` tính bằng **tỷ VND**.

---

## 4. senses-api: news, sự kiện quyền, hồ sơ, ratio

Base: `https://api-bo.dnse.com.vn/senses-api`

| Route | HTTP | Nội dung |
|---|---|---|
| `/news?symbol=FPT&page=1&page_size=20` | 200 ✅ | **Còn cập nhật** (bài mới nhất là hôm nay). Có full HTML `content`, `publishTime` dạng UTC `Z`, `sensesUrl`. Lùi được khoảng 20 trang (tới 2023) |
| `/corporate-actions/history?symbol=FPT&page=1` | 200 ✅ | FPT có 73 sự kiện: loại, `exRightsDate`, `recordDate` (kèm `+07:00`), tiêu đề |
| `/corporate-actions` | 200 | Sự kiện sắp tới **toàn thị trường** |
| `/company-information?symbol=FPT&language_id=1` (nhận cả `symbols=A,B`) | 200 ✅ | Khoảng 50 field: MST, địa chỉ, vốn điều lệ, kiểm toán, ICB/GICS… |
| `/leaderships?symbol=`, `/share-holders?symbol=` (chỉ top 4) | 200 | Ban lãnh đạo, cổ đông lớn |
| `/v5/financial-info/financial-index?symbol=FPT` | 200 ✅ | **Chỉ snapshot hiện tại**: EPS, ROE, ROA, BVPS, beta… (`pe`/`pb` không có giá trị). **Không có lịch sử** |
| `/financial-report/details`, `/business-result` | **400** ✅ | Endpoint có tồn tại, nhưng bundle web không chứa param đúng |
| `/v2/financial-info` | 200 | **Chết**: dừng ở 2023-Q2, `content` rỗng |
| `/exchange-news` | 200 | **Cũ**: tin mới nhất từ 2023-10 |

```json
// /news?symbol=FPT&page=1&page_size=3 (trích)
[{"id":35288348,"title":"Cổ phiếu FPT về đáy 3 năm, 'hở room ngoại' hơn 20%","content":"<div class=\"mekong-detail-body\">…",
  "publishTime":"2026-10-14T03:20:59.306332Z","type":"crawled_news","domain":"mekongasean.vn",
  "sensesUrl":"https://www.dnse.com.vn/senses/tin-tuc/co-phieu-fpt-ve-ay-3-nam-ho-room-ngoai-hon-20-35288…","symbols":["FPT"]}]
// /corporate-actions/history?symbol=FPT&page=1 (trích)
{"corporateActions":[{"symbol":"FPT","name":"Thưởng cổ phiếu","title":"Thưởng cổ phiếu tỷ lệ 10:1",
  "exRightsDate":"2026-09-21T00:00:00+07:00","recordDate":"2026-09-22T00:00:00+07:00","eventType":1}]}
```
So với vnstock VCI: news của VCI **không có link bài** ([vnstock §5.4](../vnstock/README.md)), còn DNSE có `sensesUrl` và nội dung đầy đủ.

---

## 5. Không tìm thấy ở bất kỳ đâu (kể cả nội bộ)

- **BCTC** (CĐKT / KQKD / LCTT theo kỳ): `financial-report/details` trả 400, `v2/financial-info` đã chết.
- **Ratio theo lịch sử kỳ**: chỉ có snapshot.
- **Khối ngoại lịch sử nhiều ngày**: GraphQL chỉ có hôm nay. OpenAPI chính thức thì có, nhưng mỗi call ≤ 1 ngày ([02](02-rest-market-data.md)).
