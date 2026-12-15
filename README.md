# CapyHSK — Nền tảng Luyện Viết Hán Tự & Học Ngoại Ngữ (Flask + Docker)

Ứng dụng web học tiếng Trung (tập trung nửa cuối HSK 3 và mở rộng đa giáo trình), tích hợp Mễ tự cách chấm nét (HanziWriter), SRS (SM-2), Flashcard 3D, Game phản xạ, Đọc tự động, Hộp thư phản hồi kèm tệp, Chuông thông báo Pop-up, Đồng bộ Email/Mật khẩu + Google OAuth 2.0 và Quản trị phân quyền Admin.

## 1. Chạy Local trên Windows
- Nhấp đúp `setup_and_run.bat` để tự động tạo `.venv`, cài thư viện, sinh `.env`, tải thư viện offline và mở `http://127.0.0.1:5000`.
- Thay linh vật riêng: đặt ảnh vào `app/static/icons/brand/mascot-logo.png` (hoặc `.webp`). Hệ thống tự dùng ảnh này làm cả Logo lẫn Icon trên tab trình duyệt.

## 2. Tài khoản Quản trị (Admin)
- Đường dẫn đăng nhập: `/login`
- Cổng Quản trị người dùng & Phản hồi: `/admin`
- Quản lý học liệu (Khóa học / Bài học / JSON): `/manage`
- Mặc định trong `.env`: `ADMIN_EMAIL=admin@capyhsk.local` | `ADMIN_PASSWORD=Admin@123456` (nên đổi ngay trước khi đưa lên mạng).

## 3. Triển khai VPS Docker + Nginx HTTPS (`capyhsk.castle-tech.cloud`)
- Cổng nội bộ mặc định trong `docker-compose.yml`: `127.0.0.1:5089:5000` (tránh trùng cổng ứng dụng khác).
- Kho GitHub: `https://github.com/wn123484-star/capyhsk`
- Khi bật Google OAuth trên máy chủ, nhớ thêm Authorized redirect URI:
  `https://capyhsk.castle-tech.cloud/auth/google/callback`
