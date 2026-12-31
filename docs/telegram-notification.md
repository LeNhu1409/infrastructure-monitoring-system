# Gửi thông báo cảnh báo qua Telegram (tùy chọn)

Alertmanager v0.27.0 hỗ trợ sẵn `telegram_configs` (các trường: `bot_token` hoặc `bot_token_file` (chỉ chọn một), `chat_id`, `parse_mode`, `send_resolved`, `message`). File mẫu: `config/alertmanager.telegram.example.yml`.

## Profile tùy chọn và kiểm tra credential

Compose nội suy biến của mọi service trước khi lọc profile, nên không thể đặt
`${TELEGRAM_CHAT_ID:?...}` theo điều kiện profile. Khi không bật Telegram,
`docker compose config --quiet` không cần Telegram credential; mật khẩu Grafana
vẫn cần được cấu hình như bình thường.

Khi bật relay bằng `--profile telegram`, command khởi động kiểm tra `TELEGRAM_CHAT_ID`
và file token không rỗng trước khi chạy relay. Thiếu một trong hai sẽ in lỗi rõ
ràng và thoát mã 2; Telegram relay chưa khởi động nên không thể gửi thông báo
với cấu hình thiếu.

Kiểm tra cấu hình không bật Telegram:

```bash
docker compose config --quiet
```

Sau khi đã cấu hình credentials thật, bật relay:

```bash
docker compose --profile telegram up telegram-relay
```

`docker compose --profile telegram config --quiet` chỉ kiểm tra cấu hình; Compose
không kiểm tra credential theo profile tại bước này. Guard được thực thi khi
container relay khởi chạy.

## Đo hai độ trễ

1. **Detection latency:** ghi timestamp injection bằng chính kịch bản rồi chạy
   `python tools/measure_alert_latency.py --alertname ServiceDown --failure-injected-at <UTC_TIMESTAMP>`.
   Script ghi `detection_latency_seconds` sau khi Prometheus trả thấy `ALERTS ... alertstate="firing"`.
2. **Notification latency:** relay Alertmanager ghi timestamp nhận webhook và timestamp
   Telegram API trả về trong `scenarios/results/telegram_events.jsonl`.
   Chỉ ghi `delivered: true` khi Telegram HTTP status là 200 và JSON có `"ok": true`.

Khởi relay:

```bash
TELEGRAM_BOT_TOKEN_FILE=secrets/telegram_token \
TELEGRAM_CHAT_ID=-1001234567890 \
TELEGRAM_EVENT_LOG=scenarios/results/telegram_events.jsonl \
python tools/telegram_relay.py
```

Alertmanager có thể gửi JSON webhook tới `http://host.docker.internal:8085/`
trên Docker Desktop. Cấu hình receiver là phần riêng trên máy; không commit token
hoặc chat ID thật.

> Chỉ dùng **bot và nhóm Telegram test của nhóm**. Không commit token, không dùng kênh của VNPT.

## 1. Tạo bot và lấy chat_id
1. Trên Telegram nhắn `@BotFather`, gõ `/newbot`, đặt tên, nhận **token**.
2. Tạo nhóm test, thêm bot vào nhóm, gửi một tin bất kỳ trong nhóm.
3. Mở trên trình duyệt `https://api.telegram.org/bot<TOKEN>/getUpdates` và lấy `chat.id` (nhóm thường là số âm).

## 2. Đặt token ngoài Git
```bash
mkdir secrets
echo "<TOKEN>" > secrets/telegram_token   # thư mục secrets/ đã nằm trong .gitignore
```

## 3. Bật cấu hình
1. Sửa `chat_id` trong `config/alertmanager.telegram.example.yml`, rồi copy thành `config/alertmanager.yml` trên **máy của bạn** (đừng commit chat_id thật nếu nhóm không muốn công khai).
2. Trong `docker-compose.yml`, ở service alertmanager thêm volume:
   `- ./secrets:/etc/alertmanager/secrets:ro`
3. Kiểm tra cú pháp rồi nạp lại:
```bash
docker compose exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
docker compose up -d alertmanager
```
(Đường dẫn file cấu hình trong container tùy theo docker-compose của nhóm.)

## 4. Thử
Chạy `bash scenarios/vm/03_service_down_vm.sh`: sẽ nhận tin CẢNH BÁO, và tin ĐÃ KHẮC PHỤC khi dịch vụ lên lại (sau `group_interval`). Chụp ảnh tin nhắn bỏ vào `scenarios/results/`.

## Lưu ý
- Mất khoảng `group_wait` (10s) + thời gian `for:` mới có tin đầu tiên.
- Lộ token: vào `@BotFather` chọn `/revoke` để cấp token mới.
