# HKDN UTH – VNPT NET | Đề tài N4.7

**Xây dựng hệ thống giám sát máy chủ, Cloud và trung tâm dữ liệu**

Nhóm 11 – Học kỳ doanh nghiệp UTH – VNPT NET (01/11/2026 – 06/03/2027)

Prototype quan sát (observability) trong môi trường lab kiểm soát: thu thập metric, dashboard, cảnh báo ngưỡng và mô phỏng lỗi. Đây là mô hình nhiều máy chủ phục vụ thử nghiệm giám sát, không phải mô phỏng đầy đủ nền tảng Cloud hay thay thế NOC/DCIM trung tâm dữ liệu thực tế.

## 1. Kiến trúc triển khai hiện tại

`Prometheus`, `Grafana`, `Alertmanager`, `Node Exporter`, `Redis Exporter`, `cAdvisor`, `Blackbox Exporter`, `Docker Compose`, `VirtualBox`, `Vagrant`.

## Môi trường lab
Hệ thống gồm 2 vùng triển khai
1. **Đối tượng giám sát chính (VirtualBox + Vagrant):** 3 VM Ubuntu 22.04 trên mạng host-only `192.168.56.0/24`:
   - `vm-web` (`192.168.56.11`): Nginx (`:80`), Node Exporter (`:9100`).
   - `vm-db` (`192.168.56.12`): Redis (`:6379`), MariaDB (`:3306`), Node Exporter (`:9100`), Redis Exporter (`:9121`), điểm mount thử nghiệm `/mnt/hkdn-small-disk`.
   - `vm-app` (`192.168.56.13`): Python API (`:8000/health`, service `hkdn-api`), Node Exporter (`:9100`).
2. **Monitoring stack (Docker Compose):** Chạy Prometheus, Grafana, Alertmanager, Blackbox Exporter cùng các target phụ trợ (`node-exporter` `lab-host-1`, `cAdvisor`, `demo-web`).

## Cổng dịch vụ và Phụ thuộc khởi chạy

### Danh sách cổng sử dụng

| Vùng triển khai | Thành phần / Host | Cổng | Phạm vi truy cập | Vai trò |
| :--- | :--- | :---: | :--- | :--- |
| Docker Compose | `hkdn-grafana` | `3000` | Host (`localhost:3000`) | Giao diện Dashboard & lịch sử cảnh báo |
| Docker Compose | `hkdn-cadvisor` | `8080` | Host (`localhost:8080`) | Metric tài nguyên container (phụ trợ) |
| Docker Compose | `hkdn-demo-web` | `8081` → `80` | Host (`localhost:8081`) | Dịch vụ Nginx mẫu trong Docker (phụ trợ) |
| Docker Compose | `hkdn-prometheus` | `9090` | Host (`localhost:9090`) | Thu thập metric, truy vấn PromQL, đánh giá luật |
| Docker Compose | `hkdn-alertmanager` | `9093` | Host (`localhost:9093`) | Gom nhóm, ức chế (`inhibit`), tạm ẩn cảnh báo |
| Docker Compose | `hkdn-node-exporter` | `9100` | Nội bộ Docker | Metric Docker Desktop (`lab-host-1`, phụ trợ) |
| Docker Compose | `hkdn-blackbox` | `9115` | Nội bộ Docker | Probe HTTP (`http_2xx`) và TCP (`tcp_connect`) |
| 3 VM Vagrant | `vm-web` (`192.168.56.11`) | `80`, `9100` | Mạng `192.168.56.0/24` | Nginx & Node Exporter |
| 3 VM Vagrant | `vm-db` (`192.168.56.12`) | `6379`, `3306`, `9100`, `9121` | Mạng `192.168.56.0/24` | Redis, MariaDB, Node Exporter & Redis Exporter |
| 3 VM Vagrant | `vm-app` (`192.168.56.13`) | `8000`, `9100` | Mạng `192.168.56.0/24` | Python API (`hkdn-api`) & Node Exporter |

### Thứ tự phụ thuộc khi triển khai

1. **Tầng hạ tầng VM chạy trước:** 3 VM Ubuntu (`vm-web`, `vm-db`, `vm-app`) cần được khởi chạy qua Vagrant trước để mở mạng host-only `192.168.56.0/24` và đưa ra các cổng exporter/dịch vụ.
2. **Tầng Monitoring Stack (Docker Compose) chạy sau:**
   - Yêu cầu file `.env` (tạo từ `.env.example`) khai báo `GRAFANA_ADMIN_USER` và `GRAFANA_ADMIN_PASSWORD`.
   - Phụ thuộc giữa các container: `prometheus` phụ thuộc `alertmanager`; `grafana` phụ thuộc `prometheus` (tự động nạp datasource và dashboard từ `grafana/provisioning/datasources/datasource.yml` và `dashboards/`).
 


## Dựng lab trên máy sạch

### 1. Yêu cầu môi trường
- Máy tính cá nhân có RAM từ **8–16 GB** (khuyến nghị 16 GB khi chạy đồng thời 3 VM và Docker Desktop).
- Đã cài đặt **Docker** và **Docker Compose**.
- Đã cài đặt **VirtualBox** và **Vagrant** (để dựng cụm 3 VM Linux; xem chi tiết tại `docs/vm-environment.md`).
- Đã cài đặt `git` và `curl` (cần thêm `python3` nếu chạy các công cụ trong `tools/`).
- **Lưu ý cho Windows:** Bật WSL2 backend trong Docker Desktop và dùng WSL (Ubuntu) hoặc Git Bash để chạy các script `.sh` trong thư mục `scenarios/`. VirtualBox trên Windows có thể xung đột với WSL2/Hyper-V; nếu vagrant up báo lỗi ảo hóa, cần kiểm tra cấu hình hypervisor trên máy host.

### 2. Các bước khởi chạy từ đầu
**Bước 1 – Clone repo và tạo file biến môi trường**
```bash
git clone <link-repo>
cd infrastructure-monitoring-system
cp .env.example .env     # đổi mật khẩu Grafana trong .env tại GRAFANA_ADMIN_PASSWORD
```

*(Trên Linux/WSL, chạy thêm mkdir -p scenarios/textfile nếu thư mục chưa tồn tại để tránh Docker tự tạo thư mục dưới quyền root.)*


**Bước 2 – Dựng cụm 3 VM Linux**
```bash 
cd vagrant
vagrant up
vagrant status  # kiểm tra cả 3 VM (vm-web, vm-db, vm-app) đều ở trạng thái running
cd ..
```

**Bước 3 - Khởi chạy Monitoring stack bằng Docker Compose**
```bash
docker compose up -d
docker compose ps  # kiểm tra đủ 7 container ở trạng thái Up
```

### 3. Kiểm tra trạng thái khi dựng lab
| Dịch vụ | Địa chỉ | Cách kiểm tra hoạt động |
|---|---|---|
| Prometheus | http://localhost:9090 | Vào mục `Status` -> `Targets`, kiểm tra đủ 6 job (`prometheus`, `node` gồm `lab-host-1` và  `3 VM`, `redis`, `cadvisor`, `blackbox-http`, `blackbox-tcp`) đều hiện **UP**. Vào /rules kiểm tra 9 luật cảnh báo nạp không lỗi. |
| Grafana | http://localhost:3000 (tài khoản trong `.env`) | Đăng nhập bằng tài khoản trong `.env`, vào `Dashboards` -> thư mục `HKDN N4.7` -> mở **HKDN N4.7 - Host & Service Overview**, kiểm tra 4 bộ lọc (Máy chủ, Dịch vụ, Container (id), Mountpoint).  |
| Alertmanager | http://localhost:9093 | Mở giao diện kiểm tra kết nối với Prometheus và danh sách cảnh báo/Silences. |
| cAdvisor | http://localhost:8080 | Xem chỉ số CPU, RAM của các container đang chạy (target phụ trợ). |
| Demo web (đối tượng bị giám sát) | http://localhost:8081 | Hiển thị trang mặc định của Nginx (đối tượng mẫu bị giám sát HTTP trong Docker) |



### 4. Thao tác vận hành nhanh
- **Nạp lại cấu hình Prometheus** sau khi sửa `config/prometheus.yml` hoặc `config/alert.rules.yml`:
  ```bash
  curl -X POST http://localhost:9090/-/reload
  # hoặc khởi động lại container: 
  docker compose restart prometheus
  ```
- **Bật cảnh báo Telegram (tùy chọn):** Thực hiện theo hướng dẫn tại docs/telegram-notification.md (lưu token cục bộ tại secrets/telegram_token, bổ sung mount ./secrets:/etc/alertmanager/secrets:ro khi bật và không commit lên Git).
- **Dừng toàn bộ lab:**
  ```bash
  docker compose down          # thêm -v nếu muốn xóa dữ liệu metric đã lưu
  cd vagrant && vagrant halt   # tắt 3 VM Linux
  ```

### 5. Xử lý lỗi thường gặp
- Lỗi *Hay tao file .env tu .env.example* khi chạy `docker compose up -d`: Chưa tạo tệp .env hoặc để trống GRAFANA_ADMIN_PASSWORD. Chạy lại `cp .env.example .env` và điền mật khẩu hợp lệ.
- Lỗi trùng cổng (*port is already allocated*): Một ứng dụng khác trên máy đang dùng cổng 3000, 8080, 8081, 9090 hoặc 9093. Dừng ứng dụng đang chiếm cổng trước khi bật lab.
- Lỗi `\r: command not found` khi chạy script `.sh` trên Windows: File bị chuyển sang định dạng xuống dòng CRLF. Chạy trên WSL/Git Bash hoặc chuyển về LF bằng `sed -i 's/\r$//' <ten-file.sh>`.
- Target của 3 VM hiển thị DOWN trong Prometheus: Kiểm tra `vagrant status` để chắc chắn 3 VM đang chạy và mạng host-only `192.168.56.0/24` không bị tường lửa máy host chặn.
- Lỗi ảo hóa khi chạy `vagrant up` trên Windows: Kiểm tra xung đột giữa VirtualBox với Hyper-V/WSL2 theo ghi chú trong `docs/vm-environment.md`.
- Cảnh báo `HighCpuUsage` tự bật khi chưa chạy tải: Có thể do tiến trình cập nhật ngầm của Ubuntu (unattended-upgrades, dpkg) chạy trên VM 1 vCPU; xem hướng dẫn xử lý tại *Mục 5* của `docs/runbook.md`.


Dừng monitoring stack: `docker compose down`.  
Dừng các VM: vào thư mục `vagrant` và chạy `vagrant halt`.  
Chỉ dùng `docker compose down -v` khi chủ động muốn xóa volume dữ liệu của Docker.

```
├── docker-compose.yml       # triển khai Monitoring Stack (7 container)
├── .env.example             # mẫu biến môi trường (copy sang .env khi chạy)
├── .github/workflows/       # quy trình CI kiểm tra cú pháp cấu hình (promtool)
├── config/                  # prometheus.yml, alert.rules.yml, alertmanager.yml, blackbox.yml, alertmanager.telegram.example.yml
├── vagrant/                 # vagrantfile và provision/ (common.sh, web.sh, db.sh, app.sh) cho 3 VM
├── grafana/provisioning/    # tự động nạp datasource (Prometheus) và thư mục dashboard HKDN N4.7
├── dashboards/              # JSON dashboard export từ Grafana (host-service-overview.json)
├── scenarios/               # kịch bản mô phỏng lỗi 
├── tools/                   # script đo baseline (Baseline/baseline.py) và đánh giá NAB (nab_threshold_eval.py)
├── docs/                    # kiến trúc, yêu cầu, baseline, môi trường VM, runbook, tích hợp, demo                 
```

#### Tài liệu chính trong docs/:
- Tổng quan tài liệu: `docs/README.md`
- Phân tích & thiết kế: `docs/requirements.md`, `docs/architecture.md`, `docs/baseline_result.md`, `docs/nab_result.md`
- Triển khai & vận hành: `docs/vm-environment.md`, `docs/runbook.md`, `docs/telegram-notification.md`
- Kiểm thử & demo: `docs/integration_check.md`, `docs/demo-script.md`

## Quy tắc làm việc

1. Không commit trực tiếp vào `main`; làm việc trên nhánh `feature/<ten-viec>`.
2. Mỗi task nên gắn với issue; nhánh và commit ghi rõ nội dung công việc.
3. Hoàn thành task thì mở Pull Request, có ít nhất một người review trước khi merge.
4. Commit nhỏ, thông điệp rõ ràng; tránh các thông điệp chung chung như `update` hoặc `fix`.
5. Không commit mật khẩu, token, webhook, credential hoặc dữ liệu nội bộ. Dùng `.env` cục bộ và giữ file này ngoài Git.

## 9. Tiêu chí nghiệm thu

- [ ] Thu thập và hiển thị metric từ các máy chủ/dịch vụ trong lab.
- [ ] Dashboard thể hiện được trạng thái và tài nguyên của ba Linux VM.
- [ ] Có minh chứng cho ít nhất ba kịch bản: CPU cao, Disk Full giả lập, Service Down.
- [ ] Có kết quả baseline, luật cảnh báo và thời gian phát hiện/khôi phục.
- [ ] Có hướng dẫn dựng lab và runbook xử lý cảnh báo.
- [ ] Không sử dụng credential hoặc dữ liệu của hệ thống sản xuất.

## 10. Sản phẩm bàn giao

- [ ] Sơ đồ kiến trúc giám sát (`docs/architecture.md` + `.drawio`/PNG)
- [ ] Dashboard và cấu hình cảnh báo có version control
- [ ] Bộ kịch bản lỗi và kết quả thử nghiệm (`scenarios/`)
- [ ] Runbook xử lý cảnh báo và hướng dẫn dựng lại lab (`docs/runbook.md`, `README.md`)

## 11. Infrastructure Performance & Capacity Intelligence

| Module | Implementation | Live verification |
|---|---|---|
| Prometheus data readiness | Implemented | Not tested: Docker daemon unavailable |
| Local benchmark engine and comparison | Implemented | Not tested: no local monitoring stack |
| Capacity forecasting and held-out MAE/RMSE | Implemented | Not tested: insufficient live history |
| Telegram delivery and two latency measurements | Implemented | Not tested: no Telegram credential/access |
| EC2 CloudWatch read-only collector | Implemented | Not tested: no AWS credential/access |
| Nginx/API SLO and error budget | Implemented | Not tested: Prometheus unavailable |
| Evidence-based health assessment | Implemented | Not tested: Prometheus unavailable |
| Grafana intelligence dashboards | Implemented | Not tested: Grafana unavailable |

The combined runner is `scripts/run_all_experiments.sh`. It deliberately skips
capacity forecasting and CloudWatch when the required real CSV or AWS variables
are absent. It never runs benchmarks against EC2.

## 12. Giới hạn cần lưu ý

- Nếu chạy bằng Docker Desktop (Windows/macOS), Node Exporter (lab-host-1) đo máy ảo Linux bên trong Docker chứ không phải máy thật, và cAdvisor dùng nhãn id thay vì name ở các panel container. Các target này chỉ đóng vai trò phụ trợ; đối tượng giám sát chính là 3 VM Linux (vm-web, vm-db, vm-app).
- Toàn bộ 9 luật cảnh báo trong config/alert.rules.yml (gồm 2 luật sẵn sàng NodeExporterDown, ServiceDown và 7 luật ngưỡng tài nguyên CPU 70%/90%, RAM 80%/90%, Disk root / 80%/90%, Disk giả lập >80%) đã được bật dựa trên kết quả đo baseline 18 giờ (docs/baseline_result.md) để phục vụ kiểm thử prototype. Đây là ngưỡng đề xuất trong phạm vi lab, chưa phải tiêu chuẩn production và đang chờ thống nhất chính thức với UTH cùng mentor VNPT. Luật ServiceDown hiện áp dụng cho HTTP probe (blackbox-http); chi tiết danh mục luật và quy trình xử lý xem tại docs/runbook.md.
