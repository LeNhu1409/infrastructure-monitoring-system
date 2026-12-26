# AWS Cloud Baseline – EC2

## 1. Mục tiêu

Báo cáo ghi nhận baseline tài nguyên của máy chủ AWS EC2 trong môi trường thử nghiệm N4.7. Các chỉ số được thu thập từ Prometheus và Node Exporter, nhằm mô tả trạng thái hoạt động của guest OS trong điều kiện tải nhẹ.

Kết quả này là baseline mô tả của một máy EC2 trong khoảng đo được thực hiện, không đại diện cho hiệu năng của toàn bộ hạ tầng AWS hoặc môi trường production.

## 2. Môi trường thử nghiệm

| Thành phần | Thông tin |
|---|---|
| Cloud provider | AWS EC2 |
| Instance | `n47-cloud-monitor` |
| Instance type | `t3.small` |
| vCPU / RAM | 2 vCPU / 2 GiB |
| Hệ điều hành | Ubuntu 24.04.5 |
| Region / AZ | `ap-southeast-2` / `ap-southeast-2b` |
| Prometheus | 2.45.3 |
| Node Exporter | 1.7.0 |
| Prometheus scrape interval | 15 giây |
| Prometheus retention | 15 ngày |
| Host label | `cloud-vm1` |
| Network interface | `ens5` |

Prometheus và Node Exporter chạy trên cùng EC2. Prometheus truy vấn Node Exporter qua địa chỉ loopback. Các chỉ số CPU, RAM, filesystem và network trong báo cáo là metric ở lớp guest OS do Node Exporter cung cấp; đây không phải toàn bộ metric hạ tầng AWS CloudWatch.

## 3. Phương pháp đo

- Cửa sổ thống kê: rolling window 18 giờ 30 phút.
- Chu kỳ scrape Prometheus: 15 giây.
- Các thống kê phân vị và trung bình được tính trên chuỗi đánh giá theo bước 1 phút.
- CPU sử dụng `rate(...[5m])` để tính tốc độ thay đổi bộ đếm CPU trong cửa sổ 5 phút.
- Network Receive/Transmit cũng sử dụng `rate(...[5m])`.
- Disk chỉ xét filesystem root `/`, loại trừ các filesystem tạm.
- Các truy vấn được thực hiện riêng biệt; thời điểm đánh giá cuối của từng truy vấn không hoàn toàn trùng nhau.

### 3.1. Mốc thời gian và tính đồng bộ

Các truy vấn baseline được thực hiện ngày **11/12/2026 (UTC)**, mỗi truy vấn sử dụng cửa sổ rolling **18 giờ 30 phút**. Tuy nhiên, thời điểm đánh giá cuối của từng metric khác nhau do truy vấn được gửi riêng biệt. Vì vậy, không thể xác định một cặp thời điểm bắt đầu–kết thúc chung và chính xác cho tất cả metric từ các kết quả truy vấn hiện được lưu lại.

Báo cáo không gán một mốc thời gian chung giả định cho các metric. Khi cần so sánh đồng bộ tuyệt đối, cần chạy lại các truy vấn với cùng một `start`, `end` cố định trong Prometheus API.

### 3.2. Kiểm tra tính liên tục dữ liệu

Với scrape interval 15 giây và cửa sổ 18 giờ 30 phút, số mẫu kỳ vọng là:

`18,5 × 60 × 60 / 15 = 4.440 mẫu`

Các truy vấn `count_over_time` ghi nhận 4.440 mẫu cho các chuỗi CPU, RAM, Disk root và Network trong cửa sổ được kiểm tra. Truy vấn `min_over_time(up{job="node"}[18h30m])` trả về `1`, cho thấy target Node Exporter không có trạng thái `DOWN` trong cửa sổ kiểm tra tương ứng.

Lưu ý: kết quả `up` và số mẫu được truy vấn ở các thời điểm riêng; đây là bằng chứng về tính liên tục trong từng cửa sổ truy vấn, không chứng minh tất cả metric có chung một cửa sổ đồng bộ.

## 4. Workload thử nghiệm

Trong thời gian thử nghiệm, EC2 chạy workload tại `cloud/loadgen/workload.py`. Chương trình gửi HTTP GET đến `http://127.0.0.1/` với tần suất:

- Ban ngày (07:00–21:59, giờ Việt Nam): khoảng 1 request/giây.
- Ban đêm (22:00–06:59, giờ Việt Nam): khoảng 1 request/30 giây.

Đây là workload nhẹ, chủ yếu duy trì hoạt động HTTP cơ bản; không chủ động tạo tải CPU hoặc RAM. Vì vậy, CPU trung bình thấp trong kết quả baseline phản ánh điều kiện tải nhẹ của thử nghiệm, không đại diện cho hiệu năng EC2 khi chịu tải cao.

## 5. Kết quả Cloud Baseline

Các giá trị CPU, RAM và Disk được biểu diễn theo phần trăm. Network được biểu diễn bằng byte/giây (B/s).

| Chỉ số | Average | P50 | P95 | P99 | Maximum |
|---|---:|---:|---:|---:|---:|
| CPU (%) | 0.369 | Chưa lưu | 0.620 | 1.282 | 2.523 |
| RAM (%) | 24.445 | Chưa lưu | 25.315 | 25.426 | 26.929 |
| Disk root `/` (%) | 38.984 | Chưa lưu | 39.125 | 39.145 | 39.151 |
| Network Receive (B/s) | 178.579 | 6.877 | 42.867 | 120.872 | 30,431.253 |
| Network Transmit (B/s) | 15.434 | Chưa lưu | 32.089 | 91.346 | 316.151 |

**Ghi chú:** P50 chỉ được truy vấn bổ sung cho Network Receive. Các ô P50 còn lại được ghi "Chưa lưu" thay vì suy đoán hoặc tự tính từ các thống kê đã có.

### 5.1. Dung lượng filesystem root

Kết quả kiểm tra trực tiếp bằng `df -hT /`:

| Thuộc tính | Giá trị |
|---|---:|
| Filesystem | `/dev/root` |
| Filesystem type | `ext4` |
| Dung lượng filesystem root | 6.8 GB |
| Đã sử dụng | 2.7 GB |
| Còn trống | 4.1 GB |
| Tỷ lệ sử dụng tại thời điểm kiểm tra | 40% |

Kết quả `lsblk` cho thấy block device `nvme0n1` có dung lượng 8 GiB; phân vùng root `nvme0n1p1` có dung lượng 7 GiB. Dung lượng hiển thị của filesystem root nhỏ hơn dung lượng block device do cách phân vùng và định dạng filesystem.

Giá trị Disk baseline khoảng 38.98% là tỷ lệ sử dụng filesystem root trong cửa sổ thống kê. Kết quả kiểm tra trực tiếp sau đó cho thấy filesystem có 4.1 GB còn trống. Do đó, tỷ lệ khoảng 39–40% không đồng nghĩa với việc ổ đĩa gần đầy.

Mức sử dụng nền trên EC2 có thể bao gồm hệ điều hành Ubuntu, các gói hệ thống, Snap và các thành phần được cài đặt để phục vụ thử nghiệm. Đây là giải thích theo cấu hình môi trường; báo cáo chưa thực hiện phân tích chi tiết dung lượng theo từng thư mục.

## 6. Nhận xét kết quả

### 6.1. CPU

CPU trung bình khoảng 0.369%, P95 khoảng 0.620% và giá trị lớn nhất khoảng 2.523%. Mức sử dụng thấp phù hợp với workload HTTP nhẹ đang chạy. Kết quả không thể dùng để kết luận EC2 còn bao nhiêu năng lực xử lý khi có tải lớn hoặc tải đồng thời.

### 6.2. RAM

RAM sử dụng trung bình khoảng 24.445%, P95 khoảng 25.315% và lớn nhất khoảng 26.929%. Mức sử dụng tương đối ổn định trong cửa sổ đo được.

### 6.3. Disk

Disk root có mức sử dụng trung bình khoảng 38.984%, P95 khoảng 39.125% và lớn nhất khoảng 39.151%. Kiểm tra `df -hT /` cho thấy filesystem root còn khoảng 4.1 GB trống tại thời điểm kiểm tra trực tiếp. Cần phân biệt tỷ lệ sử dụng với dung lượng tuyệt đối còn trống.

### 6.4. Network

Network Receive có Average khoảng 178.579 B/s, trong khi P50 chỉ khoảng 6.877 B/s và P95 khoảng 42.867 B/s. Average cao hơn đáng kể so với median cho thấy phân phối lưu lượng lệch phải; một số thời điểm có lưu lượng tăng cao đã kéo giá trị trung bình lên.

Network Transmit có Average khoảng 15.434 B/s, P95 khoảng 32.089 B/s và Maximum khoảng 316.151 B/s.

Các phép đo network sử dụng `rate(...[5m])`, tức tốc độ trung bình trên cửa sổ 5 phút. Vì vậy, một đợt tăng lưu lượng có thể ảnh hưởng đến nhiều điểm đánh giá liên tiếp; giá trị `rate` không thể hiện tức thời từng packet hoặc toàn bộ hình dạng của spike ngắn.

## 7. Giới hạn thử nghiệm và so sánh với Local Lab

### 7.1. Giới hạn Cloud

- Chỉ thử nghiệm trên một EC2 `t3.small`, không đại diện cho nhiều instance hoặc kiến trúc Cloud quy mô lớn.
- Metric trong báo cáo chủ yếu là guest-OS metric từ Node Exporter.
- Chưa tích hợp CloudWatch vào bộ thu thập baseline. Các metric đặc thù EC2 như CPU credit cần được xem xét qua CloudWatch; RAM và filesystem cũng cần CloudWatch Agent nếu muốn thu thập theo hướng đó.
- Workload hiện tại nhẹ và tương đối phẳng, không tạo tải CPU/RAM có kiểm soát.
- Các cửa sổ truy vấn rolling được thực hiện riêng biệt, không đồng bộ tuyệt đối giữa mọi metric.
- Kết quả mới mô tả baseline trong khoảng đo, chưa đủ để đại diện cho biến động theo ngày/tuần hoặc tải production.

### 7.2. Không so sánh trực tiếp Cloud và Local

Không so sánh trực tiếp các giá trị CPU, RAM và Disk giữa Cloud và Local để kết luận môi trường nào hiệu quả hơn. EC2 `t3.small` có 2 vCPU và 2 GiB RAM, trong khi các Local VM sử dụng cấu hình 1 vCPU và 1 GiB RAM. Workload, hệ điều hành và các dịch vụ chạy trên hai môi trường cũng khác nhau.

Do đó, hai bộ baseline được sử dụng để mô tả trạng thái của từng môi trường riêng biệt, không phải phép so sánh hiệu năng trong điều kiện tương đương.

## 8. Kết luận

Thử nghiệm đã triển khai Prometheus và Node Exporter trên AWS EC2, thu thập được các metric guest OS về CPU, RAM, filesystem và network. Trong cửa sổ rolling 18 giờ 30 phút được kiểm tra, Node Exporter duy trì trạng thái UP và các chuỗi metric được truy vấn có số mẫu phù hợp với chu kỳ scrape 15 giây.

Kết quả cho thấy EC2 hoạt động ở mức tải nhẹ: CPU trung bình khoảng 0.369%, RAM trung bình khoảng 24.445%, Disk root trung bình khoảng 38.984%. Network Receive có phân phối lệch phải, thể hiện qua Average lớn hơn nhiều so với P50.

Đây là kết quả baseline ban đầu cho nhánh thử nghiệm Cloud của đề tài. Để mở rộng đánh giá, cần thu thập dữ liệu trong các cửa sổ thời gian đồng bộ, bổ sung workload có kiểm soát, tích hợp CloudWatch và kiểm thử cảnh báo trên môi trường EC2.
