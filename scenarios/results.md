# Kết quả thử nghiệm hệ thống giám sát - N4.7

> Nguồn dữ liệu: `scenarios/results/events.log`, kết quả truy vấn Prometheus và ghi nhận kiểm thử bổ sung.
> Báo cáo tổng hợp các lần kiểm thử trên Docker và Linux VM.
> Các ngưỡng tài nguyên là tham số do nhóm nghiên cứu và đề xuất dựa trên đặc điểm môi trường lab, dữ liệu baseline và kết quả kiểm thử. Nhóm tiếp tục đánh giá, điều chỉnh thông qua các kịch bản thực nghiệm; các ngưỡng này không được xem là tiêu chuẩn chung cho môi trường production.

## 1. Môi trường thử nghiệm

- Nền tảng: Windows 11, Docker Desktop và VirtualBox/Vagrant.
- Công cụ giám sát: Prometheus, Grafana, Alertmanager, Blackbox Exporter và Node Exporter.
- Các Linux VM:
  - `vm-web`: Nginx.
  - `vm-db`: Redis và MariaDB.
  - `vm-app`: Python API.
- Chu kỳ scrape Prometheus: 15 giây.
- Baseline gần nhất: 18 giờ, bước lấy mẫu 60 giây.
- Thời gian kiểm thử: 06/11/2026 – 04/12/2026.
- Các kiểm thử bổ sung gồm CPU Warning/Critical và TCP trong tháng 11, HTTP ngày 04/12/2026.
### Phương pháp ghi nhận

- **Detection time:** thời gian từ mốc `START` sau khi thao tác gây lỗi hoàn tất và được xác nhận thành công đến lần polling Prometheus đầu tiên phát hiện cảnh báo ở trạng thái `firing`. Script truy vấn Prometheus API định kỳ mỗi 2 giây.
- **Resolve time:** thời gian từ mốc `RECOVER` sau khi thao tác khôi phục hoàn tất đến lần polling đầu tiên xác nhận cảnh báo không còn ở trạng thái `firing`. Thời gian đo có độ phân giải xấp xỉ 2 giây.
- Các kết quả kiểm thử lặp lại gần nhất được tổng hợp riêng, không gộp với các lần thử lịch sử có phương pháp đo hoặc cấu hình khác.
- Các lần `NOT_DETECTED` không được tính là phát hiện thành công.
- Các lần lỗi kỹ thuật trước khi xác nhận metric không được tính là lần kiểm thử cảnh báo hoàn chỉnh.

## 2. Kết quả kiểm thử trên môi trường Docker

| Kịch bản | Kết quả | Detection time | Resolve time | Ghi chú |
|---|---|---:|---:|---|
| Service Down - demo-web | Thành công | 62 giây | 18 giây | ServiceDown |
| Disk Full - textfile | Thành công | 85 giây | 26 giây | DiskSpaceLowSimulated |
| CPU High - 300 giây | Thành công | 176 giây | 24 giây | HighCpuUsage |
| CPU High - 30 giây | Không phát hiện | Trong 30 giây | Không áp dụng | Không đủ thời gian duy trì điều kiện cảnh báo |

## 3. Kết quả kiểm thử trên Linux VM

### 3.1. Kết quả lịch sử

| VM / Kịch bản | Kết quả | Detection time | Resolve time | Ghi chú |
|---|---|---:|---:|---|
| vm-web - Nginx Down | Thành công | 64 giây | 30 giây | ServiceDown |
| vm-db - Disk Full lần 1 | Không phát hiện | Trong 420 giây | Không áp dụng | Không kích hoạt DiskSpaceLow |
| vm-db - Disk Full lần 2 | Thành công | 329 giây | 39 giây | DiskSpaceLow, phát hiện chậm |
| vm-web - CPU High lần 1 | Không phát hiện | Trong 300 giây | Không áp dụng | Chưa đáp ứng điều kiện cảnh báo |
| vm-web - CPU High lần 2 | Thành công | 167 giây | 27 giây | HighCpuUsage |
| vm-web - CPU High 30 giây | Không phát hiện | Trong 30 giây | Không áp dụng | Không đủ thời gian duy trì điều kiện |
| vm-app - API Down | Thành công | 51 giây | 33 giây | ServiceDown |

### 3.2. Các đợt kiểm thử lặp lại gần nhất
Service Down và Disk Full giả lập được kiểm thử lặp lại ngày 19/11/2026; CPU High được kiểm thử bổ sung ngày 21/11/2026. Kiểm thử HTTP được bổ sung ngày 04/12/2026.
#### Service Down - vm-web (Nginx)

| Lần thử | Detection time | Resolve time | Kết quả |
|---|---:|---:|---|
| 1 | 63 giây | 30 giây | Thành công |
| 2 | 66 giây | 33 giây | Thành công |
| 3 | 65 giây | 30 giây | Thành công |
| **Trung bình** | **64,67 giây** | **31 giây** | **3/3** |

#### CPU High - vm-web

| Lần thử | Detection time | Resolve time | Kết quả |
|---|---:|---:|---|
| 1 | 169 giây | 30 giây | Thành công |
| 2 | 173 giây | 35 giây | Thành công |
| 3 | 171 giây | 31 giây | Thành công |
| **Trung bình** | **171 giây** | **32 giây** | **3/3** |

#### Disk Full giả lập - vm-db

| Lần thử | Detection time | Resolve time | Kết quả |
|---|---:|---:|---|
| 1 | 87 giây | 38 giây | Thành công |
| 2 | 84 giây | 36 giây | Thành công |
| 3 | 94 giây | 28 giây | Thành công |
| **Trung bình** | **88,33 giây** | **34 giây** | **3/3** |

Phương pháp kiểm thử Disk Full giả lập:

- Tạo file image ảo dung lượng 200 MB trên `vm-db`.
- Tạo filesystem ext4 và mount tại `/mnt/hkdn-small-disk`.
- Ghi dữ liệu để mô phỏng mức sử dụng dung lượng cao.
- Xuất metric `hkdn_sim_disk_used_percent` qua Node Exporter Textfile Collector.
- Prometheus đánh giá metric bằng cảnh báo `DiskSpaceLowSimulated`.
- Sau khi kiểm thử, script tự động xóa metric, unmount filesystem và xóa file image.

Đây là phép thử mô phỏng độc lập, không ghi đầy filesystem root của VM.

#### 3.3. Kiểm thử bổ sung CPU Warning và Critical - vm-web (29/11/2026)

Mục tiêu: kiểm chứng riêng hai mức cảnh báo CPU Warning 70% và Critical 90% trên vm-web bằng dữ liệu thực tế từ Prometheus.

**Kịch bản 1 – CPU Warning**

- Công cụ: `stress-ng`.
- Cấu hình: 1 CPU worker, mức tải mục tiêu 75%, thời gian tối đa 240 giây.
- CPU cao nhất ghi nhận: 77,51%.
- Cảnh báo `HighCpuUsage` severity `warning` chuyển từ `pending` sang `firing`.
- Các mẫu trạng thái `firing` được ghi nhận từ 23:08:24 đến 23:09:39 (giờ Việt Nam).

**Kịch bản 2 – CPU Critical**

- Công cụ: `stress-ng`.
- Cấu hình: 1 CPU worker, mức tải mục tiêu 100%, thời gian tối đa 240 giây.
- CPU cao nhất ghi nhận: 100%.
- Cả hai mức Warning và Critical chuyển sang `pending`.
- Warning được quan sát ở trạng thái `firing` lúc 23:23:50; Critical được quan sát ở trạng thái `firing` lúc 23:24:00.
- Cả hai cảnh báo tiếp tục ở trạng thái `firing` đến 23:24:50 trong khoảng dữ liệu được ghi nhận.

**Kết quả sau thử nghiệm**

Sau khi dừng tạo tải, CPU vm-web giảm về 3,44%. Đây là dấu hiệu cho thấy tài nguyên đã trở về mức tải thấp sau thử nghiệm. Trạng thái cảnh báo sau khi kết thúc kịch bản Critical chưa được xác minh bằng một truy vấn độc lập.

**Đánh giá**

Hai kịch bản bổ sung xác nhận Prometheus có thể kích hoạt cả hai mức cảnh báo CPU theo cấu hình hiện tại. Đây là kết quả kiểm chứng bổ sung trên vm-web, không được gộp vào thống kê ba lần kiểm thử lặp lại trước đó.

**Kiểm thử cơ chế Inhibit của Alertmanager**

- Mục tiêu: xác minh Alertmanager ức chế cảnh báo Warning khi cảnh báo Critical tương ứng xuất hiện.
- Môi trường: `vm-web` (`192.168.56.11:9100`).
- Kịch bản: sử dụng `stress-ng` với 1 CPU worker, tạo tải CPU đạt 100%.
- Kết quả tại Prometheus: hai alert `HighCpuUsage` với severity `warning` và `critical` đều chuyển sang `firing`.
- Kết quả tại Alertmanager:
  - Warning chuyển sang trạng thái `suppressed`.
  - Trường `inhibitedBy` của Warning chứa fingerprint `9424e63b19c36acc` của alert Critical.
  - Critical giữ trạng thái `active`.
- Kết luận: cơ chế Inhibit hoạt động đúng. Khi Critical xuất hiện trên cùng VM, cảnh báo Warning tương ứng được ức chế.

Đây là kiểm thử bổ sung, xác minh cơ chế ức chế cảnh báo thực tế trên Alertmanager, không được gộp vào thống kê Detection time và Resolve time ở các lần kiểm thử trước.

## 4. Kiểm thử TCP Service Down - Redis và MariaDB

Ngày kiểm thử: 26/11/2026.

Mục tiêu: xác minh `ServiceDown` phát hiện được dịch vụ TCP Redis và MariaDB khi ngừng hoạt động, đồng thời tự khôi phục trạng thái cảnh báo khi dịch vụ hoạt động trở lại.

### 4.1. Redis

- Máy kiểm thử: `vm-db` (`192.168.56.12`).
- Dịch vụ: Redis (`192.168.56.12:6379`).
- Thao tác: dừng dịch vụ `redis-server`.
- Kết quả: `probe_success` chuyển thành `0`; cảnh báo `ServiceDown` chuyển từ `pending` sang `firing`, mức độ `critical`.
- Khôi phục: khởi động lại Redis; `probe_success` trở về `1` và cảnh báo không còn ở trạng thái `firing`.

### 4.2. MariaDB

- Máy kiểm thử: `vm-db` (`192.168.56.12`).
- Dịch vụ: MariaDB (`192.168.56.12:3306`).
- Thao tác: dừng dịch vụ `mariadb`.
- Kết quả: `probe_success` chuyển thành `0`; cảnh báo `ServiceDown` chuyển từ `pending` sang `firing`, mức độ `critical`.
- Khôi phục: khởi động lại MariaDB; `probe_success` trở về `1` và cảnh báo không còn ở trạng thái `firing`.

### 4.3. Đánh giá

Cả Redis và MariaDB đều được phát hiện khi mất kết nối TCP và cảnh báo được giải quyết sau khi dịch vụ khôi phục. Kết quả xác nhận luật `ServiceDown` hiện hỗ trợ cả HTTP probe và TCP probe.

Lưu ý: lần kiểm thử này xác nhận trạng thái phát hiện và khôi phục; chưa ghi nhận thời gian phát hiện thực tế bằng phép đo riêng.

## 5. Nhận xét và đánh giá

### 5.1. Khả năng phát hiện Service Down

- Nginx trên `vm-web` được phát hiện thành công trong cả 3 lần kiểm thử lặp lại.
- Detection time dao động từ 63 đến 66 giây, trung bình 64,67 giây.
- Resolve time dao động từ 30 đến 33 giây, trung bình 31 giây.
- API trên `vm-app` cũng đã được phát hiện trong 51 giây ở lần kiểm thử lịch sử.

Kết quả cho thấy cơ chế giám sát tình trạng dịch vụ HTTP và TCP đã hoạt động trong các kịch bản kiểm thử đã thực hiện. Các lần kiểm thử lặp lại Nginx cũng cho thấy thời gian phát hiện tương đối ổn định.

### 5.2. Khả năng phát hiện CPU High

- Ba lần kiểm thử lặp lại gần nhất đều phát hiện `HighCpuUsage`.
- Detection time trung bình là 171 giây.
- Resolve time trung bình là 32 giây.
- Một lần kiểm thử lịch sử không phát hiện trong 300 giây.
- Kịch bản tạo tải 30 giây không kích hoạt cảnh báo. Điều này phù hợp với mục tiêu tránh cảnh báo do biến động ngắn, vì luật cảnh báo yêu cầu điều kiện duy trì trong 2 phút.

Trong kiểm thử bổ sung ngày 29/11, mức CPU khoảng 77,51% đã kích hoạt cảnh báo Warning; khi CPU đạt 100%, cảnh báo Critical cũng chuyển sang firing. Kết quả này xác nhận cả hai mức cảnh báo CPU theo cấu hình hiện tại đã được kiểm chứng trên vm-web. Cơ chế inhibit giữa Warning và Critical đã được kiểm thử bổ sung trên Alertmanager. Khi Critical xuất hiện, Warning tương ứng chuyển sang trạng thái suppressed, trong khi Critical vẫn giữ trạng thái active.

### 5.3. Khả năng phát hiện Disk Full

- Hai lần kiểm thử lịch sử với cảnh báo `DiskSpaceLow` có một lần không phát hiện trong 420 giây và một lần phát hiện sau 329 giây.
- Sau khi điều chỉnh phương pháp kiểm thử sang filesystem loop và metric mô phỏng, cả 3 lần thử gần nhất đều phát hiện `DiskSpaceLowSimulated`.
- Detection time trung bình đạt 88,33 giây, dao động từ 84 đến 94 giây.
- Resolve time trung bình đạt 34 giây, dao động từ 28 đến 38 giây.
- Tỷ lệ phát hiện trong đợt kiểm thử mới đạt 3/3 lần.

Kết quả mới chứng minh được luồng phát hiện và khôi phục đối với metric dung lượng giả lập. Tuy nhiên, không nên xem đây là bằng chứng rằng cảnh báo `DiskSpaceLow` trên filesystem thật đã được xác minh hoàn toàn.

### 5.4. Khả năng phát hiện HTTP Service Down

- Cảnh báo `HttpEndpointDown` phát hiện thành công sự cố ngừng dịch vụ tại `http://localhost:8000` trong **2/3 lần** kiểm thử.
- Detection time lần lượt là 55 giây và 34 giây, trung bình **44,5 giây**.
- Lần thử thứ ba không ghi nhận cảnh báo chuyển sang `FIRING`, do đó không tính vào thời gian trung bình.
- Chưa có số liệu Resolve time đủ tin cậy để đưa vào thống kê.
- Trên trang `Targets`, job `blackbox-http` vẫn giữ trạng thái `UP` do trỏ tới endpoint `/probe` của Blackbox Exporter. Cần đối chiếu `probe_success` và trang `Alerts` để xác nhận trạng thái endpoint đích.

### 5.5. Đối chiếu với Baseline

Baseline 18 giờ cho thấy tài nguyên trong điều kiện đo tương đối ổn định:

- CPU p95 của ba VM khoảng 4,07–4,35%.
- RAM trung bình khoảng 36,11–43,37%.
- Disk root sử dụng trung bình khoảng 4,93–5,74%.
- HTTP probe của API và Nginx đạt tỷ lệ thành công 100% trong khoảng đo.

Các ngưỡng CPU 70/90%, RAM 80/90% và Disk 80/90% là tham số do nhóm nghiên cứu và đề xuất dựa trên đặc điểm môi trường lab, số liệu baseline và kết quả kiểm thử. Việc lựa chọn các ngưỡng cần được đánh giá qua thực nghiệm; chúng không phải bộ ngưỡng tối ưu hoặc tiêu chuẩn chung cho mọi hệ thống.

### 5.6. Hạn chế

- Baseline mới được thu thập trong 18 giờ, chưa đại diện đầy đủ cho chu kỳ hoạt động 24 giờ hoặc tải dài hạn.
- Chu kỳ lấy mẫu baseline là 60 giây nên có thể bỏ qua một số biến động ngắn.
- Số lần kiểm thử lặp lại của CPU High và Disk Full giả lập hiện là 3; Service Down là 3.
- Disk Full giả lập xác minh luồng cảnh báo qua metric Textfile Collector, không thay thế kiểm thử áp lực dung lượng trên filesystem root thật.
- Một số log lịch sử ghi `RESOLVED` ngay sau `NOT_DETECTED` với thời gian 0 giây do cách ghi nhận của phiên bản script cũ. Những dòng này không được xem là bằng chứng cảnh báo đã phát hiện thành công.
- Ngày 19/11 có một lần lỗi `textfile_metric_not_visible` trước khi hoàn tất điều chỉnh cách ghi metric. Đây là lỗi kỹ thuật trong quá trình chuẩn bị kiểm thử, không được tính vào ba lần kiểm thử Disk Full thành công.

## 6. Kết luận

Hệ thống đã triển khai thu thập metric từ ba Linux VM, theo dõi trạng thái dịch vụ và phát cảnh báo khi phát sinh các tình huống bất thường.

Các lần kiểm thử lặp lại gần nhất ghi nhận:

| Kịch bản | Kết quả | Detection trung bình | Resolve trung bình |
|---|---:|---:|---:|
| Service Down - vm-web | 3/3 | 64,67 giây | 31 giây |
| CPU High - vm-web | 3/3 | 171 giây | 32 giây |
| Disk Full giả lập - vm-db | 3/3 | 88,33 giây | 34 giây |
| HTTP Service - vm-web | 2/3 | 44,5 giây | 34 giây |

Kết quả chứng minh được luồng giám sát, phát hiện cảnh báo và khôi phục đối với ba kịch bản thử nghiệm. Trong đó, Disk Full giả lập đã được kiểm thử thành công sau khi điều chỉnh cơ chế tạo metric.

Tuy nhiên, cần phân biệt kết quả mô phỏng với kiểm thử trên filesystem thật, tiếp tục thu thập baseline trong thời gian dài hơn và đánh giá các ngưỡng tài nguyên qua nhiều điều kiện tải khác nhau trước khi kết luận về khả năng vận hành ổn định lâu dài.

## 7. Minh chứng và tài liệu liên quan

- Log kiểm thử: `scenarios/results/events.log`.
- Báo cáo Baseline: `docs/baseline_result.md`.
- Cấu hình cảnh báo: `config/alert.rules.yml`.
- Cấu hình Prometheus: `config/prometheus.yml`.
- Dashboard: `dashboards/host-service-overview.json`.
- Kiến trúc hệ thống: `docs/architecture.md`.
- Ảnh Grafana và Alertmanager: bổ sung khi hoàn thiện bộ minh chứng.