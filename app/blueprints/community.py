import math
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort, send_file
from flask_login import login_required, current_user
from app.extensions import db
from app.models.user import User
from app.models.curriculum import Lesson
from app.models.community import Feedback, Notification
from app.services.study_service import StudyService
from app.utils.uploads import save_uploaded_file, resolve_uploaded_file

community_bp = Blueprint("community", __name__)


@community_bp.route("/feedback")
@login_required
def feedback_page():
    selected_lesson_id = request.args.get("lesson_id", type=int)
    lessons = StudyService.get_visible_lessons(current_user)
    my_feedbacks = (
        Feedback.query.filter_by(user_id=current_user.id)
        .order_by(Feedback.created_at.desc(), Feedback.id.desc())
        .all()
    )
    return render_template("feedback.html", lessons=lessons, selected_lesson_id=selected_lesson_id, my_feedbacks=my_feedbacks)


@community_bp.route("/feedback/submit", methods=["POST"])
@login_required
def submit_feedback():
    category = (request.form.get("category") or "content_error").strip()
    subject = (request.form.get("subject") or "").strip()
    message = (request.form.get("message") or "").strip()
    raw_lesson_id = request.form.get("lesson_id", type=int) or None
    lesson_id = None
    if raw_lesson_id:
        ls = db.session.get(Lesson, raw_lesson_id)
        if ls and StudyService.can_access_lesson(current_user, ls):
            lesson_id = ls.id

    if not subject or not message:
        flash("Vui lòng nhập tiêu đề và nội dung phản hồi.", "danger")
        return redirect(url_for("community.feedback_page", lesson_id=lesson_id))

    try:
        rel_path, orig_name, file_kind = save_uploaded_file(request.files.get("attachment"), "feedback", private=True)
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(url_for("community.feedback_page", lesson_id=lesson_id))

    fb = Feedback(
        user_id=current_user.id,
        lesson_id=lesson_id,
        category=category,
        subject=subject,
        message=message,
        attachment_path=rel_path,
        attachment_name=orig_name,
        attachment_type=file_kind,
        status="pending",
    )
    db.session.add(fb)
    db.session.flush()

    admins = User.query.filter_by(role="admin", is_active=True).all()
    for adm in admins:
        db.session.add(
            Notification(
                recipient_id=adm.id,
                sender_id=current_user.id,
                category="feedback",
                title=f"Phản hồi mới từ {current_user.full_name}",
                content=f"Chủ đề: {subject}\n\n{message[:260]}",
                link_url=url_for("admin.dashboard") + "#feedbackSection",
            )
        )

    db.session.commit()
    flash("Đã gửi phản hồi bảo mật tới Quản trị viên!", "success")
    return redirect(url_for("community.feedback_page"))


@community_bp.route("/uploads/feedback/<int:fb_id>")
@login_required
def download_feedback_attachment(fb_id: int):
    fb = db.get_or_404(Feedback, fb_id)
    if not current_user.is_admin and fb.user_id != current_user.id:
        abort(403)
    target = resolve_uploaded_file(fb.attachment_path)
    if not target:
        abort(404)
    return send_file(target, download_name=fb.attachment_name or target.name)


@community_bp.route("/notifications")
@login_required
def notifications_archive():
    tab = (request.args.get("tab") or "all").strip()
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = 20

    q = Notification.query.filter_by(recipient_id=current_user.id)
    if tab == "unread":
        q = q.filter_by(is_read=False)
    elif tab in ("system", "feedback"):
        q = q.filter_by(category=tab)

    total = q.count()
    total_pages = max(1, math.ceil(total / per_page))
    page = min(page, total_pages)
    items = q.order_by(Notification.created_at.desc(), Notification.id.desc()).offset((page - 1) * per_page).limit(per_page).all()

    return render_template(
        "notifications.html",
        items=items,
        tab=tab,
        page=page,
        total_pages=total_pages,
        total=total,
    )


@community_bp.route("/notifications/clear-read", methods=["POST"])
@login_required
def clear_read_notifications():
    deleted = Notification.query.filter_by(recipient_id=current_user.id, is_read=True).delete()
    db.session.commit()
    flash(f"Đã dọn {deleted} thông báo đã đọc.", "info")
    return redirect(url_for("community.notifications_archive"))


@community_bp.route("/api/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_notification_read(notif_id: int):
    notif = db.get_or_404(Notification, notif_id)
    if notif.recipient_id != current_user.id:
        return jsonify({"ok": False}), 403
    if not notif.is_read:
        notif.is_read = True
        db.session.commit()
    unread = Notification.query.filter_by(recipient_id=current_user.id, is_read=False).count()
    return jsonify({"ok": True, "unread_count": unread})


@community_bp.route("/api/notifications/read-all", methods=["POST"])
@login_required
def mark_all_notifications_read():
    Notification.query.filter_by(recipient_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return jsonify({"ok": True, "unread_count": 0})


@community_bp.route("/api/preferences/audio", methods=["POST"])
def update_audio_preferences():
    payload = request.get_json(silent=True) or {}
    if not current_user.is_authenticated:
        return jsonify({"ok": True, "guest": True})

    if "auto_speak" in payload:
        current_user.auto_speak = bool(payload["auto_speak"])
    if "speech_rate" in payload:
        try:
            rate = float(payload["speech_rate"])
            current_user.speech_rate = min(1.5, max(0.6, rate))
        except (TypeError, ValueError):
            pass
    if "hanzi_size" in payload and payload["hanzi_size"] in ("normal", "large"):
        current_user.hanzi_size = payload["hanzi_size"]

    db.session.commit()
    return jsonify(
        {
            "ok": True,
            "auto_speak": current_user.auto_speak,
            "speech_rate": current_user.speech_rate,
            "hanzi_size": current_user.hanzi_size,
        }
    )
