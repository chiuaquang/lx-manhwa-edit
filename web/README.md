# LX Manhwa Edit Web

Giao diện SnowBear Studio cho trình duyệt máy tính và điện thoại. Chạy cùng
public_gateway (không cần cài APK), phục vụ tại đường dẫn /.
Backend OCR/dịch/xóa/chèn chữ hiện hữu được sử dụng trực tiếp.

- Tạo bộ truyện, chapter, nhập JPG/PNG/WebP/ZIP/CBZ và sắp xếp theo tên.
- Từ điển tên riêng và ngữ cảnh theo bộ truyện; tiến độ theo trang thực tế.
- Dịch miễn phí Google/Index, hoặc AI riêng (khóa chỉ trong phiên trình duyệt).
- So sánh ảnh, biên tập lớp chữ và inpaint, xuất PNG hoặc chapter ZIP/CBZ.
- Trang chưa đổi hoặc còn vùng bỏ qua không được tính xong tự động.
- Dữ liệu dự án nằm trong IndexedDB trình duyệt. Xuất bản dịch trước khi xóa dữ liệu.
- Không đưa khóa máy chủ hoặc khóa AI của người dùng vào mã nguồn.

Kiểm thử: `node --test web/static/*.test.mjs` và `python -m unittest discover -s tests -q`.
Nguồn backend và hướng dẫn triển khai nằm trong thư mục backend, engine và scripts.
