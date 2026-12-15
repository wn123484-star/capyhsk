import calendar
import csv
import io
import json
import random
from datetime import date, timedelta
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
from app.models.community import PracticeLog, ExamAttempt
from app.utils.time_utils import utc_now_naive, vn_today


def _parse_bool_flag(raw, default: bool = True) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        low = raw.strip().lower()
        if not low:
            return default
        return low in ("1", "true", "yes", "on")
    return bool(raw)


def _normalize_objectives(raw) -> str:
    if isinstance(raw, list):
        cleaned = [str(x).strip() for x in raw if str(x).strip()]
        return json.dumps(cleaned, ensure_ascii=False) if cleaned else ""
    return str(raw or "").strip()


def _normalize_grammar_examples(g: dict) -> tuple[str, str, str, str]:
    examples = []
    raw_list = g.get("examples")
    if isinstance(raw_list, list):
        for ex in raw_list:
            if isinstance(ex, dict) and (ex.get("zh") or ex.get("example_zh")):
                examples.append(
                    {
                        "zh": str(ex.get("zh") or ex.get("example_zh") or "").strip(),
                        "pinyin": str(ex.get("pinyin") or ex.get("example_pinyin") or "").strip(),
                        "vi": str(ex.get("vi") or ex.get("example_vi") or "").strip(),
                    }
                )
    ex_zh = str(g.get("example_zh") or "").strip()
    ex_py = str(g.get("example_pinyin") or "").strip()
    ex_vi = str(g.get("example_vi") or "").strip()
    if not examples and ex_zh:
        examples.append({"zh": ex_zh, "pinyin": ex_py, "vi": ex_vi})
    if examples and not ex_zh:
        ex_zh = examples[0]["zh"]
        ex_py = examples[0]["pinyin"]
        ex_vi = examples[0]["vi"]
    return ex_zh, ex_py, ex_vi, (json.dumps(examples, ensure_ascii=False) if examples else "")


def _flatten_dialogues(entry: dict) -> list[dict]:
    lines: list[dict] = []
    sections = entry.get("dialogue_sections")
    if isinstance(sections, list):
        for s_idx, sec in enumerate(sections, start=1):
            if not isinstance(sec, dict):
                continue
            sec_title = str(sec.get("title") or sec.get("section_title") or f"Bài khóa {s_idx}").strip()
            sec_ctx = str(sec.get("context") or sec.get("context_note") or "").strip()
            for l_idx, line in enumerate(sec.get("lines") or [], start=1):
                if not isinstance(line, dict):
                    continue
                zh = str(line.get("line_zh") or line.get("zh") or "").strip()
                if not zh:
                    continue
                lines.append(
                    {
                        "section_title": sec_title,
                        "context_note": str(line.get("context_note") or sec_ctx).strip(),
                        "sort_order": int(line.get("sort_order") or l_idx),
                        "speaker": str(line.get("speaker") or "").strip(),
                        "line_zh": zh,
                        "line_pinyin": str(line.get("line_pinyin") or line.get("pinyin") or "").strip(),
                        "line_vi": str(line.get("line_vi") or line.get("vi") or "").strip(),
                    }
                )
    raw_dialogues = entry.get("dialogues")
    if isinstance(raw_dialogues, list):
        for idx, d in enumerate(raw_dialogues, start=1):
            if not isinstance(d, dict):
                continue
            zh = str(d.get("line_zh") or d.get("zh") or "").strip()
            if not zh:
                continue
            lines.append(
                {
                    "section_title": str(d.get("section_title") or "Bài khóa 1").strip(),
                    "context_note": str(d.get("context_note") or "").strip(),
                    "sort_order": int(d.get("sort_order") or idx),
                    "speaker": str(d.get("speaker") or "").strip(),
                    "line_zh": zh,
                    "line_pinyin": str(d.get("line_pinyin") or d.get("pinyin") or "").strip(),
                    "line_vi": str(d.get("line_vi") or d.get("vi") or "").strip(),
                }
            )
    return lines


def _apply_srs_step(prog: UserWordProgress, clean_score: int, quality: int, now_utc) -> None:
    prog.practice_count = (prog.practice_count or 0) + 1
    prog.write_accuracy = max(prog.write_accuracy or 0, clean_score)
    prog.last_practiced_at = now_utc

    ef = float(prog.ease_factor or 2.5)
    if quality == 1:
        prog.mastery_level = max(0, (prog.mastery_level or 0) - 1)
        prog.wrong_count = (prog.wrong_count or 0) + 1
        prog.interval_days = 0
        prog.next_review_at = now_utc + timedelta(minutes=15)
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
        prog.next_review_at = now_utc + timedelta(days=prog.interval_days)
        prog.status = "mastered" if prog.mastery_level >= 2 or (clean_score >= 90 and prog.practice_count >= 2) else "learning"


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
    def get_user_progress_map(user_id: int | None) -> dict[int, UserWordProgress]:
        if not user_id:
            return {}
        rows = UserWordProgress.query.filter_by(user_id=user_id).all()
        return {r.word_id: r for r in rows}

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
            query = query.filter(Lesson.is_published.is_(True), or_(Course.id.is_(None), Course.is_published.is_(True)))
        if user_id:
            query = query.filter(or_(VocabWord.is_custom.is_(False), VocabWord.owner_user_id == user_id))
        else:
            query = query.filter(VocabWord.is_custom.is_(False))

        words = query.order_by(VocabWord.lesson_id.asc(), VocabWord.id.asc()).all()
        if not user_id or scope == "all":
            return words

        pmap = StudyService.get_user_progress_map(user_id)
        now_naive = utc_now_naive()

        if scope == "bookmarked":
            return [w for w in words if pmap.get(w.id) and pmap[w.id].is_bookmarked]
        if scope == "mastered":
            return [w for w in words if pmap.get(w.id) and pmap[w.id].status == "mastered"]
        if scope == "unmastered":
            unmastered = [w for w in words if not (pmap.get(w.id) and pmap[w.id].status == "mastered")]
            unmastered.sort(
                key=lambda w: (
                    -(pmap[w.id].wrong_count if w.id in pmap else 0),
                    pmap[w.id].mastery_level if w.id in pmap else -1,
                    w.id,
                )
            )
            return unmastered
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
    def perform_daily_checkin(user: User) -> dict:
        today = vn_today()
        act = DailyActivity.query.filter_by(user_id=user.id, study_date=today).first()
        if act and act.checked_in:
            return {
                "ok": True,
                "already": True,
                "message": "Hôm nay bạn đã điểm danh rồi!",
                "streak": user.active_streak,
                "coins": user.coins,
                "xp": user.xp,
                "level": user.level,
            }

        if not act:
            act = DailyActivity(user_id=user.id, study_date=today)
            db.session.add(act)

        act.checked_in = True
        act.checked_in_at = utc_now_naive()
        user.touch_streak(today)

        coins_delta = 10
        xp_delta = 15
        milestone_bonus = 0
        if user.streak_days > 0 and user.streak_days % 7 == 0:
            milestone_bonus = 30
            coins_delta += milestone_bonus

        user.coins = (user.coins or 0) + coins_delta
        user.xp = (user.xp or 0) + xp_delta
        act.coins_earned = (act.coins_earned or 0) + coins_delta
        act.xp_earned = (act.xp_earned or 0) + xp_delta

        db.session.add(
            PracticeLog(
                user_id=user.id,
                mode="checkin",
                item_label=f"Điểm danh ngày {today.strftime('%d/%m/%Y')} (Chuỗi {user.streak_days} ngày)",
                score=100,
                is_correct=True,
                xp_earned=xp_delta,
                coins_earned=coins_delta,
            )
        )
        db.session.commit()

        return {
            "ok": True,
            "already": False,
            "streak": user.active_streak,
            "coins": user.coins,
            "xp": user.xp,
            "level": user.level,
            "coins_delta": coins_delta,
            "xp_delta": xp_delta,
            "milestone_bonus": milestone_bonus,
        }

    @staticmethod
    def build_sentence_exercises(words: list[VocabWord], grammars: list[GrammarPoint] | None = None) -> dict:
        scramble_items: list[dict] = []
        fill_items: list[dict] = []
        seen_sentences: set[str] = set()
        known_tokens = sorted({w.hanzi.strip() for w in words if w.hanzi and len(w.hanzi.strip()) >= 1}, key=len, reverse=True)

        def _split_chinese_chunks(sentence: str) -> list[str]:
            clean = sentence.strip().rstrip("。！？.!?")
            tokens: list[str] = []
            i = 0
            n = len(clean)
            while i < n:
                ch = clean[i]
                if ch in "，、；：,;: ":
                    i += 1
                    continue
                matched = None
                for kw in known_tokens:
                    if len(kw) >= 2 and clean.startswith(kw, i):
                        matched = kw
                        break
                if matched:
                    tokens.append(matched)
                    i += len(matched)
                else:
                    step = 2 if (i + 2 <= n and clean[i + 1] not in "，、；：,;: ") else 1
                    tokens.append(clean[i : i + step])
                    i += step
            return tokens

        for w in words:
            ex = (w.example_zh or "").strip()
            if not ex or len(ex) < 4:
                continue
            if ex not in seen_sentences:
                chunks = _split_chinese_chunks(ex)
                if 3 <= len(chunks) <= 10:
                    seen_sentences.add(ex)
                    scramble_items.append(
                        {
                            "word_id": w.id,
                            "lesson_number": w.lesson.lesson_number if w.lesson else 0,
                            "sentence_zh": ex,
                            "pinyin": w.example_pinyin or "",
                            "meaning_vi": w.example_vi or w.meaning_vi,
                            "chunks": chunks,
                        }
                    )
            if w.hanzi and w.hanzi in ex:
                fill_items.append(
                    {
                        "word_id": w.id,
                        "lesson_number": w.lesson.lesson_number if w.lesson else 0,
                        "prompt_zh": ex.replace(w.hanzi, " ______ ", 1),
                        "full_zh": ex,
                        "answer_hanzi": w.hanzi,
                        "answer_pinyin": w.pinyin,
                        "meaning_vi": w.meaning_vi,
                        "example_vi": w.example_vi or "",
                    }
                )

        if grammars:
            for g in grammars:
                for ex in g.examples_list:
                    zh = ex.get("zh", "")
                    if not zh or zh in seen_sentences or len(zh) < 4:
                        continue
                    chunks = _split_chinese_chunks(zh)
                    if 3 <= len(chunks) <= 10:
                        seen_sentences.add(zh)
                        scramble_items.append(
                            {
                                "word_id": 0,
                                "lesson_number": g.lesson.lesson_number if g.lesson else 0,
                                "sentence_zh": zh,
                                "pinyin": ex.get("pinyin", ""),
                                "meaning_vi": ex.get("vi", ""),
                                "chunks": chunks,
                            }
                        )

        return {"scramble": scramble_items, "fill": fill_items}

    @staticmethod
    def build_listening_pack(user: User | None, lesson_id: int | None = None, scope: str = "all") -> dict:
        is_adm = StudyService.is_admin(user)
        uid = user.id if (user and getattr(user, "is_authenticated", False)) else None

        visible_lessons = StudyService.get_visible_lessons(user)
        vis_ids = {ls.id for ls in visible_lessons}
        if lesson_id and lesson_id not in vis_ids:
            return {"words": [], "sentences": [], "dialogues": [], "sections": []}

        words = StudyService.get_visible_words(uid, lesson_id=lesson_id, scope=scope, include_hidden=is_adm)
        pmap = StudyService.get_user_progress_map(uid)
        known_tokens = sorted({w.hanzi.strip() for w in words if w.hanzi and len(w.hanzi.strip()) >= 1}, key=len, reverse=True)

        def _chunk_sentence(sentence: str) -> list[str]:
            clean = (sentence or "").strip().rstrip("。！？.!?")
            tokens: list[str] = []
            i = 0
            n = len(clean)
            while i < n:
                ch = clean[i]
                if ch in "，、；：,;: ":
                    i += 1
                    continue
                matched = None
                for kw in known_tokens:
                    if len(kw) >= 2 and clean.startswith(kw, i):
                        matched = kw
                        break
                if matched:
                    tokens.append(matched)
                    i += len(matched)
                else:
                    step = 2 if (i + 2 <= n and clean[i + 1] not in "，、；：,;: ") else 1
                    tokens.append(clean[i : i + step])
                    i += step
            return tokens

        word_items = []
        sentence_items = []
        seen_sent: set[str] = set()

        for w in words:
            lnum = w.lesson.lesson_number if w.lesson else 0
            p = pmap.get(w.id)
            bm = bool(p.is_bookmarked) if p else False
            mlvl = int(p.mastery_level or 0) if p else 0
            wcnt = int(p.wrong_count or 0) if p else 0
            word_items.append(
                {
                    "word_id": w.id,
                    "lesson_id": w.lesson_id,
                    "lesson_number": lnum,
                    "text_zh": w.hanzi,
                    "pinyin": w.pinyin,
                    "meaning_vi": w.meaning_vi,
                    "pos": w.pos,
                    "example_zh": w.example_zh or "",
                    "example_vi": w.example_vi or "",
                    "is_bookmarked": bm,
                    "mastery_level": mlvl,
                    "wrong_count": wcnt,
                    "chunks": list(w.hanzi),
                }
            )
            ex = (w.example_zh or "").strip()
            if ex and len(ex) >= 3 and ex not in seen_sent:
                seen_sent.add(ex)
                sentence_items.append(
                    {
                        "word_id": w.id,
                        "lesson_id": w.lesson_id,
                        "lesson_number": lnum,
                        "text_zh": ex,
                        "pinyin": w.example_pinyin or w.pinyin,
                        "meaning_vi": w.example_vi or w.meaning_vi,
                        "is_bookmarked": bm,
                        "mastery_level": mlvl,
                        "wrong_count": wcnt,
                        "chunks": _chunk_sentence(ex),
                    }
                )

        dl_q = DialogueLine.query
        if lesson_id:
            dl_q = dl_q.filter_by(lesson_id=lesson_id)
        elif vis_ids:
            dl_q = dl_q.filter(DialogueLine.lesson_id.in_(list(vis_ids)))
        else:
            dl_q = dl_q.filter(False)

        raw_dl = dl_q.order_by(DialogueLine.lesson_id.asc(), DialogueLine.id.asc()).all()
        dialogue_items = []
        sections_map: dict[tuple[int, str], dict] = {}
        for d in raw_dl:
            lnum = d.lesson.lesson_number if d.lesson else 0
            sec_title = (d.section_title or "Bài khóa 1").strip()
            item = {
                "word_id": 0,
                "lesson_id": d.lesson_id,
                "lesson_number": lnum,
                "section_title": sec_title,
                "context_note": d.context_note or "",
                "speaker": d.speaker or "",
                "text_zh": d.line_zh,
                "pinyin": d.line_pinyin or "",
                "meaning_vi": d.line_vi or "",
                "is_bookmarked": False,
                "mastery_level": 0,
                "wrong_count": 0,
                "chunks": _chunk_sentence(d.line_zh),
            }
            dialogue_items.append(item)
            key = (d.lesson_id, sec_title)
            if key not in sections_map:
                sections_map[key] = {
                    "lesson_number": lnum,
                    "title": f"Bài {lnum} • {sec_title}",
                    "context": d.context_note or "",
                    "lines": [],
                }
            sections_map[key]["lines"].append(item)

        return {
            "words": word_items,
            "sentences": sentence_items,
            "dialogues": dialogue_items,
            "sections": list(sections_map.values()),
        }

    @staticmethod
    def build_mock_exam(user: User | None, lesson_id: int | None = None, count: int = 12) -> list[dict]:
        is_adm = StudyService.is_admin(user)
        uid = user.id if (user and getattr(user, "is_authenticated", False)) else None
        words = StudyService.get_visible_words(uid, lesson_id=lesson_id, scope="all", include_hidden=is_adm)
        if len(words) < 4:
            return []

        count = min(20, max(6, int(count)))
        listen_n = max(2, count // 3)
        read_n = max(2, count // 3)
        write_n = max(2, count - listen_n - read_n)

        shuffled = list(words)
        random.shuffle(shuffled)
        questions: list[dict] = []

        def _pick_unique_opts(correct_val: str, pool_vals: list[str]) -> list[str]:
            seen = {correct_val}
            uniq = []
            for v in pool_vals:
                if v and v not in seen:
                    seen.add(v)
                    uniq.append(v)
            random.shuffle(uniq)
            opts = [correct_val] + uniq[:3]
            random.shuffle(opts)
            return opts

        for w in shuffled[:listen_n]:
            opts = _pick_unique_opts(w.meaning_vi, [x.meaning_vi for x in words if x.id != w.id])
            questions.append(
                {
                    "section": "Nghe hiểu",
                    "type": "listen",
                    "word_id": w.id,
                    "audio_text": w.example_zh if w.example_zh else w.hanzi,
                    "prompt": f"Nghe phát âm tiếng Trung và chọn nghĩa đúng của từ '{w.hanzi}'",
                    "hanzi_hint": w.hanzi,
                    "pinyin": w.pinyin,
                    "options": opts,
                    "answer": w.meaning_vi,
                }
            )

        read_pool = shuffled[listen_n : listen_n + read_n] or shuffled[:read_n]
        for w in read_pool:
            opts = _pick_unique_opts(w.hanzi, [x.hanzi for x in words if x.id != w.id])
            prompt = f"Chọn chữ Hán đúng nghĩa: “{w.meaning_vi}” ({w.pinyin})"
            if w.example_zh and w.hanzi in w.example_zh:
                prompt = f"Điền từ phù hợp vào câu: {w.example_zh.replace(w.hanzi, '（  ）', 1)} — {w.example_vi or w.meaning_vi}"
            questions.append(
                {
                    "section": "Đọc hiểu",
                    "type": "read",
                    "word_id": w.id,
                    "prompt": prompt,
                    "hanzi_hint": w.hanzi,
                    "pinyin": w.pinyin,
                    "options": opts,
                    "answer": w.hanzi,
                }
            )

        write_pool = shuffled[listen_n + read_n : listen_n + read_n + write_n] or shuffled[:write_n]
        for w in write_pool:
            ctx = w.example_zh.replace(w.hanzi, " ______ ", 1) if (w.example_zh and w.hanzi in w.example_zh) else f"Gõ chữ Hán cho: {w.pinyin}"
            questions.append(
                {
                    "section": "Viết Hán tự",
                    "type": "write",
                    "word_id": w.id,
                    "prompt": ctx,
                    "sub_hint": f"Pinyin: {w.pinyin} • Nghĩa: {w.meaning_vi}",
                    "hanzi_hint": w.hanzi,
                    "pinyin": w.pinyin,
                    "answer": w.hanzi,
                }
            )

        return questions

    @staticmethod
    def save_exam_attempt(
        user: User,
        title: str,
        lesson_id: int | None,
        duration_seconds: int,
        items: list[dict],
    ) -> dict:
        if not isinstance(items, list) or len(items) == 0:
            return {"ok": False, "error": "Bài thi không có câu hỏi."}
        if len(items) > 30:
            items = items[:30]

        valid_lesson_id = None
        if lesson_id:
            ls = db.session.get(Lesson, int(lesson_id))
            if ls and StudyService.can_access_lesson(user, ls):
                valid_lesson_id = ls.id

        correct = 0
        cleaned_details = []
        now_utc = utc_now_naive()
        pmap = StudyService.get_user_progress_map(user.id)

        for it in items:
            if not isinstance(it, dict):
                continue
            try:
                wid = int(it.get("word_id") or 0)
            except (TypeError, ValueError):
                wid = 0
            q_type = str(it.get("type") or "").strip().lower()
            word = db.session.get(VocabWord, wid) if wid > 0 else None
            if not word or not StudyService.can_access_word(user, word):
                continue

            expected = word.meaning_vi.strip() if q_type == "listen" else word.hanzi.strip()
            user_ans = str(it.get("user_answer") or "").strip()
            is_ok = bool(expected) and user_ans == expected
            if is_ok:
                correct += 1

            prog = pmap.get(word.id)
            if not prog:
                prog = UserWordProgress(user_id=user.id, word_id=word.id, status="learning")
                db.session.add(prog)
                pmap[word.id] = prog
            _apply_srs_step(prog, 100 if is_ok else 35, 3 if is_ok else 1, now_utc)

            cleaned_details.append(
                {
                    "section": str(it.get("section") or ("Nghe hiểu" if q_type == "listen" else ("Đọc hiểu" if q_type == "read" else "Viết Hán tự")))[:60],
                    "type": q_type[:20],
                    "word_id": word.id,
                    "prompt": str(it.get("prompt") or word.hanzi)[:260],
                    "hanzi_hint": word.hanzi,
                    "pinyin": word.pinyin,
                    "answer": expected,
                    "user_answer": user_ans[:160],
                    "is_correct": is_ok,
                }
            )

        total = len(cleaned_details)
        if total == 0:
            return {"ok": False, "error": "Không có câu hỏi hợp lệ trong dữ liệu bài thi."}

        score_pct = round((correct / total) * 100)
        attempt = ExamAttempt(
            user_id=user.id,
            lesson_id=valid_lesson_id,
            title=str(title or "Kiểm tra tổng hợp HSK 3")[:200],
            total_questions=total,
            correct_count=correct,
            score_pct=score_pct,
            duration_seconds=min(7200, max(1, int(duration_seconds or 1))),
            details_json=json.dumps(cleaned_details, ensure_ascii=False),
        )
        db.session.add(attempt)

        xp_delta = min(150, max(10, correct * 6))
        coins_delta = min(60, max(5, correct * 2))
        today = vn_today()
        user.xp = (user.xp or 0) + xp_delta
        user.coins = (user.coins or 0) + coins_delta
        user.touch_streak(today)

        act = DailyActivity.query.filter_by(user_id=user.id, study_date=today).first()
        if not act:
            act = DailyActivity(user_id=user.id, study_date=today)
            db.session.add(act)
        act.words_practiced = (act.words_practiced or 0) + total
        act.correct_answers = (act.correct_answers or 0) + correct
        act.xp_earned = (act.xp_earned or 0) + xp_delta
        act.coins_earned = (act.coins_earned or 0) + coins_delta

        db.session.add(
            PracticeLog(
                user_id=user.id,
                lesson_id=valid_lesson_id,
                mode="exam",
                item_label=f"{attempt.title} ({correct}/{total})"[:250],
                score=score_pct,
                is_correct=score_pct >= 60,
                xp_earned=xp_delta,
                coins_earned=coins_delta,
            )
        )
        db.session.commit()
        return {
            "ok": True,
            "attempt_id": attempt.id,
            "score_pct": score_pct,
            "correct": correct,
            "total": total,
            "xp_delta": xp_delta,
            "coins_delta": coins_delta,
        }

    @staticmethod
    def get_monthly_calendar(user: User, year: int, month: int) -> dict:
        today = vn_today()
        year = min(2099, max(2020, int(year)))
        month = min(12, max(1, int(month)))
        first_day = date(year, month, 1)
        last_dom = calendar.monthrange(year, month)[1]
        last_day = date(year, month, last_dom)

        acts = DailyActivity.query.filter(
            DailyActivity.user_id == user.id,
            DailyActivity.study_date >= first_day,
            DailyActivity.study_date <= last_day,
        ).all()
        act_map = {a.study_date: a for a in acts}

        cal = calendar.Calendar(firstweekday=0)
        weeks = []
        active_days = month_words = month_xp = 0

        for week in cal.monthdatescalendar(year, month):
            row = []
            for d in week:
                in_month = d.month == month
                a = act_map.get(d) if in_month else None
                cnt = int(a.words_practiced or 0) if a else 0
                checked = bool(a.checked_in) if a else False
                xp_v = int(a.xp_earned or 0) if a else 0
                if in_month and (checked or cnt > 0):
                    active_days += 1
                    month_words += cnt
                    month_xp += xp_v
                lvl = 4 if cnt >= 25 else (3 if cnt >= 12 else (2 if cnt >= 4 else (1 if (cnt > 0 or checked) else 0)))
                row.append(
                    {
                        "day": d.day,
                        "in_month": in_month,
                        "is_today": d == today,
                        "checked_in": checked,
                        "words": cnt,
                        "xp": xp_v,
                        "level": lvl,
                        "date_str": d.strftime("%d/%m/%Y"),
                    }
                )
            weeks.append(row)

        prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
        next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)

        return {
            "year": year,
            "month": month,
            "weeks": weeks,
            "active_days": active_days,
            "month_words": month_words,
            "month_xp": month_xp,
            "prev_year": prev_y,
            "prev_month": prev_m,
            "next_year": next_y,
            "next_month": next_m,
        }

    @staticmethod
    def global_search(user: User | None, q: str) -> dict:
        kw = (q or "").strip()
        if not kw:
            return {"lessons": [], "words": [], "grammars": []}
        kw_low = kw.lower()

        visible_lessons = StudyService.get_visible_lessons(user)
        vis_ids = [ls.id for ls in visible_lessons]
        is_adm = StudyService.is_admin(user)
        uid = user.id if (user and getattr(user, "is_authenticated", False)) else None

        matched_lessons = [
            {
                "id": ls.id,
                "lesson_number": ls.lesson_number,
                "title_zh": ls.title_zh,
                "title_vi": ls.title_vi,
                "url": f"/lessons/{ls.id}",
            }
            for ls in visible_lessons
            if kw in ls.title_zh
            or kw_low in (ls.title_pinyin or "").lower()
            or kw_low in (ls.title_vi or "").lower()
            or kw_low in (ls.grammar_focus or "").lower()
            or f"bài {ls.lesson_number}" in kw_low
        ][:6]

        all_words = StudyService.get_visible_words(uid, include_hidden=is_adm)
        matched_words = [
            {
                "id": w.id,
                "hanzi": w.hanzi,
                "pinyin": w.pinyin,
                "meaning_vi": w.meaning_vi,
                "lesson_number": w.lesson.lesson_number if w.lesson else 0,
                "url": f"/lessons/{w.lesson_id}",
            }
            for w in all_words
            if kw in w.hanzi or kw_low in (w.pinyin or "").lower() or kw_low in (w.meaning_vi or "").lower()
        ][:8]

        matched_grammars = []
        if vis_ids:
            gps = GrammarPoint.query.filter(GrammarPoint.lesson_id.in_(vis_ids)).all()
            for g in gps:
                if kw_low in (g.title or "").lower() or kw_low in (g.pattern or "").lower() or kw in (g.example_zh or ""):
                    matched_grammars.append(
                        {
                            "id": g.id,
                            "title": g.title,
                            "pattern": g.pattern,
                            "lesson_number": g.lesson.lesson_number if g.lesson else 0,
                            "url": f"/lessons/{g.lesson_id}#tabGrammar",
                        }
                    )
                    if len(matched_grammars) >= 5:
                        break

        return {"lessons": matched_lessons, "words": matched_words, "grammars": matched_grammars}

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

        progress_map = StudyService.get_user_progress_map(user_id)
        now_naive = utc_now_naive()
        mastered_count = learning_count = due_count = bookmarked_count = 0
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
        today = vn_today()
        monday = today - timedelta(days=today.weekday())
        active_dates: set[date] = set()
        today_practiced = 0
        checked_in_today = False
        if user_id:
            acts = DailyActivity.query.filter(DailyActivity.user_id == user_id, DailyActivity.study_date >= monday).all()
            for a in acts:
                if a.checked_in or (a.words_practiced or 0) > 0 or (a.writing_sessions or 0) > 0:
                    active_dates.add(a.study_date)
                if a.study_date == today:
                    today_practiced = a.words_practiced or 0
                    checked_in_today = bool(a.checked_in)

        week_days = []
        for i, lbl in enumerate(["T2", "T3", "T4", "T5", "T6", "T7", "CN"]):
            d = monday + timedelta(days=i)
            done = d in active_dates
            state = "done" if done else ("today_pending" if d == today else ("missed" if d < today else "future"))
            week_days.append({"label": lbl, "date_str": d.strftime("%d/%m"), "is_today": d == today, "done": done, "state": state})

        g_counts = dict(db.session.query(GrammarPoint.lesson_id, func.count(GrammarPoint.id)).group_by(GrammarPoint.lesson_id).all())
        d_counts = dict(db.session.query(DialogueLine.lesson_id, func.count(func.distinct(DialogueLine.section_title))).group_by(DialogueLine.lesson_id).all())

        lesson_cards = []
        grouped_lessons: dict[str, list[dict]] = {}
        categories_seen: list[str] = []
        for ls in lessons:
            ls_words = words_by_lesson.get(ls.id, [])
            ls_mastered = sum(1 for w in ls_words if progress_map.get(w.id) and progress_map[w.id].status == "mastered")
            card = {
                "lesson": ls,
                "word_count": len(ls_words),
                "grammar_count": int(g_counts.get(ls.id, 0)),
                "dialogue_count": int(d_counts.get(ls.id, 0)),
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
        active_streak = user.active_streak if user_id else 0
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
            "checked_in_today": checked_in_today,
            "active_streak": active_streak,
            "week_days": week_days,
            "lesson_cards": lesson_cards,
            "grouped_lessons": grouped_lessons,
            "categories": ["Tất cả"] + categories_seen,
            "progress_map": progress_map,
        }

    @staticmethod
    def record_word_practice(
        user: User,
        word_id: int,
        mode: str,
        score: int = 100,
        quality: int | None = None,
        custom_label: str | None = None,
    ) -> dict:
        word = db.session.get(VocabWord, word_id)
        if not word or not StudyService.can_access_word(user, word):
            return {"ok": False, "error": "Không tìm thấy từ vựng hoặc không có quyền truy cập."}

        prog = UserWordProgress.query.filter_by(user_id=user.id, word_id=word_id).first()
        if not prog:
            prog = UserWordProgress(user_id=user.id, word_id=word_id, status="learning")
            db.session.add(prog)

        clean_score = min(100, max(0, int(score)))
        if quality is None:
            quality = 4 if clean_score >= 90 else (3 if clean_score >= 75 else (2 if clean_score >= 60 else 1))
        else:
            quality = min(4, max(1, int(quality)))

        _apply_srs_step(prog, clean_score, quality, utc_now_naive())

        coins_delta = 1 if quality == 1 else (5 if mode in ("write", "dictation", "ai_sentence") else (4 if mode in ("game", "listen") else 3))
        xp_delta = 4 if quality == 1 else (15 if mode in ("write", "dictation", "ai_sentence") else (12 if mode in ("game", "listen") else 10))
        today = vn_today()
        user.coins = (user.coins or 0) + coins_delta
        user.xp = (user.xp or 0) + xp_delta
        user.touch_streak(today)

        act = DailyActivity.query.filter_by(user_id=user.id, study_date=today).first()
        if not act:
            act = DailyActivity(user_id=user.id, study_date=today)
            db.session.add(act)
        act.words_practiced = (act.words_practiced or 0) + 1
        if mode in ("write", "dictation", "ai_sentence"):
            act.writing_sessions = (act.writing_sessions or 0) + 1
        if quality >= 3:
            act.correct_answers = (act.correct_answers or 0) + 1
        act.coins_earned = (act.coins_earned or 0) + coins_delta
        act.xp_earned = (act.xp_earned or 0) + xp_delta

        label = (custom_label or f"{word.hanzi} ({word.pinyin}) — {word.meaning_vi}")[:250]
        db.session.add(
            PracticeLog(
                user_id=user.id,
                word_id=word.id,
                lesson_id=word.lesson_id,
                mode=str(mode or "write")[:30],
                item_label=label,
                score=clean_score,
                is_correct=(quality >= 2),
                xp_earned=xp_delta,
                coins_earned=coins_delta,
            )
        )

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
            "streak": user.active_streak,
            "today_practiced": act.words_practiced,
            "daily_goal": goal,
            "goal_pct": min(100, round((act.words_practiced / goal) * 100)),
            "coins_delta": coins_delta,
            "xp_delta": xp_delta,
        }

    @staticmethod
    def record_lesson_practice(
        user: User,
        lesson_id: int | None,
        mode: str,
        score: int = 100,
        quality: int | None = None,
        item_label: str = "",
    ) -> dict:
        valid_lid = None
        if lesson_id:
            ls = db.session.get(Lesson, int(lesson_id))
            if not ls or not StudyService.can_access_lesson(user, ls):
                return {"ok": False, "error": "Không tìm thấy bài học hợp lệ."}
            valid_lid = ls.id

        clean_score = min(100, max(0, int(score)))
        if quality is None:
            quality = 4 if clean_score >= 90 else (3 if clean_score >= 75 else (2 if clean_score >= 60 else 1))
        else:
            quality = min(4, max(1, int(quality)))

        coins_delta = 1 if quality == 1 else (5 if mode in ("dictation", "write") else 3)
        xp_delta = 4 if quality == 1 else (14 if mode in ("dictation", "write") else 10)
        today = vn_today()
        user.coins = (user.coins or 0) + coins_delta
        user.xp = (user.xp or 0) + xp_delta
        user.touch_streak(today)

        act = DailyActivity.query.filter_by(user_id=user.id, study_date=today).first()
        if not act:
            act = DailyActivity(user_id=user.id, study_date=today)
            db.session.add(act)
        act.words_practiced = (act.words_practiced or 0) + 1
        if mode in ("write", "dictation"):
            act.writing_sessions = (act.writing_sessions or 0) + 1
        if quality >= 3:
            act.correct_answers = (act.correct_answers or 0) + 1
        act.coins_earned = (act.coins_earned or 0) + coins_delta
        act.xp_earned = (act.xp_earned or 0) + xp_delta

        db.session.add(
            PracticeLog(
                user_id=user.id,
                word_id=None,
                lesson_id=valid_lid,
                mode=str(mode or "dictation")[:30],
                item_label=(item_label or "Luyện bài khóa hội thoại")[:250],
                score=clean_score,
                is_correct=(quality >= 2),
                xp_earned=xp_delta,
                coins_earned=coins_delta,
            )
        )
        db.session.commit()
        goal = user.daily_goal or 15
        return {
            "ok": True,
            "coins": user.coins,
            "xp": user.xp,
            "level": user.level,
            "level_progress": user.level_progress,
            "streak": user.active_streak,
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
        today = vn_today()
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
    def parse_import_payload(raw_text: str, fmt: str = "json") -> tuple[list[dict], list[str], list[str]]:
        text_data = (raw_text or "").strip()
        errors: list[str] = []
        warnings: list[str] = []
        normalized: list[dict] = []

        if not text_data:
            return [], ["Nội dung nhập đang trống."], []

        if fmt == "json":
            try:
                payload = json.loads(text_data)
            except json.JSONDecodeError as exc:
                return [], [f"Lỗi cú pháp JSON tại dòng {exc.lineno}, cột {exc.colno}: {exc.msg}"], []

            top_course = {}
            if isinstance(payload, dict):
                if "course" in payload and isinstance(payload["course"], dict):
                    top_course = payload["course"]
                if "lessons" in payload and isinstance(payload["lessons"], list):
                    raw_list = payload["lessons"]
                elif "lesson_number" in payload:
                    raw_list = [payload]
                else:
                    return [], ["Tệp JSON cần có khóa 'lessons' (danh sách bài học) hoặc là một mảng [...] bài học."], []
            elif isinstance(payload, list):
                raw_list = payload
            else:
                return [], ["Cấu trúc JSON gốc phải là Object hoặc Array."], []

            grouped_flat_words: dict[tuple[str, int], dict] = {}
            for idx, entry in enumerate(raw_list, start=1):
                if not isinstance(entry, dict):
                    warnings.append(f"Mục #{idx} không phải đối tượng hợp lệ, đã bỏ qua.")
                    continue
                if "hanzi" in entry and not any(k in entry for k in ("words", "grammar_points", "dialogues", "dialogue_sections")):
                    code = str(entry.get("course_code") or top_course.get("code") or "").strip().upper()
                    try:
                        lnum = int(entry.get("lesson_number") or 1)
                    except (TypeError, ValueError):
                        lnum = 1
                    bucket = grouped_flat_words.setdefault(
                        (code, lnum),
                        {
                            "course_code": code,
                            "course_title": str(entry.get("course_title") or top_course.get("title") or code).strip(),
                            "language": str(entry.get("language") or top_course.get("language") or "Tiếng Trung").strip(),
                            "level_label": str(entry.get("level_label") or top_course.get("level_label") or "Chuẩn").strip(),
                            "lesson_number": lnum,
                            "title_zh": str(entry.get("title_zh") or f"第{lnum}课").strip(),
                            "title_pinyin": str(entry.get("title_pinyin") or "").strip(),
                            "title_vi": str(entry.get("title_vi") or f"Bài {lnum}").strip(),
                            "words": [],
                            "grammar_points": [],
                            "dialogues": [],
                        },
                    )
                    bucket["words"].append(entry)
                else:
                    merged = dict(entry)
                    if top_course:
                        merged.setdefault("course_code", top_course.get("code", ""))
                        merged.setdefault("course_title", top_course.get("title", ""))
                        merged.setdefault("language", top_course.get("language", "Tiếng Trung"))
                        merged.setdefault("level_label", top_course.get("level_label", "Chuẩn"))
                    try:
                        lnum = int(merged.get("lesson_number") or 0)
                    except (TypeError, ValueError):
                        lnum = 0
                    if lnum <= 0:
                        errors.append(f"Bài học thứ #{idx} thiếu 'lesson_number' hợp lệ (số nguyên dương).")
                        continue
                    merged["lesson_number"] = lnum
                    merged["_flat_dialogues"] = _flatten_dialogues(merged)
                    normalized.append(merged)

            for item in grouped_flat_words.values():
                item["_flat_dialogues"] = []
                normalized.append(item)
        else:
            try:
                rows = list(csv.DictReader(io.StringIO(text_data)))
            except Exception as exc:
                return [], [f"Không đọc được định dạng CSV: {exc}"], []
            if not rows:
                return [], ["Tệp CSV không có dòng dữ liệu nào."], []
            buckets: dict[tuple[str, int], dict] = {}
            for r_idx, row in enumerate(rows, start=2):
                hanzi = (row.get("hanzi") or "").strip()
                meaning = (row.get("meaning_vi") or "").strip()
                if not hanzi or not meaning:
                    warnings.append(f"Dòng CSV #{r_idx} thiếu hanzi hoặc meaning_vi, đã bỏ qua.")
                    continue
                code = (row.get("course_code") or "").strip().upper()
                try:
                    lnum = int(row.get("lesson_number") or 1)
                except (TypeError, ValueError):
                    lnum = 1
                b = buckets.setdefault(
                    (code, lnum),
                    {
                        "course_code": code,
                        "course_title": (row.get("course_title") or code).strip(),
                        "lesson_number": lnum,
                        "title_zh": (row.get("title_zh") or f"第{lnum}课").strip(),
                        "title_pinyin": (row.get("title_pinyin") or "").strip(),
                        "title_vi": (row.get("title_vi") or f"Bài {lnum}").strip(),
                        "grammar_focus": (row.get("grammar_focus") or "").strip(),
                        "category": (row.get("category") or "Lộ trình chính").strip(),
                        "words": [],
                        "grammar_points": [],
                        "_flat_dialogues": [],
                    },
                )
                b["words"].append(row)
            normalized.extend(buckets.values())

        if not normalized and not errors:
            errors.append("Không tìm thấy bài học hoặc từ vựng hợp lệ nào trong dữ liệu.")
        return normalized, errors, warnings

    @staticmethod
    def preview_import_data(
        raw_text: str,
        fmt: str = "json",
        default_course_id: int | None = None,
        conflict_mode: str = "update",
    ) -> dict:
        entries, errors, warnings = StudyService.parse_import_payload(raw_text, fmt=fmt)
        if errors:
            return {"ok": False, "errors": errors, "warnings": warnings}

        stats = {
            "courses_new": 0,
            "lessons_new": 0,
            "lessons_existing": 0,
            "words_new": 0,
            "words_existing": 0,
            "grammar_total": 0,
            "dialogues_total": 0,
        }
        seen_new_courses: set[str] = set()
        warned_hidden_courses: set[int] = set()
        lessons_preview: list[dict] = []

        for entry in entries:
            code = str(entry.get("course_code") or "").strip().upper()
            cid = default_course_id
            target_course = None
            if code:
                existing_course = Course.query.filter_by(code=code).first()
                if existing_course:
                    cid = existing_course.id
                    target_course = existing_course
                else:
                    cid = None
                    if code not in seen_new_courses:
                        seen_new_courses.add(code)
                        stats["courses_new"] += 1
            elif cid:
                target_course = db.session.get(Course, cid)

            if target_course and not target_course.is_published and target_course.id not in warned_hidden_courses:
                warned_hidden_courses.add(target_course.id)
                warnings.append(f"Khóa học đích '{target_course.title}' đang ở trạng thái ẨN — học viên sẽ chưa thấy bài nạp vào cho đến khi bạn bật công khai khóa này.")

            lnum = int(entry["lesson_number"])
            existing_ls = Lesson.query.filter_by(course_id=cid, lesson_number=lnum).first() if (cid is not None or not code) else None
            if existing_ls:
                stats["lessons_existing"] += 1
                action_label = "Ghi đè nội dung" if conflict_mode == "replace" else ("Cập nhật bổ sung" if conflict_mode == "update" else "Chỉ thêm mục mới")
            else:
                stats["lessons_new"] += 1
                action_label = "Tạo bài mới"

            words_in = [w for w in (entry.get("words") or []) if isinstance(w, dict) and str(w.get("hanzi") or "").strip() and str(w.get("meaning_vi") or "").strip()]
            existing_hanzi = {w.hanzi for w in existing_ls.words.all()} if existing_ls else set()
            w_new = sum(1 for w in words_in if str(w.get("hanzi")).strip() not in existing_hanzi)
            stats["words_new"] += w_new
            stats["words_existing"] += len(words_in) - w_new

            grammars_in = [g for g in (entry.get("grammar_points") or []) if isinstance(g, dict) and str(g.get("title") or "").strip()]
            dialogues_in = entry.get("_flat_dialogues") or []
            stats["grammar_total"] += len(grammars_in)
            stats["dialogues_total"] += len(dialogues_in)

            lessons_preview.append(
                {
                    "lesson_number": lnum,
                    "title_zh": str(entry.get("title_zh") or f"第{lnum}课").strip(),
                    "title_vi": str(entry.get("title_vi") or f"Bài {lnum}").strip(),
                    "course_code": code or "Theo bộ chọn",
                    "action": action_label,
                    "words_count": len(words_in),
                    "grammar_count": len(grammars_in),
                    "dialogues_count": len(dialogues_in),
                }
            )

        if conflict_mode == "replace" and stats["lessons_existing"] > 0:
            warnings.append("Chế độ 'Ghi đè sạch' sẽ thay mới hoàn toàn ngữ pháp, bài khóa và từ công khai của các bài đã tồn tại.")

        return {"ok": True, "errors": [], "warnings": warnings, "stats": stats, "lessons_preview": lessons_preview}

    @staticmethod
    def bulk_import_data(
        user: User,
        raw_text: str,
        fmt: str = "json",
        default_course_id: int | None = None,
        conflict_mode: str = "update",
    ) -> tuple[bool, str]:
        entries, errors, _warnings = StudyService.parse_import_payload(raw_text, fmt=fmt)
        if errors:
            return False, errors[0]

        conflict_mode = conflict_mode if conflict_mode in ("update", "skip", "replace") else "update"
        created_courses = created_lessons = updated_lessons = created_words = updated_words = created_grammar = created_dialogues = 0
        hidden_target_courses: list[str] = []
        result_ok = False
        result_msg = ""

        try:
            for entry in entries:
                code = str(entry.get("course_code") or "").strip().upper()
                cid = default_course_id
                target_course = None
                if code:
                    course = Course.query.filter_by(code=code).first()
                    if not course:
                        course = Course(
                            code=code,
                            title=str(entry.get("course_title") or code).strip(),
                            language=str(entry.get("language") or "Tiếng Trung").strip(),
                            level_label=str(entry.get("level_label") or "Chuẩn").strip(),
                            description=str(entry.get("course_description") or "").strip(),
                            is_published=True,
                        )
                        db.session.add(course)
                        db.session.flush()
                        created_courses += 1
                    cid = course.id
                    target_course = course
                elif cid:
                    target_course = db.session.get(Course, cid)

                if target_course and not target_course.is_published and target_course.title not in hidden_target_courses:
                    hidden_target_courses.append(target_course.title)

                lnum = int(entry["lesson_number"])
                ls = Lesson.query.filter_by(course_id=cid, lesson_number=lnum).first()
                entry_has_pub = "is_published" in entry and entry.get("is_published") is not None
                entry_pub_val = _parse_bool_flag(entry.get("is_published"), default=True)
                if not ls:
                    ls = Lesson(
                        course_id=cid,
                        lesson_number=lnum,
                        title_zh=str(entry.get("title_zh") or f"第{lnum}课").strip(),
                        title_pinyin=str(entry.get("title_pinyin") or "").strip(),
                        title_vi=str(entry.get("title_vi") or f"Bài {lnum}").strip(),
                        grammar_focus=str(entry.get("grammar_focus") or "").strip(),
                        category=str(entry.get("category") or "Lộ trình chính").strip(),
                        difficulty=min(5, max(1, int(entry.get("difficulty") or 3))),
                        description=str(entry.get("description") or "").strip(),
                        objectives=_normalize_objectives(entry.get("objectives")),
                        cultural_note=str(entry.get("cultural_note") or "").strip(),
                        estimated_minutes=max(5, int(entry.get("estimated_minutes") or 25)),
                        is_published=entry_pub_val,
                        owner_user_id=user.id,
                    )
                    db.session.add(ls)
                    db.session.flush()
                    created_lessons += 1
                elif conflict_mode in ("update", "replace"):
                    if entry.get("title_zh"):
                        ls.title_zh = str(entry["title_zh"]).strip()
                    if entry.get("title_pinyin") is not None:
                        ls.title_pinyin = str(entry["title_pinyin"]).strip()
                    if entry.get("title_vi"):
                        ls.title_vi = str(entry["title_vi"]).strip()
                    if entry.get("grammar_focus") is not None:
                        ls.grammar_focus = str(entry["grammar_focus"]).strip()
                    if entry.get("category"):
                        ls.category = str(entry["category"]).strip()
                    if entry.get("difficulty"):
                        ls.difficulty = min(5, max(1, int(entry["difficulty"])))
                    if entry.get("description") is not None:
                        ls.description = str(entry["description"]).strip()
                    if entry.get("objectives") is not None:
                        ls.objectives = _normalize_objectives(entry["objectives"])
                    if entry.get("cultural_note") is not None:
                        ls.cultural_note = str(entry["cultural_note"]).strip()
                    if entry.get("estimated_minutes"):
                        ls.estimated_minutes = max(5, int(entry["estimated_minutes"]))
                    if entry_has_pub:
                        ls.is_published = entry_pub_val
                    updated_lessons += 1

                words_in = entry.get("words")
                if isinstance(words_in, list) and words_in:
                    if conflict_mode == "replace":
                        VocabWord.query.filter_by(lesson_id=ls.id, is_custom=False).delete(synchronize_session=False)
                        db.session.flush()
                    for w in words_in:
                        if not isinstance(w, dict):
                            continue
                        hanzi = str(w.get("hanzi") or "").strip()
                        meaning = str(w.get("meaning_vi") or "").strip()
                        if not hanzi or not meaning:
                            continue
                        existing_w = VocabWord.query.filter_by(lesson_id=ls.id, hanzi=hanzi).first()
                        if existing_w:
                            if conflict_mode == "update":
                                existing_w.pinyin = str(w.get("pinyin") or existing_w.pinyin).strip()
                                existing_w.meaning_vi = meaning
                                if w.get("pos"):
                                    existing_w.pos = str(w["pos"]).strip()
                                if w.get("example_zh") is not None:
                                    existing_w.example_zh = str(w["example_zh"]).strip()
                                if w.get("example_pinyin") is not None:
                                    existing_w.example_pinyin = str(w["example_pinyin"]).strip()
                                if w.get("example_vi") is not None:
                                    existing_w.example_vi = str(w["example_vi"]).strip()
                                if w.get("writing_tip") is not None:
                                    existing_w.writing_tip = str(w["writing_tip"]).strip()
                                if w.get("components") is not None:
                                    existing_w.components = str(w["components"]).strip()
                                if w.get("usage_note") is not None:
                                    existing_w.usage_note = str(w["usage_note"]).strip()
                                updated_words += 1
                            continue
                        db.session.add(
                            VocabWord(
                                lesson_id=ls.id,
                                hanzi=hanzi,
                                pinyin=str(w.get("pinyin") or hanzi).strip(),
                                meaning_vi=meaning,
                                pos=str(w.get("pos") or "Từ vựng").strip(),
                                example_zh=str(w.get("example_zh") or "").strip(),
                                example_pinyin=str(w.get("example_pinyin") or "").strip(),
                                example_vi=str(w.get("example_vi") or "").strip(),
                                writing_tip=str(w.get("writing_tip") or "").strip(),
                                components=str(w.get("components") or "").strip(),
                                usage_note=str(w.get("usage_note") or "").strip(),
                                is_custom=False,
                                owner_user_id=user.id,
                            )
                        )
                        created_words += 1

                grammars_in = entry.get("grammar_points")
                if isinstance(grammars_in, list) and grammars_in:
                    if conflict_mode == "replace":
                        GrammarPoint.query.filter_by(lesson_id=ls.id).delete(synchronize_session=False)
                        db.session.flush()
                    for idx, g in enumerate(grammars_in, start=1):
                        if not isinstance(g, dict):
                            continue
                        title = str(g.get("title") or "").strip()
                        if not title:
                            continue
                        ex_zh, ex_py, ex_vi, ex_json = _normalize_grammar_examples(g)
                        existing_g = GrammarPoint.query.filter_by(lesson_id=ls.id, title=title).first()
                        if existing_g:
                            if conflict_mode == "update":
                                existing_g.sort_order = int(g.get("sort_order") or idx)
                                existing_g.pattern = str(g.get("pattern") or existing_g.pattern).strip()
                                existing_g.explanation = str(g.get("explanation") or existing_g.explanation).strip()
                                existing_g.example_zh = ex_zh
                                existing_g.example_pinyin = ex_py
                                existing_g.example_vi = ex_vi
                                existing_g.examples_json = ex_json
                                existing_g.common_mistakes = str(g.get("common_mistakes") or existing_g.common_mistakes).strip()
                                existing_g.note = str(g.get("note") or existing_g.note).strip()
                            continue
                        db.session.add(
                            GrammarPoint(
                                lesson_id=ls.id,
                                sort_order=int(g.get("sort_order") or idx),
                                title=title,
                                pattern=str(g.get("pattern") or "").strip(),
                                explanation=str(g.get("explanation") or "").strip(),
                                example_zh=ex_zh,
                                example_pinyin=ex_py,
                                example_vi=ex_vi,
                                examples_json=ex_json,
                                common_mistakes=str(g.get("common_mistakes") or "").strip(),
                                note=str(g.get("note") or "").strip(),
                            )
                        )
                        created_grammar += 1

                dialogues_in = entry.get("_flat_dialogues") or []
                if dialogues_in:
                    if conflict_mode == "replace":
                        DialogueLine.query.filter_by(lesson_id=ls.id).delete(synchronize_session=False)
                        db.session.flush()
                    for d in dialogues_in:
                        dup = DialogueLine.query.filter_by(lesson_id=ls.id, section_title=d["section_title"], line_zh=d["line_zh"]).first()
                        if dup:
                            if conflict_mode == "update":
                                dup.context_note = d["context_note"]
                                dup.sort_order = d["sort_order"]
                                dup.speaker = d["speaker"]
                                dup.line_pinyin = d["line_pinyin"]
                                dup.line_vi = d["line_vi"]
                            continue
                        db.session.add(
                            DialogueLine(
                                lesson_id=ls.id,
                                section_title=d["section_title"],
                                context_note=d["context_note"],
                                sort_order=d["sort_order"],
                                speaker=d["speaker"],
                                line_zh=d["line_zh"],
                                line_pinyin=d["line_pinyin"],
                                line_vi=d["line_vi"],
                            )
                        )
                        created_dialogues += 1

            db.session.commit()
            warn_note = (
                f" Lưu ý: Khóa học {', '.join(hidden_target_courses)} đang ẨN, hãy bật công khai để học viên thấy bài."
                if hidden_target_courses
                else ""
            )
            result_ok = True
            result_msg = (
                f"Nạp hoàn tất: +{created_courses} khóa, +{created_lessons} bài mới ({updated_lessons} cập nhật), "
                f"+{created_words} từ mới ({updated_words} cập nhật), +{created_grammar} ngữ pháp, +{created_dialogues} câu bài khóa.{warn_note}"
            )
        except Exception as exc:
            db.session.rollback()
            result_ok = False
            result_msg = f"Lỗi khi ghi vào cơ sở dữ liệu: {exc}"
        return result_ok, result_msg

    @staticmethod
    def export_data(user: User) -> dict:
        lessons = Lesson.query.order_by(Lesson.course_id.asc(), Lesson.lesson_number.asc()).all()
        out = []
        for ls in lessons:
            words = StudyService.get_visible_words(user.id, lesson_id=ls.id, include_hidden=True)
            grammars = ls.grammar_points.order_by(GrammarPoint.sort_order.asc(), GrammarPoint.id.asc()).all()
            dialogues = ls.dialogue_lines.order_by(DialogueLine.section_title.asc(), DialogueLine.sort_order.asc(), DialogueLine.id.asc()).all()

            sec_map: dict[str, dict] = {}
            for d in dialogues:
                st = d.section_title or "Bài khóa 1"
                if st not in sec_map:
                    sec_map[st] = {"title": st, "context": d.context_note or "", "lines": []}
                sec_map[st]["lines"].append(
                    {"sort_order": d.sort_order, "speaker": d.speaker, "line_zh": d.line_zh, "line_pinyin": d.line_pinyin, "line_vi": d.line_vi}
                )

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
                    "estimated_minutes": ls.estimated_minutes,
                    "is_published": ls.is_published,
                    "description": ls.description or "",
                    "objectives": ls.objectives_list,
                    "cultural_note": ls.cultural_note or "",
                    "words": [
                        {
                            "hanzi": w.hanzi,
                            "pinyin": w.pinyin,
                            "meaning_vi": w.meaning_vi,
                            "pos": w.pos,
                            "components": w.components or "",
                            "usage_note": w.usage_note or "",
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
                            "examples": g.examples_list,
                            "common_mistakes": g.common_mistakes or "",
                            "note": g.note,
                        }
                        for g in grammars
                    ],
                    "dialogue_sections": list(sec_map.values()),
                }
            )
        return {"exported_at": utc_now_naive().isoformat(), "lessons": out}
