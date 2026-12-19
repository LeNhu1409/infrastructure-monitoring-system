# DANH SÁCH METRIC THU THẬP
## 1. Giới thiệu
- Tài liệu này tổng hợp các Metric được thu thập trong dự án
"Xây dựng hệ thống giám sát máy chủ, Cloud và trung tâm dữ liệu".
Hệ thống sử dụng 4 Exporter:
- Node Exporter: Thu thập thông tin CPU, RAM, Disk, Network và Uptime.
- cAdvisor: Thu thập thông tin tài nguyên và hoạt động của Docker.
- Blackbox Exporter: Kiểm tra trạng thái và khả năng truy cập của Endpoint.
- Redis Exporter: Thu thập thông tin trạng thái, bộ nhớ, kết nối và hoạt động của Redis.
- Tài liệu tổng hợp 25 Metric tiêu biểu được thu thập từ 4 Exporter. Các Metric của Node Exporter được kiểm chứng trên nhiều máy chủ (`lab-host-1`, `vm-web`, `vm-db` và `vm-app`). Trong đó, ba máy chủ VM (`vm-web`, `vm-db`, `vm-app`) hiện được cấu hình chung trong job `node` của Prometheus.

### 1.1. Nguồn thu thập Metric và Prometheus Targets

Hệ thống sử dụng Prometheus để thu thập Metric từ bốn Exporter chính: Node Exporter, cAdvisor, Blackbox Exporter và Redis Exporter. Các cấu hình scrape được khai báo trong file `config/prometheus.yml`, với chu kỳ thu thập mặc định là 15 giây.

|     Exporter      | Job Prometheus |         Target           | Đối tượng giám sát                 |
|       ---         |      ---       |          ---             |          ---                       |
| Node Exporter     | `node`         | `node-exporter:9100`     | Máy chủ `lab-host-1`               |
| Node Exporter     | `node`         | `192.168.56.11:9100`     | Máy ảo `vm-web`                    |
| Node Exporter     | `node`         | `192.168.56.12:9100`     | Máy ảo `vm-db`                     |
| Node Exporter     | `node`         | `192.168.56.13:9100`     | Máy ảo `vm-app`                    |
| cAdvisor          | `cadvisor`     | `cadvisor:8080`          | Container Docker trên `lab-host-1` |
| Redis Exporter    | `redis`        | `192.168.56.12:9121`     | Redis trên `vm-db`                 |
| Prometheus        | `prometheus`   | `localhost:9090`         | Giám sát chính Prometheus          |
| Blackbox Exporter | `blackbox-http`| `blackbox-exporter:9115` | Kiểm tra các Endpoint HTTP         |
| Blackbox Exporter | `blackbox-tcp` | `blackbox-exporter:9115` | Kiểm tra các Endpoint TCP          |

**Các Endpoint được Blackbox Exporter kiểm tra:**

| Giao thức |        Endpoint                    |      Dịch vụ         |
|   ---     |           ---                      |        ---           |
|   HTTP    | `http://demo-web:80`               | Demo Web             |
|   HTTP    | `http://192.168.56.11:80`          | Nginx trên `vm-web`  |
|   HTTP    | `http://192.168.56.13:8000/health` | API trên `vm-app`    |
|   TCP     | `192.168.56.12:6379`               | Redis trên `vm-db`   |
| TCP       | `192.168.56.12:3306`               | MariaDB trên `vm-db` |

**Ghi chú:**
- Job `node` sử dụng chung cho máy chủ `lab-host-1` và ba máy ảo. Các máy chủ được phân biệt bằng label `host`.
- cAdvisor chỉ thu thập thông tin container Docker trên `lab-host-1`; tài nguyên cấp hệ điều hành của các máy ảo được theo dõi bằng Node Exporter.
- Redis Exporter cung cấp Metric hoạt động của Redis trên `vm-db`.
- Blackbox Exporter kiểm tra khả năng truy cập của các dịch vụ thông qua HTTP và TCP. Prometheus lấy kết quả kiểm tra thông qua target `blackbox-exporter:9115`.
- Ngoài bốn Exporter trên, Prometheus còn có job `prometheus` với target `localhost:9090` để tự giám sát hoạt động của chính nó.

## 2. Node Exporter
- Node Exporter được sử dụng để thu thập thông tin tài nguyên và trạng thái hoạt động của các máy chủ đang được giám sát, bao gồm CPU, RAM, Disk, Network và Uptime.

### 2.1. CPU Usage
- **Ý nghĩa:** Phần trăm CPU đang sử dụng.
- **Đơn vị:** %
- **PromQL:**

```promql
100 * (1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[5m])))
```

### 2.2. Memory Usage
- **Ý nghĩa:** Phần trăm RAM đang sử dụng.
- **Đơn vị:** %
- **PromQL:**

```promql
100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)
```

### 2.3. Filesystem Available
- **Ý nghĩa:** Dung lượng ổ đĩa còn khả dụng trên filesystem được giám sát.
- **Đơn vị:** Bytes
- **PromQL:**

```promql
node_filesystem_avail_bytes{mountpoint=~"/|/mnt/host/c", fstype!="rootfs"}
```

### 2.4. Filesystem Size
- **Ý nghĩa:** Tổng dung lượng của filesystem được giám sát.
- **Đơn vị:** Bytes
- **PromQL:**

```promql
node_filesystem_size_bytes{mountpoint=~"/|/mnt/host/c", fstype!="rootfs"}
```

### 2.5. Filesystem Usage
- **Ý nghĩa:** Phần trăm dung lượng filesystem đã sử dụng.
- **Đơn vị:** %
- **PromQL:**

```promql
100 * (1 - node_filesystem_avail_bytes{mountpoint=~"/|/mnt/host/c", fstype!="rootfs"} / node_filesystem_size_bytes{mountpoint=~"/|/mnt/host/c", fstype!="rootfs"})
```

### 2.6. Network Receive Rate
- **Ý nghĩa:** Tốc độ nhận dữ liệu mạng trên các giao diện mạng của máy chủ.
- **Đơn vị:** Bytes/s
- **PromQL:**

```promql
rate(node_network_receive_bytes_total{device!="lo"}[5m])
```

### 2.7. Network Transmit Rate
- **Ý nghĩa:** Tốc độ gửi dữ liệu mạng trên các giao diện mạng của máy chủ.
- **Đơn vị:** Bytes/s
- **PromQL:**

```promql
rate(node_network_transmit_bytes_total{device!="lo"}[5m])
```

### 2.8. Uptime
- **Ý nghĩa:** Thời gian hệ thống hoạt động kể từ lần khởi động gần nhất.
- **Đơn vị:** Seconds (s)
- **PromQL:**

```promql
node_time_seconds - node_boot_time_seconds
```

**Ghi chú:** Các truy vấn trên được sử dụng để theo dõi tài nguyên của bốn máy chủ: `lab-host-1`, `vm-web`, `vm-db` và `vm-app`. Trong đó, ba máy chủ VM (`vm-web`, `vm-db`, `vm-app`) được cấu hình chung trong job `node` của Prometheus. Kết quả truy vấn được phân biệt thông qua các nhãn như `host`, `instance` và `job`.

## 3. cAdvisor
- cAdvisor được sử dụng để thu thập thông tin tài nguyên và trạng thái hoạt động của các container Docker, bao gồm CPU, RAM, Network và Disk I/O.

- Trong mô hình hiện tại, cAdvisor được triển khai thông qua Docker Compose trên máy `lab-host-1`. Prometheus thu thập dữ liệu từ cAdvisor thông qua job `cadvisor`, với target `cadvisor:8080`.

- Các metric cAdvisor phản ánh thông tin tài nguyên container trên Docker host này. cAdvisor không trực tiếp giám sát container bên trong ba máy ảo `vm-web`, `vm-db` và `vm-app`, do các máy ảo này chưa được triển khai cAdvisor riêng.

- Tài nguyên ở cấp hệ điều hành của ba máy ảo được theo dõi thông qua Node Exporter.

### 3.1. Docker cgroup CPU Usage
- **Ý nghĩa:** Phần trăm CPU được sử dụng bởi cgroup Docker /docker, tính theo mức sử dụng tương đương một lõi CPU.
- **Đơn vị:** %
- **PromQL:**

```promql
rate(container_cpu_usage_seconds_total{cpu="total",id="/docker"}[1m]) * 100
```

- **Giá trị thực tế:** 1.0138589229

### 3.2. Docker cgroup Memory Usage
- **Ý nghĩa:** Lượng bộ nhớ đang được sử dụng bởi cgroup /docker.
- **Đơn vị:** Bytes
- **PromQL:**

```promql
container_memory_usage_bytes{id="/docker"}
```

- **Giá trị thực tế:** 503603200

### 3.3. Root cgroup Network Receive Rate (eth0)
- **Ý nghĩa:** Tốc độ nhận dữ liệu mạng của root cgroup trên giao diện eth0.
- **Đơn vị:** Bytes/s
- **PromQL:**

```promql
rate(container_network_receive_bytes_total{id="/",interface="eth0"}[1m])
```
- **Giá trị thực tế:** 5871.331975206969

### 3.4. Root cgroup Network Transmit Rate (eth0)
- **Ý nghĩa:** Tốc độ gửi dữ liệu mạng của root cgroup trên giao diện eth0.
- **Đơn vị:** Bytes/s
- **PromQL:**

```promql
rate(container_network_transmit_bytes_total{id="/",interface="eth0"}[1m])
```
- **Giá trị thực tế:** 13158.946810227562

### 3.5. Docker Disk Read Rate (/dev/sdd)
- **Ý nghĩa:** Tốc độ đọc dữ liệu từ thiết bị lưu trữ /dev/sdd của cgroup /docker.
- **Đơn vị:** Bytes/s
- **PromQL:**

```promql
rate(container_fs_reads_bytes_total{id="/docker",device="/dev/sdd"}[1m])
```
- **Giá trị thực tế:** 0

### 3.6. Docker Disk Write Rate (/dev/sdd)
- **Ý nghĩa:** Tốc độ ghi dữ liệu vào thiết bị lưu trữ /dev/sdd của cgroup /docker.
- **Đơn vị:** Bytes/s
- **PromQL:**
```promql
rate(container_fs_writes_bytes_total{id="/docker",device="/dev/sdd"}[1m])
```
- **Giá trị thực tế:** 3463.7351200156118

**Ghi chú:** Các Metric Network sử dụng root cgroup (id="/") và giao diện mạng eth0. Các Metric Disk I/O sử dụng cgroup /docker và thiết bị /dev/sdd. Các giá trị thực tế là kết quả ghi nhận tại thời điểm thu thập.

## 4. Lưu ý quan trọng về cAdvisor
1. **CPU và Memory:** Dữ liệu đang lấy từ cgroup `/docker`, phản ánh mức sử dụng CPU và RAM của nhóm tiến trình thuộc cgroup này, không phải tổng CPU và RAM của toàn bộ máy tính.

2. **Network:** Hai metric Network sử dụng root cgroup (`id="/"`) và giao diện mạng `eth0`, phản ánh số liệu mạng ở cấp root cgroup, không phải lưu lượng riêng của từng container.

3. **Disk I/O:** Hai metric Disk Read và Disk Write sử dụng cgroup `/docker` và thiết bị lưu trữ `/dev/sdd`, phản ánh hoạt động đọc/ghi được ghi nhận tại phạm vi đã chọn.

4. **Disk Read:** Giá trị bằng `0` nghĩa là trong khoảng thời gian quan sát 1 phút, Prometheus không ghi nhận tốc độ đọc dữ liệu tại cgroup và thiết bị đã chọn. Điều này không có nghĩa ổ đĩa hoàn toàn không hoạt động.

5. **Phạm vi giám sát:** cAdvisor hiện thu thập metric từ Docker host `lab-host-1` thông qua target `cadvisor:8080`. Ba máy ảo `vm-web`, `vm-db` và `vm-app` chưa có cAdvisor riêng; tài nguyên cấp hệ điều hành của các VM được theo dõi bằng Node Exporter.

## 5. Blackbox Exporter
- Blackbox Exporter được sử dụng để kiểm tra trạng thái hoạt động và khả năng truy cập của các Endpoint dịch vụ thông qua các giao thức HTTP và TCP.
- Trong mô hình hiện tại, Blackbox Exporter được cấu hình để kiểm tra 5 Endpoint:

| Giao thức | Endpoint | Dịch vụ |
|---|---|---|
| HTTP | `http://demo-web:80` | Demo Web |
| HTTP | `http://192.168.56.11:80` | Nginx trên vm-web |
| HTTP | `http://192.168.56.13:8000/health` | API trên vm-app |
| TCP | `192.168.56.12:6379` | Redis trên vm-db |
| TCP | `192.168.56.12:3306` | MariaDB trên vm-db |

- Prometheus thu thập kết quả kiểm tra thông qua hai job `blackbox-http` và `blackbox-tcp`.
- Các metric của Blackbox Exporter phản ánh khả năng truy cập và trạng thái dịch vụ, không phản ánh mức sử dụng CPU, RAM hay Disk của máy chủ.
- Kết quả dưới đây ghi nhận trạng thái kiểm tra các Endpoint tại thời điểm thu thập.

### 5.1. Probe Success
- **Ý nghĩa:** Kiểm tra Endpoint có truy cập thành công hay không.
- **Đơn vị:** 0 hoặc 1
- **PromQL:**

```promql
probe_success
```

- **Kết quả thực tế:** Cả 5 Endpoint đều có giá trị `1`.
- **Ghi chú:** Giá trị `1` nghĩa là kiểm tra thành công, `0` nghĩa là kiểm tra thất bại.

### 5.2. HTTP Status Code
- **Ý nghĩa:** Mã trạng thái HTTP trả về từ Endpoint được kiểm tra.
- **Đơn vị:** HTTP Status Code
- **PromQL:**

```promql
probe_http_status_code
```

- **Kết quả thực tế:** Cả 3 Endpoint sử dụng HTTP đều trả về mã `200`.
- **Ghi chú:** Mã `200` cho biết yêu cầu HTTP được xử lý thành công. Metric này không áp dụng cho hai Endpoint TCP Redis và MariaDB.

### 5.3. Probe Duration
- **Ý nghĩa:** Thời gian thực hiện một lần kiểm tra Endpoint.
- **Đơn vị:** Seconds (s)
- **PromQL:**

```promql
probe_duration_seconds
```

- **Ghi chú:** Giá trị thể hiện tổng thời gian thực hiện một lần kiểm tra Endpoint, có thể thay đổi theo từng lần đo.

## 6. Redis Exporter
- Redis Exporter thu thập các metric về trạng thái, bộ nhớ, kết nối và hoạt động của Redis trên máy chủ `vm-db`.
- **Địa chỉ Exporter:** `192.168.56.12:9121`
- **Prometheus job:** `redis`
- **Host:** `vm-db`

### 6.1. Redis Status
- **Ý nghĩa:** Kiểm tra Redis có hoạt động và có thể được Exporter thu thập dữ liệu hay không.
- **Đơn vị:** Trạng thái (0 hoặc 1)
- **PromQL:**

```promql
redis_up{host="vm-db"}
```

- **Giá trị thực tế:** 1
- **Ghi chú:** Giá trị 1 cho biết Redis đang hoạt động và Exporter thu thập dữ liệu thành công.

### 6.2. Redis Memory Usage
- **Ý nghĩa:** Dung lượng bộ nhớ Redis đang sử dụng.
- **Đơn vị:** Bytes
- **PromQL:**

```promql
redis_memory_used_bytes{host="vm-db"}
```

- **Giá trị thực tế:** 873280 Bytes (khoảng 0.83 MiB)
- **Ghi chú:** Giá trị thể hiện lượng bộ nhớ Redis sử dụng tại thời điểm truy vấn.

### 6.3. Connected Clients
- **Ý nghĩa:** Số lượng client đang kết nối đến Redis.
- **Đơn vị:** Clients
- **PromQL:**

```promql
redis_connected_clients{host="vm-db"}
```

- **Giá trị thực tế:** 1
- **Ghi chú:** Có 1 client đang kết nối tại thời điểm kiểm tra.

### 6.4. Commands Processed
- **Ý nghĩa:** Tổng số lệnh Redis đã xử lý.
- **Đơn vị:** Commands
- **PromQL:**

```promql
redis_commands_processed_total{host="vm-db"}
```

- **Giá trị thực tế:** 1112
- **Ghi chú:** Đây là bộ đếm tích lũy, giá trị tăng theo số lệnh Redis xử lý.

### 6.5. Cache Hits
- **Ý nghĩa:** Tổng số lần tra cứu key thành công.
- **Đơn vị:** Hits
- **PromQL:**

```promql
redis_keyspace_hits_total{host="vm-db"}
```

- **Giá trị thực tế:** 0
- **Ghi chú:** Chưa ghi nhận lần truy cập dữ liệu thành công tại thời điểm kiểm tra.

### 6.6. Cache Misses
- **Ý nghĩa:** Tổng số lần tra cứu key không tìm thấy.
- **Đơn vị:** Misses
- **PromQL:**

```promql
redis_keyspace_misses_total{host="vm-db"}
```

- **Giá trị thực tế:** 0
- **Ghi chú:** Chưa ghi nhận lần truy cập không tìm thấy dữ liệu tại thời điểm kiểm tra.

### 6.7. Database Keys
- **Ý nghĩa:** Số lượng key được lưu trong từng Redis Database.
- **Đơn vị:** Keys
- **PromQL:**

```promql
redis_db_keys{host="vm-db"}
```

- **Giá trị thực tế:** 0 ở db0–db15
- **Ghi chú:** Các database được kiểm tra (db0 đến db15) đều chưa có key.

### 6.8. Redis Uptime
- **Ý nghĩa:** Thời gian Redis đã hoạt động kể từ khi khởi động.
- **Đơn vị:** Seconds (s)
- **PromQL:**

```promql
redis_uptime_in_seconds{host="vm-db"}
```

- **Giá trị thực tế:** 3461 Seconds (s) (khoảng 57 phút 41 giây)
- **Ghi chú:** Thời gian hoạt động được tính từ lần khởi động Redis gần nhất.

## 7. Kết quả thu thập Metric từ lab-host-1 trong môi trường hiện tại
- Sau khi triển khai ba máy ảo `vm-web`, `vm-db` và `vm-app`, hệ thống tiếp tục thu thập dữ liệu Node Exporter từ máy chủ `lab-host-1`.
- Prometheus thu thập dữ liệu thông qua job `node`, sử dụng target `node-exporter:9100`.
- Các metric được ghi nhận bao gồm CPU, RAM, Disk, Network và Uptime.

### 7.1. Kết quả thu thập
- **Host:** `lab-host-1`
- **Job:** `node`
- **Instance:** `node-exporter:9100`

| STT | Nhóm Metric                  | Giá trị thực tế | Đơn vị      |
| --- |     ---                      |   ---           |             |
| 1   | CPU Usage                    | 0.6069          | %           |
| 2   | RAM Usage                    | 14.1440         | %           |
| 3   | Disk C Available             | 10,467,934,208  | Bytes       |
| 4   | Disk C Size                  | 241,286,770,688 | Bytes       |
| 5   | Disk C Usage                 | 95.6612         | %           |
| 6   | Network Receive Rate – eth0  | 41.6023         | Bytes/s     |
| 7   | Network Transmit Rate – eth0 | 932.6563        | Bytes/s     |
| 8   | Uptime                       | 10,733.15       | Seconds (s) |

### 7.2. Các truy vấn PromQL

**1. CPU Usage**
```promql
100 * (1 - avg by (host) (rate(node_cpu_seconds_total{host="lab-host-1", mode="idle"}[5m])))
```

**2. RAM Usage**
```promql
100 * (1 - node_memory_MemAvailable_bytes{host="lab-host-1"} / node_memory_MemTotal_bytes{host="lab-host-1"})
```

**3. Disk C Available**
```promql
node_filesystem_avail_bytes{host="lab-host-1", mountpoint="/mnt/host/c"}
```

**4. Disk C Size**
```promql
node_filesystem_size_bytes{host="lab-host-1", mountpoint="/mnt/host/c"}
```

**5. Disk C Usage**
```promql
100 * (1 - node_filesystem_avail_bytes{host="lab-host-1", mountpoint="/mnt/host/c"} / node_filesystem_size_bytes{host="lab-host-1", mountpoint="/mnt/host/c"})
```

**6. Network Receive Rate**
```promql
rate(node_network_receive_bytes_total{host="lab-host-1", device="eth0"}[5m])
```

**7. Network Transmit Rate**
```promql
rate(node_network_transmit_bytes_total{host="lab-host-1", device="eth0"}[5m])
```

**8. Uptime**
```promql
node_time_seconds{host="lab-host-1"} - node_boot_time_seconds{host="lab-host-1"}
```

### 7.3. Nhận xét
- Prometheus đã truy vấn thành công 8 metric từ máy chủ `lab-host-1`, bao gồm CPU, RAM, Disk, Network và Uptime. Các giá trị phản ánh trạng thái máy chủ tại thời điểm quan sát và có thể thay đổi theo thời gian.

## 8. Thu thập Metric từ 3 VM sau khi hợp nhất cấu hình Node Exporter
### 8.1. Kiểm tra trạng thái thu thập Metric từ 3 VM
- Sau khi cấu hình Prometheus sử dụng chung job `node` cho ba máy ảo `vm-web`, `vm-db` và `vm-app`, tiến hành kiểm tra trạng thái các target Node Exporter. Mỗi máy ảo được phân biệt thông qua label `host`.
Truy vấn PromQL:

```promql
up{job="node", host=~"vm-web|vm-db|vm-app"}
```

Kết quả:
| Host   | Instance           | Job  | Trạng thái |
|  ---   |     ---            |  --- |            |
| vm-web | 192.168.56.11:9100 | node | 1          |
| vm-db  | 192.168.56.12:9100 | node | 1          |
| vm-app | 192.168.56.13:9100 | node | 1          |

- Giá trị 1 cho biết Prometheus đang thu thập dữ liệu thành công từ Node Exporter trên máy tương ứng. Cả ba VM đều ở trạng thái UP.

### 8.2. Thu thập thông tin CPU
- Sử dụng Node Exporter để thu thập mức sử dụng CPU trên ba máy ảo.
Truy vấn PromQL:
CPU Usage:
```promql

100 * (1 - avg by (host) (
  rate(node_cpu_seconds_total{
    job="node",
    host=~"vm-web|vm-db|vm-app",
    mode="idle"
  }[5m])
))
```

CPU theo từng chế độ hoạt động:

```promql
sum by (host, mode) (
  rate(node_cpu_seconds_total{
    job="node",
    host=~"vm-web|vm-db|vm-app"
  }[5m])
)
```

Kết quả CPU Usage:
| Máy ảo | CPU Usage (%) |
|  ---   |     ---       |
| vm-web | 10.0686       |
| vm-db  | 10.5449       |
| vm-app | 7.9910        |

- Ngoài mức sử dụng CPU tổng thể, hệ thống còn thu thập thời gian CPU theo từng chế độ hoạt động thông qua metric node_cpu_seconds_total. Dữ liệu được phân loại theo các mode như idle, user, system, iowait, irq, nice, softirq và steal.
- Các dữ liệu này giúp theo dõi hoạt động CPU và hỗ trợ phân tích nguyên nhân khi mức sử dụng CPU tăng cao.

### 8.3. Thu thập thông tin RAM
- Sử dụng các metric của Node Exporter để theo dõi tỷ lệ sử dụng RAM, dung lượng RAM khả dụng và tổng dung lượng RAM.
Truy vấn PromQL:
RAM Usage:

```promql
100 * (
  1 - node_memory_MemAvailable_bytes{
    job="node",
    host=~"vm-web|vm-db|vm-app"
  }
  /
  node_memory_MemTotal_bytes{
    job="node",
    host=~"vm-web|vm-db|vm-app"
  }
)
```

- Kết quả RAM Usage:
| Máy ảo | RAM Usage (%) |
|  ---   |     ---       |
| vm-web | 35.0547       |
| vm-db  | 42.0810       |
| vm-app | 35.4227       |

Truy vấn PromQL:
RAM Available:

```promql
node_memory_MemAvailable_bytes{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```

RAM Total:

```promql
node_memory_MemTotal_bytes{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```

Thông tin dung lượng bộ nhớ:
| Máy ảo | RAM khả dụng (Bytes) | Tổng RAM (Bytes) |
|  ---   |     ---              |   ---            |
| vm-web | 652357632            | 1003905024       |
| vm-db  | 581267456            | 1003905024       |
| vm-app | 648032256            | 1003905024       |

- Các metric này giúp theo dõi tình trạng sử dụng bộ nhớ của từng VM và xác định máy chủ có mức tiêu thụ RAM cao.

### 8.4. Thu thập thông tin Disk
- Sử dụng các metric node_filesystem_avail_bytes và node_filesystem_size_bytes để theo dõi dung lượng ổ đĩa trên phân vùng /.
Disk Usage:

```promql
100 * (
  1 - node_filesystem_avail_bytes{
    job="node",
    host=~"vm-web|vm-db|vm-app",
    mountpoint="/",
    fstype!="rootfs"
  }
  /
  node_filesystem_size_bytes{
    job="node",
    host=~"vm-web|vm-db|vm-app",
    mountpoint="/",
    fstype!="rootfs"
  }
)
```

Kết quả Disk Usage:
| Máy ảo | Disk Usage (%) |
|  ---   |     ---        |
| vm-web | 5.8329         |
| vm-db  | 6.4277         |
| vm-app | 5.6179         |

Disk Available:

```promql
node_filesystem_avail_bytes{
  job="node",
  host=~"vm-web|vm-db|vm-app",
  mountpoint="/",
  fstype!="rootfs"
}
```

Disk Size:

```promql
node_filesystem_size_bytes{
  job="node",
  host=~"vm-web|vm-db|vm-app",
  mountpoint="/",
  fstype!="rootfs"
}
```

Thông tin dung lượng ổ đĩa:
| Máy ảo | Dung lượng còn khả dụng (Bytes) | Tổng dung lượng (Bytes) |
|  ---   |     ---                         |   ---                   |
| vm-web | 39131586560                     | 41555521536             |
| vm-db  | 38884413440                     | 41555521536             |
| vm-app | 39220973568                     | 41555521536             |

- Các dữ liệu này giúp theo dõi dung lượng lưu trữ còn lại và tỷ lệ sử dụng ổ đĩa trên từng máy ảo.

### 8.5. Thu thập thông tin Network
Network Receive:

```promql
node_network_receive_bytes_total{
  job="node",
  host=~"vm-web|vm-db|vm-app",
  device!="lo"
}
```

Network Transmit:

```promql
node_network_transmit_bytes_total{
  job="node",
  host=~"vm-web|vm-db|vm-app",
  device!="lo"
}
```

Network Interface Status:

```promql
node_network_up{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```

- Sử dụng Node Exporter để thu thập dữ liệu lưu lượng mạng thông qua các metric:
- node_network_receive_bytes_total: tổng số byte đã nhận trên giao diện mạng.
- node_network_transmit_bytes_total: tổng số byte đã gửi trên giao diện mạng.
- node_network_up: trạng thái hoạt động của giao diện mạng.
- Các metric lưu lượng nhận và gửi là bộ đếm tích lũy (counter), không phải tốc độ truyền dữ liệu tức thời.
- Kết quả kiểm tra trạng thái giao diện mạng cho thấy các giao diện enp0s3 và enp0s8 trên cả ba VM đều có giá trị node_network_up = 1. Giao diện lo là giao diện loopback nội bộ. Giá trị 0 tại metric node_network_up không đồng nghĩa với việc các giao diện mạng phục vụ kết nối giữa các máy ảo bị lỗi.
- Dữ liệu Network giúp theo dõi hoạt động truyền nhận dữ liệu và tình trạng các giao diện mạng trên từng máy ảo.

### 8.6. Thu thập Uptime và thông tin hệ thống
- Ngoài các nhóm metric chính, hệ thống còn thu thập thời gian hoạt động, số tiến trình đang chạy và tải hệ thống.
Uptime:
```promql
node_time_seconds{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
-
node_boot_time_seconds{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```
Kết quả Uptime:
| Máy ảo | Uptime (Seconds) |
|  ---   |     ---          |
| vm-web | 2125.8985        |
| vm-db  | 2062.5692        |
| vm-app | 1980.4508        |

Số tiến trình đang chạy:
```promql
node_procs_running{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```
- Số tiến trình đang chạy (`node_procs_running`):
| Máy ảo | Số tiến trình |
|  ---   |     ---       |
| vm-web | 4             |
| vm-db  | 4             |
| vm-app | 3             |

Load Average 1 phút:
```promql
node_load1{
  job="node",
  host=~"vm-web|vm-db|vm-app"
}
```
- Tải hệ thống trong 1 phút (`node_load1`):
| Máy ảo | Load Average 1 phút |
|  ---   |     ---             |
| vm-web | 0                   |
| vm-db  | 0.01                |
| vm-app | 0                   |

- Các thông tin này hỗ trợ đánh giá thời gian hoạt động và tình trạng tải của từng máy chủ.
- `node_procs_running`: Số lượng tiến trình đang chạy trên máy chủ.
- `node_load1`: Giá trị tải trung bình của hệ thống trong 1 phút, không phải phần trăm sử dụng CPU.

### 8.7. Nhận xét kết quả thu thập

- Sau khi hợp nhất cấu hình Node Exporter vào job `node`, Prometheus có thể thu thập metric từ cả ba VM thông qua cùng một job và phân biệt từng máy chủ bằng nhãn `host`.
- Kết quả thu thập cho thấy:
  - Cả ba VM `vm-web`, `vm-db` và `vm-app` đều có trạng thái UP.
  - CPU Usage của ba máy ảo trong lần ghi nhận này dao động khoảng 7.99% đến 10.54%.
  - RAM Usage dao động khoảng 35.05% đến 42.08%.
  - Disk Usage trên phân vùng `/` dao động khoảng 5.62% đến 6.43%.
  - Các metric Network ghi nhận dữ liệu truyền nhận và trạng thái các giao diện mạng.
  - Hệ thống thu thập thêm Uptime, số tiến trình và Load Average để hỗ trợ theo dõi tình trạng hoạt động của máy chủ.
- Như vậy, cấu hình Prometheus hiện tại đáp ứng việc thu thập và phân loại các nhóm metric cơ bản từ ba máy ảo thông qua một job Node Exporter chung.

## 9. Tổng kết
- Hệ thống đã lựa chọn và ghi nhận 25 Metric tiêu biểu từ 4 Exporter. Danh sách 25 Metric này được thống kê riêng theo từng Exporter. Ngoài ra, tài liệu còn bổ sung kết quả kiểm chứng chi tiết các nhóm Metric CPU, RAM, Disk, Network và thông tin hệ thống trên `lab-host-1` cùng ba máy ảo `vm-web`, `vm-db` và `vm-app`. Các Metric bổ sung phục vụ việc kiểm chứng và đánh giá kết quả thu thập, không được tính vào tổng số 25 Metric tiêu biểu.

| Exporter          | Số lượng Metric | Nhóm thông tin                                                      |
|  ---              |     ---         |   ---                                                               |
| Node Exporter     | 8               | CPU, RAM, Disk, Network, Uptime                                     |
| cAdvisor          | 6               | CPU, Memory, Network, Disk I/O                                      |
| Blackbox Exporter | 3               | Endpoint, HTTP Status, Probe Duration                               |
| Redis Exporter    | 8               | Trạng thái Redis, Memory, Clients, Commands, Cache, Database, Uptime|
| **Tổng cộng**     | **25**          |              4 Exporter                                             |

- Các Metric được truy vấn bằng PromQL trên Prometheus và ghi nhận giá trị thực tế tại thời điểm kiểm tra. Hệ thống sử dụng Node Exporter để thu thập thông tin tài nguyên máy chủ, cAdvisor để giám sát container, Blackbox Exporter để kiểm tra khả năng truy cập của các Endpoint thông qua giao thức HTTP và TCP, và Redis Exporter để thu thập thông tin hoạt động của Redis.
- Dữ liệu thu thập được có thể sử dụng để xây dựng Dashboard, thiết lập ngưỡng cảnh báo và phân tích tình trạng hoạt động của hệ thống.