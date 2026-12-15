from datetime import datetime, timezone
from app.extensions import db


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
    created_at = db.Column(db.DateTime, default=_utc_now_naive, index=True)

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
    created_at = db.Column(db.DateTime, default=_utc_now_naive, index=True)

    recipient = db.relationship("User", foreign_keys=[recipient_id], backref=db.backref("notifications", lazy="dynamic", cascade="all, delete-orphan"))
    sender = db.relationship("User", foreign_keys=[sender_id])
