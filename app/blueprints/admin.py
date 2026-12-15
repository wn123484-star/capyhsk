from datetime import datetime
import math
from pathlib import Path
import sqlite3
import time
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_file, jsonify
from flask_login import login_required, current_user
from sqlalchemy import func
from app.extensions import db
from app.models.user import User
from app.models.curriculum import Course, Lesson, VocabWord, DailyActivity
from app.models.community import Feedback, Notification, PracticeLog, ExamAttempt, AdminAuditLog, AiGradeCache
from app.services.auth_service import AuthService
from app.services.study_service import StudyService
from app.services.audit_service import AuditService
from app.services.settings_service import SettingsService, FEATURE_META
from app.services.ai_service import AiService
from app.utils.decorators import admin_required
from app.utils.time_utils import utc_now_naive, vn_today
from app.utils.uploads import save_uploaded_file, delete_uploaded_file

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _active_admin_count() -> int:
    return User.query.filter_by(role="admin", is_active=True).count()


def _sanitize_notif_link(raw_url: str | None) -> str | None:
    url = (raw_url or "").strip()
    if not url:
        return None
    if (url.startswith("/") and not url.startswith("//")) or url.startswith("https://") or url.startswith("http://"):
        return url
    return None


@admin_bp.route("/")
@login_required
@admin_required
def dashboard():
    q = (request.args.get("q") or "").strip().lower()
    role_filter = (request.args.get("role") or "").strip()
    fb_status = (request.args.get("fb_status") or "").strip()
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = 20

    query = User.query
    if role_filter in ("admin", "member"):
        query = query.filter_by(role=role_filter)
    users_all = query.order_by(User.role.asc(), User.created_at.desc()).all()
    if q:
        users_all = [
            u for u in users_all
            if q in u.email.lower() or q in (u.full_name or "").lower() or q in (u.google_email or "").lower()
        ]

    total_filtered = len(users_all)
    total_pages = max(1, math.ceil(total_filtered / per_page))
    page = min(page, total_pages)
    users = users_all[(page - 1) * per_page : page * per_page]

    fb_query = Feedback.query
    if fb_status in ("pending", "reviewing", "resolved"):
        fb_query = fb_query.filter_by(status=fb_status)
    feedbacks = fb_query.order_by(Feedback.created_at.desc(), Feedback.id.desc()).limit(50).all()
    audit_logs = AdminAuditLog.query.order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc()).limit(30).all()

    today_sessions = (
        db.session.query(func.coalesce(func.sum(DailyActivity.words_practiced), 0))
        .filter(DailyActivity.study_date == vn_today())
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
        "ai_cache_count": AiGradeCache.query.count(),
    }

    pool_info = SettingsService.serialize_groq_pool()
    groq_info = {
        **pool_info,
        "model": SettingsService.get_groq_model(),
        "daily_limit": SettingsService.get_groq_daily_limit(),
        "cached_models": SettingsService.get_cached_groq_models(),
    }
    all_active_users = User.query.filter_by(is_active=True).order_by(User.full_name.asc()).all()
    return render_template(
        "admin.html",
        users=users,
        page=page,
        total_pages=total_pages,
        total_filtered=total_filtered,
        all_active_users=all_active_users,
        feedbacks=feedbacks,
        audit_logs=audit_logs,
        kpis=kpis,
        feature_meta=FEATURE_META,
        groq_info=groq_info,
        q=q,
        role_filter=role_filter,
        fb_status=fb_status,
    )


@admin_bp.route("/settings/features", methods=["POST"])
@login_required
@admin_required
def save_feature_flags():
    enabled_list = []
    disabled_list = []
    for item in FEATURE_META:
        key = item["key"]
        is_on = request.form.get(key) == "on"
        SettingsService.set(key, "1" if is_on else "0")
        (enabled_list if is_on else disabled_list).append(key)

    AuditService.log(
        current_user,
        "UPDATE_FEATURES",
        target=f"Bật {len(enabled_list)} / Tắt {len(disabled_list)}",
        detail="Tắt: " + (", ".join(disabled_list) if disabled_list else "Không có"),
    )
    db.session.commit()
    flash("Đã lưu công tắc bật/tắt tính năng! Thay đổi có hiệu lực ngay.", "success")
    return redirect(url_for("admin.dashboard") + "#featureToggleSection")


@admin_bp.route("/settings/groq", methods=["POST"])
@login_required
@admin_required
def save_groq_settings():
    model = (request.form.get("groq_model") or "").strip()
    daily_limit = min(500, max(5, request.form.get("groq_daily_limit", type=int) or 40))
    if model:
        SettingsService.set("groq_model", model)
    SettingsService.set("groq_daily_limit", str(daily_limit))

    new_keys_raw = (request.form.get("groq_api_keys_bulk") or "").strip()
    key_label = (request.form.get("key_label") or "").strip()
    added = 0
    skipped = 0
    reasons: list[str] = []
    if new_keys_raw:
        added, skipped, reasons = SettingsService.add_groq_keys_detailed(new_keys_raw, key_label)

    AuditService.log(
        current_user,
        "UPDATE_GROQ_AI",
        target=model or "(tự chọn)",
        detail=f"Hạn mức {daily_limit}/ngày" + (f" • Thêm +{added} Key" if added else ""),
    )
    db.session.commit()
    msg = "Đã lưu cấu hình Groq AI!"
    if added > 0:
        msg += f" Đã thêm +{added} Key vào kho xoay vòng."
    if skipped > 0:
        msg += f" Bỏ qua {skipped} mục ({'; '.join(reasons[:2])})."
    flash(msg, "warning" if (skipped > 0 and added == 0) else "success")
    return redirect(url_for("admin.dashboard") + "#groqSection")


@admin_bp.route("/settings/groq/keys/add", methods=["POST"])
@login_required
@admin_required
def add_groq_keys():
    raw_keys = (request.form.get("groq_api_keys_bulk") or "").strip()
    label = (request.form.get("key_label") or "").strip()
    added, skipped, reasons = SettingsService.add_groq_keys_detailed(raw_keys, label)
    if added > 0:
        AuditService.log(current_user, "ADD_GROQ_KEYS", target=f"+{added} Key", detail=f"Bỏ qua: {skipped}", commit=True)
        extra = f" (bỏ qua {skipped}: {'; '.join(reasons[:2])})" if skipped else "!"
        flash(f"Đã thêm {added} API Key vào kho xoay vòng{extra}", "success")
    else:
        detail = "; ".join(reasons[:2]) if reasons else "vui lòng dán Key dạng gsk_... chưa trùng lặp."
        flash(f"Không thêm được Key nào ({detail})", "warning")
    return redirect(url_for("admin.dashboard") + "#groqSection")


@admin_bp.route("/api/groq/keys/add", methods=["POST"])
@login_required
@admin_required
def api_add_groq_keys():
    payload = request.get_json(silent=True) or {}
    raw_keys = str(payload.get("raw_keys") or payload.get("groq_api_keys_bulk") or "").strip()
    label = str(payload.get("label") or payload.get("key_label") or "").strip()
    added, skipped, reasons = SettingsService.add_groq_keys_detailed(raw_keys, label)
    if added > 0:
        AuditService.log(current_user, "ADD_GROQ_KEYS", target=f"+{added} Key", detail=f"Bỏ qua: {skipped}", commit=True)
        msg = f"Đã thêm {added} API Key vào kho xoay vòng."
        if skipped > 0:
            msg += f" Bỏ qua {skipped} mục."
    else:
        msg = "Không thêm được Key nào."
    return (
        jsonify(
            {
                "ok": added > 0,
                "added": added,
                "skipped": skipped,
                "reasons": reasons,
                "message": msg,
                "pool_info": SettingsService.serialize_groq_pool(),
            }
        ),
        (200 if added > 0 else 400),
    )


@admin_bp.route("/api/groq/keys/<int:key_id>/rename", methods=["POST"])
@login_required
@admin_required
def api_rename_groq_key(key_id: int):
    payload = request.get_json(silent=True) or {}
    new_label = str(payload.get("label") or "").strip()
    ok, msg = SettingsService.rename_groq_key(key_id, new_label)
    if ok:
        AuditService.log(current_user, "RENAME_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    return jsonify({"ok": ok, "message": msg, "pool_info": SettingsService.serialize_groq_pool()}), (200 if ok else 400)


@admin_bp.route("/api/groq/keys/<int:key_id>/reset", methods=["POST"])
@login_required
@admin_required
def api_reset_groq_key(key_id: int):
    ok, msg = SettingsService.reset_groq_key(key_id)
    if ok:
        AuditService.log(current_user, "RESET_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    return jsonify({"ok": ok, "message": msg, "pool_info": SettingsService.serialize_groq_pool()}), (200 if ok else 404)


@admin_bp.route("/api/groq/keys/<int:key_id>/toggle", methods=["POST"])
@login_required
@admin_required
def api_toggle_groq_key(key_id: int):
    ok, msg = SettingsService.toggle_groq_key(key_id)
    if ok:
        AuditService.log(current_user, "TOGGLE_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    return jsonify({"ok": ok, "message": msg, "pool_info": SettingsService.serialize_groq_pool()}), (200 if ok else 404)


@admin_bp.route("/api/groq/keys/<int:key_id>/delete", methods=["POST"])
@login_required
@admin_required
def api_delete_groq_key(key_id: int):
    ok, msg = SettingsService.delete_groq_key(key_id)
    if ok:
        AuditService.log(current_user, "DELETE_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    return jsonify({"ok": ok, "message": msg, "pool_info": SettingsService.serialize_groq_pool()}), (200 if ok else 404)


@admin_bp.route("/settings/groq/keys/<int:key_id>/toggle", methods=["POST"])
@login_required
@admin_required
def toggle_groq_key(key_id: int):
    ok, msg = SettingsService.toggle_groq_key(key_id)
    if ok:
        AuditService.log(current_user, "TOGGLE_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    flash(msg, "info" if ok else "warning")
    return redirect(url_for("admin.dashboard") + "#groqSection")


@admin_bp.route("/settings/groq/keys/<int:key_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_groq_key(key_id: int):
    ok, msg = SettingsService.delete_groq_key(key_id)
    if ok:
        AuditService.log(current_user, "DELETE_GROQ_KEY", target=f"Key#{key_id}", detail=msg, commit=True)
    flash(msg, "info" if ok else "warning")
    return redirect(url_for("admin.dashboard") + "#groqSection")


@admin_bp.route("/api/groq/keys/<int:key_id>/test", methods=["POST"])
@login_required
@admin_required
def api_test_single_groq_key(key_id: int):
    ok, msg = AiService.test_single_key(key_id)
    return jsonify({"ok": ok, "message": msg, "pool_info": SettingsService.serialize_groq_pool()}), (200 if ok else 503)


@admin_bp.route("/settings/groq/clear-cache", methods=["POST"])
@login_required
@admin_required
def clear_groq_cache():
    removed = AiGradeCache.query.delete()
    AuditService.log(current_user, "CLEAR_AI_CACHE", target=f"{removed} mục", detail="Xóa bộ nhớ đệm chấm câu AI")
    db.session.commit()
    flash(f"Đã xóa {removed} kết quả trong bộ nhớ đệm AI.", "info")
    return redirect(url_for("admin.dashboard") + "#groqSection")


@admin_bp.route("/api/groq/discover-models", methods=["POST"])
@login_required
@admin_required
def api_discover_groq_models():
    payload = request.get_json(silent=True) or {}
    inline_keys = str(payload.get("api_key") or "").strip()
    inline_label = str(payload.get("key_label") or "").strip()
    added = 0
    skipped = 0
    reasons: list[str] = []
    if inline_keys:
        added, skipped, reasons = SettingsService.add_groq_keys_detailed(inline_keys, inline_label)
    ok, models, msg = AiService.discover_available_models()
    if ok:
        AuditService.log(current_user, "SCAN_GROQ_MODELS", target=f"{len(models)} mô hình", detail=msg[:300], commit=True)
    return (
        jsonify(
            {
                "ok": ok,
                "models": models,
                "selected_model": SettingsService.get_groq_model(),
                "added_keys": added,
                "skipped_keys": skipped,
                "reasons": reasons,
                "pool_info": SettingsService.serialize_groq_pool(),
                "message": msg,
            }
        ),
        (200 if ok else 503),
    )


@admin_bp.route("/api/groq/test-grade", methods=["POST"])
@login_required
@admin_required
def api_test_groq_grade():
    payload = request.get_json(silent=True) or {}
    sentence = str(payload.get("sentence") or "").strip() or "我喜欢去图书馆看书。"
    target = str(payload.get("target") or "").strip() or "图书馆"
    res = AiService.grade_sentence(
        user=current_user,
        target_hanzi=target,
        target_pinyin="túshūguǎn" if target == "图书馆" else "",
        target_meaning="thư viện" if target == "图书馆" else target,
        sentence_zh=sentence,
        is_admin_test=True,
        bypass_cache=True,
    )
    status = 200 if res.get("ok") else int(res.get("http_status") or 503)
    res["pool_info"] = SettingsService.serialize_groq_pool()
    res["http_status"] = status
    return jsonify(res), status


@admin_bp.route("/users/<int:user_id>")
@login_required
@admin_required
def user_detail(user_id: int):
    target = db.get_or_404(User, user_id)
    today = vn_today()
    stats = StudyService.get_dashboard_stats(target)
    cal = StudyService.get_monthly_calendar(target, today.year, today.month)
    recent_logs = PracticeLog.query.filter_by(user_id=target.id).order_by(PracticeLog.created_at.desc()).limit(25).all()
    recent_exams = ExamAttempt.query.filter_by(user_id=target.id).order_by(ExamAttempt.created_at.desc()).limit(10).all()
    return render_template("admin_user_detail.html", target=target, stats=stats, cal=cal, recent_logs=recent_logs, recent_exams=recent_exams)


@admin_bp.route("/backup-db")
@login_required
@admin_required
def backup_database():
    if db.engine.dialect.name != "sqlite":
        flash("Tính năng tải tệp .db chỉ áp dụng khi chạy SQLite.", "warning")
        return redirect(url_for("admin.dashboard"))
    db_file = db.engine.url.database
    if not db_file or db_file == ":memory:":
        flash("Không tìm thấy tệp cơ sở dữ liệu SQLite.", "danger")
        return redirect(url_for("admin.dashboard"))
    src_path = Path(db_file)
    if not src_path.exists():
        flash("Không tìm thấy tệp cơ sở dữ liệu SQLite.", "danger")
        return redirect(url_for("admin.dashboard"))

    custom_dir = current_app.config.get("BACKUP_DIR")
    backups_dir = Path(custom_dir) if custom_dir else (Path(current_app.root_path).parent / "backups")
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

    AuditService.log(current_user, "BACKUP_DB", target=dest_path.name, detail="Xuất bản sao lưu SQLite", commit=True)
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
    AuditService.log(current_user, "CREATE_USER", target=email, detail=f"Vai trò: {role}")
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
    AuditService.log(current_user, "TOGGLE_ROLE", target=target.email, detail=f"Vai trò mới: {target.role}")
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
    AuditService.log(current_user, "TOGGLE_ACTIVE", target=target.email, detail="Mở khóa" if target.is_active else "Tạm khóa")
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
    AuditService.log(current_user, "RESET_PASSWORD", target=target.email, detail="Đặt lại mật khẩu mới")
    db.session.commit()
    flash(f"Đã đặt lại mật khẩu cho {target.email}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/unlink-google", methods=["POST"])
@login_required
@admin_required
def admin_unlink_google(user_id: int):
    target = db.get_or_404(User, user_id)
    ok, msg = AuthService.unlink_google(target, force_by_admin=True)
    if ok:
        AuditService.log(current_user, "UNLINK_GOOGLE", target=target.email, detail="Gỡ liên kết Google", commit=True)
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
    AuditService.log(current_user, "DELETE_USER", target=email, detail="Xóa tài khoản")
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
    recipients = User.query.filter_by(is_active=True).all() if target_val == "all" else ([u] if (target_val.isdigit() and (u := db.session.get(User, int(target_val)))) else [])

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
    AuditService.log(current_user, "SEND_NOTIFICATION", target=f"{len(recipients)} người nhận", detail=title)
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
        fb.replied_at = utc_now_naive()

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
    AuditService.log(current_user, "REPLY_FEEDBACK", target=f"FB#{fb.id}", detail=f"Trạng thái: {status}")
    db.session.commit()
    flash("Đã lưu phản hồi và gửi thông báo tới học viên.", "success")
    return redirect(url_for("admin.dashboard") + "#feedbackSection")
