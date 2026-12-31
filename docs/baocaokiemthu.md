# Báo cáo kiểm thử hệ thống giám sát

## I. Trạng thái bằng chứng

Tài liệu này không khẳng định một số đo là thực tế trừ khi có timestamp,
nguồn metric/cấu hình, và kết quả có thể truy xuất lại.

**Trạng thái hiện tại:** không có kết quả chạy trực tiếp trong phiên này vì
Docker Desktop không chạy được daemon và Prometheus không trả lời tại
`localhost:9090`. Cả Docker Compose, Vagrant/VM và Telegram chưa được xác nhận
đã hoạt động. Vì vậy, các thời gian phát hiện và thời gian khôi phục cũ không
còn được coi là số liệu đã kiểm chứng.

Các dữ liệu cũ trong tài liệu trước đây đã bị loại bỏ vì chứa timestamp/thời
lượng không nhất quán hoặc chưa gắn kịch bản, run ID và log có thể truy xuất.

## II. Phạm vi

- Prometheus, Alertmanager, Grafana và exporter trên Docker Compose.
- Node, Redis, cAdvisor và probe Nginx/API.
- CPU, RAM, disk và network.
- Ba kịch bản lỗi: CPU cao, disk mô phỏng, service down.
- CloudWatch EC2.

## III. Kịch bản chưa được đo lại

| Kịch bản | Timestamp injection | Timestamp firing | Detection latency | Trạng thái |
|---|---|---|---|---|
| CPU cao | Chưa có bằng chứng | Chưa có bằng chứng | Chưa đo | Not tested |
| Disk mô phỏng | Chưa có bằng chứng | Chưa có bằng chứng | Chưa đo | Not tested |
| Service down | Chưa có bằng chứng | Chưa có bằng chứng | Chưa đo | Not tested |
| Telegram delivery | Chưa có bằng chứng | Chưa có bằng chứng | Chưa đo | Not tested |

Để thay thế bảng trên bằng số đo thực, dùng:

```bash
python tools/prometheus_readiness.py --prom http://localhost:9090
python tools/measure_alert_latency.py --alertname ServiceDown --failure-injected-at <UTC_TIMESTAMP>
```

## IV. Telegram

Relay chỉ ghi `relay_accepted: true` khi request hợp lệ đã được ghi nhận.
`telegram_api_confirmed: true` yêu cầu Telegram API trả HTTP 200 cùng JSON
`ok: true`; trường này không chứng minh người nhận đã nhìn thấy tin nhắn.
`notification_latency_ms` hiện đo từ lúc relay nhận webhook đến phản hồi API,
không bao gồm thời gian Alertmanager xếp hàng hoặc `group_wait`.

## V. Kết luận

- Không có kết quả đo live nào trong bản báo cáo này.
- Các module có thể triển khai được phải được phân loại implemented/not tested.
- Các số đo cũ không còn được sử dụng làm bằng chứng.
