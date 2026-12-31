
# Mục lục tài liệu

Tài liệu của đề tài N4.7 sắp theo quy trình phân tích, thiết kế, hiện thực, triển khai, thử nghiệm.

| Giai đoạn | Tài liệu | Nội dung |
|---|---|---|
| Phân tích | [requirements.md](requirements.md) | Phạm vi, bên liên quan, use case, yêu cầu chức năng và phi chức năng, truy vết nghiệm thu |
| Thiết kế | [architecture.md](architecture.md) | Kiến trúc hệ thống, luồng dữ liệu, quy ước nhãn, kịch bản lỗi và các hạn chế |
| Thiết kế | [architecture.drawio.png](architecture.drawio.png), [architecture.drawio](architecture.drawio) | Sơ đồ kiến trúc (nguồn chỉnh sửa bằng draw.io) |
| Thiết kế | [alert_rules_plan.md](alert_rules_plan.md) | Luật cảnh báo, cách xác định ngưỡng từ baseline, phân biệt cảnh báo giả, việc tiếp theo |
| Thiết kế | [baseline_result.md](baseline_result.md), [nab_result.md](nab_result.md) | Kết quả đo baseline và kiểm chứng phương pháp đặt ngưỡng bằng NAB |
| Triển khai | [../README.md](../README.md) | Dựng lab và quy tắc làm việc |
| Triển khai | [vm-environment.md](vm-environment.md) | Dựng 3 VM Linux đa dịch vụ bằng Vagrant, nhãn, kịch bản lỗi trên VM |
| Triển khai | [runbook.md](runbook.md) | Xử lý từng cảnh báo, phân biệt cảnh báo giả |
| Triển khai | [telegram-notification.md](telegram-notification.md) | Hướng dẫn gửi thông báo qua Telegram (tùy chọn, chưa kích hoạt) |
| Thử nghiệm | [../scenarios/README.md](../scenarios/README.md), [../scenarios/results.md](../scenarios/results.md) | Kịch bản lỗi và kết quả từng lần chạy |
| Thử nghiệm | [integration_check.md](integration_check.md) | Kiểm tra end-to-end trên máy sạch |
| Thử nghiệm | [demo-script.md](demo-script.md) | Kịch bản demo và bảng thời gian phát hiện |
| Intelligence | [prometheus_data_readiness.md](prometheus_data_readiness.md) | Kiểm tra target, metric và dữ liệu lịch sử |
| Intelligence | [benchmark_engine.md](benchmark_engine.md) | Benchmark HTTP local step/stress/spike |
| Intelligence | [capacity_intelligence.md](capacity_intelligence.md) | Dự báo capacity và MAE/RMSE |
| Intelligence | [cloudwatch_ec2.md](cloudwatch_ec2.md) | Thu thập CloudWatch EC2 read-only |
| Intelligence | [slo_and_health.md](slo_and_health.md) | SLI/SLO, error budget và health assessment |
