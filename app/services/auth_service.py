from datetime import datetime, timezone
from app.extensions import db
from app.models.user import User


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AuthService:
    @staticmethod
    def normalize_email(email: str) -> str:
        return (email or "").strip().lower()

    @staticmethod
    def register_with_password(email: str, full_name: str, password: str) -> tuple[User | None, str | None]:
        clean_email = AuthService.normalize_email(email)
        clean_name = (full_name or "").strip() or clean_email.split("@")[0]

        if not clean_email or "@" not in clean_email:
            return None, "Email không hợp lệ."
        if len(password or "") < 6:
            return None, "Mật khẩu cần tối thiểu 6 ký tự."

        existing = User.query.filter_by(email=clean_email).first()
        if existing:
            if existing.has_google and not existing.has_password:
                return None, "Email này đã liên kết Google. Hãy đăng nhập bằng Google trước rồi tạo mật khẩu trong Hồ sơ."
            return None, "Email này đã được đăng ký. Vui lòng đăng nhập."

        user = User(email=clean_email, full_name=clean_name, role="member", is_active=True)
        user.set_password(password)
        user.last_login_at = _utc_now_naive()
        db.session.add(user)
        db.session.commit()
        return user, None

    @staticmethod
    def login_with_password(email: str, password: str) -> tuple[User | None, str | None]:
        clean_email = AuthService.normalize_email(email)
        user = User.query.filter_by(email=clean_email).first()
        if not user:
            return None, "Không tìm thấy tài khoản với email này."
        if not user.is_active:
            return None, "Tài khoản này đang bị tạm khóa bởi Quản trị viên."
        if not user.has_password:
            return None, "Tài khoản đang dùng Google Sign-In và chưa đặt mật khẩu. Hãy đăng nhập bằng Google trước."
        if not user.check_password(password):
            return None, "Mật khẩu chưa chính xác."
        user.last_login_at = _utc_now_naive()
        db.session.commit()
        return user, None

    @staticmethod
    def login_or_link_google(
        google_id: str,
        email: str,
        full_name: str,
        avatar_url: str | None,
    ) -> tuple[User | None, str | None, bool]:
        clean_email = AuthService.normalize_email(email)
        if not clean_email or not google_id:
            return None, "Google không trả về thông tin email hợp lệ.", False

        user = User.query.filter_by(google_id=google_id).first()
        linked_existing = False

        if not user:
            user = User.query.filter_by(email=clean_email).first()
            if user:
                if not user.is_active:
                    return None, "Tài khoản này đang bị tạm khóa bởi Quản trị viên.", False
                user.google_id = google_id
                if avatar_url and not user.avatar_url:
                    user.avatar_url = avatar_url
                linked_existing = True
            else:
                user = User(
                    email=clean_email,
                    full_name=(full_name or "").strip() or clean_email.split("@")[0],
                    avatar_url=avatar_url,
                    google_id=google_id,
                    role="member",
                    is_active=True,
                )
                db.session.add(user)
        elif not user.is_active:
            return None, "Tài khoản này đang bị tạm khóa bởi Quản trị viên.", False

        user.last_login_at = _utc_now_naive()
        db.session.commit()
        return user, None, linked_existing

    @staticmethod
    def update_or_set_password(user: User, new_password: str, current_password: str | None = None) -> tuple[bool, str]:
        if len(new_password or "") < 6:
            return False, "Mật khẩu mới phải có ít nhất 6 ký tự."
        if user.has_password and (not current_password or not user.check_password(current_password)):
            return False, "Mật khẩu hiện tại không đúng."
        user.set_password(new_password)
        db.session.commit()
        return True, "Đã cập nhật mật khẩu thành công!"

    @staticmethod
    def unlink_google(user: User) -> tuple[bool, str]:
        if not user.has_google:
            return False, "Tài khoản hiện chưa liên kết Google."
        if not user.has_password:
            return False, "Cần tạo mật khẩu trước khi hủy liên kết Google để tránh mất quyền truy cập."
        user.google_id = None
        db.session.commit()
        return True, "Đã hủy liên kết Google an toàn."
