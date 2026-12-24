<p align="center">
  <img src="web/static/snowbear-avatar.webp" alt="LX Manhwa Edit" width="112" height="112">
</p>

<h1 align="center">LX Manhwa Edit</h1>
<p align="center"><strong>SnowBear Studio · Website dịch Manhwa và Manga</strong></p>
<p align="center">
  <a href="https://lxmanhwaedit.dpdns.org/">🌐 Mở website</a> ·
  <a href="https://github.com/chiuaquang/lx-manhwa-edit/issues">🐛 Báo lỗi</a> ·
  <a href="https://github.com/chiuaquang/lx-manhwa-edit/commits/main/">📋 Cập nhật</a>
</p>

LX Manhwa Edit là dự án mã nguồn mở hỗ trợ dịch và biên tập truyện tranh trực tiếp trên trình duyệt điện thoại hoặc máy tính. **Không cần cài APK.** Từ 24/12/2026, dự án chỉ phát triển bản website. Bản Android trước đây đã ngừng phát triển và được loại khỏi nhánh chính.

## 🌐 Sử dụng

**[https://lxmanhwaedit.dpdns.org/](https://lxmanhwaedit.dpdns.org/)**

1. Chọn **Dự án mới** để tạo bộ truyện hoặc **Dịch ngay** cho phiên dịch nhanh.
2. Tạo chapter, đặt tên và nhập nhiều ảnh JPG/PNG/WebP hoặc một tệp ZIP/CBZ.
3. Chọn công cụ dịch và ngôn ngữ nguồn; đích dịch hiện tại là tiếng Việt.
4. Bấm **Bắt đầu dịch**, theo dõi từng trang và các công đoạn máy chủ báo về.
5. So sánh ảnh gốc với kết quả. Chỉnh sửa những ô còn thiếu hoặc nền khó nếu cần.
6. Lưu vào dự án, đọc thử liên tục theo chiều dọc và xuất PNG hoặc tải chapter ZIP/CBZ khi hoàn tất.

## ✨ Tính năng

| Nhóm | Chức năng |
| --- | --- |
| Dự án | Nhiều bộ truyện và chapter; cảnh báo trùng tên, tiến độ thực theo trang |
| Nhập truyện | Ảnh riêng, nhiều ảnh, ZIP/CBZ; thứ tự tên tệp tự nhiên |
| Dịch tự động | Nhận diện vùng chữ, OCR, dịch, xóa chữ gốc, chèn lại chữ |
| Từ điển | Thuật ngữ và tên nhân vật riêng theo bộ, ghi chú xưng hô/ngữ cảnh |
| Biên tập | Ảnh gốc, bản dịch, lớp chữ và lớp ảnh sạch; thêm/sửa ô thoại, kéo khung, phóng to, hoàn tác |
| Xóa nền | Rect Tool, Inpaint Tool, mask xem trước, khôi phục vùng ảnh; OpenCV/AOT/LaMa tùy model máy chủ |
| Font | Patrick Hand, Bangers, Nunito; kiểm tra ký tự tiếng Việt thực tế, nhập TTF/OTF/ZIP và xem trước |
| Đọc & xuất | Đọc Webtoon dọc, chuyển ảnh gốc/bản dịch, xuất PNG giữ kích thước gốc, tải cả chapter |
| Giao diện | SnowBear Studio xanh băng, tối/sáng, responsive và tùy chỉnh hình ảnh cục bộ |

### Công cụ dịch

- **Google Dịch** — miễn phí đối với người dùng khi dịch vụ máy chủ có sẵn.
- **Index-Translate 2B / 9B / 35B** — các lựa chọn miễn phí/thử nghiệm; khả năng hoạt động phụ thuộc endpoint.
- **Gemini, DeepSeek, OpenAI** — sử dụng API key riêng và model được tài khoản hỗ trợ. Có thể phát sinh phí, không tự động chuyển sang nhà cung cấp khác.

Tên riêng khớp trong từ điển được bảo vệ khi dùng Google. Ngữ cảnh và xưng hô được đưa vào yêu cầu với Index/AI; không đảm bảo máy dịch luôn xử lý đúng mọi tình huống.

## 🔒 Dữ liệu & bảo mật

Dự án, ảnh gốc, bản dịch, font cá nhân và từ điển được lưu trong IndexedDB của trình duyệt; tùy chọn giao diện lưu cục bộ. Không xóa dữ liệu website nếu chưa xuất bản dịch cần giữ.

Máy chủ xử lý ảnh khi người dùng yêu cầu dịch/biên tập; kết quả tác vụ chỉ được giữ tạm và dọn sau khi nhận hoặc hết hạn. API key AI riêng giữ trong phiên trình duyệt và gửi văn bản tới nhà cung cấp đã chọn. Khóa quản trị máy chủ, trọng số model và mật khẩu không được đưa lên GitHub.

Không báo hoàn tất nếu ảnh không đổi hoặc còn ô bị bỏ qua. OCR, dịch và phục hồi nền không thể đảm bảo hoàn hảo trên mọi trang; kiểm tra bản dịch trước khi xuất hoặc phát hành.

## 🧩 Cấu trúc mã nguồn

```text
web/static/       HTML, CSS, JavaScript, UI, editor, font library
backend/          FastAPI + public gateway, xử lý ảnh/tiến độ tác vụ
engine/source/    Engine BallonsTranslator và adapter dịch
scripts/          Cài đặt, khởi động, nâng cấp và sao lưu nguồn VPS
tests/            Kiểm thử backend
.github/          Kiểm thử và sao lưu source website
```

## 🖥️ Tự triển khai VPS

Máy chủ Debian 12 amd64 hoặc Debian 13; cần Python, RAM, ổ đĩa đủ cho OCR và trọng số AI.

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates
sudo git clone --depth 1 https://github.com/chiuaquang/lx-manhwa-edit.git /opt/lx-manhwa-edit
cd /opt/lx-manhwa-edit
sudo bash scripts/start-server.sh setup
sudo LX_PREVIEW_PORT=7862 bash scripts/start-public-preview.sh
```

Website và API cùng chạy tại `http://127.0.0.1:7862/`. Khi công khai cần reverse proxy hoặc Cloudflare Tunnel với HTTPS và giới hạn tài nguyên phù hợp. Không mở trực tiếp cổng nội bộ hoặc chia sẻ token quản trị. Cấu hình dịch vụ Google cần được quản trị viên cung cấp riêng nếu nhà cung cấp yêu cầu; model phải được cài theo điều khoản upstream.

Kiểm tra read-only: `curl -fsS http://127.0.0.1:7862/health`.

Xem [hướng dẫn VPS](scripts/README-VPS.md) để cập nhật, khôi phục và lưu source.

## 🧪 Kiểm thử

```bash
python -m unittest discover -s tests -q
node --test web/static/*.test.mjs
```

Tại lần cập nhật 24/12/2026: 96 bài kiểm thử Python và 17 bài kiểm thử JavaScript đạt; 2 bài IndexedDB không chạy trên Node vì cần trình duyệt. Website đã được kiểm tra mở trang, tạo bộ truyện và hiển thị thư viện font thật. Dịch từng trang, provider bên ngoài và biên tập đầy đủ vẫn cần kiểm tra thực tế theo ảnh/model sử dụng.

## 🤝 Đóng góp & liên hệ

- GitHub: [chiuaquang/lx-manhwa-edit](https://github.com/chiuaquang/lx-manhwa-edit)
- Góp ý hoặc báo lỗi: [Issues](https://github.com/chiuaquang/lx-manhwa-edit/issues)
- Email: **chiuaquang@gmail.com**

Mã nguồn: [GPL-3.0](LICENSE). Engine dựa trên [BallonsTranslator](https://github.com/dmMaze/BallonsTranslator), font đi kèm giấy phép OFL tương ứng. Artwork SnowBear Project: chỉ dùng hai ảnh tĩnh được cung cấp, không phân phối tệp model Live2D; các quyền với ảnh và nhãn hiệu thuộc chủ sở hữu tương ứng. Không sử dụng lại artwork hoặc model nếu chưa có quyền.

<p align="center">LX Manhwa Edit · Cảm ơn bạn đã sử dụng!</p>
