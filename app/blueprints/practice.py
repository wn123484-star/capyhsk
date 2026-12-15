import hashlib
from pathlib import Path
from urllib.parse import quote
import requests
from flask import Blueprint, render_template, request, jsonify, send_file, current_app, abort
from flask_login import current_user, login_required
from app.extensions import db
from app.models.curriculum import GrammarPoint, Lesson, VocabWord, UserWordProgress
from app.models.community import ExamAttempt
from app.services.study_service import StudyService
from app.services.ai_service import AiService
from app.utils.decorators import feature_required

practice_bp = Blueprint("practice", __name__)


def _serialize_words(words, user_id: int | None) -> list[dict]:
    pmap = StudyService.get_user_progress_map(user_id)
    return [
        {
            "id": w.id,
            "lesson_number": w.lesson.lesson_number if w.lesson else 0,
            "lesson_title": w.lesson.title_vi if w.lesson else "",
            "grammar_focus": w.lesson.grammar_focus if w.lesson else "",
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


def _prune_tts_cache(cache_dir: Path, max_files: int = 1500) -> None:
    try:
        files = list(cache_dir.glob("*.mp3"))
        if len(files) > max_files:
            files.sort(key=lambda p: p.stat().st_mtime)
            for old in files[: len(files) - max_files + 100]:
                old.unlink(missing_ok=True)
    except OSError:
        pass


@practice_bp.route("/api/tts")
def api_google_tts():
    text = (request.args.get("text") or "").strip()
    if not text:
        return jsonify({"ok": False, "error": "Thiếu văn bản cần đọc."}), 400
    text = text[:200]
    lang = (request.args.get("lang") or "zh-CN").strip()
    if lang not in ("zh-CN", "zh-TW"):
        lang = "zh-CN"

    cache_dir = Path(current_app.root_path).parent / "instance" / "tts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{lang}:{text}".encode("utf-8")).hexdigest()
    mp3_path = cache_dir / f"{key}.mp3"

    if not mp3_path.exists() or mp3_path.stat().st_size < 128:
        tts_url = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl={lang}&q={quote(text)}"
        try:
            resp = requests.get(
                tts_url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                    "Referer": "https://translate.google.com/",
                },
                timeout=8,
            )
            if resp.status_code == 200 and len(resp.content) > 128:
                mp3_path.write_bytes(resp.content)
                _prune_tts_cache(cache_dir)
            else:
                return jsonify({"ok": False, "fallback": True}), 503
        except requests.RequestException:
            return jsonify({"ok": False, "fallback": True}), 503

    response = send_file(mp3_path, mimetype="audio/mpeg", conditional=True)
    response.headers["Cache-Control"] = "public, max-age=2592000"
    return response


@practice_bp.route("/practice/listen")
@feature_required("feat_listen")
def listen_studio():
    lesson_id = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    tab = request.args.get("tab", "radio")
    user = current_user if current_user.is_authenticated else None
    lessons_all = StudyService.get_visible_lessons(user)
    pack = StudyService.build_listening_pack(user, lesson_id=lesson_id, scope=scope)
    return render_template(
        "listen_studio.html",
        pack_json=pack,
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        scope=scope,
        initial_tab=tab,
    )


@practice_bp.route("/practice/dictation")
@feature_required("feat_dictation")
def dictation_studio():
    lesson_id = request.args.get("lesson_id", type=int)
    scope = request.args.get("scope", "all")
    level = request.args.get("level", "sentences")
    user = current_user if current_user.is_authenticated else None
    lessons_all = StudyService.get_visible_lessons(user)
    pack = StudyService.build_listening_pack(user, lesson_id=lesson_id, scope=scope)
    return render_template(
        "dictation_studio.html",
        pack_json=pack,
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        scope=scope,
        initial_level=level,
    )


@practice_bp.route("/practice/write")
@feature_required("feat_write")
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


@practice_bp.route("/api/ai/grade-sentence", methods=["POST"])
@login_required
@feature_required("feat_ai_grading")
def api_ai_grade_sentence():
    payload = request.get_json(silent=True) or {}
    word_id = payload.get("word_id")
    sentence = str(payload.get("sentence") or "").strip()

    word = None
    if word_id is not None and str(word_id).strip() != "":
        try:
            word = db.session.get(VocabWord, int(word_id))
        except (TypeError, ValueError):
            word = None
        if not word or not StudyService.can_access_word(current_user, word):
            return jsonify({"ok": False, "error": "Không tìm thấy từ vựng hợp lệ."}), 404
    elif not current_user.is_admin:
        return jsonify({"ok": False, "error": "Thiếu mã từ vựng mục tiêu (word_id)."}), 400

    target_hanzi = word.hanzi if word else str(payload.get("target_hanzi") or "").strip()
    target_pinyin = word.pinyin if word else str(payload.get("target_pinyin") or "").strip()
    target_meaning = word.meaning_vi if word else str(payload.get("target_meaning") or "").strip()
    grammar_focus = word.lesson.grammar_focus if (word and word.lesson) else ""

    res = AiService.grade_sentence(
        user=current_user,
        target_hanzi=target_hanzi,
        target_pinyin=target_pinyin,
        target_meaning=target_meaning,
        sentence_zh=sentence,
        grammar_focus=grammar_focus,
    )

    if res.get("ok") and word:
        score = int(res.get("score") or 0)
        quality = 4 if score >= 90 else (3 if score >= 75 else (2 if score >= 60 else 1))
        corr = str(res.get("corrected_zh") or "").strip()
        summary_label = f"AI ({word.hanzi}): {sentence[:75]}" + (f" → {corr[:75]}" if corr and corr != sentence else "")
        prog = StudyService.record_word_practice(
            current_user,
            word.id,
            mode="ai_sentence",
            score=score,
            quality=quality,
            custom_label=summary_label,
        )
        res["progress"] = prog

    status_code = 200 if (res.get("ok") or res.get("precheck")) else int(res.get("http_status") or 503)
    return jsonify(res), status_code


@practice_bp.route("/practice/sentences")
@feature_required("feat_sentences")
def sentence_practice():
    lesson_id = request.args.get("lesson_id", type=int)
    mode = request.args.get("mode", "scramble")
    user = current_user if current_user.is_authenticated else None
    is_adm = StudyService.is_admin(user)
    lessons_all = StudyService.get_visible_lessons(user)
    vis_ids = {ls.id for ls in lessons_all}

    if lesson_id and lesson_id not in vis_ids:
        return render_template(
            "sentence_practice.html",
            exercises_json={"scramble": [], "fill": []},
            lessons_all=lessons_all,
            selected_lesson=lesson_id,
            initial_mode=mode,
        )

    words = StudyService.get_visible_words(user.id if user else None, lesson_id=lesson_id, scope="all", include_hidden=is_adm)
    grammar_q = GrammarPoint.query
    if lesson_id:
        grammar_q = grammar_q.filter_by(lesson_id=lesson_id)
    elif vis_ids:
        grammar_q = grammar_q.filter(GrammarPoint.lesson_id.in_(list(vis_ids)))
    else:
        grammar_q = grammar_q.filter(False)

    exercises = StudyService.build_sentence_exercises(words, grammar_q.all())
    return render_template(
        "sentence_practice.html",
        exercises_json=exercises,
        lessons_all=lessons_all,
        selected_lesson=lesson_id,
        initial_mode=mode,
    )


@practice_bp.route("/practice/exam")
@feature_required("feat_exam")
def exam_room():
    lesson_id = request.args.get("lesson_id", type=int)
    count = request.args.get("count", type=int) or 12
    user = current_user if current_user.is_authenticated else None
    lessons_all = StudyService.get_visible_lessons(user)
    vis_ids = {ls.id for ls in lessons_all}

    selected_ls = db.session.get(Lesson, lesson_id) if (lesson_id and lesson_id in vis_ids) else None
    questions = StudyService.build_mock_exam(user, lesson_id=selected_ls.id if selected_ls else None, count=count) if (not lesson_id or selected_ls) else []
    exam_title = f"Kiểm tra Bài {selected_ls.lesson_number}: {selected_ls.title_vi}" if selected_ls else "Kiểm tra tổng hợp HSK 3"
    return render_template(
        "exam_room.html",
        questions_json=questions,
        lessons_all=lessons_all,
        selected_lesson=selected_ls.id if selected_ls else None,
        selected_count=count,
        exam_title=exam_title,
    )


@practice_bp.route("/api/exam/submit", methods=["POST"])
@login_required
@feature_required("feat_exam")
def api_submit_exam():
    payload = request.get_json(silent=True) or {}
    try:
        raw_lid = payload.get("lesson_id")
        lid = int(raw_lid) if (raw_lid is not None and str(raw_lid).strip() != "") else None
        dur = int(payload.get("duration_seconds") or 1)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Tham số bài thi không hợp lệ."}), 400

    res = StudyService.save_exam_attempt(
        user=current_user,
        title=payload.get("title") or "Kiểm tra tổng hợp HSK 3",
        lesson_id=lid,
        duration_seconds=dur,
        items=payload.get("items") or [],
    )
    if not res.get("ok"):
        return jsonify(res), 400
    return jsonify(res)


@practice_bp.route("/practice/exam/<int:attempt_id>")
@login_required
@feature_required("feat_exam")
def exam_review(attempt_id: int):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.user_id != current_user.id and not current_user.is_admin:
        abort(403)
    wrong_word_ids = sorted({d["word_id"] for d in attempt.details_list if not d.get("is_correct") and d.get("word_id")})
    return render_template("exam_review.html", attempt=attempt, wrong_word_ids=wrong_word_ids)


@practice_bp.route("/api/words/bookmark-bulk", methods=["POST"])
@login_required
def api_bookmark_bulk():
    payload = request.get_json(silent=True) or {}
    ids = payload.get("word_ids") or []
    added = 0
    for wid in ids:
        try:
            word = db.session.get(VocabWord, int(wid))
        except (TypeError, ValueError):
            continue
        if not word or not StudyService.can_access_word(current_user, word):
            continue
        prog = UserWordProgress.query.filter_by(user_id=current_user.id, word_id=word.id).first()
        if not prog:
            prog = UserWordProgress(user_id=current_user.id, word_id=word.id, status="learning", is_bookmarked=True)
            db.session.add(prog)
            added += 1
        elif not prog.is_bookmarked:
            prog.is_bookmarked = True
            added += 1
    db.session.commit()
    return jsonify({"ok": True, "added": added})


@practice_bp.route("/practice/flashcards")
@feature_required("feat_flashcards")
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
@feature_required("feat_game")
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
    mode = str(payload.get("mode") or "write").strip()[:30]
    try:
        word_id = int(payload.get("word_id") or 0)
        score = int(payload.get("score") if payload.get("score") is not None else 100)
        raw_q = payload.get("quality")
        quality = int(raw_q) if raw_q is not None else None
        raw_lid = payload.get("lesson_id")
        lesson_id = int(raw_lid) if (raw_lid is not None and str(raw_lid).strip() != "") else None
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Tham số tiến độ không hợp lệ."}), 400

    if word_id > 0:
        res = StudyService.record_word_practice(
            current_user,
            word_id,
            mode=mode,
            score=score,
            quality=quality,
        )
        return jsonify(res), (200 if res.get("ok") else 400)

    if lesson_id or payload.get("item_label"):
        res = StudyService.record_lesson_practice(
            current_user,
            lesson_id=lesson_id,
            mode=mode,
            score=score,
            quality=quality,
            item_label=str(payload.get("item_label") or "").strip(),
        )
        return jsonify(res), (200 if res.get("ok") else 400)

    return jsonify({"ok": False, "error": "Thiếu word_id hoặc lesson_id."}), 400


@practice_bp.route("/api/words/<int:word_id>/bookmark", methods=["POST"])
def api_toggle_bookmark(word_id: int):
    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Vui lòng đăng nhập để đánh dấu từ khó."}), 401
    return jsonify(StudyService.toggle_bookmark(current_user, word_id))
