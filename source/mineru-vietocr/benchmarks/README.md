# Benchmark artifacts

Thư mục này chỉ chứa các JSON metric tổng hợp đã tạo trong quá trình đánh giá.
Dataset, crop ảnh, prediction từng dòng và checkpoint không được phân phối cùng
runtime package.

Các kết quả chính và phương pháp đo được mô tả tại
[`docs/PROCESSING_FLOW_REPORT.md`](../docs/PROCESSING_FLOW_REPORT.md). Để chạy
benchmark trên dữ liệu khác, dùng `scripts/benchmark_vietocr.py` với một manifest
TSV như hướng dẫn trong [`docs/USAGE.md`](../docs/USAGE.md).

Không ghi run mới trực tiếp vào thư mục gốc này. Dùng `benchmarks/runs/<run-id>`;
thư mục `runs/` được loại khỏi package manifest.
