from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_file
from flask_login import login_required, current_user
from sqlalchemy import func
from app.extensions import db
from app.models.user import User
from app.models.curriculum import Course, Lesson, VocabWord, DailyActivity
from app.models.community import Feedback, Notification
from app.services.auth_service import AuthService
from app.utils.decorators import admin_required
from app.utils.uploads import save_uploaded_file, delete_uploaded_file

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _active_admin_count() -> int:
    return User.query.filter_by(role="admin", is_active=True).count()


def _sanitize_notif_link(raw_url: str | None) -> str | None:
    url = (raw_url or "").strip()
    if not url:
        return None
    if url.startswith("/") and not url.startswith("//"):
        return url
    if url.startswith("https://") or url.startswith("http://"):
        return url
    return None


@admin_bp.route("/")
@login_required
@admin_required
def dashboard():
    q = (request.args.get("q") or "").strip().lower()
    role_filter = (request.args.get("role") or "").strip()
    fb_status = (request.args.get("fb_status") or "").strip()

    query = User.query
    if role_filter in ("admin", "member"):
        query = query.filter_by(role=role_filter)
    users = query.order_by(User.role.asc(), User.created_at.desc()).all()
    if q:
        users = [
            u for u in users
            if q in u.email.lower()
            or q in (u.full_name or "").lower()
            or q in (u.google_email or "").lower()
        ]

    fb_query = Feedback.query
    if fb_status in ("pending", "reviewing", "resolved"):
        fb_query = fb_query.filter_by(status=fb_status)
    feedbacks = fb_query.order_by(Feedback.created_at.desc(), Feedback.id.desc()).limit(50).all()

    today_sessions = (
        db.session.query(func.coalesce(func.sum(DailyActivity.words_practiced), 0))
        .filter(DailyActivity.study_date == date.today())
        .scalar()
        or 0
    )
    kpis = {
        "total_users": User.query.count(),
        "active_users": User.query.filter_by(is_active=True).count(),
        "admin_users": User.query.filter_by(role="admin").count(),
        "courses": Course.query.count(),
        "lessons": Lesson.query.count(),
        "words": VocabWord.query.count(),
        "today_sessions": int(today_sessions),
        "pending_feedbacks": Feedback.query.filter(Feedback.status.in_(["pending", "reviewing"])).count(),
    }
    all_active_users = User.query.filter_by(is_active=True).order_by(User.full_name.asc()).all()
    return render_template(
        "admin.html",
        users=users,
        all_active_users=all_active_users,
        feedbacks=feedbacks,
        kpis=kpis,
        q=q,
        role_filter=role_filter,
        fb_status=fb_status,
    )


@admin_bp.route("/backup-db")
@login_required
@admin_required
def backup_database():
    uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if not uri.startswith("sqlite:///"):
        flash("Tính năng tải tệp .db chỉ áp dụng khi chạy SQLite.", "warning")
        return redirect(url_for("admin.dashboard"))

    src_path = Path(uri.replace("sqlite:///", "", 1))
    if not src_path.exists():
        flash("Không tìm thấy tệp cơ sở dữ liệu SQLite.", "danger")
        return redirect(url_for("admin.dashboard"))

    backups_dir = Path(current_app.root_path).parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_path = backups_dir / f"capyhsk_backup_{stamp}.db"

    src_conn = sqlite3.connect(str(src_path))
    dst_conn = sqlite3.connect(str(dest_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    return send_file(dest_path, as_attachment=True, download_name=dest_path.name)


@admin_bp.route("/users/create", methods=["POST"])
@login_required
@admin_required
def create_user():
    email = AuthService.normalize_email(request.form.get("email", ""))
    full_name = (request.form.get("full_name") or "").strip()[:120] or email.split("@")[0]
    password = request.form.get("password", "")
    role = request.form.get("role", "member")
    role = role if role in ("admin", "member") else "member"

    if not email or "@" not in email or len(password) < 6:
        flash("Email không hợp lệ hoặc mật khẩu dưới 6 ký tự.", "danger")
        return redirect(url_for("admin.dashboard"))
    if User.query.filter_by(email=email).first():
        flash("Email này đã tồn tại.", "warning")
        return redirect(url_for("admin.dashboard"))

    u = User(email=email, full_name=full_name, role=role, is_active=True)
    u.set_password(password)
    db.session.add(u)
    db.session.commit()
    flash(f"Đã tạo tài khoản '{email}' ({role}).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/toggle-role", methods=["POST"])
@login_required
@admin_required
def toggle_role(user_id: int):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        flash("Không thể tự đổi quyền của chính mình.", "warning")
        return redirect(url_for("admin.dashboard"))
    if target.is_admin and target.is_active and _active_admin_count() <= 1:
        flash("Không thể hạ quyền Quản trị viên hoạt động cuối cùng.", "danger")
        return redirect(url_for("admin.dashboard"))
    target.role = "member" if target.is_admin else "admin"
    db.session.commit()
    flash(f"Đã đổi vai trò {target.email} thành '{target.role}'.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/toggle-active", methods=["POST"])
@login_required
@admin_required
def toggle_active(user_id: int):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        flash("Không thể tự khóa tài khoản đang đăng nhập.", "warning")
        return redirect(url_for("admin.dashboard"))
    if target.is_admin and target.is_active and _active_admin_count() <= 1:
        flash("Không thể khóa Quản trị viên hoạt động cuối cùng.", "danger")
        return redirect(url_for("admin.dashboard"))
    target.is_active = not bool(target.is_active)
    db.session.commit()
    flash(f"Đã {'mở khóa' if target.is_active else 'tạm khóa'} {target.email}.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@login_required
@admin_required
def reset_password(user_id: int):
    target = db.get_or_404(User, user_id)
    new_pw = (request.form.get("new_password") or "").strip()
    if len(new_pw) < 6:
        flash("Mật khẩu đặt lại cần tối thiểu 6 ký tự.", "danger")
        return redirect(url_for("admin.dashboard"))
    target.set_password(new_pw)
    db.session.commit()
    flash(f"Đã đặt lại mật khẩu cho {target.email}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/unlink-google", methods=["POST"])
@login_required
@admin_required
def admin_unlink_google(user_id: int):
    target = db.get_or_404(User, user_id)
    ok, msg = AuthService.unlink_google(target, force_by_admin=True)
    flash(msg, "info" if ok else "warning")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_user(user_id: int):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        flash("Không thể tự xóa tài khoản đang đăng nhập.", "warning")
        return redirect(url_for("admin.dashboard"))
    if target.is_admin and target.is_active and _active_admin_count() <= 1:
        flash("Không thể xóa Quản trị viên hoạt động cuối cùng.", "danger")
        return redirect(url_for("admin.dashboard"))
    for fb in target.feedbacks.all():
        delete_uploaded_file(fb.attachment_path)
    email = target.email
    db.session.delete(target)
    db.session.commit()
    flash(f"Đã xóa tài khoản {email}.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/notifications/broadcast", methods=["POST"])
@login_required
@admin_required
def send_notification():
    title = (request.form.get("title") or "").strip()
    content = (request.form.get("content") or "").strip()
    link_url = _sanitize_notif_link(request.form.get("link_url"))
    target_val = (request.form.get("target_user") or "all").strip()

    if not title or not content:
        flash("Vui lòng nhập tiêu đề và nội dung thông báo.", "danger")
        return redirect(url_for("admin.dashboard"))

    try:
        rel_path, _, file_kind = save_uploaded_file(request.files.get("notif_image"), "notifications")
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(url_for("admin.dashboard"))

    img_path = rel_path if file_kind == "image" else None
    if target_val == "all":
        recipients = User.query.filter_by(is_active=True).all()
    else:
        u = db.session.get(User, int(target_val)) if target_val.isdigit() else None
        recipients = [u] if u else []

    for r in recipients:
        db.session.add(
            Notification(
                recipient_id=r.id,
                sender_id=current_user.id,
                category="system",
                title=title,
                content=content,
                image_path=img_path,
                link_url=link_url,
            )
        )
    db.session.commit()
    flash(f"Đã gửi thông báo tới {len(recipients)} tài khoản!", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/feedback/<int:fb_id>/reply", methods=["POST"])
@login_required
@admin_required
def reply_feedback(fb_id: int):
    fb = db.get_or_404(Feedback, fb_id)
    status = request.form.get("status", "resolved")
    if status not in ("pending", "reviewing", "resolved"):
        status = "resolved"
    reply_text = (request.form.get("admin_reply") or "").strip()

    fb.status = status
    if reply_text:
        fb.admin_reply = reply_text
        fb.replied_at = datetime.now(timezone.utc).replace(tzinfo=None)

    db.session.add(
        Notification(
            recipient_id=fb.user_id,
            sender_id=current_user.id,
            category="feedback",
            title=f"Phản hồi của bạn đã được cập nhật: {fb.subject}",
            content=reply_text or f"Trạng thái xử lý mới: {status}.",
            link_url=url_for("community.feedback_page"),
        )
    )
    db.session.commit()
    flash("Đã lưu phản hồi và gửi thông báo tới học viên.", "success")
    return redirect(url_for("admin.dashboard") + "#feedbackSection")
