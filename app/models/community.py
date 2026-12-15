from datetime import datetime
import json
from app.extensions import db
from app.utils.time_utils import utc_now_naive


class Feedback(db.Model):
    __tablename__ = "feedbacks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True, index=True)
    category = db.Column(db.String(60), nullable=False, default="content_error")
    subject = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    attachment_path = db.Column(db.String(300), nullable=True)
    attachment_name = db.Column(db.String(200), nullable=True)
    attachment_type = db.Column(db.String(20), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="pending", index=True)
    admin_reply = db.Column(db.Text, nullable=True)
    replied_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)

    user = db.relationship("User", foreign_keys=[user_id], backref=db.backref("feedbacks", lazy="dynamic", cascade="all, delete-orphan"))
    lesson = db.relationship("Lesson", foreign_keys=[lesson_id])


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    category = db.Column(db.String(40), nullable=False, default="system")
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    image_path = db.Column(db.String(300), nullable=True)
    link_url = db.Column(db.String(300), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)

    recipient = db.relationship("User", foreign_keys=[recipient_id], backref=db.backref("notifications", lazy="dynamic", cascade="all, delete-orphan"))
    sender = db.relationship("User", foreign_keys=[sender_id])


class PracticeLog(db.Model):
    __tablename__ = "practice_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    word_id = db.Column(db.Integer, db.ForeignKey("vocab_words.id", ondelete="SET NULL"), nullable=True, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True, index=True)
    mode = db.Column(db.String(30), nullable=False, default="write", index=True)
    item_label = db.Column(db.String(260), nullable=False, default="")
    score = db.Column(db.Integer, nullable=False, default=100)
    is_correct = db.Column(db.Boolean, nullable=False, default=True, index=True)
    xp_earned = db.Column(db.Integer, nullable=False, default=0)
    coins_earned = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)

    user = db.relationship("User", foreign_keys=[user_id], backref=db.backref("practice_logs", lazy="dynamic", cascade="all, delete-orphan"))
    lesson = db.relationship("Lesson", foreign_keys=[lesson_id])


class ExamAttempt(db.Model):
    __tablename__ = "exam_attempts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False, default="Kiểm tra tổng hợp HSK 3")
    total_questions = db.Column(db.Integer, nullable=False, default=0)
    correct_count = db.Column(db.Integer, nullable=False, default=0)
    score_pct = db.Column(db.Integer, nullable=False, default=0)
    duration_seconds = db.Column(db.Integer, nullable=False, default=0)
    details_json = db.Column(db.Text, nullable=False, default="[]")
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)

    user = db.relationship("User", foreign_keys=[user_id], backref=db.backref("exam_attempts", lazy="dynamic", cascade="all, delete-orphan"))
    lesson = db.relationship("Lesson", foreign_keys=[lesson_id])

    @property
    def details_list(self) -> list[dict]:
        try:
            data = json.loads(self.details_json or "[]")
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, TypeError, ValueError):
            return []


class AdminAuditLog(db.Model):
    __tablename__ = "admin_audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    admin_email = db.Column(db.String(160), nullable=False, default="")
    action = db.Column(db.String(80), nullable=False, index=True)
    target = db.Column(db.String(200), nullable=False, default="")
    detail = db.Column(db.String(400), nullable=False, default="")
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)


class SystemSetting(db.Model):
    __tablename__ = "system_settings"

    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, default=utc_now_naive, onupdate=utc_now_naive)


class AiGradeCache(db.Model):
    __tablename__ = "ai_grade_cache"

    id = db.Column(db.Integer, primary_key=True)
    cache_key = db.Column(db.String(64), unique=True, nullable=False, index=True)
    target_word = db.Column(db.String(60), nullable=False, default="")
    sentence_zh = db.Column(db.String(300), nullable=False, default="")
    model_name = db.Column(db.String(120), nullable=False, default="")
    result_json = db.Column(db.Text, nullable=False, default="{}")
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)


class GroqApiKey(db.Model):
    __tablename__ = "groq_api_keys"

    id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(60), nullable=False, default="Key Groq")
    api_key = db.Column(db.String(220), unique=True, nullable=False, index=True)
    is_enabled = db.Column(db.Boolean, nullable=False, default=True, index=True)
    uses_count = db.Column(db.Integer, nullable=False, default=0)
    errors_count = db.Column(db.Integer, nullable=False, default=0)
    cooldown_until = db.Column(db.Integer, nullable=False, default=0)
    last_status = db.Column(db.String(40), nullable=False, default="ready")
    last_error = db.Column(db.String(200), nullable=False, default="")
    last_used_at = db.Column(db.BigInteger, nullable=False, default=0, index=True)
    created_at = db.Column(db.DateTime, default=utc_now_naive, index=True)
