# Vận hành LX Manhwa Edit Web trên VPS

Dự án hiện chỉ chạy website. Không cài hoặc build Android, Flutter hay APK trên VPS. GitHub chứa mã nguồn web, FastAPI, engine BallonsTranslator và các script triển khai. Không đưa token, khóa API, ảnh người dùng, model weights hoặc môi trường Python vào GitHub.

## Cài mới trên Debian 12 amd64 hoặc Debian 13

```bash
apt-get update && apt-get install -y git ca-certificates
git clone --depth 1 https://github.com/chiuaquang/lx-manhwa-edit.git /opt/lx-manhwa-edit
cd /opt/lx-manhwa-edit
bash scripts/start-server.sh setup
LX_PREVIEW_PORT=7862 bash scripts/start-public-preview.sh
```

Định tuyến tên miền HTTPS tới `127.0.0.1:7862`. Cổng này phục vụ giao diện web và API công khai có giới hạn. Không cần chạy thêm tiến trình riêng cổng 7860 hay 7861. Dùng quản lý tiến trình của nhà cung cấp VPS để khởi động lại nếu máy chủ được khởi động lại.

Cần tải và kiểm tra trọng số OCR/inpaint theo tài liệu của engine. Có thể chọn `LX_PREVIEW_INPAINTER=opencv-tela` cho VPS nhẹ hoặc `lama_large_512px` nếu trọng số hợp lệ đã cài. Không tải model theo yêu cầu tùy ý của client. Nếu nhà cung cấp Google yêu cầu credential, cung cấp từ cấu hình riêng của người quản trị, không nhúng vào web.

```bash
curl -fsS http://127.0.0.1:7862/health
```

Health chỉ chứng minh tiến trình và cấu hình cơ bản, không chứng minh một trang truyện đã được dịch.

## Cập nhật nguồn web

```bash
git -C /opt/lx-manhwa-edit fetch origin main
git -C /opt/lx-manhwa-edit merge --ff-only origin/main
```

Kiểm tra requirements, kiểm thử backend/web và đợi phiên dịch đang xử lý kết thúc rồi khởi động lại duy nhất public gateway trên cổng 7862. Không ghi đè thay đổi chưa lưu hoặc xóa thư mục model.

## Sao lưu nguồn

```bash
bash scripts/server-source.sh archive /root/lx-manhwa-web-source.tar.gz
```

Chỉ archive file được Git theo dõi tại HEAD; lưu cấu hình riêng tư bằng phương thức bảo mật. Không đưa nguyên thư mục làm việc, ảnh đã dịch hoặc model weights lên công khai.
