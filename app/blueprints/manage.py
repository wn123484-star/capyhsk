import json
from flask import Blueprint, render_template, request, redirect, url_for, flash, Response, jsonify
from flask_login import login_required, current_user
from app.extensions import db
from app.models.curriculum import Course, Lesson, VocabWord, GrammarPoint, DialogueLine, LessonMaterial
from app.services.study_service import StudyService
from app.services.audit_service import AuditService
from app.utils.decorators import admin_required
from app.utils.uploads import save_uploaded_file, delete_uploaded_file

manage_bp = Blueprint("manage", __name__, url_prefix="/manage")


@manage_bp.route("/")
@login_required
@admin_required
def index():
    courses = Course.query.order_by(Course.sort_order.asc(), Course.id.asc()).all()
    lessons = Lesson.query.order_by(Lesson.course_id.asc(), Lesson.lesson_number.asc()).all()
    word_counts = StudyService.get_lesson_word_counts()
    hidden_courses_count = sum(1 for c in courses if not c.is_published)
    public_lessons_count = sum(
        1 for ls in lessons if ls.is_published and (not ls.course or ls.course.is_published)
    )
    hidden_lessons_count = len(lessons) - public_lessons_count
    return render_template(
        "manage.html",
        courses=courses,
        lessons=lessons,
        word_counts=word_counts,
        words_count=sum(word_counts.values()),
        empty_lessons_count=sum(1 for ls in lessons if word_counts.get(ls.id, 0) == 0),
        hidden_courses_count=hidden_courses_count,
        public_lessons_count=public_lessons_count,
        hidden_lessons_count=hidden_lessons_count,
    )


@manage_bp.route("/publish-all", methods=["POST"])
@login_required
@admin_required
def publish_all_content():
    courses_changed = Course.query.filter(Course.is_published.is_(False)).update({"is_published": True}, synchronize_session=False)
    lessons_changed = Lesson.query.filter(Lesson.is_published.is_(False)).update({"is_published": True}, synchronize_session=False)
    AuditService.log(
        current_user,
        "PUBLISH_ALL",
        target=f"+{courses_changed} khóa / +{lessons_changed} bài",
        detail="Bật công khai toàn bộ khóa học và bài học cho học viên",
    )
    db.session.commit()
    flash(
        f"Đã bật công khai toàn bộ học liệu ({courses_changed} khóa và {lessons_changed} bài vừa chuyển sang Công khai)!",
        "success",
    )
    return redirect(url_for("manage.index"))


@manage_bp.route("/courses/create", methods=["POST"])
@login_required
@admin_required
def create_course():
    code = (request.form.get("code") or "").strip().upper()
    title = (request.form.get("title") or "").strip()
    if not code or not title:
        flash("Vui lòng nhập Mã khóa học và Tên hiển thị.", "danger")
        return redirect(url_for("manage.index"))
    if Course.query.filter_by(code=code).first():
        flash(f"Mã khóa học '{code}' đã tồn tại.", "warning")
        return redirect(url_for("manage.index"))
    db.session.add(
        Course(
            code=code,
            title=title,
            language=(request.form.get("language") or "Tiếng Trung").strip(),
            level_label=(request.form.get("level_label") or "Chuẩn").strip(),
            description=(request.form.get("description") or "").strip(),
            is_published=request.form.get("is_published") == "on",
        )
    )
    db.session.commit()
    flash(f"Đã tạo khóa học '{title}'.", "success")
    return redirect(url_for("manage.index"))


@manage_bp.route("/courses/<int:course_id>/toggle-publish", methods=["POST"])
@login_required
@admin_required
def toggle_course_publish(course_id: int):
    course = db.get_or_404(Course, course_id)
    course.is_published = not bool(course.is_published)
    db.session.commit()
    flash(f"Khóa học '{course.title}' đã chuyển sang {'Công khai' if course.is_published else 'Đang ẩn'}.", "info")
    return redirect(url_for("manage.index"))


@manage_bp.route("/courses/<int:course_id>/edit", methods=["POST"])
@login_required
@admin_required
def edit_course(course_id: int):
    course = db.get_or_404(Course, course_id)
    course.title = (request.form.get("title") or course.title).strip()
    course.language = (request.form.get("language") or course.language).strip()
    course.level_label = (request.form.get("level_label") or course.level_label).strip()
    course.description = (request.form.get("description") or "").strip()
    if "has_publish_field" in request.form:
        course.is_published = request.form.get("is_published") == "on"
    db.session.commit()
    flash(f"Đã cập nhật khóa học '{course.title}'.", "success")
    return redirect(url_for("manage.index"))


@manage_bp.route("/courses/<int:course_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_course(course_id: int):
    course = db.get_or_404(Course, course_id)
    title = course.title
    db.session.delete(course)
    AuditService.log(current_user, "DELETE_COURSE", target=title, detail=f"Mã: {course.code}")
    db.session.commit()
    flash(f"Đã xóa khóa học '{title}'.", "info")
    return redirect(url_for("manage.index"))


@manage_bp.route("/lessons/create", methods=["POST"])
@login_required
@admin_required
def create_lesson():
    course_id = request.form.get("course_id", type=int) or None
    lesson_number = request.form.get("lesson_number", type=int)
    title_zh = (request.form.get("title_zh") or "").strip()
    title_vi = (request.form.get("title_vi") or "").strip()
    if not lesson_number or not title_zh or not title_vi:
        flash("Vui lòng nhập Số bài, Tiêu đề tiếng Trung và Nghĩa tiếng Việt.", "danger")
        return redirect(url_for("manage.index"))
    if Lesson.query.filter_by(course_id=course_id, lesson_number=lesson_number).first():
        flash(f"Bài {lesson_number} đã tồn tại trong khóa học này.", "warning")
        return redirect(url_for("manage.index"))

    ls = Lesson(
        course_id=course_id,
        lesson_number=lesson_number,
        title_zh=title_zh,
        title_pinyin=(request.form.get("title_pinyin") or "").strip(),
        title_vi=title_vi,
        grammar_focus=(request.form.get("grammar_focus") or "").strip(),
        category=(request.form.get("category") or "Lộ trình chính").strip(),
        difficulty=min(5, max(1, request.form.get("difficulty", type=int) or 3)),
        description=(request.form.get("description") or "").strip(),
        objectives=(request.form.get("objectives") or "").strip(),
        cultural_note=(request.form.get("cultural_note") or "").strip(),
        estimated_minutes=max(5, request.form.get("estimated_minutes", type=int) or 25),
        is_published=request.form.get("is_published") == "on",
        owner_user_id=current_user.id,
    )
    db.session.add(ls)
    db.session.commit()
    flash(f"Đã tạo Bài {lesson_number}: {title_vi}.", "success")
    return redirect(url_for("manage.index"))


@manage_bp.route("/lessons/<int:lesson_id>/toggle-publish", methods=["POST"])
@login_required
@admin_required
def toggle_lesson_publish(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    ls.is_published = not bool(ls.is_published)
    db.session.commit()
    flash(f"Bài {ls.lesson_number} đã chuyển sang {'Công khai' if ls.is_published else 'Đang ẩn'}.", "info")
    return redirect(request.referrer or url_for("manage.index"))


@manage_bp.route("/lessons/<int:lesson_id>/edit", methods=["POST"])
@login_required
@admin_required
def edit_lesson(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    ls.course_id = request.form.get("course_id", type=int) or None
    ls.title_zh = (request.form.get("title_zh") or ls.title_zh).strip()
    ls.title_pinyin = (request.form.get("title_pinyin") or "").strip()
    ls.title_vi = (request.form.get("title_vi") or ls.title_vi).strip()
    ls.grammar_focus = (request.form.get("grammar_focus") or "").strip()
    ls.category = (request.form.get("category") or ls.category).strip()
    ls.difficulty = min(5, max(1, request.form.get("difficulty", type=int) or ls.difficulty))
    ls.description = (request.form.get("description") or "").strip()
    if "has_publish_field" in request.form:
        ls.is_published = request.form.get("is_published") == "on"
    db.session.commit()
    flash(f"Đã cập nhật thông tin Bài {ls.lesson_number}.", "success")
    return redirect(request.referrer or url_for("manage.index"))


@manage_bp.route("/lessons/<int:lesson_id>/meta-rich", methods=["POST"])
@login_required
@admin_required
def update_lesson_rich_meta(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    ls.objectives = (request.form.get("objectives") or "").strip()
    ls.cultural_note = (request.form.get("cultural_note") or "").strip()
    ls.estimated_minutes = max(5, request.form.get("estimated_minutes", type=int) or 25)
    db.session.commit()
    flash("Đã lưu Mục tiêu bài học & Ghi chú văn hóa.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=ls.id))


@manage_bp.route("/lessons/<int:lesson_id>/content")
@login_required
@admin_required
def lesson_builder(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    words = VocabWord.query.filter_by(lesson_id=lesson.id).order_by(VocabWord.id.asc()).all()
    grammars = lesson.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
    dialogues = lesson.dialogue_lines.order_by(DialogueLine.section_title.asc(), DialogueLine.sort_order.asc(), DialogueLine.id.asc()).all()
    materials = lesson.materials.order_by(LessonMaterial.created_at.desc()).all()
    return render_template(
        "manage_lesson_content.html",
        lesson=lesson,
        words=words,
        grammars=grammars,
        dialogues=dialogues,
        materials=materials,
    )


@manage_bp.route("/lessons/<int:lesson_id>/grammar/add", methods=["POST"])
@login_required
@admin_required
def add_grammar(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    title = (request.form.get("title") or "").strip()
    if not title:
        flash("Vui lòng nhập tên cấu trúc ngữ pháp.", "danger")
        return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))

    ex_zh = (request.form.get("example_zh") or "").strip()
    ex_py = (request.form.get("example_pinyin") or "").strip()
    ex_vi = (request.form.get("example_vi") or "").strip()
    examples_list = []
    if ex_zh:
        examples_list.append({"zh": ex_zh, "pinyin": ex_py, "vi": ex_vi})
    ex2_zh = (request.form.get("example2_zh") or "").strip()
    if ex2_zh:
        examples_list.append(
            {
                "zh": ex2_zh,
                "pinyin": (request.form.get("example2_pinyin") or "").strip(),
                "vi": (request.form.get("example2_vi") or "").strip(),
            }
        )

    db.session.add(
        GrammarPoint(
            lesson_id=lesson.id,
            sort_order=request.form.get("sort_order", type=int) or (lesson.grammar_points.count() + 1),
            title=title,
            pattern=(request.form.get("pattern") or "").strip(),
            explanation=(request.form.get("explanation") or "").strip(),
            example_zh=ex_zh,
            example_pinyin=ex_py,
            example_vi=ex_vi,
            examples_json=json.dumps(examples_list, ensure_ascii=False) if examples_list else "",
            common_mistakes=(request.form.get("common_mistakes") or "").strip(),
            note=(request.form.get("note") or "").strip(),
        )
    )
    db.session.commit()
    flash("Đã thêm điểm ngữ pháp mới.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))


@manage_bp.route("/grammar/<int:gid>/edit", methods=["POST"])
@login_required
@admin_required
def edit_grammar(gid: int):
    gp = db.get_or_404(GrammarPoint, gid)
    gp.title = (request.form.get("title") or gp.title).strip()
    gp.sort_order = request.form.get("sort_order", type=int) or gp.sort_order
    gp.pattern = (request.form.get("pattern") or "").strip()
    gp.explanation = (request.form.get("explanation") or "").strip()
    gp.common_mistakes = (request.form.get("common_mistakes") or "").strip()
    gp.note = (request.form.get("note") or "").strip()
    ex1_zh = (request.form.get("example_zh") or "").strip()
    ex1_py = (request.form.get("example_pinyin") or "").strip()
    ex1_vi = (request.form.get("example_vi") or "").strip()
    ex_list = []
    if ex1_zh:
        ex_list.append({"zh": ex1_zh, "pinyin": ex1_py, "vi": ex1_vi})
    ex2_zh = (request.form.get("example2_zh") or "").strip()
    if ex2_zh:
        ex_list.append(
            {
                "zh": ex2_zh,
                "pinyin": (request.form.get("example2_pinyin") or "").strip(),
                "vi": (request.form.get("example2_vi") or "").strip(),
            }
        )
    gp.example_zh = ex1_zh
    gp.example_pinyin = ex1_py
    gp.example_vi = ex1_vi
    gp.examples_json = json.dumps(ex_list, ensure_ascii=False) if ex_list else ""
    db.session.commit()
    flash("Đã cập nhật điểm ngữ pháp.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=gp.lesson_id))


@manage_bp.route("/grammar/<int:gid>/delete", methods=["POST"])
@login_required
@admin_required
def delete_grammar(gid: int):
    gp = db.get_or_404(GrammarPoint, gid)
    lid = gp.lesson_id
    db.session.delete(gp)
    db.session.commit()
    flash("Đã xóa điểm ngữ pháp.", "info")
    return redirect(url_for("manage.lesson_builder", lesson_id=lid))


@manage_bp.route("/lessons/<int:lesson_id>/dialogue/add", methods=["POST"])
@login_required
@admin_required
def add_dialogue(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    line_zh = (request.form.get("line_zh") or "").strip()
    if not line_zh:
        flash("Vui lòng nhập nội dung câu chữ Hán.", "danger")
        return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))
    db.session.add(
        DialogueLine(
            lesson_id=lesson.id,
            section_title=(request.form.get("section_title") or "Bài khóa 1").strip(),
            context_note=(request.form.get("context_note") or "").strip(),
            sort_order=request.form.get("sort_order", type=int) or (lesson.dialogue_lines.count() + 1),
            speaker=(request.form.get("speaker") or "").strip(),
            line_zh=line_zh,
            line_pinyin=(request.form.get("line_pinyin") or "").strip(),
            line_vi=(request.form.get("line_vi") or "").strip(),
        )
    )
    db.session.commit()
    flash("Đã thêm câu hội thoại vào bài khóa.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))


@manage_bp.route("/dialogue/<int:did>/edit", methods=["POST"])
@login_required
@admin_required
def edit_dialogue(did: int):
    dl = db.get_or_404(DialogueLine, did)
    dl.section_title = (request.form.get("section_title") or dl.section_title).strip()
    dl.context_note = (request.form.get("context_note") or "").strip()
    dl.sort_order = request.form.get("sort_order", type=int) or dl.sort_order
    dl.speaker = (request.form.get("speaker") or "").strip()
    dl.line_zh = (request.form.get("line_zh") or dl.line_zh).strip()
    dl.line_pinyin = (request.form.get("line_pinyin") or "").strip()
    dl.line_vi = (request.form.get("line_vi") or "").strip()
    db.session.commit()
    flash("Đã cập nhật câu hội thoại.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=dl.lesson_id))


@manage_bp.route("/dialogue/<int:did>/delete", methods=["POST"])
@login_required
@admin_required
def delete_dialogue(did: int):
    dl = db.get_or_404(DialogueLine, did)
    lid = dl.lesson_id
    db.session.delete(dl)
    db.session.commit()
    flash("Đã xóa câu hội thoại.", "info")
    return redirect(url_for("manage.lesson_builder", lesson_id=lid))


@manage_bp.route("/lessons/<int:lesson_id>/materials/add", methods=["POST"])
@login_required
@admin_required
def add_material(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    title = (request.form.get("title") or "").strip()
    try:
        rel_path, orig_name, file_kind = save_uploaded_file(request.files.get("material_file"), "materials")
    except ValueError as err:
        flash(str(err), "danger")
        return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))

    if not rel_path:
        flash("Vui lòng chọn tệp ảnh hoặc tài liệu để đính kèm.", "danger")
        return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))

    db.session.add(
        LessonMaterial(
            lesson_id=lesson.id,
            title=title or orig_name,
            description=(request.form.get("description") or "").strip(),
            file_path=rel_path,
            file_name=orig_name,
            file_type=file_kind,
        )
    )
    db.session.commit()
    flash("Đã đính kèm tài liệu/ảnh vào bài học.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))


@manage_bp.route("/materials/<int:mid>/delete", methods=["POST"])
@login_required
@admin_required
def delete_material(mid: int):
    mat = db.get_or_404(LessonMaterial, mid)
    lid = mat.lesson_id
    delete_uploaded_file(mat.file_path)
    db.session.delete(mat)
    db.session.commit()
    flash("Đã gỡ tài liệu và dọn tệp khỏi máy chủ.", "info")
    return redirect(url_for("manage.lesson_builder", lesson_id=lid))


@manage_bp.route("/lessons/<int:lesson_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_lesson(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    num = ls.lesson_number
    for mat in ls.materials.all():
        delete_uploaded_file(mat.file_path)
    db.session.delete(ls)
    AuditService.log(current_user, "DELETE_LESSON", target=f"Bài {num}", detail=ls.title_vi)
    db.session.commit()
    flash(f"Đã xóa Bài {num}.", "info")
    return redirect(url_for("manage.index"))


@manage_bp.route("/api/import-preview", methods=["POST"])
@login_required
@admin_required
def api_import_preview():
    fmt = request.form.get("format", "json")
    conflict_mode = request.form.get("conflict_mode", "update")
    default_course_id = request.form.get("course_id", type=int) or None
    raw_text = request.form.get("raw_data", "")

    uploaded = request.files.get("data_file")
    if uploaded and uploaded.filename:
        raw_text = uploaded.read().decode("utf-8-sig")
        if uploaded.filename.lower().endswith(".csv"):
            fmt = "csv"
        elif uploaded.filename.lower().endswith(".json"):
            fmt = "json"

    result = StudyService.preview_import_data(
        raw_text=raw_text,
        fmt=fmt,
        default_course_id=default_course_id,
        conflict_mode=conflict_mode,
    )
    return jsonify(result)


@manage_bp.route("/import", methods=["POST"])
@login_required
@admin_required
def import_data():
    fmt = request.form.get("format", "json")
    conflict_mode = request.form.get("conflict_mode", "update")
    raw_text = request.form.get("raw_data", "")
    uploaded = request.files.get("data_file")
    if uploaded and uploaded.filename:
        raw_text = uploaded.read().decode("utf-8-sig")
        if uploaded.filename.lower().endswith(".csv"):
            fmt = "csv"
        elif uploaded.filename.lower().endswith(".json"):
            fmt = "json"

    ok, msg = StudyService.bulk_import_data(
        current_user,
        raw_text,
        fmt=fmt,
        default_course_id=request.form.get("course_id", type=int) or None,
        conflict_mode=conflict_mode,
    )
    if ok:
        AuditService.log(current_user, "IMPORT_DATA", target=fmt.upper(), detail=msg[:350], commit=True)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("manage.index"))


@manage_bp.route("/sample-json")
@login_required
@admin_required
def download_sample_json():
    sample = {
        "course": {
            "code": "HSK3-P2",
            "title": "Giáo trình chuẩn HSK 3 • Tập 2 (Bài 11–20)",
            "language": "Tiếng Trung",
            "level_label": "HSK 3",
        },
        "lessons": [
            {
                "lesson_number": 11,
                "title_zh": "别忘了把空调关了",
                "title_pinyin": "Bié wàng le bǎ kōngtiáo guān le",
                "title_vi": "Đừng quên tắt điều hòa",
                "grammar_focus": "Câu chữ 把 cơ bản & Phó từ chỉ số lượng ước lượng 左右",
                "category": "Câu chữ 把",
                "difficulty": 3,
                "estimated_minutes": 30,
                "is_published": True,
                "objectives": [
                    "Nắm vững cấu trúc câu chữ 把 để diễn đạt hành động tác động lên sự vật.",
                    "Phân biệt vị trí đặt 别 / 没 / 想 trước chữ 把.",
                    "Viết và dùng thành thạo bộ từ vựng sinh hoạt hằng ngày.",
                ],
                "cultural_note": "Trong giao tiếp đời sống Trung Quốc, người bản xứ rất hay dùng câu chữ 把 khi nhờ vả hoặc nhắc nhở ngắn gọn (VD: 把门关上, 把灯打开) để câu nói tự nhiên và rõ trọng tâm.",
                "words": [
                    {
                        "hanzi": "空调",
                        "pinyin": "kōngtiáo",
                        "meaning_vi": "máy điều hòa",
                        "pos": "Danh từ",
                        "components": "空 (穴 + 工) • 调 (讠 + 周)",
                        "usage_note": "Thường đi cùng động từ 开 (bật) và 关 (tắt).",
                        "example_zh": "出去前别忘了把空调关了。",
                        "example_pinyin": "Chūqù qián bié wàng le bǎ kōngtiáo guān le.",
                        "example_vi": "Trước khi ra ngoài đừng quên tắt điều hòa nhé.",
                        "writing_tip": "Chữ 空 viết bộ Huyệt (穴) bên trên, bộ Công (工) bên dưới.",
                    }
                ],
                "grammar_points": [
                    {
                        "title": "Câu chữ 把 cơ bản",
                        "pattern": "Chủ ngữ + 把 + Tân ngữ xác định + Động từ + Thành phần khác (了 / 完 / 上 / 给...)",
                        "explanation": "Nhấn mạnh việc chủ ngữ tác động khiến tân ngữ thay đổi vị trí, trạng thái hoặc kết quả.",
                        "examples": [
                            {
                                "zh": "请把窗户关上。",
                                "pinyin": "Qǐng bǎ chuānghu guānshang.",
                                "vi": "Vui lòng đóng cửa sổ lại.",
                            },
                            {
                                "zh": "我已经把作业写完了。",
                                "pinyin": "Wǒ yǐjīng bǎ zuòyè xiě wán le.",
                                "vi": "Tôi đã viết xong bài tập rồi.",
                            },
                        ],
                        "common_mistakes": "Sai: 我把空调没关。 → Đúng: 我没把空调关了。(Phó từ phủ định luôn đứng TRƯỚC 把).",
                        "note": "Động từ trong câu chữ 把 không được đứng trơ trọi một mình, cần kèm 了, bổ ngữ hoặc lặp lại.",
                    }
                ],
                "dialogue_sections": [
                    {
                        "title": "Bài khóa 1",
                        "context": "Trong phòng học chuẩn bị ra về",
                        "lines": [
                            {
                                "speaker": "小明",
                                "line_zh": "我先走了，你别忘了把空调关了。",
                                "line_pinyin": "Wǒ xiān zǒu le, nǐ bié wàng le bǎ kōngtiáo guān le.",
                                "line_vi": "Mình về trước nhé, cậu đừng quên tắt điều hòa đấy.",
                            },
                            {
                                "speaker": "小丽",
                                "line_zh": "好的，我知道了，一会儿我就把灯和空调都关了。",
                                "line_pinyin": "Hǎo de, wǒ zhīdào le, yíhuìr wǒ jiù bǎ dēng hé kōngtiáo dōu guān le.",
                                "line_vi": "Được rồi, mình biết rồi, lát nữa mình sẽ tắt cả đèn lẫn điều hòa.",
                            },
                        ],
                    }
                ],
            }
        ],
    }
    return Response(
        json.dumps(sample, ensure_ascii=False, indent=2),
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=mau_nhap_bai_hoc_capyhsk_v6.json"},
    )


@manage_bp.route("/export")
@login_required
@admin_required
def export_data():
    body = json.dumps(StudyService.export_data(current_user), ensure_ascii=False, indent=2)
    return Response(
        body,
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=capyhsk_backup.json"},
    )


@manage_bp.route("/purge-empty-lessons", methods=["POST"])
@login_required
@admin_required
def purge_empty_lessons():
    counts = StudyService.get_lesson_word_counts()
    removed = 0
    for ls in Lesson.query.all():
        if counts.get(ls.id, 0) == 0:
            db.session.delete(ls)
            removed += 1
    db.session.commit()
    flash(f"Đã dọn sạch {removed} bài học trống.", "info")
    return redirect(url_for("manage.index"))
