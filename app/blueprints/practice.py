from flask import Blueprint, render_template, request, jsonify
from flask_login import current_user
from app.models.curriculum import UserWordProgress
from app.services.study_service import StudyService

practice_bp = Blueprint("practice", __name__)


def _serialize_words(words, user_id: int | None) -> list[dict]:
    pmap = {}
    if user_id:
        rows = UserWordProgress.query.filter_by(user_id=user_id).all()
        pmap = {r.word_id: r for r in rows}

    return [
        {
            "id": w.id,
            "lesson_number": w.lesson.lesson_number if w.lesson else 0,
            "lesson_title": w.lesson.title_vi if w.lesson else "",
            "hanzi": w.hanzi,
            "pinyin": w.pinyin,
            "meaning_vi": w.meaning_vi,
            "pos": w.pos,
            "example_zh": w.example_zh,
            "example_pinyin": w.example_pinyin,
            "example_vi": w.example_vi,
            "writing_tip": w.writing_tip or "",
            "is_bookmarked": bool(pmap[w.id].is_bookmarked) if w.id in pmap else False,
            "mastery_level": int(pmap[w.id].mastery_level or 0) if w.id in pmap else 0,
        }
        for w in words
    ]


@practice_bp.route("/practice/write")
def write_studio():
    lesson_id = request.args.get("lesson_id", type=int)
    word_id = request.args.get("word_id", type=int)
    scope = request.args.get("scope", "all")
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_id, scope=scope, include_hidden=is_adm)
    lessons_all = StudyService.get_visible_lessons(user)
    return render_template(
        "write_studio.html",
        words_json=_serialize_words(words, user.id if user else None),
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        scope=scope,
        initial_word_id=word_id,
    )


@practice_bp.route("/practice/flashcards")
def flashcards():
    lesson_id = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_id, scope=scope, include_hidden=is_adm)
    lessons_all = StudyService.get_visible_lessons(user)
    return render_template(
        "flashcards.html",
        words_json=_serialize_words(words, user.id if user else None),
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        scope=scope,
    )


@practice_bp.route("/practice/game")
def reflex_game():
    lesson_id = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_id, scope=scope, include_hidden=is_adm)
    lessons_all = StudyService.get_visible_lessons(user)
    return render_template(
        "reflex_game.html",
        words_json=_serialize_words(words, user.id if user else None),
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        scope=scope,
    )


@practice_bp.route("/api/progress/record", methods=["POST"])
def api_record_progress():
    if not current_user.is_authenticated:
        return jsonify({"ok": True, "guest": True, "message": "Đăng nhập để lưu XP, Streak & SRS lâu dài."})

    payload = request.get_json(silent=True) or {}
    word_id = payload.get("word_id")
    mode = payload.get("mode", "write")
    score = payload.get("score", 100)
    quality = payload.get("quality")
    if not word_id:
        return jsonify({"ok": False, "error": "Thiếu word_id"}), 400

    res = StudyService.record_word_practice(
        current_user,
        int(word_id),
        mode=mode,
        score=int(score),
        quality=int(quality) if quality is not None else None,
    )
    return jsonify(res)


@practice_bp.route("/api/words/<int:word_id>/bookmark", methods=["POST"])
def api_toggle_bookmark(word_id: int):
    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Vui lòng đăng nhập để đánh dấu từ khó."}), 401
    return jsonify(StudyService.toggle_bookmark(current_user, word_id))
