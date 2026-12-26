# Luật cảnh báo và cách xác định ngưỡng

- Nguồn: `config/alert.rules.yml`, `config/alertmanager.yml`, `config/prometheus.yml`, `docs/baseline_result.md`, `scenarios/results.md`, `docs/nab_result.md`
- Ngưỡng là bản đề xuất do nhóm chọn dựa trên baseline và kết quả kiểm thử, cần đánh giá thêm qua thực nghiệm và xác nhận với mentor/PM
- Đối chiếu với `alert.rules.yml` và `alertmanager.yml` trên `main` ngày 26/12/2026

## Phạm vi lab

Lab gồm 3 máy ảo Linux (Vagrant), dùng chung một bộ luật và phân biệt theo nhãn `host`

| VM | Đối tượng giám sát |
|---|---|
| vm-web | Node Exporter, HTTP probe Nginx |
| vm-db | Node Exporter, Redis Exporter, TCP probe Redis (6379) và MariaDB (3306), disk giả lập |
| vm-app | Node Exporter, HTTP probe API (`/health`) |
| Monitoring stack | Prometheus, Alertmanager, Grafana (giám sát tự thân) |

Môi trường Cloud (AWS EC2) có bộ luật riêng tại `cloud/prometheus/alert.rules.yml`, không thuộc phạm vi bảng bên dưới.

## 1. Luật cảnh báo cần có

| STT | Tên luật | Điều kiện | Mức | Ngưỡng | for | Phạm vi | Trạng thái |
|---|---|---|---|---|---|---|---|
| 1 | NodeExporterDown | `up{job="node",host=~"vm-web\|vm-db\|vm-app"} == 0` | critical | không cần | 1m | 3 VM | đã bật, chưa có kết quả kiểm thử trong `results.md` |
| 2 | ServiceDown | `probe_success{job=~"blackbox-(http\|tcp)"} == 0` | critical | không cần | 30s | HTTP: demo-web, Nginx, API; TCP: Redis, MariaDB | đã bật; Nginx 3/3; TCP Redis và MariaDB đã kiểm thử 26/11; HTTP cổng 8000 2/3 |
| 3 | AlertmanagerDown | `up{job="alertmanager"} == 0` | critical | không cần | 1m | Alertmanager | đã bật, chưa kiểm thử |
| 4 | GrafanaDown | `up{job="grafana"} == 0` | critical | không cần | 1m | Grafana | đã bật, chưa kiểm thử |
| 5 | HighCpuUsage | CPU dùng > ngưỡng | warning / critical | 70% / 90% | 2m | 3 VM | đã bật, đã kiểm thử cả hai mức và inhibit |
| 6 | HighMemoryUsage | RAM dùng > ngưỡng | warning / critical | 80% / 90% | 5m | 3 VM | đã bật; có ghi nhận Firing/Resolved trong báo cáo ngày 30/11, chưa có số liệu trong `results.md` |
| 7 | DiskSpaceLow | Disk `/` (ext4) dùng > ngưỡng | warning / critical | 80% / 90% | 5m | 3 VM | đã bật, chưa xác minh đầy đủ trên filesystem thật |
| 8 | DiskSpaceLowSimulated | `hkdn_sim_disk_used_percent` > ngưỡng | warning | 80% | 1m | vm-db | đã bật, đã kiểm thử (luật phục vụ demo) |

- Bảng trên có 8 tên luật; vì CPU, RAM, Disk mỗi loại có hai mức warning và critical nên `config/alert.rules.yml` có tổng cộng 11 khối `alert`, tất cả đang bật (đối chiếu ngày 26/12/2026)
- Warning và critical của cùng một luật dùng chung `alertname`, khác `severity`, để inhibit rule của Alertmanager hoạt động (áp dụng cho CPU, RAM, Disk)
- AlertmanagerDown do chính Alertmanager xử lý nên khi Alertmanager ngừng, cảnh báo này chỉ xem được trên trang Alerts của Prometheus, không có thông báo gửi đi
- Network không đặt ngưỡng vì lưu lượng thấp và biến động lớn (max nhận đến 113.279 B/s so với p95 khoảng 77 B/s), chưa có cơ sở

### 1.1 Luật đề xuất thêm

| Tên luật | Điều kiện dự kiến | Lý do |
|---|---|---|
| RedisExporterDown | `up{job="redis"} == 0` | Job `redis` chưa có cảnh báo mất kết nối |
| DiskSpaceLowSimulated mức critical | `hkdn_sim_disk_used_percent > 90` | Luật hiện chỉ có mức warning |
| Cảnh báo container | metric cAdvisor | Dữ liệu container chưa ổn định, làm sau khi sửa truy vấn |

### 1.2 Cấu hình Alertmanager (`config/alertmanager.yml`)

Rà soát ngày 26/12/2026 (file không đổi so với lần rà soát 28/11/2026):

| Thành phần | Hiện trạng | Đánh giá |
|---|---|---|
| route | `group_by: [alertname, instance, mountpoint]`, `group_wait: 10s`, `group_interval: 1m`, `repeat_interval: 1h` | Phù hợp lab, `group_wait` ngắn để không làm chậm thời gian phát hiện |
| receivers | Chỉ có receiver `default`; chưa cấu hình kênh gửi thông báo ra bên ngoài như Telegram, Email hoặc Webhook | Cảnh báo chỉ xem được trên giao diện Alertmanager (`localhost:9093`) |
| send_resolved | Chưa cấu hình | Cần bật khi thêm kênh gửi, vì email mặc định không gửi thông báo hết cảnh báo |
| inhibit_rules | critical ức chế warning cùng `alertname`, `instance`, `mountpoint` | Đã kiểm thử ngày 29/11: Warning chuyển `suppressed`, Critical giữ `active` |

- Luật CPU và RAM không có nhãn `mountpoint`, nên so khớp `equal` vẫn đúng vì hai phía cùng trống
- Repo có sẵn hướng dẫn và file mẫu Telegram (`docs/telegram-notification.md`, `config/alertmanager.telegram.example.yml`), nhưng file mẫu chưa được nạp vào hệ thống. Khi áp dụng cần giữ `mountpoint` trong `group_by` và `equal` (file mẫu đang thiếu) và mount thư mục `secrets` vào container Alertmanager
- Không ghi token hoặc mật khẩu thật vào file cấu hình, token đặt trong `secrets/telegram_token` (đã nằm trong `.gitignore`)

## 2. Cách xác định ngưỡng sau khi đo baseline

### 2.1. Baseline lab 3 VM

- Khoảng đo: 2026-11-18 21:06 UTC → 2026-11-19 15:06 UTC (18 giờ)
- Chu kỳ lấy mẫu baseline 60s (Prometheus thu thập metric mỗi 15s, `scrape_interval: 15s`), 1081 mẫu mỗi chuỗi, điều kiện vận hành bình thường, không bơm lỗi
- Disk chỉ tính phân vùng root (`/`), loại bỏ shared folder `/vagrant`

| host | CPU avg (%) | CPU p95 (%) | CPU max (%) | RAM avg (%) | RAM max (%) | Disk root avg (%) | Disk root max (%) |
|---|---:|---:|---:|---:|---:|---:|---:|
| vm-app | 3,483 | 4,073 | 13,744 | 36,661 | 37,343 | 4,955 | 4,966 |
| vm-db | 3,756 | 4,351 | 12,764 | 43,365 | 43,935 | 5,743 | 5,758 |
| vm-web | 3,639 | 4,220 | 13,712 | 36,112 | 36,847 | 4,934 | 5,297 |

HTTP probe của API và Nginx thành công 100% trong khoảng đo, thời gian probe trung bình 0,004s.

### 2.2. Cách xác định ngưỡng

| Bước | Việc làm | Áp dụng cho lab |
|---|---|---|
| 1 | Phân loại chỉ số | `up`, `probe_success` chỉ có hai trạng thái nên không cần ngưỡng. CPU, RAM dao động nên đặt theo baseline. Disk gần như không đổi nên dùng ngưỡng tuyệt đối |
| 2 | Chọn ngưỡng | Đối chiếu baseline và lựa chọn ngưỡng phù hợp với mục tiêu vận hành lab. CPU: max 13,7% nên đề xuất 70% / 90%. RAM: max 43,9% nên đề xuất 80% / 90%. Disk root: max 5,8% nên đề xuất 80% / 90% theo mức dung lượng cần dự phòng |
| 3 | Chọn `for:` | Đủ dài để bỏ qua đợt tăng ngắn, đủ ngắn để phát hiện kịp. CPU 2m, RAM và Disk 5m |
| 4 | Kiểm tra | Chạy kịch bản trên VM (bảng 2.3 và 2.3b). Kịch bản CPU 30 giây không kích hoạt cảnh báo, phù hợp với `for: 2m` |
| 5 | Chốt số | Trình bày bảng ngưỡng với mentor/PM. Sau khi thống nhất, điền giá trị vào `alert.rules.yml`, chạy `docker compose restart prometheus` |

Các ngưỡng hiện là ngưỡng đề xuất để thử nghiệm: nhóm chọn mức cao hơn rõ rệt so với max baseline và theo mức nguy hiểm thực tế, không suy ra bằng công thức thống kê từ baseline. Cần đối chiếu thêm bằng kịch bản và dữ liệu dài hơn trước khi chốt.

### 2.3. Kết quả kiểm thử lặp lại trên VM

Các đợt lặp lại gần nhất (Service Down, Disk Full giả lập ngày 19/11/2026; CPU High ngày 21/11/2026; HTTP ngày 04/12/2026), nguồn `scenarios/results.md`:

| Kịch bản | Luật | Detection (giây) | Trung bình | Kết quả |
|---|---|---|---|---|
| Service Down, vm-web (Nginx) | ServiceDown | 63, 66, 65 | 64,67 | 3/3 |
| CPU High, vm-web | HighCpuUsage | 169, 173, 171 | 171 | 3/3 |
| Disk Full giả lập, vm-db | DiskSpaceLowSimulated | 87, 84, 94 | 88,33 | 3/3 |
| HTTP endpoint (cổng 8000) | `HttpEndpointDown` theo `results.md` | 55, 34, không phát hiện | 44,5 (2 lần phát hiện) | 2/3 |

- Thời gian phát hiện của CPU (171 giây) lớn hơn `for: 2m` (120 giây) do còn chu kỳ lấy mẫu và đánh giá luật
- Lần thử HTTP thứ 3 không phát hiện: trang Alerts không chuyển FIRING dù đã tắt cổng 8000; nguyên nhân chưa xác định
- `results.md` ghi tên luật `HttpEndpointDown` (`for: 15s`) trong khi `alert.rules.yml` trên `main` chỉ có `ServiceDown` (`for: 30s`); cần xác nhận lại với người phụ trách kiểm thử

### 2.3b. Kiểm thử bổ sung (nguồn `scenarios/results.md`)

Các kiểm thử dưới đây không gộp vào thống kê Detection time ở bảng 2.3.

| Kiểm thử | Ngày | Kết quả |
|---|---|---|
| TCP Redis, vm-db (dừng `redis-server`) | 26/11 | `probe_success` về 0, `ServiceDown` từ pending sang firing (critical); khôi phục thì `probe_success` về 1 và hết firing; chưa đo thời gian phát hiện |
| TCP MariaDB, vm-db (dừng `mariadb`) | 26/11 | Kết quả tương tự Redis; chưa đo thời gian phát hiện |
| CPU Warning, vm-web (`stress-ng`, mục tiêu 75%) | 29/11 | CPU cao nhất 77,51%, `HighCpuUsage` mức warning chuyển sang firing |
| CPU Critical, vm-web (`stress-ng`, mục tiêu 100%) | 29/11 | CPU cao nhất 100%, cả warning và critical chuyển sang firing |
| Inhibit của Alertmanager, vm-web | 29/11 | Warning ở trạng thái `suppressed` (`inhibitedBy` là fingerprint của Critical), Critical giữ `active` |

### 2.4. Lưu ý

- Baseline mới 18 giờ, chu kỳ 60 giây, chưa đại diện đầy đủ cho chu kỳ 24 giờ hoặc tải dài hạn
- Kịch bản Disk Full giả lập xác minh luồng cảnh báo qua metric textfile. Hai lần thử lịch sử với `DiskSpaceLow` trên filesystem thật có một lần không phát hiện trong 420 giây và một lần phát hiện sau 329 giây, nên luật này chưa được xem là xác minh hoàn toàn
- Luật RAM: ngày 30/11 ghi nhận `HighMemoryUsage` trên vm-app chuyển Firing rồi Resolved khi chạy `stress-ng`, nhưng chưa có số liệu trong `results.md`
- Kết quả kịch bản VM mất kết nối và FakeAlert chưa có trong `scenarios/results.md` trên `main`
- Trong kiểm thử CPU Critical ngày 29/11, trạng thái cảnh báo sau khi dừng tải chưa được xác minh bằng truy vấn độc lập
- Kiểm thử HTTP có 1 trong 3 lần không phát hiện, cho thấy nguy cơ bỏ sót cảnh báo; chưa có số liệu Resolve time đủ tin cậy
- NAB lấy mẫu 5 phút/điểm, lab thu thập 15 giây/điểm (`scrape_interval`), nên chỉ dùng NAB để so sánh các cách đặt ngưỡng, không lấy số NAB làm ngưỡng cho lab
- Luật `AlertmanagerDown` và `GrafanaDown` cần xác nhận trên trang Targets của Prometheus rằng hai job `alertmanager` và `grafana` đang ở trạng thái UP

### 2.5. Phân biệt cảnh báo giả

| Dấu hiệu | Cách kiểm tra | Xử lý |
|---|---|---|
| Cảnh báo nổ rồi tự hết rất nhanh | Xem biểu đồ metric trong Prometheus quanh thời điểm nổ | Tăng `for:` nếu chỉ là đợt tăng ngắn |
| Cảnh báo nổ khi không có sự cố | Đối chiếu với `up`, `probe_success` và log dịch vụ | Kiểm tra biểu thức, nhãn lọc (`host`, `mountpoint`, `fstype`) |
| `HighCpuUsage` nổ khi không chạy kịch bản | Xem tiến trình trên VM, kiểm tra tác vụ tự cập nhật ngầm (`unattended-upgrades`, `apt-daily-upgrade.timer`) | Tắt các tác vụ này trên VM lab (theo báo cáo hằng ngày ngày 30/11) |
| Nhận hai thông báo warning và critical cho cùng sự cố | Xem trên Alertmanager, warning phải ở trạng thái `suppressed` | Kiểm tra `equal` trong `alertmanager.yml` |
| Cảnh báo từ dữ liệu mô phỏng | Xem tên luật `DiskSpaceLowSimulated` | Đây là luật demo, không phải sự cố thật |

### 2.6. Bảng giải thích ngưỡng

| Luật | Ngưỡng warning / critical | for | Căn cứ baseline 18 giờ | Thời gian phát hiện đo được |
|---|---|---|---|---|
| NodeExporterDown | `up == 0` | 1m | Không cần ngưỡng, chỉ có hai trạng thái | Chưa có số liệu |
| ServiceDown | `probe_success == 0` | 30s | HTTP probe thành công 100% trong khoảng đo | Nginx: 63, 66, 65 giây (3/3); HTTP cổng 8000: 55, 34 giây (2/3); TCP Redis và MariaDB: đã phát hiện và khôi phục, chưa đo giây |
| AlertmanagerDown, GrafanaDown | `up == 0` | 1m | Không cần ngưỡng | Chưa kiểm thử |
| HighCpuUsage | 70% / 90% | 2m | CPU trung bình 3,5 đến 3,8%, p95 khoảng 4,1 đến 4,4%, max 13,7% | 169, 173, 171 giây (3/3); 29/11: 77,51% kích hoạt warning, 100% kích hoạt cả hai mức |
| HighMemoryUsage | 80% / 90% | 5m | RAM max 43,9% | Chưa có số liệu trong `results.md` |
| DiskSpaceLow | 80% / 90% | 5m | Disk root max 5,8% | Chưa xác minh đầy đủ trên filesystem thật |
| DiskSpaceLowSimulated | 80% | 1m | Dùng cho demo | 87, 84, 94 giây (3/3) |

- Ngưỡng được chọn cao hơn rõ so với giá trị lớn nhất của baseline để tránh cảnh báo giả, là ngưỡng đề xuất của nhóm và cần xác nhận với mentor/PM
- Baseline mới 18 giờ nên cần đo thêm trước khi chốt
- Các ô "chưa có số liệu" sẽ cập nhật khi `scenarios/results.md` có kết quả mới

## 3. Việc tiếp theo

- Cấu hình kênh gửi thông báo (Telegram hoặc email) và bật `send_resolved`; giữ `mountpoint` trong `group_by` và `equal`; kiểm thử thông báo Firing và Resolved
- Xác nhận với người phụ trách kiểm thử nguyên nhân HTTP lần 3 không phát hiện, tên luật `HttpEndpointDown` và Resolve time
- Xin kết quả kịch bản RAM, VM mất kết nối và FakeAlert để bổ sung mục 2.3b và 2.5
- Đo thời gian phát hiện cho kịch bản TCP và kiểm thử `AlertmanagerDown`, `GrafanaDown`
- Thêm kịch bản kiểm thử cho luật DiskSpaceLow trên filesystem thật
- Trao đổi với mentor/PM để xác nhận ngưỡng và KPI thời gian phát hiện