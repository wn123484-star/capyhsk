from datetime import datetime, date, timezone
import json
from app.extensions import db


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(60), unique=True, nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    language = db.Column(db.String(60), nullable=False, default="Tiếng Trung")
    level_label = db.Column(db.String(60), nullable=False, default="Chuẩn")
    description = db.Column(db.Text, nullable=True)
    is_published = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, default=_utc_now_naive)

    lessons = db.relationship("Lesson", backref="course", lazy="dynamic")


class Lesson(db.Model):
    __tablename__ = "lessons"
    __table_args__ = (
        db.UniqueConstraint("course_id", "lesson_number", name="uq_course_lesson_num"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="SET NULL"), nullable=True, index=True)
    lesson_number = db.Column(db.Integer, nullable=False, index=True)
    title_zh = db.Column(db.String(200), nullable=False)
    title_pinyin = db.Column(db.String(250), nullable=False, default="")
    title_vi = db.Column(db.String(250), nullable=False)
    grammar_focus = db.Column(db.String(300), nullable=False, default="")
    category = db.Column(db.String(80), nullable=False, default="Lộ trình chung")
    difficulty = db.Column(db.Integer, nullable=False, default=3)
    description = db.Column(db.Text, nullable=True)
    objectives = db.Column(db.Text, nullable=False, default="")
    cultural_note = db.Column(db.Text, nullable=False, default="")
    estimated_minutes = db.Column(db.Integer, nullable=False, default=25)
    is_published = db.Column(db.Boolean, nullable=False, default=True)
    owner_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=_utc_now_naive)

    words = db.relationship("VocabWord", backref="lesson", lazy="dynamic", cascade="all, delete-orphan")
    grammar_points = db.relationship("GrammarPoint", backref="lesson", lazy="dynamic", cascade="all, delete-orphan")
    dialogue_lines = db.relationship("DialogueLine", backref="lesson", lazy="dynamic", cascade="all, delete-orphan")
    materials = db.relationship("LessonMaterial", backref="lesson", lazy="dynamic", cascade="all, delete-orphan")

    @property
    def objectives_list(self) -> list[str]:
        raw = (self.objectives or "").strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if str(x).strip()]
            except (json.JSONDecodeError, TypeError, ValueError):
                return [line.strip(" -•\t") for line in raw.splitlines() if line.strip(" -•\t")]
        return [line.strip(" -•\t") for line in raw.splitlines() if line.strip(" -•\t")]


class VocabWord(db.Model):
    __tablename__ = "vocab_words"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    hanzi = db.Column(db.String(40), nullable=False, index=True)
    pinyin = db.Column(db.String(100), nullable=False)
    meaning_vi = db.Column(db.String(200), nullable=False)
    pos = db.Column(db.String(40), nullable=False, default="Từ vựng")
    example_zh = db.Column(db.String(300), nullable=False, default="")
    example_pinyin = db.Column(db.String(300), nullable=False, default="")
    example_vi = db.Column(db.String(300), nullable=False, default="")
    writing_tip = db.Column(db.String(250), nullable=True)
    components = db.Column(db.String(200), nullable=False, default="")
    usage_note = db.Column(db.String(300), nullable=False, default="")
    is_custom = db.Column(db.Boolean, nullable=False, default=False)
    owner_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=_utc_now_naive)

    progresses = db.relationship("UserWordProgress", backref="word", lazy="dynamic", cascade="all, delete-orphan")


class GrammarPoint(db.Model):
    __tablename__ = "grammar_points"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order = db.Column(db.Integer, nullable=False, default=1)
    title = db.Column(db.String(200), nullable=False)
    pattern = db.Column(db.String(250), nullable=False, default="")
    explanation = db.Column(db.Text, nullable=False, default="")
    example_zh = db.Column(db.String(300), nullable=False, default="")
    example_pinyin = db.Column(db.String(300), nullable=False, default="")
    example_vi = db.Column(db.String(300), nullable=False, default="")
    examples_json = db.Column(db.Text, nullable=False, default="")
    common_mistakes = db.Column(db.Text, nullable=False, default="")
    note = db.Column(db.String(300), nullable=False, default="")

    @property
    def examples_list(self) -> list[dict]:
        items: list[dict] = []
        raw = (self.examples_json or "").strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, TypeError, ValueError):
                parsed = []
            if isinstance(parsed, list):
                for ex in parsed:
                    if isinstance(ex, dict) and (ex.get("zh") or ex.get("example_zh")):
                        items.append(
                            {
                                "zh": str(ex.get("zh") or ex.get("example_zh") or "").strip(),
                                "pinyin": str(ex.get("pinyin") or ex.get("example_pinyin") or "").strip(),
                                "vi": str(ex.get("vi") or ex.get("example_vi") or "").strip(),
                            }
                        )
        if not items and (self.example_zh or "").strip():
            items.append(
                {
                    "zh": self.example_zh.strip(),
                    "pinyin": (self.example_pinyin or "").strip(),
                    "vi": (self.example_vi or "").strip(),
                }
            )
        return items


class DialogueLine(db.Model):
    __tablename__ = "dialogue_lines"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    section_title = db.Column(db.String(120), nullable=False, default="Bài khóa 1")
    context_note = db.Column(db.String(250), nullable=False, default="")
    sort_order = db.Column(db.Integer, nullable=False, default=1)
    speaker = db.Column(db.String(80), nullable=False, default="")
    line_zh = db.Column(db.Text, nullable=False)
    line_pinyin = db.Column(db.Text, nullable=False, default="")
    line_vi = db.Column(db.Text, nullable=False, default="")


class LessonMaterial(db.Model):
    __tablename__ = "lesson_materials"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(300), nullable=False, default="")
    file_path = db.Column(db.String(300), nullable=False)
    file_name = db.Column(db.String(200), nullable=False)
    file_type = db.Column(db.String(20), nullable=False, default="doc")
    created_at = db.Column(db.DateTime, default=_utc_now_naive)


class UserWordProgress(db.Model):
    __tablename__ = "user_word_progress"
    __table_args__ = (
        db.UniqueConstraint("user_id", "word_id", name="uq_user_word_progress"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    word_id = db.Column(db.Integer, db.ForeignKey("vocab_words.id", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="new")
    mastery_level = db.Column(db.Integer, nullable=False, default=0)
    ease_factor = db.Column(db.Float, nullable=False, default=2.5)
    interval_days = db.Column(db.Integer, nullable=False, default=0)
    next_review_at = db.Column(db.DateTime, nullable=True, index=True)
    write_accuracy = db.Column(db.Integer, nullable=False, default=0)
    practice_count = db.Column(db.Integer, nullable=False, default=0)
    wrong_count = db.Column(db.Integer, nullable=False, default=0)
    is_bookmarked = db.Column(db.Boolean, nullable=False, default=False)
    last_practiced_at = db.Column(db.DateTime, default=_utc_now_naive)


class DailyActivity(db.Model):
    __tablename__ = "daily_activities"
    __table_args__ = (
        db.UniqueConstraint("user_id", "study_date", name="uq_user_study_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    study_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    words_practiced = db.Column(db.Integer, nullable=False, default=0)
    writing_sessions = db.Column(db.Integer, nullable=False, default=0)
    correct_answers = db.Column(db.Integer, nullable=False, default=0)
    coins_earned = db.Column(db.Integer, nullable=False, default=0)
    xp_earned = db.Column(db.Integer, nullable=False, default=0)
    checked_in = db.Column(db.Boolean, nullable=False, default=False)
    checked_in_at = db.Column(db.DateTime, nullable=True)


class UserLessonNote(db.Model):
    __tablename__ = "user_lesson_notes"
    __table_args__ = (
        db.UniqueConstraint("user_id", "lesson_id", name="uq_user_lesson_note"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, default=_utc_now_naive, onupdate=_utc_now_naive)
