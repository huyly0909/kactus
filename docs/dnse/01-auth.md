# DNSE — Đăng ký, xác thực, rate limit

> **Kiểm chứng ngày**: 2026-10-14. Đọc trực tiếp developers.dnse.com.vn, spec YAML chính thức, và SDK chính thức [dnse-tech/openapi-sdk](https://github.com/dnse-tech/openapi-sdk). **Chưa có API key**, nên các response trong doc này lấy từ docs/spec của DNSE. Probe thật chỉ có ở §3.3 (gọi không kèm key).
> **Liên quan**: [README](README.md) · [02-rest-market-data.md](02-rest-market-data.md) · [03-realtime-websocket.md](03-realtime-websocket.md)

---

## 1. Ba thế hệ API, chỉ dùng V2

| Thế hệ | Auth | Host | Trạng thái |
|---|---|---|---|
| **V2: DNSE OpenAPI** ("LightSpeed API V2") | API Key + Secret, ký HMAC-SHA256 | REST `https://openapi.dnse.com.vn`, WS `wss://ws-openapi.dnse.com.vn` | ✅ hiện hành |
| V1 (KRX) | user/pass → JWT 8h | `api.dnse.com.vn`, MQTT `datafeed-lts-krx.dnse.com.vn` | legacy |
| Trước KRX | JWT | `services.entrade.com.vn`, MQTT `datafeed-lts.dnse.com.vn` | legacy |

Docs: [V2 platform](https://developers.dnse.com.vn/docs/guide/intro/api_platform/) · [V1 (hdsd)](https://hdsd.dnse.com.vn/san-pham-dich-vu/dnse-lightspeed-api/tai-lieu-lightspeed-api-v1.md) · [trước KRX](https://hdsd.dnse.com.vn/san-pham-dich-vu/lightspeed-api-truoc-krx/iii.-market-data/2.-dac-ta-thong-tin-cac-message/2.1.-moi-truong.md)

---

## 2. Đăng ký

- **Bắt buộc có tài khoản chứng khoán DNSE** ([FAQ](https://developers.dnse.com.vn/docs/guide/faq/)).
- **Cá nhân đăng ký online**:
  1. Vào entradex.dnse.com.vn → Họ tên → Thông tin tài khoản → **LightSpeed API**.
  2. Chọn **1** phương thức 2FA: Smart OTP hoặc Email OTP.
  3. Bấm Đăng ký, nhập OTP.
  4. Nhận **API Key + API Secret**. Secret **chỉ hiện 1 lần**. Tạo lại key thì cặp cũ bị vô hiệu ngay.

  Nguồn: [register_guide](https://developers.dnse.com.vn/docs/guide/intro/register_guide/).
- **Tổ chức** đăng ký bằng giấy qua CSKH ([hdsd V2](https://hdsd.dnse.com.vn/san-pham-dich-vu/dnse-lightspeed-api/dnse-lightspeed-api-v2.md)).
- **Phí**: không có trang chính thức nào nêu phí API. ❓ **Chưa xác minh, cần hỏi DNSE.**
- **Sandbox** (có từ 2026-09-08):
  - REST `https://sb-openapi.dnse.com.vn`, WS `wss://ws-sb-openapi.dnse.com.vn`.
  - Dùng key riêng, dữ liệu giả lập.
  - Phải đăng ký production trước ([sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/)).
- Hỗ trợ: Discord https://discord.gg/N7vtABhYqT

### 2.1 ⚠️ Điều khoản dữ liệu (chặn use case của Kactus)

[Điều khoản sản phẩm LightSpeed API](https://hdsd.dnse.com.vn/die-u-khoa-n-di-ch-vu-dnse/dieu-khoan-san-pham-dich-vu/dieu-khoan-san-pham-lightspeed-api.md), trích nguyên văn:

> **đ)** Khách hàng cam kết mọi thông tin hay dữ liệu nhận được từ Dịch vụ Lightspeed API **chỉ được phục vụ cho mục đích giao dịch chứng khoán của Khách hàng**. Khách hàng không được sử dụng cho mục đích khác, **không được cung cấp cho bên thứ ba** nào khác một phần hay toàn bộ các thông tin (bao gồm thông tin nguyên bản nhận được từ API và **thông tin đã được xử lý** từ thông tin nguyên bản đó). Mọi trường hợp Khách hàng cung cấp dịch vụ, phân phối lại cho bất kỳ bên thứ ba nào khác […] **phải có thông báo bằng văn bản và phải được sự chấp thuận của DNSE**, đồng thời […] tuân thủ mọi yêu cầu, thủ tục liên quan với các Sở giao dịch chứng khoán […] (bao gồm cả việc xin giấy phép […]).

Các điều khoản liên quan khác:

- **d)** Không được đưa thông tin xác thực (key) cho bên thứ ba.
- **e)** DNSE có thể yêu cầu IP riêng, VPN hoặc leased line. Nếu cần vượt hạn mức mặc định, phải xin DNSE chấp thuận.
- **k)** DNSE có quyền ngừng dịch vụ **không cần báo trước**.

→ Kactus hiển thị giá cho user khác, nên **phải có chấp thuận bằng văn bản** của DNSE (và có thể cả Sở GDCK). Riêng việc dùng cho tài khoản/danh mục của chính chủ key thì nằm trong phạm vi cho phép.

---

## 3. Ký request REST (HMAC-SHA256)

Nguồn: [authentication](https://developers.dnse.com.vn/docs/guide/intro/authentication/) · SDK [common.py](https://github.com/dnse-tech/openapi-sdk/blob/main/python/dnse/api/common.py)

Mọi request đều cần các header `X-API-Key`, `X-Signature`, `Date` (RFC1123 UTC, lệch tối đa **±1 phút**). Header `version` là tùy chọn.

**Signing string**: 3 dòng nối bằng `\n`, method và tên field viết thường.
```
(request-target): get /price/ohlc
date: Tue, 14 Oct 2026 05:00:00 +0000
nonce: c9a8f88b472c9721fde161e0d89df8cc
```
- `path` **không gồm query string**: SDK lấy `parse.urlparse(url).path`.
- `nonce` là uuid4 hex 32 ký tự, sinh mới cho mỗi request.
- Cách tính: HMAC-SHA256(secret) → Base64 → chỉ URL-encode `+ / =`.

```
X-Signature: Signature keyId="<API_KEY>",algorithm="hmac-sha256",headers="(request-target) date",signature="<ENC>",nonce="<NONCE>"
```

Python tối thiểu, viết lại theo SDK:
```python
import base64, hashlib, hmac
from datetime import UTC, datetime
from urllib.parse import quote
from uuid import uuid4

def dnse_headers(method: str, path: str, key: str, secret: str) -> dict[str, str]:
    date = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S %z")  # "... +0000"
    nonce = uuid4().hex
    msg = f"(request-target): {method.lower()} {path}\ndate: {date}\nnonce: {nonce}"
    sig = quote(base64.b64encode(hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()).decode(), safe="")
    return {
        "X-API-Key": key, "Date": date, "version": "2026-07-23",
        "X-Signature": f'Signature keyId="{key}",algorithm="hmac-sha256",'
                       f'headers="(request-target) date",signature="{sig}",nonce="{nonce}"',
    }
```

Lỗi auth: `{"status":"error","code":"OA-400","message":"Authorization field missing, malformed or invalid"}`.

### 3.1 Docs chính thức tự mâu thuẫn (cần thử khi có key)

| Điểm | Nguồn A | Nguồn B |
|---|---|---|
| Tên header ngày | Guide và SDK: `Date` | Spec YAML: `X-Aux-Date` (SDK cho override bằng env `DATE_HEADER`) |
| Prefix path | Guide và FAQ: `/openapi/registration/...` | Spec và SDK: không có `/openapi` |
| `version` mặc định | Docs: `2026-05-07` | SDK: `2026-07-23` |

### 3.2 Versioning

Nguồn: [versioning](https://developers.dnse.com.vn/docs/guide/versioning/api/)

- Truyền phiên bản qua header `version: YYYY-MM-DD`.
- `2026-07-23` là bản breaking: `orderId` chuyển sang string, GET orders có phân trang.
- Chưa có chính sách sunset.
- Spec: [2026-05-07](https://cdn.entrade.com.vn/dnse-openapi/doc/dnse-openapi-2026-05-07.yaml) · [2026-07-23](https://cdn.entrade.com.vn/dnse-openapi/doc/dnse-openapi-2026-07-23.yaml) · [mới nhất 2026-09-15 (GitHub)](https://github.com/dnse-tech/openapi-sdk/blob/main/spec/dnse-openapi-2026-09-15.yaml)

### 3.3 Probe thật (không key)

```bash
$ curl -s "https://openapi.dnse.com.vn/price/ohlc?symbol=FPT&resolution=1D&from=1759968000&to=1760400000"
{"status": "error", "message": "X-API-Key header required", "code": "OA-401"}    # HTTP 401
```
Không có đường đọc market data V2 nào không cần key.

---

## 4. Trading token (chỉ khi đặt lệnh, market data không cần)

1. Lấy OTP bằng 1 trong 3 cách:
   - Email OTP: `POST /registration/send-email-otp`, OTP sống 2 phút.
   - Smart OTP trên app, OTP sống 30 giây.
   - Handoff: `POST /registration/smart-otp/handoff`.
2. `POST /registration/trading-token` với body `{"otpType":"email_otp"|"smart_otp","passcode":"..."}` → `{"trading-token":"7ceef658-..."}`, token sống **8h**.
3. Gửi token qua header `trading-token` khi đặt, sửa, hủy lệnh, đóng hoặc đảo vị thế.

Nguồn: [authentication §Xác thực giao dịch](https://developers.dnse.com.vn/docs/guide/intro/authentication/). Kactus không đặt lệnh (CLAUDE.md §Action links: "deliberately no buy/sell"), nên phần này nằm ngoài phạm vi.

---

## 5. Rate limit (theo API key × endpoint)

Nguồn: [ratelimits](https://developers.dnse.com.vn/docs/guide/ratelimits/). Nhóm market data:

| Endpoint | Rate / giờ | Quota / ngày |
|---|---:|---:|
| OHLC | 50,000 | 100,000 |
| Trades, Latest Trades, Quotes, Latest Quotes, Foreign Trading, Expected Price | 10,000 | 100,000 |
| Security Definition, Instruments, Volume Profile, Trading Session, Market Index, Closed Price | 1,000 | 10,000 |
| Working Dates | 100 | 1,000 |

- Vượt rate/giờ → **429** `{"error":"Rate Limit Exceeded"}`.
- Vượt quota/ngày → **403** `{"status":"error","message":"Quota exceeded","code":"OA-401"}`.
- Header trả về: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.

**So với vnstock free** (60/phút = 3,600/giờ, 10,000/ngày, chung cho mọi call; xem [vnstock](../vnstock/README.md) §2.1): DNSE rộng hơn rất nhiều, quota tính **riêng cho từng endpoint**, và lỗi trả về là HTTP status bình thường chứ không phải `sys.exit()`.
