import json
from flask import Blueprint, render_template, request, redirect, url_for, flash, Response
from flask_login import login_required, current_user
from app.extensions import db
from app.models.curriculum import Course, Lesson, VocabWord, GrammarPoint, DialogueLine, LessonMaterial
from app.services.study_service import StudyService
from app.utils.decorators import admin_required
from app.utils.uploads import save_uploaded_file

manage_bp = Blueprint("manage", __name__, url_prefix="/manage")


@manage_bp.route("/")
@login_required
@admin_required
def index():
    courses = Course.query.order_by(Course.sort_order.asc(), Course.id.asc()).all()
    lessons = Lesson.query.order_by(Lesson.course_id.asc(), Lesson.lesson_number.asc()).all()
    word_counts = StudyService.get_lesson_word_counts()
    return render_template(
        "manage.html",
        courses=courses,
        lessons=lessons,
        word_counts=word_counts,
        words_count=sum(word_counts.values()),
        empty_lessons_count=sum(1 for ls in lessons if word_counts.get(ls.id, 0) == 0),
    )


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
    flash(f"Khóa học '{course.title}' đã chuyển sang trạng thái {'Công khai' if course.is_published else 'Đang ẩn (Nháp)'}.", "info")
    return redirect(url_for("manage.index"))


@manage_bp.route("/courses/<int:course_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_course(course_id: int):
    course = db.get_or_404(Course, course_id)
    title = course.title
    db.session.delete(course)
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
        is_published=request.form.get("is_published") == "on",
        owner_user_id=current_user.id,
    )
    db.session.add(ls)
    db.session.commit()
    flash(f"Đã tạo Bài {lesson_number}: {title_vi}. Bạn có thể bấm 'Soạn nội dung' để thêm ngữ pháp, hội thoại và từ vựng.", "success")
    return redirect(url_for("manage.index"))


@manage_bp.route("/lessons/<int:lesson_id>/toggle-publish", methods=["POST"])
@login_required
@admin_required
def toggle_lesson_publish(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    ls.is_published = not bool(ls.is_published)
    db.session.commit()
    flash(f"Bài {ls.lesson_number} đã chuyển sang {'Công khai' if ls.is_published else 'Đang ẩn (Nháp)'}.", "info")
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
    db.session.commit()
    flash(f"Đã cập nhật thông tin Bài {ls.lesson_number}.", "success")
    return redirect(request.referrer or url_for("manage.index"))


@manage_bp.route("/lessons/<int:lesson_id>/content")
@login_required
@admin_required
def lesson_builder(lesson_id: int):
    lesson = db.get_or_404(Lesson, lesson_id)
    words = VocabWord.query.filter_by(lesson_id=lesson.id).order_by(VocabWord.id.asc()).all()
    grammars = lesson.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
    dialogues = lesson.dialogue_lines.order_by(DialogueLine.sort_order.asc(), DialogueLine.id.asc()).all()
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
    db.session.add(
        GrammarPoint(
            lesson_id=lesson.id,
            sort_order=request.form.get("sort_order", type=int) or (lesson.grammar_points.count() + 1),
            title=title,
            pattern=(request.form.get("pattern") or "").strip(),
            explanation=(request.form.get("explanation") or "").strip(),
            example_zh=(request.form.get("example_zh") or "").strip(),
            example_pinyin=(request.form.get("example_pinyin") or "").strip(),
            example_vi=(request.form.get("example_vi") or "").strip(),
            note=(request.form.get("note") or "").strip(),
        )
    )
    db.session.commit()
    flash("Đã thêm điểm ngữ pháp mới.", "success")
    return redirect(url_for("manage.lesson_builder", lesson_id=lesson.id))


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
    db.session.delete(mat)
    db.session.commit()
    flash("Đã gỡ tài liệu khỏi bài học.", "info")
    return redirect(url_for("manage.lesson_builder", lesson_id=lid))


@manage_bp.route("/lessons/<int:lesson_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_lesson(lesson_id: int):
    ls = db.get_or_404(Lesson, lesson_id)
    num = ls.lesson_number
    db.session.delete(ls)
    db.session.commit()
    flash(f"Đã xóa Bài {num}.", "info")
    return redirect(url_for("manage.index"))


@manage_bp.route("/import", methods=["POST"])
@login_required
@admin_required
def import_data():
    fmt = request.form.get("format", "json")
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
    )
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("manage.index"))


@manage_bp.route("/sample-json")
@login_required
@admin_required
def download_sample_json():
    sample = {
        "lessons": [
            {
                "course_code": "HSK3-P2",
                "course_title": "Giáo trình chuẩn HSK 3 • Tập 2",
                "lesson_number": 11,
                "title_zh": "别忘了把空调关了",
                "title_pinyin": "Bié wàng le bǎ kōngtiáo guān le",
                "title_vi": "Đừng quên tắt điều hòa",
                "grammar_focus": "Câu chữ 把 cơ bản",
                "category": "Câu chữ 把",
                "difficulty": 3,
                "is_published": True,
                "words": [
                    {
                        "hanzi": "空调",
                        "pinyin": "kōngtiáo",
                        "meaning_vi": "máy điều hòa",
                        "pos": "Danh từ",
                        "example_zh": "别忘了把空调关了。",
                        "example_pinyin": "Bié wàng le bǎ kōngtiáo guān le.",
                        "example_vi": "Đừng quên tắt điều hòa nhé.",
                        "writing_tip": "Chữ 空 gồm bộ Huyệt (穴) và Công (工).",
                    }
                ],
                "grammar_points": [
                    {
                        "title": "Câu chữ 把 cơ bản",
                        "pattern": "Chủ ngữ + 把 + Tân ngữ + Động từ + Thành phần khác",
                        "explanation": "Dùng để nhấn mạnh sự tác động làm thay đổi vị trí hoặc trạng thái của sự vật.",
                        "example_zh": "请把窗户关上。",
                        "example_pinyin": "Qǐng bǎ chuānghu guānshang.",
                        "example_vi": "Vui lòng đóng cửa sổ lại.",
                        "note": "Phó từ phủ định 别 hoặc 没 đặt trước chữ 把.",
                    }
                ],
                "dialogues": [
                    {
                        "speaker": "小明",
                        "line_zh": "我们走吧，别忘了把空调关了。",
                        "line_pinyin": "Wǒmen zǒu ba, bié wàng le bǎ kōngtiáo guān le.",
                        "line_vi": "Chúng ta đi thôi, đừng quên tắt điều hòa nhé.",
                    }
                ],
            }
        ]
    }
    return Response(
        json.dumps(sample, ensure_ascii=False, indent=2),
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=mau_nhap_bai_hoc_capyhsk.json"},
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
