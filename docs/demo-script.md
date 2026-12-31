# Kịch bản demo (khoảng 7 đến 8 phút)

## Đo dữ liệu mới cho buổi demo

The runner accepts `OVERALL_EXECUTION_TIMEOUT_SECONDS` (default `600`, maximum
`3600`). It records the start/end timestamps, pre/post Compose services,
profile configurations, and failure reasons in a run-specific
`results/<run-id>-experiment_manifest.json`.
Module records distinguish `completed`, `failed`, `skipped`, `insufficient_data`,
and `stopped_by_safety`. The runner validates each module's result JSON as well
as its process exit code. A required non-completed outcome fails the experiment;
optional skips are listed separately, while optional failures and safety stops
are not reported as an unqualified completion.

Before workloads, the runner snapshots Compose container IDs and waits for
`http://127.0.0.1:8081/`. It refuses pre-existing stopped containers, uses
`docker compose up -d --no-recreate`, and stops only newly created running
container IDs during cleanup. It does not remove containers or volumes, or stop
container IDs that existed before the run.

1. Start Docker: `docker compose up -d`.
2. Verify readiness: `python tools/prometheus_readiness.py --prom http://localhost:9090 --lookback-hours 24 --minimum-coverage 0.95`.
3. Run benchmark only on loopback: `bash scripts/run_all_experiments.sh`.
4. Use `/` and Grafana dashboards for actual data; forecast and actual panels are separate.
5. Inject a failure only in the local lab, record UTC timestamp, then run:
   `python tools/measure_alert_latency.py --alertname ServiceDown --failure-injected-at <UTC_TIMESTAMP>`.
6. Configure Telegram credentials only outside Git. A
   `telegram_api_confirmed: true` event means Telegram's API accepted the send
   request; it does not confirm that a recipient saw the message.
7. Generate completed Readiness, Capacity, and 30-day SLO JSON reports. Run Health
   Assessment with `--readiness-report`, `--capacity-report`, and `--slo-report`;
   running it without those inputs is metrics-only and cannot establish integrated
   health. Insufficient history or failed queries must remain visible in the report.

> Các chỗ có dấu `___` điền sau khi chạy kịch bản chính thức; không đọc số ước tính. Ngưỡng cảnh báo là mức đề xuất do nhóm nghiên cứu dựa trên đặc điểm môi trường lab, kết quả baseline và các kịch bản kiểm thử. Đây chưa phải ngưỡng tiêu chuẩn áp dụng chung cho môi trường production.

## Chuẩn bị trước buổi demo

- [ ] Lab chạy ổn định ít nhất 15 phút.
- [ ] Docker Compose có đủ 7 container cần thiết: Prometheus, Alertmanager, Grafana, Node Exporter, cAdvisor, Blackbox Exporter và demo-web.
- [ ] Ba VM `vm-web`, `vm-db`, `vm-app` đều ở trạng thái `running` (`vagrant status`).
- [ ] Luật cảnh báo CPU/RAM/disk đã được bật và nạp tại http://localhost:9090/rules.
- [ ] Mở sẵn Grafana (:3000), Prometheus `/alerts` (:9090), Alertmanager (:9093) và sơ đồ `docs/architecture.drawio.png`.
- [ ] Mở terminal tại thư mục gốc repo.
- [ ] Đã chạy thử trọn bộ ít nhất một lần; có ảnh hoặc video quay sẵn mỗi kịch bản làm phương án dự phòng.
- [ ] Dọn dữ liệu thừa: `scenarios/results/events.log` rỗng hoặc đã lưu bản cũ.

## Trình tự

| Thời gian | Nội dung | Làm gì | Gợi ý lời nói |
|---|---|---|---|
| 0:00 đến 0:30 | Mở đầu | Giới thiệu đề tài | "Đề tài N4.7 là prototype giám sát trong lab kiểm soát, không thay thế NOC/DCIM. Nhóm thu metric từ máy chủ, container và dịch vụ, hiển thị trên dashboard, cảnh báo khi vượt ngưỡng và đo thời gian phát hiện qua các kịch bản lỗi." |
| 0:30 đến 1:30 | Kiến trúc | Mở `architecture.drawio.png` | "Lab có ba máy ảo Linux: vm-web, vm-db và vm-app, chạy các dịch vụ khác nhau. Prometheus thu metric từ Node Exporter, cAdvisor và Blackbox Exporter. Luật cảnh báo được đánh giá rồi chuyển sang Alertmanager; Grafana đọc dữ liệu từ Prometheus. Các thành phần giám sát được triển khai bằng Docker Compose." |
| 1:30 đến 2:30 | Baseline và ngưỡng | Mở `docs/baseline_result.md` và bảng ngưỡng trong `docs/architecture.md` | "Nhóm đã đo baseline trong khoảng 18 giờ của lần thu thập gần nhất, chưa đủ 24 giờ. Nhóm sử dụng số liệu baseline thực tế để tham khảo trạng thái bình thường và đề xuất ngưỡng vận hành. Các kịch bản thử nghiệm được dùng để đánh giá khả năng phát hiện sự cố; dữ liệu NAB được tham khảo để đánh giá phương pháp đặt ngưỡng và thời gian giữ cảnh báo, không sử dụng trực tiếp làm ngưỡng cho lab." |
| 2:30 đến 3:00 | Dashboard lúc bình thường | Mở Grafana | "Đây là trạng thái bình thường: các dịch vụ đang hoạt động, CPU và RAM ở mức thấp, chưa có cảnh báo." |
| 3:00 đến 4:00 | Kịch bản 3: Service down | `bash scenarios/vm/03_service_down_vm.sh` | Chỉ `ServiceDown` chuyển `pending` rồi `firing` trên Prometheus, sau đó xuất hiện trên Alertmanager. "Thời gian phát hiện khoảng ___ giây." |
| 4:00 đến 4:45 | Kịch bản 4: CPU spike ngắn | `bash scenarios/vm/01_cpu_high_vm.sh 30` | Chỉ `HighCpuUsage` ở `pending`, không chuyển `firing`. "Đỉnh CPU ngắn hơn thời gian giữ `for:` nên không phát sinh cảnh báo firing." |
| 4:45 đến 5:45 | Kịch bản 1: CPU cao | `bash scenarios/vm/01_cpu_high_vm.sh` | Chỉ `HighCpuUsage` chuyển `firing`. "Thời gian phát hiện khoảng ___ giây." Nếu có mức critical, giải thích cơ chế inhibit khi critical xuất hiện. |
| 5:45 đến 6:30 | Kịch bản 2: Disk đầy giả lập | `bash scenarios/vm/02_disk_full_vm.sh` | Chỉ `DiskSpaceLowSimulated`. "Kịch bản này tạo ổ đĩa loop giả lập trên vm-db, không làm đầy ổ đĩa thật." |
| 6:30 đến 7:15 | Lịch sử cảnh báo và runbook | Quay lại Grafana, mở `docs/runbook.md` | "Các đợt cảnh báo được thể hiện trên dashboard. Mỗi cảnh báo có hướng kiểm tra và xử lý tương ứng trong runbook." |
| 7:15 đến 8:00 | Kết quả và hạn chế | Mở `scenarios/results.md` | Đọc bảng thời gian phát hiện thực tế và nêu hạn chế về môi trường lab, container và kênh thông báo. |

> Các kịch bản mặc định có thời lượng tương đối dài. Có thể dùng `bash scenarios/vm/01_cpu_high_vm.sh 150` để rút ngắn demo CPU cao, nhưng thời lượng phải đủ dài để luật cảnh báo chuyển sang `firing`. Kịch bản CPU spike ngắn dùng riêng thời lượng 30 giây.

## Bảng điền thời gian phát hiện

Lấy số liệu từ `scenarios/results/events.log` sau khi chạy kịch bản chính thức.

| Kịch bản | Lần 1 (s) | Lần 2 (s) | Lần 3 (s) | Trung bình (s) |
|---|---:|---:|---:|---:|
| Service down | | | | |
| CPU cao | | | | |
| Disk đầy giả lập | | | | |
| CPU spike ngắn | Không áp dụng | Không áp dụng | Không áp dụng | Không áp dụng |

## Phương án dự phòng

- Kịch bản không `firing` đúng hẹn: mở ảnh hoặc video quay sẵn, nói rõ đây là bản ghi từ lần chạy trước.
- Docker hoặc mạng trục trặc: dùng ảnh Grafana và Prometheus đã chụp trong `scenarios/results/`.
- Panel container trống: nêu rõ đây là hạn chế đã biết của môi trường Docker Desktop/cAdvisor.
- VM không hoạt động: kiểm tra `vagrant status` và trạng thái dịch vụ bằng `systemctl`.

## Câu hỏi thường gặp

- **Vì sao chọn ngưỡng này?** Baseline lab phản ánh môi trường thử nghiệm, không đại diện tải production. Ngưỡng được nhóm đề xuất dựa trên đặc điểm môi trường lab, baseline và kết quả kiểm thử. NAB được sử dụng để đánh giá phương pháp lựa chọn ngưỡng và thời gian duy trì cảnh báo, không phải công cụ trực tiếp xác định ngưỡng cho lab. Các ngưỡng này chưa phải tiêu chuẩn chung cho production.
- **NAB dùng để làm gì?** So sánh các cách đặt ngưỡng và thời gian giữ `for:` thông qua số cảnh báo giả và số sự cố phát hiện được; không lấy trực tiếp số liệu NAB làm ngưỡng cho lab.
- **CPU spike ngắn có ý nghĩa gì?** Kiểm tra khả năng lọc đỉnh CPU ngắn bằng thời gian giữ `for:`, tránh phát sinh cảnh báo `firing` không cần thiết.
- **Thông báo gửi đi đâu?** Hiện xem trên Alertmanager và Grafana; gửi Telegram là phần mở rộng (xem `docs/telegram-notification.md`).