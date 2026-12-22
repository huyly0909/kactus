# DNSE — Realtime market data (WebSocket V2)

> **Kiểm chứng ngày**: 2026-10-14. Nguồn: [Market data / connect](https://developers.dnse.com.vn/docs/guide/market-data/connect/), [SDK / build_websocket](https://developers.dnse.com.vn/docs/sdk/build_websocket/), [changelog](https://developers.dnse.com.vn/docs/changelog/), và SDK chính thức [`python/dnse/websocket/`](https://github.com/dnse-tech/openapi-sdk/tree/main/python/dnse/websocket). **Chưa kết nối thật** vì chưa có key; payload bên dưới lấy từ docs DNSE.
> **Liên quan**: [README](README.md) · [01-auth.md](01-auth.md) · [02-rest-market-data.md](02-rest-market-data.md)

---

## 1. Kết nối & xác thực

```
wss://ws-openapi.dnse.com.vn/v1/stream?encoding=json      # hoặc encoding=msgpack (nhẹ hơn)
```
URL lấy từ SDK [`client.py`](https://github.com/dnse-tech/openapi-sdk/blob/main/python/dnse/websocket/client.py): `f"{base_url}/v1/stream?encoding={encoding}"`.

1. Server gửi `{"action":"welcome","session_id":...}` và chờ client auth trong **30 giây**.
2. Client gửi:
   ```json
   {"action":"auth","api_key":"<KEY>","signature":"<hex>","timestamp":1791950000,"nonce":"1791950000123456"}
   ```
   Cách ký **khác REST**: `hex(HMAC-SHA256(secret, f"{api_key}:{timestamp}:{nonce}"))`, với timestamp tính bằng giây và nonce tính bằng micro giây. Không ký path, không dùng Base64. Xem SDK [`auth.py`](https://github.com/dnse-tech/openapi-sdk/blob/main/python/dnse/websocket/auth.py).
3. Server trả `auth_success`. Client subscribe:
   ```json
   {"action":"subscribe","channels":[{"name":"tick.G1.json","symbols":["FPT","VCB"]}]}
   ```
   `unsubscribe` dùng cùng shape. Mã chứng khoán phải **viết hoa**.

---

## 2. Channels

| Channel | Nội dung | Kiểu |
|---|---|---|
| `security_definition.{boardId}.{enc}` | Giá tham chiếu, trần, sàn, trạng thái mã (BOD ~08:00 & ~20:00) | Batch |
| `tick.{boardId}.{enc}` | Khớp lệnh: giá, KL, lũy kế ngày, O/H/L | Real-time |
| `tick_extra.{boardId}.{enc}` | Như `tick`, thêm mua/bán chủ động và giá khớp TB | Real-time |
| `top_price.{boardId}.{enc}` | Sổ lệnh: HOSE **3** bước giá, HNX/UPCOM **10** bước | Real-time |
| `ohlc.{resolution}.{enc}` | Nến đang hình thành (1, 3, 5, 15, 30, 1H, 1D, 1W) | Real-time |
| `ohlc_closed.{resolution}.{enc}` | Nến đã đóng, không đổi sau đó | Periodic |
| `expected_price.{boardId}.{enc}` | Giá/KL dự khớp ATO/ATC | Real-time |
| `market_index.{indexName}.{enc}` | Chỉ số (VNINDEX, VN30, HNX, UPCOM…), cập nhật mỗi **5 giây** | Periodic |
| `foreign.{boardId}.{enc}` | Khối ngoại mua/bán, lũy kế, **room còn lại** | Real-time |
| `estimated_market_index.VN30.{enc}` | VN30 dự tính (chỉ có VN30) | Real-time |
| `session.{productGrpId}.{boardId}.{enc}` | Trạng thái phiên | Real-time |
| `market_index_influence.{index}.{1\|7\|14\|30}.{enc}` | Top mã ảnh hưởng chỉ số | Real-time |

- `boardId`: `G1` lô chẵn · `G3` PLO · `G4` lô lẻ · `T1/T3/T4/T6` thỏa thuận ([enum](https://developers.dnse.com.vn/docs/guide/enum/market_data)).
- Với phái sinh, OHLC nhận `symbolType` (`VN30F1M`), không nhận mã (`41I1G4000`).

**Payload `tick`** (lấy từ docs):
```jsonc
{"marketId": "STO", "boardId": "G1", "isin": "VN000000HPG4", "symbol": "HPG",
 "matchPrice": 24.35, "matchQtty": 40, "totalVolumeTraded": 1184240,
 "grossTradeAmount": 287.17458, "highestPrice": 24.35, "lowestPrice": 24.15, "openPrice": 24.25,
 "tradingSessionId": "40", "time": {"Seconds": 1779762571, "Nanos": 101000000}}
```
- Giá tính bằng **nghìn VND**, giống OHLC của KBS trong vnstock.
- Docs không ghi đơn vị của `grossTradeAmount`. Mẫu trên khớp với đơn vị ~10⁸ VND (1,184,240 × 24.25k ≈ 28.7 tỷ). ❓ Cần đối chiếu khi có dữ liệu thật.
- `time` là `{Seconds, Nanos}` UTC, nên `event_dt` suy ra trực tiếp, **không cần** chuyển từ giờ VN (xem [timezone rule](../../.claude/rules/timezone.md)).

**Payload `ohlc`**: `{"time","open","high","low","close","volume","symbol","resolution","lastUpdated","type":"STOCK|DERIVATIVE|INDEX"}`.

⚠️ **Breaking change 2026-04-07** ([changelog](https://developers.dnse.com.vn/docs/changelog/)): field đổi từ snake_case sang camelCase (`board_id` → `boardId`), enum đổi từ số sang chuỗi. DNSE đổi format mà không đổi URL, nên client phải parse lỏng.

---

## 3. Giới hạn & vòng đời kết nối

| | Giá trị | Nguồn |
|---|---|---|
| Kết nối | **10 connections/user** | [connect](https://developers.dnse.com.vn/docs/guide/market-data/connect/), changelog 2026-09-08 |
| Stream | **200 streams/connection** (ví dụ `auth_success` lại ghi `subscriptions_max: 100`, mâu thuẫn) | như trên |
| Tin nhắn | `messages_per_second: 100` (trong ví dụ `auth_success`) | [build_websocket](https://developers.dnse.com.vn/docs/sdk/build_websocket/) |
| Tuổi thọ | Tối đa **8 giờ**: server gửi `connection_expired` / `MAX_DURATION_EXCEEDED` rồi đóng với close 1008. Client cần reconnect và subscribe lại | connect, build_websocket |
| Heartbeat | Server PING mỗi 3 phút. Client phải PONG trong 60 giây, nếu không bị đóng với close 1008. Client đọc chậm, đầy queue thì bị đóng với close 1013 | build_websocket |
| Auth | Timestamp lệch tối đa ±5 phút; nonce không được dùng lại | build_websocket |

**Ước tính cho toàn thị trường** (giả định *1 stream = 1 cặp channel × mã*, ❓ chưa xác minh): 10 × 200 = **2,000 stream/user**. Như vậy đủ cho **1** channel (ví dụ `top_price`) trên khoảng 1,600 mã HOSE/HNX/UPCOM, nhưng không đủ cho 2. Chỉ stream watchlist (union các portfolio) thì dư.

---

## 4. Áp dụng vào Kactus

- **Đặt ở `kactus-data-plane`**: 1 worker, 1 replica, nên chỉ có 1 WS client và không nhân đôi kết nối. Nhận `tick`/`top_price` cho watchlist union, ghi `stock_price_board`, rồi bắn nudge qua Redis pub/sub sang SSE (cùng đường portfolio đang dùng, CLAUDE.md §Redis).
- Thay được cron quotes hằng giờ (vnstock #2 `Trading.price_board`) bằng push realtime. Quote vẫn **mỗi lần 1 mã** (xem [02 §3](02-rest-market-data.md)), nên REST chỉ dùng để backfill.
- Điều kiện tiên quyết: chấp thuận phân phối lại từ DNSE ([01 §2.1](01-auth.md)).

---

## 5. Legacy: MQTT (V1 / trước KRX), không dùng cho tích hợp mới

- **V1 (KRX)**:
  - Kết nối: `wss://datafeed-lts-krx.dnse.com.vn:443/wss`.
  - Đăng nhập: username = `investorId` (lấy từ `/user-service/api/me`), password = JWT (lấy từ `POST https://api.dnse.com.vn/user-service/api/auth`).
  - Topic dạng `plaintext/quotes/krx/mdds/{stockinfo|topprice|tick}/v1/roundlot/symbol/{symbol}`, `plaintext/quotes/krx/mdds/index/{indexName}`, `plaintext/quotes/krx/mdds/v2/ohlc/{stock|derivative|index}/{resolution}/{symbol}`.
  - Docs: [tai-lieu-lightspeed-api-v1](https://hdsd.dnse.com.vn/san-pham-dich-vu/dnse-lightspeed-api/tai-lieu-lightspeed-api-v1.md).
- **Trước KRX**: `wss://datafeed-lts.dnse.com.vn:443/wss`. Docs: [topics](https://hdsd.dnse.com.vn/san-pham-dich-vu/lightspeed-api-truoc-krx/iii.-market-data/2.-dac-ta-thong-tin-cac-message/2.2.-topics.md).
