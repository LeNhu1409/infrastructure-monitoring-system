# Gửi thông báo cảnh báo qua Telegram (tùy chọn)

Có hai cách tích hợp: Alertmanager gửi trực tiếp bằng `telegram_configs`
(`config/alertmanager.telegram.example.yml`), hoặc dùng relay nội bộ đã xác thực
với cấu hình mẫu `config/alertmanager.relay.example.yml`. Relay không publish
cổng ra host; Alertmanager gọi `http://telegram-relay:8085/` trong Compose
network và phải cung cấp Bearer shared secret.

## Profile tùy chọn và kiểm tra credential

Compose nội suy biến của mọi service trước khi lọc profile, nên không thể đặt
`${TELEGRAM_CHAT_ID:?...}` theo điều kiện profile. Khi không bật Telegram,
`docker compose config --quiet` không cần Telegram credential; mật khẩu Grafana
vẫn cần được cấu hình như bình thường.

Khi bật relay bằng `--profile telegram`, command khởi động kiểm tra
`TELEGRAM_CHAT_ID`, `TELEGRAM_RELAY_SHARED_SECRET` và file token không rỗng
trước khi chạy relay. Thiếu credential sẽ in lỗi rõ ràng và thoát mã 2.

Kiểm tra cấu hình không bật Telegram:

```bash
docker compose config --quiet
```

Sau khi đã cấu hình credentials thật, bật relay:

```bash
docker compose --profile telegram up -d telegram-relay
```

`docker compose --profile telegram config --quiet` chỉ kiểm tra cấu hình; Compose
không kiểm tra credential theo profile tại bước này. Guard được thực thi khi
container relay khởi chạy.

## Cấu hình relay được xác thực

1. Tạo `secrets/telegram_token` chứa bot token và
   `secrets/telegram_relay_shared_secret` chứa một shared secret ngẫu nhiên.
   Thư mục `secrets/` được ignore bởi Git.
2. Trong `.env` cục bộ, đặt `TELEGRAM_CHAT_ID` và
   `TELEGRAM_RELAY_SHARED_SECRET` bằng cùng giá trị với file shared secret.
   Không commit `.env` hoặc bất kỳ file secret nào.
3. Dùng `config/alertmanager.relay.example.yml` làm cấu hình Alertmanager cục bộ
   (Compose mount `config/alertmanager.yml`); file credential bên trong phải là
   `/etc/alertmanager/secrets/telegram_relay_shared_secret`.
4. Bật `telegram-relay` bằng profile trên. Relay bind trong container network;
   Compose không publish `8085` ra host. Shared secret bảo vệ webhook, nhưng
   người có quyền truy cập Docker host vẫn có thể xem environment của container.

## Đo độ trễ và trạng thái gửi

1. **Detection latency:** ghi timestamp injection bằng chính kịch bản rồi chạy
   `python tools/measure_alert_latency.py --alertname ServiceDown --failure-injected-at <UTC_TIMESTAMP>`.
   Script ghi `detection_latency_seconds` sau khi Prometheus trả thấy `ALERTS ... alertstate="firing"`.
2. **Relay-to-API latency:** relay ghi thời điểm nhận webhook, phản hồi API và
   `notification_latency_ms` trong `scenarios/results/telegram_events.jsonl`.
   Đây là thời gian từ lúc relay nhận webhook đến phản hồi Telegram API, không
   bao gồm thời gian Alertmanager xếp hàng hoặc `group_wait`.
3. `relay_accepted: true` chỉ xác nhận request đã được relay chấp nhận/ghi nhận.
   `telegram_api_confirmed: true` chỉ xác nhận HTTP 200 cùng JSON `"ok": true`
   từ Telegram API. `recipient_visibility` luôn là `unconfirmed`; API không
   chứng minh người nhận đã nhìn thấy tin nhắn.

Chạy relay độc lập trên host (chỉ để phát triển; cần đặt cả hai secret trong
environment trước khi khởi chạy):

```bash
TELEGRAM_BOT_TOKEN_FILE=secrets/telegram_token \
TELEGRAM_CHAT_ID=-1001234567890 \
TELEGRAM_RELAY_SHARED_SECRET="replace-with-a-random-local-secret" \
TELEGRAM_EVENT_LOG=scenarios/results/telegram_events.jsonl \
python tools/telegram_relay.py
```

> Chỉ dùng **bot và nhóm Telegram test của nhóm**. Không commit token, không dùng kênh của VNPT.

## 1. Tạo bot và lấy chat_id
1. Trên Telegram nhắn `@BotFather`, gõ `/newbot`, đặt tên, nhận **token**.
2. Tạo nhóm test, thêm bot vào nhóm, gửi một tin bất kỳ trong nhóm.
3. Mở trên trình duyệt `https://api.telegram.org/bot<TOKEN>/getUpdates` và lấy `chat.id` (nhóm thường là số âm).

## 2. Đặt token ngoài Git
```bash
mkdir secrets
echo "<TOKEN>" > secrets/telegram_token   # thư mục secrets/ đã nằm trong .gitignore
echo "<RANDOM_SHARED_SECRET>" > secrets/telegram_relay_shared_secret
```

## 3. Bật cấu hình
1. Với relay, chọn cấu hình `config/alertmanager.relay.example.yml` cho Alertmanager cục bộ và đặt cùng shared secret trong `.env` và file credential.
2. Với cấu hình Telegram native, sửa `chat_id` trong `config/alertmanager.telegram.example.yml`; dùng `bot_token_file` thay token literal.
3. Kiểm tra cú pháp rồi nạp lại:
```bash
docker compose exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
docker compose up -d alertmanager
```

## 4. Thử
Chỉ sau khi đã chọn chủ động thử live trong lab, chạy
`bash scenarios/vm/03_service_down_vm.sh`; xác nhận API phản hồi và kiểm tra
thực tế nhóm Telegram test nếu cần chứng minh người nhận đã nhìn thấy tin.

## Lưu ý
- Mất khoảng `group_wait` (10s) + thời gian `for:` mới có tin đầu tiên.
- Lộ token: vào `@BotFather` chọn `/revoke` để cấp token mới.
- Không expose relay ra Internet. Nếu request thất bại, kiểm tra status code và
  event log; không suy luận người nhận đã thấy tin chỉ từ API confirmation.
