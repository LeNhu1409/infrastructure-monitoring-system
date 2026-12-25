# HKDN UTH – VNPT NET | Đề tài N4.7

**Xây dựng hệ thống giám sát máy chủ, Cloud và trung tâm dữ liệu**

Nhóm 11 – Học kỳ doanh nghiệp UTH – VNPT NET (01/11/2026 – 06/03/2027)

Prototype quan sát (observability) trong môi trường lab kiểm soát: thu thập metric, dashboard, cảnh báo ngưỡng và mô phỏng lỗi. Đây là mô hình nhiều máy chủ phục vụ thử nghiệm giám sát, không phải mô phỏng đầy đủ nền tảng Cloud hay thay thế NOC/DCIM trung tâm dữ liệu thực tế.

## Công nghệ

`Prometheus`, `Grafana`, `Alertmanager`, `Node Exporter`, `Redis Exporter`, `cAdvisor`, `Blackbox Exporter`, `Docker Compose`, `VirtualBox`, `Vagrant`.

## Môi trường lab

Hệ thống gồm 2 vùng triển khai chính (kèm 1 nhánh thử nghiệm Cloud độc lập trên AWS EC2):

1. **Đối tượng giám sát chính (VirtualBox + Vagrant):** 3 VM Ubuntu 22.04 (mỗi VM 1 vCPU, 1 GB RAM) trên mạng host-only `192.168.56.0/24`:
   - `vm-web` (`192.168.56.11`): Nginx (`:80`), Node Exporter (`:9100`).
   - `vm-db` (`192.168.56.12`): Redis (`:6379`), MariaDB (`:3306`), Node Exporter (`:9100`), Redis Exporter (`:9121`), điểm mount thử nghiệm `/mnt/hkdn-small-disk`.
   - `vm-app` (`192.168.56.13`): Python API (`:8000/health`, dịch vụ systemd `hkdn-api`), Node Exporter (`:9100`).
2. **Monitoring Stack (Docker Compose):** Chạy Prometheus, Grafana, Alertmanager, Blackbox Exporter cùng các target phụ trợ (`node-exporter` với nhãn `host="lab-host-1"`, `cAdvisor`, `demo-web`).

## Cổng dịch vụ và Phụ thuộc khởi chạy

### Danh sách cổng sử dụng

| Vùng triển khai | Thành phần / Host | Cổng | Phạm vi truy cập | Vai trò |
| :--- | :--- | :---: | :--- | :--- |
| Docker Compose | `hkdn-grafana` | `3000` | Host (`localhost:3000`) | Giao diện Dashboard & lịch sử cảnh báo |
| Docker Compose | `hkdn-cadvisor` | `8080` | Host (`localhost:8080`) | Metric tài nguyên container (phụ trợ) |
| Docker Compose | `hkdn-demo-web` | `8081` -> `80` | Host (`localhost:8081`) | Dịch vụ Nginx mẫu trong Docker (phụ trợ) |
| Docker Compose | `hkdn-prometheus` | `9090` | Host (`localhost:9090`) | Thu thập metric, truy vấn PromQL, đánh giá luật |
| Docker Compose | `hkdn-alertmanager` | `9093` | Host (`localhost:9093`) | Gom nhóm, ức chế (`inhibit`), tạm ẩn cảnh báo |
| Docker Compose | `hkdn-node-exporter` | `9100` | Nội bộ Docker | Metric môi trường Docker Desktop (`lab-host-1`, phụ trợ) |
| Docker Compose | `hkdn-blackbox` | `9115` | Nội bộ Docker | Probe HTTP (`http_2xx`) và TCP (`tcp_connect`) |
| 3 VM Vagrant | `vm-web` (`192.168.56.11`) | `80`, `9100` | Mạng `192.168.56.0/24` | Nginx & Node Exporter |
| 3 VM Vagrant | `vm-db` (`192.168.56.12`) | `6379`, `3306`, `9100`, `9121` | Mạng `192.168.56.0/24` | Redis, MariaDB, Node Exporter & Redis Exporter |
| 3 VM Vagrant | `vm-app` (`192.168.56.13`) | `8000`, `9100` | Mạng `192.168.56.0/24` | Python API (`hkdn-api`) & Node Exporter |

### Thứ tự phụ thuộc khi triển khai

1. **Tầng hạ tầng VM chạy trước:** 3 VM Ubuntu (`vm-web`, `vm-db`, `vm-app`) cần được khởi chạy qua Vagrant trước để mở mạng host-only `192.168.56.0/24` và phơi bày các cổng exporter/dịch vụ.
2. **Tầng Monitoring Stack (Docker Compose) chạy sau:**
   - Yêu cầu tệp `.env` (tạo từ `.env.example`) khai báo `GRAFANA_ADMIN_USER` và `GRAFANA_ADMIN_PASSWORD`.
   - Phụ thuộc giữa các container: `prometheus` phụ thuộc `alertmanager`; `grafana` phụ thuộc `prometheus` (tự động nạp datasource từ `grafana/provisioning/datasources/datasource.yml` và dashboard từ `dashboards/`).

## Dựng lab trên máy sạch

### 1. Yêu cầu môi trường

- Máy tính cá nhân có RAM từ **8–16 GB** (khuyến nghị 16 GB khi chạy đồng thời 3 VM và Docker Desktop).
- Đã cài đặt **Docker** và **Docker Compose** (v2, dùng lệnh `docker compose`).
- Đã cài đặt **VirtualBox** và **Vagrant** (xem hướng dẫn chi tiết tại `docs/vm-environment.md`).
- Đã cài đặt `git` và `curl` (cần thêm `python3` nếu chạy các công cụ phân tích trong `tools/`).
- **Lưu ý cho Windows:** Dùng WSL (Ubuntu) hoặc Git Bash để chạy các script `.sh` trong thư mục `scenarios/`. VirtualBox trên Windows có thể xung đột với WSL2/Hyper-V; nếu `vagrant up` báo lỗi ảo hóa, cần kiểm tra cấu hình hypervisor trên máy host.

### 2. Các bước khởi chạy từ đầu

**Bước 1 – Clone repo và tạo tệp biến môi trường**

```bash
git clone [https://github.com/LeNhu1409/infrastructure-monitoring-system.git]
cd infrastructure-monitoring-system
cp .env.example .env     # đặt mật khẩu Grafana tại biến GRAFANA_ADMIN_PASSWORD
```

*(Trên Linux/WSL, chạy thêm `mkdir -p scenarios/textfile` nếu thư mục chưa tồn tại để tránh Docker tự tạo thư mục dưới quyền `root`.)*

**Bước 2 – Dựng cụm 3 VM Linux**

```bash
cd vagrant
vagrant up
vagrant status  # kiểm tra cả 3 VM (vm-web, vm-db, vm-app) đều ở trạng thái running
cd ..
```

**Bước 3 – Khởi chạy Monitoring Stack bằng Docker Compose**

```bash
docker compose up -d
docker compose ps  # kiểm tra đủ 7 container ở trạng thái Up
```

### 3. Kiểm tra trạng thái khi dựng lab

Chờ khoảng 1–2 phút để các exporter có số liệu, sau đó kiểm tra lần lượt các dịch vụ (chi tiết 17 bước kiểm thử end-to-end xem tại `docs/integration_check.md`):

| Dịch vụ | Địa chỉ | Cách kiểm tra hoạt động |
| :--- | :--- | :--- |
| Prometheus | `http://localhost:9090` | Vào `Status` → `Targets`, kiểm tra đủ 6 job (`prometheus`, `node` gồm `lab-host-1` và 3 VM, `redis`, `cadvisor`, `blackbox-http`, `blackbox-tcp`) đều hiện **UP**; vào `/rules` kiểm tra 9 luật cảnh báo nạp không lỗi. |
| Grafana | `http://localhost:3000` | Đăng nhập bằng tài khoản trong `.env`, vào `Dashboards` → thư mục `HKDN N4.7` → mở **HKDN N4.7 - Host & Service Overview**, kiểm tra 4 bộ lọc (`Máy chủ`, `Dịch vụ`, `Container (id)`, `Mountpoint`). |
| Alertmanager | `http://localhost:9093` | Mở giao diện kiểm tra kết nối với Prometheus và danh sách cảnh báo/Silences. |
| cAdvisor | `http://localhost:8080` | Xem chỉ số CPU, RAM của các container đang chạy (target phụ trợ). |
| Demo Web | `http://localhost:8081` | Hiển thị trang mặc định của Nginx (đối tượng mẫu bị giám sát HTTP trong Docker). |

### 4. Thao tác vận hành nhanh

- **Nạp lại cấu hình Prometheus** sau khi sửa `config/prometheus.yml` hoặc `config/alert.rules.yml`:
  ```bash
  curl -X POST http://localhost:9090/-/reload
  # Hoặc khởi động lại container:
  docker compose restart prometheus
  ```
- **Bật thông báo Telegram (tùy chọn):** Thực hiện theo hướng dẫn tại `docs/telegram-notification.md` (lưu token cục bộ tại `secrets/telegram_token`, bổ sung mount `./secrets:/etc/alertmanager/secrets:ro` khi bật và không commit lên Git).
- **Dừng toàn bộ lab:**
  ```bash
  docker compose down          # thêm -v nếu muốn xóa toàn bộ dữ liệu metric và volume đã lưu
  cd vagrant && vagrant halt   # tắt 3 VM Linux
  ```

### 5. Xử lý lỗi thường gặp

- **Lỗi `Hay tao file .env tu .env.example` khi chạy `docker compose up -d`:** Chưa tạo tệp `.env` hoặc để trống `GRAFANA_ADMIN_PASSWORD`. Chạy lại `cp .env.example .env` và điền mật khẩu hợp lệ.
- **Lỗi trùng cổng (`port is already allocated`):** Một ứng dụng khác trên máy đang chiếm cổng `3000`, `8080`, `8081`, `9090` hoặc `9093`. Dừng ứng dụng đang chiếm cổng trước khi bật lab.
- **Lỗi `\r: command not found` khi chạy script `.sh` trên Windows:** Tệp bị chuyển sang định dạng xuống dòng CRLF. Chạy trên WSL/Git Bash hoặc chuyển về LF bằng `sed -i 's/\r$//' <ten-file.sh>`.
- **Target của 3 VM hiển thị `DOWN` trong Prometheus:** Chạy `vagrant status` trong thư mục `vagrant/` để chắc chắn cả 3 VM đang `running`, đồng thời kiểm tra mạng host-only `192.168.56.0/24` không bị tường lửa máy host chặn.
- **Lỗi ảo hóa khi chạy `vagrant up` trên Windows:** Kiểm tra xung đột giữa VirtualBox với Hyper-V/WSL2 theo ghi chú trong `docs/vm-environment.md`.
- **Cảnh báo `HighCpuUsage` tự bật khi chưa chạy tải:** Có thể do tiến trình cập nhật ngầm của Ubuntu (`unattended-upgrades`, `dpkg`) chạy trên VM 1 vCPU; xem hướng dẫn xử lý tại Mục 5 của `docs/runbook.md`.

## Triển khai thử nghiệm Cloud (AWS EC2)

## Cấu trúc thư mục

```text
├── docker-compose.yml       # Triển khai Monitoring Stack (7 container)
├── .env.example             # Mẫu biến môi trường (copy sang .env khi chạy)
├── .github/workflows/       # Quy trình CI kiểm tra cú pháp cấu hình (promtool)
├── config/                  # prometheus.yml, alert.rules.yml, alertmanager.yml, blackbox.yml, alertmanager.telegram.example.yml
├── cloud/                   # Cấu hình Prometheus (4 luật) và workload HTTP cho nhánh thử nghiệm AWS EC2
├── vagrant/                 # Vagrantfile và provision/ (common.sh, web.sh, db.sh, app.sh) cho 3 VM
├── grafana/provisioning/    # Tự động nạp datasource (Prometheus) và thư mục dashboard HKDN N4.7
├── dashboards/              # Tệp JSON dashboard export từ Grafana (host-service-overview.json)
├── scenarios/               # Kịch bản mô phỏng lỗi (Docker & vm/), textfile/, results.md và results/events.log
├── tools/                   # Script đo baseline (Baseline/baseline.py) và đánh giá NAB (nab_threshold_eval.py)
├── docs/                    # Kiến trúc, yêu cầu, baseline, môi trường VM, runbook, tích hợp, demo
```

### Tài liệu chính trong `docs/`

- **Tổng quan tài liệu:** `docs/README.md`
- **Phân tích & thiết kế:** `docs/requirements.md`, `docs/architecture.md`, `docs/architecture.drawio`, `docs/baseline_result.md`, `docs/nab_result.md`
- **Triển khai & vận hành:** `docs/vm-environment.md`, `docs/runbook.md`, `docs/telegram-notification.md`
- **Kiểm thử & demo:** `docs/integration_check.md`, `docs/demo-script.md`

## Quy tắc làm việc

1. Không commit thẳng vào `main`; làm trên nhánh `feature/<ten-viec>`.
2. Mỗi task là một issue; nhánh và commit nhắc số issue (ví dụ `#12`).
3. Xong thì mở Pull Request kèm mô tả thay đổi và minh chứng kiểm thử, cần ít nhất 1 người review (review chéo theo cặp / Leader duyệt) rồi mới merge.
4. Commit nhỏ, thông điệp rõ (ví dụ `Cập nhật runbook và hướng dẫn dựng lab`), không dùng `fix`, `update` chung chung.
5. Dùng đúng tài khoản GitHub của mình để lịch sử phản ánh đúng đóng góp.
6. **Không commit** mật khẩu, token, webhook, IP/tên hệ thống/log thật của VNPT. Chỉ dùng `.env` và `secrets/` (đã nằm trong `.gitignore`).

## Tiêu chí nghiệm thu

- [ ] Metric được thu thập và hiển thị theo thời gian.
- [ ] Ít nhất 3 kịch bản cảnh báo được chứng minh bằng demo (CPU cao, disk đầy giả lập, service down).
- [ ] Có hướng dẫn xử lý và cách phân biệt cảnh báo giả; không dùng credential sản xuất.

## Sản phẩm bàn giao

- [ ] Sơ đồ kiến trúc giám sát (`docs/architecture.md` + `docs/architecture.drawio`/PNG)
- [ ] Dashboard và cấu hình cảnh báo có version control
- [ ] Bộ kịch bản lỗi và kết quả thử nghiệm (`scenarios/`)
- [ ] Runbook xử lý cảnh báo và hướng dẫn dựng lại lab (`docs/runbook.md`, `README.md`)

## Lưu ý

- Nếu chạy bằng Docker Desktop (Windows/macOS), Node Exporter (`lab-host-1`) đo máy ảo Linux bên trong Docker chứ không phải máy thật, và cAdvisor dùng nhãn `id` thay vì `name` ở các panel container. Các target này chỉ đóng vai trò phụ trợ; đối tượng giám sát chính là 3 VM Linux (`vm-web`, `vm-db`, `vm-app`).
- Toàn bộ **9 luật cảnh báo** trong `config/alert.rules.yml` (gồm 2 luật sẵn sàng `NodeExporterDown`, `ServiceDown` và 7 luật ngưỡng tài nguyên CPU `70%/90%`, RAM `80%/90%`, Disk root `/` `80%/90%`, Disk giả lập `>80%`) đã được bật dựa trên kết quả đo baseline 18 giờ (`docs/baseline_result.md`) để phục vụ kiểm thử prototype. Đây là ngưỡng đề xuất trong phạm vi lab, chưa phải tiêu chuẩn production và đang chờ thống nhất chính thức với UTH cùng mentor VNPT. Luật `ServiceDown` hiện áp dụng cho HTTP probe (`blackbox-http`); chi tiết danh mục luật và quy trình xử lý xem tại `docs/runbook.md`.