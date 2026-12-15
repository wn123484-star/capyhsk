import csv
import io
import json
from datetime import datetime, date, timedelta, timezone
from sqlalchemy import func, or_
from app.extensions import db
from app.models.user import User
from app.models.curriculum import (
    Course,
    Lesson,
    VocabWord,
    GrammarPoint,
    DialogueLine,
    UserWordProgress,
    DailyActivity,
)


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class StudyService:
    @staticmethod
    def is_admin(user: User | None) -> bool:
        return bool(user and getattr(user, "is_authenticated", False) and user.is_admin)

    @staticmethod
    def can_access_lesson(user: User | None, lesson: Lesson) -> bool:
        if StudyService.is_admin(user):
            return True
        if not lesson.is_published:
            return False
        if lesson.course and not lesson.course.is_published:
            return False
        return True

    @staticmethod
    def can_access_word(user: User | None, word: VocabWord) -> bool:
        if StudyService.is_admin(user):
            return True
        if word.lesson and not StudyService.can_access_lesson(user, word.lesson):
            return False
        if not word.is_custom:
            return True
        return bool(user and getattr(user, "is_authenticated", False) and word.owner_user_id == user.id)

    @staticmethod
    def get_visible_lessons(user: User | None, course_id: int | None = None) -> list[Lesson]:
        q = Lesson.query
        if course_id:
            q = q.filter_by(course_id=course_id)
        lessons = q.order_by(Lesson.course_id.asc(), Lesson.lesson_number.asc()).all()
        if StudyService.is_admin(user):
            return lessons
        return [ls for ls in lessons if StudyService.can_access_lesson(user, ls)]

    @staticmethod
    def get_visible_words(
        user_id: int | None,
        lesson_id: int | None = None,
        scope: str = "all",
        include_hidden: bool = False,
    ) -> list[VocabWord]:
        query = VocabWord.query.join(Lesson, VocabWord.lesson_id == Lesson.id).outerjoin(Course, Lesson.course_id == Course.id)
        if lesson_id:
            query = query.filter(VocabWord.lesson_id == lesson_id)
        if not include_hidden:
            query = query.filter(Lesson.is_published.is_(True), or_(Lesson.course_id.is_(None), Course.is_published.is_(True)))
        if user_id:
            query = query.filter(or_(VocabWord.is_custom.is_(False), VocabWord.owner_user_id == user_id))
        else:
            query = query.filter(VocabWord.is_custom.is_(False))

        words = query.order_by(VocabWord.lesson_id.asc(), VocabWord.id.asc()).all()
        if not user_id or scope == "all":
            return words

        rows = UserWordProgress.query.filter_by(user_id=user_id).all()
        pmap = {r.word_id: r for r in rows}
        now_naive = _utc_now_naive()

        if scope == "bookmarked":
            return [w for w in words if pmap.get(w.id) and pmap[w.id].is_bookmarked]
        if scope == "mastered":
            return [w for w in words if pmap.get(w.id) and pmap[w.id].status == "mastered"]
        if scope == "due":
            result = []
            for w in words:
                p = pmap.get(w.id)
                if not p or p.next_review_at is None:
                    result.append(w)
                else:
                    nr = p.next_review_at.replace(tzinfo=None) if p.next_review_at.tzinfo else p.next_review_at
                    if nr <= now_naive:
                        result.append(w)
            return result
        return words

    @staticmethod
    def get_dashboard_stats(user: User | None, course_id: int | None = None) -> dict:
        is_adm = StudyService.is_admin(user)
        course_q = Course.query if is_adm else Course.query.filter_by(is_published=True)
        courses = course_q.order_by(Course.sort_order.asc(), Course.id.asc()).all()

        lessons = StudyService.get_visible_lessons(user, course_id=course_id)
        user_id = user.id if (user and getattr(user, "is_authenticated", False)) else None
        words = StudyService.get_visible_words(user_id, include_hidden=is_adm)
        lesson_ids = {ls.id for ls in lessons}
        scoped_words = [w for w in words if w.lesson_id in lesson_ids] if course_id else words
        total_words = len(scoped_words)

        progress_map: dict[int, UserWordProgress] = {}
        if user_id:
            rows = UserWordProgress.query.filter_by(user_id=user_id).all()
            progress_map = {r.word_id: r for r in rows}

        now_naive = _utc_now_naive()
        mastered_count = 0
        learning_count = 0
        due_count = 0
        bookmarked_count = 0
        words_by_lesson: dict[int, list[VocabWord]] = {}

        for w in scoped_words:
            words_by_lesson.setdefault(w.lesson_id, []).append(w)
            p = progress_map.get(w.id)
            if p:
                if p.status == "mastered":
                    mastered_count += 1
                elif p.status == "learning":
                    learning_count += 1
                if p.is_bookmarked:
                    bookmarked_count += 1
                if p.next_review_at is None:
                    due_count += 1
                else:
                    nr = p.next_review_at.replace(tzinfo=None) if p.next_review_at.tzinfo else p.next_review_at
                    if nr <= now_naive:
                        due_count += 1
            else:
                due_count += 1

        percent = round((mastered_count / total_words) * 100) if total_words > 0 else 0
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        active_dates: set[date] = set()
        today_practiced = 0
        if user_id:
            acts = DailyActivity.query.filter(DailyActivity.user_id == user_id, DailyActivity.study_date >= monday).all()
            for a in acts:
                if (a.words_practiced or 0) > 0 or (a.writing_sessions or 0) > 0:
                    active_dates.add(a.study_date)
                if a.study_date == today:
                    today_practiced = a.words_practiced or 0

        week_days = [
            {"label": lbl, "is_today": (monday + timedelta(days=i)) == today, "done": (monday + timedelta(days=i)) in active_dates}
            for i, lbl in enumerate(["T2", "T3", "T4", "T5", "T6", "T7", "CN"])
        ]

        lesson_cards = []
        grouped_lessons: dict[str, list[dict]] = {}
        categories_seen: list[str] = []
        for ls in lessons:
            ls_words = words_by_lesson.get(ls.id, [])
            ls_mastered = sum(1 for w in ls_words if progress_map.get(w.id) and progress_map[w.id].status == "mastered")
            card = {
                "lesson": ls,
                "word_count": len(ls_words),
                "mastered_count": ls_mastered,
                "progress_pct": round((ls_mastered / len(ls_words)) * 100) if ls_words else 0,
            }
            lesson_cards.append(card)
            group_label = ls.course.title if ls.course else (ls.category or "Chưa phân loại")
            if group_label not in grouped_lessons:
                grouped_lessons[group_label] = []
                categories_seen.append(group_label)
            grouped_lessons[group_label].append(card)

        daily_goal = user.daily_goal if (user_id and user.daily_goal) else 15
        return {
            "courses": courses,
            "total_words": total_words,
            "mastered_count": mastered_count,
            "learning_count": learning_count,
            "due_count": due_count,
            "bookmarked_count": bookmarked_count,
            "percent": percent,
            "today_practiced": today_practiced,
            "daily_goal": daily_goal,
            "goal_pct": min(100, round((today_practiced / daily_goal) * 100)) if daily_goal > 0 else 0,
            "week_days": week_days,
            "lesson_cards": lesson_cards,
            "grouped_lessons": grouped_lessons,
            "categories": ["Tất cả"] + categories_seen,
            "progress_map": progress_map,
        }

    @staticmethod
    def record_word_practice(user: User, word_id: int, mode: str, score: int = 100, quality: int | None = None) -> dict:
        word = db.session.get(VocabWord, word_id)
        if not word or not StudyService.can_access_word(user, word):
            return {"ok": False, "error": "Không tìm thấy từ vựng hoặc không có quyền truy cập."}

        prog = UserWordProgress.query.filter_by(user_id=user.id, word_id=word_id).first()
        if not prog:
            prog = UserWordProgress(user_id=user.id, word_id=word_id, status="learning")
            db.session.add(prog)

        clean_score = min(100, max(0, int(score)))
        if quality is None:
            quality = 4 if clean_score >= 92 else (3 if clean_score >= 78 else (2 if clean_score >= 60 else 1))
        else:
            quality = min(4, max(1, int(quality)))

        prog.practice_count = (prog.practice_count or 0) + 1
        prog.write_accuracy = max(prog.write_accuracy or 0, clean_score)
        now = _utc_now_naive()
        prog.last_practiced_at = now

        ef = float(prog.ease_factor or 2.5)
        if quality == 1:
            prog.mastery_level = max(0, (prog.mastery_level or 0) - 1)
            prog.wrong_count = (prog.wrong_count or 0) + 1
            prog.interval_days = 0
            prog.next_review_at = now + timedelta(minutes=15)
            prog.status = "learning"
        else:
            prog.mastery_level = min(5, (prog.mastery_level or 0) + (1 if quality >= 3 else 0))
            if (prog.interval_days or 0) == 0:
                prog.interval_days = 1 if quality <= 3 else 3
            elif prog.interval_days == 1:
                prog.interval_days = 3 if quality == 2 else 6
            else:
                mult = 1.2 if quality == 2 else (ef if quality == 3 else ef * 1.25)
                prog.interval_days = max(1, round(prog.interval_days * mult))
            ef = max(1.3, ef + (0.1 - (4 - quality) * 0.14))
            prog.ease_factor = round(ef, 2)
            prog.next_review_at = now + timedelta(days=prog.interval_days)
            prog.status = "mastered" if prog.mastery_level >= 2 or (clean_score >= 90 and prog.practice_count >= 2) else "learning"

        coins_delta = 1 if quality == 1 else (5 if mode == "write" else (4 if mode == "game" else 3))
        xp_delta = 4 if quality == 1 else (15 if mode == "write" else (12 if mode == "game" else 10))
        user.coins = (user.coins or 0) + coins_delta
        user.xp = (user.xp or 0) + xp_delta
        user.touch_streak()

        today = date.today()
        act = DailyActivity.query.filter_by(user_id=user.id, study_date=today).first()
        if not act:
            act = DailyActivity(user_id=user.id, study_date=today)
            db.session.add(act)
        act.words_practiced = (act.words_practiced or 0) + 1
        if mode == "write":
            act.writing_sessions = (act.writing_sessions or 0) + 1
        if quality >= 3:
            act.correct_answers = (act.correct_answers or 0) + 1
        act.coins_earned = (act.coins_earned or 0) + coins_delta
        act.xp_earned = (act.xp_earned or 0) + xp_delta

        db.session.commit()
        goal = user.daily_goal or 15
        return {
            "ok": True,
            "status": prog.status,
            "mastery_level": prog.mastery_level,
            "next_interval_days": prog.interval_days,
            "coins": user.coins,
            "xp": user.xp,
            "level": user.level,
            "level_progress": user.level_progress,
            "streak": user.streak_days,
            "today_practiced": act.words_practiced,
            "daily_goal": goal,
            "goal_pct": min(100, round((act.words_practiced / goal) * 100)),
            "coins_delta": coins_delta,
            "xp_delta": xp_delta,
        }

    @staticmethod
    def toggle_bookmark(user: User, word_id: int) -> dict:
        word = db.session.get(VocabWord, word_id)
        if not word or not StudyService.can_access_word(user, word):
            return {"ok": False, "error": "Không tìm thấy từ vựng."}
        prog = UserWordProgress.query.filter_by(user_id=user.id, word_id=word_id).first()
        if not prog:
            prog = UserWordProgress(user_id=user.id, word_id=word_id, status="new", is_bookmarked=True)
            db.session.add(prog)
        else:
            prog.is_bookmarked = not bool(prog.is_bookmarked)
        db.session.commit()
        return {"ok": True, "is_bookmarked": prog.is_bookmarked}

    @staticmethod
    def get_lesson_word_counts() -> dict[int, int]:
        rows = db.session.query(VocabWord.lesson_id, func.count(VocabWord.id)).group_by(VocabWord.lesson_id).all()
        return {int(lid): int(cnt) for lid, cnt in rows}

    @staticmethod
    def get_analytics(user: User | None) -> dict:
        today = date.today()
        days = [today - timedelta(days=i) for i in range(6, -1, -1)]
        day_map = {d: {"label": d.strftime("%d/%m"), "words": 0, "writes": 0, "xp": 0} for d in days}

        is_adm = StudyService.is_admin(user)
        user_id = user.id if (user and getattr(user, "is_authenticated", False)) else None
        visible_words = StudyService.get_visible_words(user_id, include_hidden=is_adm)
        visible_ids = {w.id for w in visible_words}
        hard_words = []
        mastery_dist = [0, 0, 0, 0, 0, 0]

        if user_id:
            acts = DailyActivity.query.filter(DailyActivity.user_id == user_id, DailyActivity.study_date >= days[0]).all()
            for a in acts:
                if a.study_date in day_map:
                    day_map[a.study_date]["words"] = a.words_practiced or 0
                    day_map[a.study_date]["writes"] = a.writing_sessions or 0
                    day_map[a.study_date]["xp"] = a.xp_earned or 0

            progs = UserWordProgress.query.filter_by(user_id=user_id).all()
            tracked_nonzero = 0
            for p in progs:
                if p.word_id not in visible_ids:
                    continue
                lvl = min(5, max(0, int(p.mastery_level or 0)))
                if lvl > 0:
                    mastery_dist[lvl] += 1
                    tracked_nonzero += 1
            mastery_dist[0] = max(0, len(visible_ids) - tracked_nonzero)

            hard_progs = sorted(
                [p for p in progs if p.word_id in visible_ids and ((p.wrong_count or 0) > 0 or p.is_bookmarked)],
                key=lambda x: ((x.wrong_count or 0), 1 if x.is_bookmarked else 0),
                reverse=True,
            )[:12]
            for hp in hard_progs:
                if hp.word:
                    hard_words.append({"word": hp.word, "progress": hp})
        else:
            mastery_dist[0] = len(visible_ids)

        chart_rows = list(day_map.values())
        max_words = max([r["words"] for r in chart_rows] + [1])
        for r in chart_rows:
            r["height_pct"] = round((r["words"] / max_words) * 100)

        return {"chart_rows": chart_rows, "hard_words": hard_words, "mastery_dist": mastery_dist}

    @staticmethod
    def bulk_import_data(user: User, raw_text: str, fmt: str = "json", default_course_id: int | None = None) -> tuple[bool, str]:
        text_data = (raw_text or "").strip()
        if not text_data:
            return False, "Nội dung nhập đang trống."

        created_courses = 0
        created_lessons = 0
        created_words = 0
        created_grammar = 0
        created_dialogues = 0

        def _get_or_create_course(item: dict) -> int | None:
            nonlocal created_courses
            code = str(item.get("course_code") or "").strip().upper()
            if not code:
                return default_course_id
            course = Course.query.filter_by(code=code).first()
            if not course:
                course = Course(
                    code=code,
                    title=str(item.get("course_title") or code).strip(),
                    language=str(item.get("language") or "Tiếng Trung").strip(),
                    level_label=str(item.get("level_label") or "Chuẩn").strip(),
                    is_published=True,
                )
                db.session.add(course)
                db.session.flush()
                created_courses += 1
            return course.id

        def _get_or_create_lesson(item: dict) -> Lesson:
            nonlocal created_lessons
            cid = _get_or_create_course(item)
            lnum = int(item.get("lesson_number") or 1)
            ls = Lesson.query.filter_by(course_id=cid, lesson_number=lnum).first()
            if not ls:
                ls = Lesson(
                    course_id=cid,
                    lesson_number=lnum,
                    title_zh=str(item.get("title_zh") or f"第{lnum}课").strip(),
                    title_pinyin=str(item.get("title_pinyin") or "").strip(),
                    title_vi=str(item.get("title_vi") or f"Bài {lnum}").strip(),
                    grammar_focus=str(item.get("grammar_focus") or "").strip(),
                    category=str(item.get("category") or "Lộ trình chính").strip(),
                    difficulty=min(5, max(1, int(item.get("difficulty") or 3))),
                    description=str(item.get("description") or "").strip(),
                    is_published=bool(item.get("is_published", True)),
                    owner_user_id=user.id,
                )
                db.session.add(ls)
                db.session.flush()
                created_lessons += 1
            return ls

        def _add_word_if_missing(ls: Lesson, w: dict) -> None:
            nonlocal created_words
            hanzi = str(w.get("hanzi") or "").strip()
            pinyin = str(w.get("pinyin") or "").strip()
            meaning = str(w.get("meaning_vi") or "").strip()
            if not hanzi or not meaning:
                return
            if VocabWord.query.filter_by(lesson_id=ls.id, hanzi=hanzi).first():
                return
            db.session.add(
                VocabWord(
                    lesson_id=ls.id,
                    hanzi=hanzi,
                    pinyin=pinyin or hanzi,
                    meaning_vi=meaning,
                    pos=str(w.get("pos") or "Từ vựng").strip(),
                    example_zh=str(w.get("example_zh") or "").strip(),
                    example_pinyin=str(w.get("example_pinyin") or "").strip(),
                    example_vi=str(w.get("example_vi") or "").strip(),
                    writing_tip=str(w.get("writing_tip") or "").strip(),
                    is_custom=False,
                    owner_user_id=user.id,
                )
            )
            created_words += 1

        def _add_grammar(ls: Lesson, idx: int, g: dict) -> None:
            nonlocal created_grammar
            title = str(g.get("title") or "").strip()
            if not title:
                return
            if GrammarPoint.query.filter_by(lesson_id=ls.id, title=title).first():
                return
            db.session.add(
                GrammarPoint(
                    lesson_id=ls.id,
                    sort_order=int(g.get("sort_order") or idx),
                    title=title,
                    pattern=str(g.get("pattern") or "").strip(),
                    explanation=str(g.get("explanation") or "").strip(),
                    example_zh=str(g.get("example_zh") or "").strip(),
                    example_pinyin=str(g.get("example_pinyin") or "").strip(),
                    example_vi=str(g.get("example_vi") or "").strip(),
                    note=str(g.get("note") or "").strip(),
                )
            )
            created_grammar += 1

        def _add_dialogue(ls: Lesson, idx: int, d: dict) -> None:
            nonlocal created_dialogues
            line_zh = str(d.get("line_zh") or "").strip()
            if not line_zh:
                return
            db.session.add(
                DialogueLine(
                    lesson_id=ls.id,
                    sort_order=int(d.get("sort_order") or idx),
                    speaker=str(d.get("speaker") or "").strip(),
                    line_zh=line_zh,
                    line_pinyin=str(d.get("line_pinyin") or "").strip(),
                    line_vi=str(d.get("line_vi") or "").strip(),
                )
            )
            created_dialogues += 1

        try:
            if fmt == "json":
                payload = json.loads(text_data)
                if isinstance(payload, dict) and "lessons" in payload:
                    payload = payload["lessons"]
                if not isinstance(payload, list):
                    return False, "JSON phải là danh sách bài học hoặc từ vựng."
                for entry in payload:
                    if not isinstance(entry, dict):
                        continue
                    if any(k in entry for k in ("words", "grammar_points", "dialogues")):
                        ls = _get_or_create_lesson(entry)
                        for w in entry.get("words") or []:
                            if isinstance(w, dict):
                                _add_word_if_missing(ls, w)
                        for idx, g in enumerate(entry.get("grammar_points") or [], start=1):
                            if isinstance(g, dict):
                                _add_grammar(ls, idx, g)
                        for idx, d in enumerate(entry.get("dialogues") or [], start=1):
                            if isinstance(d, dict):
                                _add_dialogue(ls, idx, d)
                    elif "hanzi" in entry:
                        ls = _get_or_create_lesson(entry)
                        _add_word_if_missing(ls, entry)
            else:
                for row in csv.DictReader(io.StringIO(text_data)):
                    ls = _get_or_create_lesson(row)
                    _add_word_if_missing(ls, row)

            db.session.commit()
            return (
                True,
                f"Nhập dữ liệu thành công: +{created_courses} khóa, +{created_lessons} bài, +{created_words} từ, +{created_grammar} ngữ pháp, +{created_dialogues} câu hội thoại.",
            )
        except Exception as exc:
            db.session.rollback()
            return False, f"Lỗi định dạng ({fmt.upper()}): {exc}"

    @staticmethod
    def export_data(user: User) -> dict:
        lessons = Lesson.query.order_by(Lesson.course_id.asc(), Lesson.lesson_number.asc()).all()
        out = []
        for ls in lessons:
            words = StudyService.get_visible_words(user.id, lesson_id=ls.id, include_hidden=True)
            grammars = ls.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
            dialogues = ls.dialogue_lines.order_by(DialogueLine.sort_order.asc(), DialogueLine.id.asc()).all()
            out.append(
                {
                    "course_code": ls.course.code if ls.course else "",
                    "course_title": ls.course.title if ls.course else "",
                    "lesson_number": ls.lesson_number,
                    "title_zh": ls.title_zh,
                    "title_pinyin": ls.title_pinyin,
                    "title_vi": ls.title_vi,
                    "grammar_focus": ls.grammar_focus,
                    "category": ls.category,
                    "difficulty": ls.difficulty,
                    "is_published": ls.is_published,
                    "description": ls.description or "",
                    "words": [
                        {
                            "hanzi": w.hanzi,
                            "pinyin": w.pinyin,
                            "meaning_vi": w.meaning_vi,
                            "pos": w.pos,
                            "example_zh": w.example_zh,
                            "example_pinyin": w.example_pinyin,
                            "example_vi": w.example_vi,
                            "writing_tip": w.writing_tip or "",
                        }
                        for w in words
                    ],
                    "grammar_points": [
                        {
                            "sort_order": g.sort_order,
                            "title": g.title,
                            "pattern": g.pattern,
                            "explanation": g.explanation,
                            "example_zh": g.example_zh,
                            "example_pinyin": g.example_pinyin,
                            "example_vi": g.example_vi,
                            "note": g.note,
                        }
                        for g in grammars
                    ],
                    "dialogues": [
                        {
                            "sort_order": d.sort_order,
                            "speaker": d.speaker,
                            "line_zh": d.line_zh,
                            "line_pinyin": d.line_pinyin,
                            "line_vi": d.line_vi,
                        }
                        for d in dialogues
                    ],
                }
            )
        return {"exported_at": _utc_now_naive().isoformat(), "lessons": out}
