import math
from app.utils.time_utils import vn_today
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify
from flask_login import current_user, login_required
from app.extensions import db
from app.models.user import User
from app.models.curriculum import Lesson, VocabWord, GrammarPoint, DialogueLine, LessonMaterial, UserLessonNote
from app.models.community import PracticeLog, ExamAttempt
from app.services.study_service import StudyService
from app.utils.decorators import feature_required

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    user = current_user if current_user.is_authenticated else None
    course_id = request.args.get("course_id", type=int)
    return render_template("home.html", stats=StudyService.get_dashboard_stats(user, course_id=course_id), selected_course=course_id)


@main_bp.route("/lessons")
def lessons():
    user = current_user if current_user.is_authenticated else None
    course_id = request.args.get("course_id", type=int)
    return render_template("lessons.html", stats=StudyService.get_dashboard_stats(user, course_id=course_id), selected_course=course_id)


@main_bp.route("/lessons/<int:lesson_id>")
def lesson_detail(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    user = current_user if current_user.is_authenticated else None
    if not StudyService.can_access_lesson(user, lesson):
        abort(404)

    scope = request.args.get("scope", "all")
    is_adm = StudyService.is_admin(user)
    uid = user.id if user else None
    all_lesson_words = StudyService.get_visible_words(uid, lesson_id=lesson.id, scope="all", include_hidden=is_adm)
    words = StudyService.get_visible_words(uid, lesson_id=lesson.id, scope=scope, include_hidden=is_adm)
    grammars = lesson.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
    raw_dialogues = lesson.dialogue_lines.order_by(DialogueLine.id.asc()).all()
    materials = lesson.materials.order_by(LessonMaterial.created_at.desc(), LessonMaterial.id.desc()).all()
    pmap = StudyService.get_user_progress_map(uid)

    dialogue_sections = []
    sec_index: dict[str, int] = {}
    for d in raw_dialogues:
        key = (d.section_title or "Bài khóa 1").strip()
        if key not in sec_index:
            sec_index[key] = len(dialogue_sections)
            dialogue_sections.append({"title": key, "context": d.context_note or "", "lines": [], "speakers": []})
        bucket = dialogue_sections[sec_index[key]]
        if d.context_note and not bucket["context"]:
            bucket["context"] = d.context_note
        bucket["lines"].append(d)
        if d.speaker and d.speaker not in bucket["speakers"]:
            bucket["speakers"].append(d.speaker)
    for sec in dialogue_sections:
        sec["lines"].sort(key=lambda x: (x.sort_order, x.id))

    sibling_lessons = StudyService.get_visible_lessons(user, course_id=lesson.course_id)
    prev_lesson = next_lesson = None
    for idx, sl in enumerate(sibling_lessons):
        if sl.id == lesson.id:
            if idx > 0:
                prev_lesson = sibling_lessons[idx - 1]
            if idx + 1 < len(sibling_lessons):
                next_lesson = sibling_lessons[idx + 1]
            break

    mastered_in_lesson = sum(1 for w in all_lesson_words if pmap.get(w.id) and pmap[w.id].status == "mastered")
    lesson_progress_pct = round((mastered_in_lesson / len(all_lesson_words)) * 100) if all_lesson_words else 0

    quiz_words_json = [
        {"id": w.id, "hanzi": w.hanzi, "pinyin": w.pinyin, "meaning_vi": w.meaning_vi, "pos": w.pos}
        for w in all_lesson_words
    ]

    user_note = ""
    if uid:
        note_row = UserLessonNote.query.filter_by(user_id=uid, lesson_id=lesson.id).first()
        if note_row:
            user_note = note_row.content or ""

    return render_template(
        "lesson_detail.html",
        lesson=lesson,
        words=words,
        total_lesson_words=len(all_lesson_words),
        mastered_in_lesson=mastered_in_lesson,
        lesson_progress_pct=lesson_progress_pct,
        grammars=grammars,
        dialogue_sections=dialogue_sections,
        total_dialogue_lines=len(raw_dialogues),
        materials=materials,
        prev_lesson=prev_lesson,
        next_lesson=next_lesson,
        quiz_words_json=quiz_words_json,
        user_note=user_note,
        scope=scope,
        progress_map=pmap,
    )


@main_bp.route("/lessons/<int:lesson_id>/worksheet")
@feature_required("feat_worksheet")
def lesson_worksheet(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    user = current_user if current_user.is_authenticated else None
    if not StudyService.can_access_lesson(user, lesson):
        abort(404)
    is_adm = StudyService.is_admin(user)
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson.id, scope="all", include_hidden=is_adm)
    return render_template(
        "worksheet_print.html",
        sheet_title=f"Phiếu tập viết Bài {lesson.lesson_number}: {lesson.title_zh} — {lesson.title_vi}",
        sheet_subtitle=lesson.grammar_focus or "",
        words=words,
        back_url=url_for("main.lesson_detail", lesson_id=lesson.id),
    )


@main_bp.route("/vocabulary/worksheet")
@feature_required("feat_worksheet")
def vocabulary_worksheet():
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    lesson_filter = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "bookmarked")
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_filter, scope=scope, include_hidden=is_adm)[:60]
    label = "Từ khó đã ghim" if scope == "bookmarked" else ("Cần ôn SRS" if scope == "due" else "Kho từ vựng")
    return render_template(
        "worksheet_print.html",
        sheet_title=f"Phiếu tập viết Mễ tự cách — {label}",
        sheet_subtitle="In khổ giấy A4 hoặc Lưu PDF trực tiếp từ trình duyệt",
        words=words,
        back_url=url_for("main.vocabulary", scope=scope, lesson_id=lesson_filter),
    )


@main_bp.route("/api/search")
def api_global_search():
    user = current_user if current_user.is_authenticated else None
    q = (request.args.get("q") or "").strip()
    return jsonify({"ok": True, **StudyService.global_search(user, q)})


@main_bp.route("/history")
@login_required
@feature_required("feat_history")
def history():
    today = vn_today()
    year = request.args.get("year", type=int) or today.year
    month = request.args.get("month", type=int) or today.month
    mode_filter = (request.args.get("mode") or "").strip()
    only_wrong = request.args.get("only_wrong") == "1"
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = 25

    cal_data = StudyService.get_monthly_calendar(current_user, year, month)

    log_q = PracticeLog.query.filter_by(user_id=current_user.id)
    if mode_filter in ("listen", "dictation", "write", "ai_sentence", "flashcard", "game", "exam", "checkin"):
        log_q = log_q.filter_by(mode=mode_filter)
    if only_wrong:
        log_q = log_q.filter(PracticeLog.is_correct.is_(False))

    total_logs = log_q.count()
    total_pages = max(1, math.ceil(total_logs / per_page))
    page = min(page, total_pages)
    logs = log_q.order_by(PracticeLog.created_at.desc(), PracticeLog.id.desc()).offset((page - 1) * per_page).limit(per_page).all()

    exams = (
        ExamAttempt.query.filter_by(user_id=current_user.id)
        .order_by(ExamAttempt.created_at.desc(), ExamAttempt.id.desc())
        .limit(12)
        .all()
    )

    return render_template(
        "history.html",
        cal=cal_data,
        logs=logs,
        exams=exams,
        mode_filter=mode_filter,
        only_wrong=only_wrong,
        page=page,
        total_pages=total_pages,
        total_logs=total_logs,
    )


@main_bp.route("/api/checkin", methods=["POST"])
def api_daily_checkin():
    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Vui lòng đăng nhập để điểm danh nhận thưởng Xu & duy trì chuỗi ngày học."}), 401
    return jsonify(StudyService.perform_daily_checkin(current_user))


@main_bp.route("/api/lessons/<int:lesson_id>/note", methods=["POST"])
@login_required
def api_save_lesson_note(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    if not StudyService.can_access_lesson(current_user, lesson):
        return jsonify({"ok": False, "error": "Không có quyền truy cập bài học."}), 403
    payload = request.get_json(silent=True) or {}
    content = str(payload.get("content") or "")[:4000]
    row = UserLessonNote.query.filter_by(user_id=current_user.id, lesson_id=lesson.id).first()
    if not row:
        row = UserLessonNote(user_id=current_user.id, lesson_id=lesson.id, content=content)
        db.session.add(row)
    else:
        row.content = content
    db.session.commit()
    return jsonify({"ok": True})


@main_bp.route("/vocabulary")
def vocabulary():
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    uid = user.id if user else None
    q = (request.args.get("q") or "").strip()
    lesson_filter = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = 30

    words_all = StudyService.get_visible_words(uid, lesson_id=lesson_filter, scope=scope, include_hidden=is_adm)
    if q:
        ql = q.lower()
        words_all = [w for w in words_all if q in w.hanzi or ql in w.pinyin.lower() or ql in w.meaning_vi.lower()]

    total_words = len(words_all)
    total_pages = max(1, math.ceil(total_words / per_page))
    page = min(page, total_pages)
    words = words_all[(page - 1) * per_page : page * per_page]

    lessons_all = StudyService.get_visible_lessons(user)
    pmap = StudyService.get_user_progress_map(uid)
    return render_template(
        "vocabulary.html",
        words=words,
        total_words=total_words,
        page=page,
        total_pages=total_pages,
        lessons_all=lessons_all,
        selected_lesson=lesson_filter,
        scope=scope,
        q=q,
        progress_map=pmap,
    )


@main_bp.route("/words/add", methods=["POST"])
@login_required
def add_word():
    lesson_id = request.form.get("lesson_id", type=int)
    hanzi = (request.form.get("hanzi") or "").strip()
    pinyin = (request.form.get("pinyin") or "").strip()
    meaning_vi = (request.form.get("meaning_vi") or "").strip()
    if not lesson_id or not hanzi or not pinyin or not meaning_vi:
        flash("Vui lòng nhập đầy đủ Bài học, Chữ Hán, Pinyin và Nghĩa tiếng Việt.", "danger")
        return redirect(request.referrer or url_for("main.index"))

    lesson = db.get_or_404(Lesson, lesson_id)
    if not StudyService.can_access_lesson(current_user, lesson):
        abort(403)

    is_public = current_user.is_admin and (request.form.get("is_public") == "on")
    word = VocabWord(
        lesson_id=lesson_id,
        hanzi=hanzi,
        pinyin=pinyin,
        meaning_vi=meaning_vi,
        pos=(request.form.get("pos") or "Từ vựng").strip(),
        components=(request.form.get("components") or "").strip(),
        usage_note=(request.form.get("usage_note") or "").strip(),
        example_zh=(request.form.get("example_zh") or "").strip(),
        example_pinyin=(request.form.get("example_pinyin") or "").strip(),
        example_vi=(request.form.get("example_vi") or "").strip(),
        writing_tip=(request.form.get("writing_tip") or "").strip(),
        is_custom=not is_public,
        owner_user_id=current_user.id,
    )
    db.session.add(word)
    db.session.commit()
    flash(f"Đã thêm từ '{hanzi}' thành công!", "success")
    return redirect(request.referrer or url_for("main.lesson_detail", lesson_id=lesson_id))


@main_bp.route("/words/<int:word_id>/edit", methods=["POST"])
@login_required
def edit_word(word_id: int):
    word = db.get_or_404(VocabWord, word_id)
    if not current_user.is_admin and (not word.is_custom or word.owner_user_id != current_user.id):
        abort(403)
    word.hanzi = (request.form.get("hanzi") or word.hanzi).strip()
    word.pinyin = (request.form.get("pinyin") or word.pinyin).strip()
    word.meaning_vi = (request.form.get("meaning_vi") or word.meaning_vi).strip()
    word.pos = (request.form.get("pos") or word.pos).strip()
    word.components = (request.form.get("components") or "").strip()
    word.usage_note = (request.form.get("usage_note") or "").strip()
    word.example_zh = (request.form.get("example_zh") or "").strip()
    word.example_pinyin = (request.form.get("example_pinyin") or "").strip()
    word.example_vi = (request.form.get("example_vi") or "").strip()
    word.writing_tip = (request.form.get("writing_tip") or "").strip()
    db.session.commit()
    flash(f"Đã cập nhật từ '{word.hanzi}'.", "success")
    return redirect(request.referrer or url_for("main.vocabulary"))


@main_bp.route("/words/<int:word_id>/delete", methods=["POST"])
@login_required
def delete_word(word_id: int):
    word = db.get_or_404(VocabWord, word_id)
    if not current_user.is_admin and (not word.is_custom or word.owner_user_id != current_user.id):
        abort(403)
    label = word.hanzi
    db.session.delete(word)
    db.session.commit()
    flash(f"Đã xóa từ '{label}'.", "info")
    return redirect(request.referrer or url_for("main.vocabulary"))


@main_bp.route("/analytics")
@feature_required("feat_analytics")
def analytics():
    user = current_user if current_user.is_authenticated else None
    return render_template("analytics.html", stats=StudyService.get_dashboard_stats(user), report=StudyService.get_analytics(user))


@main_bp.route("/leaderboard")
@feature_required("feat_leaderboard")
def leaderboard():
    top_users = User.query.filter(User.is_active.is_(True)).order_by(User.xp.desc(), User.streak_days.desc()).limit(20).all()
    return render_template("leaderboard.html", top_users=top_users)
