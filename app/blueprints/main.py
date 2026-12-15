from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user, login_required
from app.extensions import db
from app.models.user import User
from app.models.curriculum import Lesson, VocabWord, GrammarPoint, DialogueLine, LessonMaterial
from app.services.study_service import StudyService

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
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson.id, scope=scope, include_hidden=is_adm)
    grammars = lesson.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
    dialogues = lesson.dialogue_lines.order_by(DialogueLine.sort_order.asc(), DialogueLine.id.asc()).all()
    materials = lesson.materials.order_by(LessonMaterial.created_at.desc(), LessonMaterial.id.desc()).all()
    stats = StudyService.get_dashboard_stats(user)

    return render_template(
        "lesson_detail.html",
        lesson=lesson,
        words=words,
        grammars=grammars,
        dialogues=dialogues,
        materials=materials,
        scope=scope,
        progress_map=stats["progress_map"],
    )


@main_bp.route("/vocabulary")
def vocabulary():
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    q = (request.args.get("q") or "").strip()
    lesson_filter = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_filter, scope=scope, include_hidden=is_adm)
    if q:
        ql = q.lower()
        words = [w for w in words if q in w.hanzi or ql in w.pinyin.lower() or ql in w.meaning_vi.lower()]
    lessons_all = StudyService.get_visible_lessons(user)
    stats = StudyService.get_dashboard_stats(user)
    return render_template(
        "vocabulary.html",
        words=words,
        lessons_all=lessons_all,
        selected_lesson=lesson_filter,
        scope=scope,
        q=q,
        progress_map=stats["progress_map"],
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
    if not current_user.is_admin and word.owner_user_id != current_user.id:
        abort(403)
    word.hanzi = (request.form.get("hanzi") or word.hanzi).strip()
    word.pinyin = (request.form.get("pinyin") or word.pinyin).strip()
    word.meaning_vi = (request.form.get("meaning_vi") or word.meaning_vi).strip()
    word.pos = (request.form.get("pos") or word.pos).strip()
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
    if not current_user.is_admin and word.owner_user_id != current_user.id:
        abort(403)
    label = word.hanzi
    db.session.delete(word)
    db.session.commit()
    flash(f"Đã xóa từ '{label}'.", "info")
    return redirect(request.referrer or url_for("main.vocabulary"))


@main_bp.route("/analytics")
def analytics():
    user = current_user if current_user.is_authenticated else None
    return render_template("analytics.html", stats=StudyService.get_dashboard_stats(user), report=StudyService.get_analytics(user))


@main_bp.route("/leaderboard")
def leaderboard():
    top_users = User.query.filter(User.is_active.is_(True)).order_by(User.xp.desc(), User.streak_days.desc()).limit(20).all()
    return render_template("leaderboard.html", top_users=top_users)
