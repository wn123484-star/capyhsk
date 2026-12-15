from datetime import datetime, date, timedelta, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from app.extensions import db


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    avatar_url = db.Column(db.String(500), nullable=True)

    role = db.Column(db.String(20), nullable=False, default="member", index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    password_hash = db.Column(db.String(255), nullable=True)
    google_id = db.Column(db.String(128), unique=True, nullable=True, index=True)
    google_email = db.Column(db.String(160), nullable=True)

    coins = db.Column(db.Integer, nullable=False, default=0)
    xp = db.Column(db.Integer, nullable=False, default=0)
    streak_days = db.Column(db.Integer, nullable=False, default=0)
    daily_goal = db.Column(db.Integer, nullable=False, default=15)
    sound_enabled = db.Column(db.Boolean, nullable=False, default=True)
    auto_speak = db.Column(db.Boolean, nullable=False, default=False)
    speech_rate = db.Column(db.Float, nullable=False, default=0.9)
    hanzi_size = db.Column(db.String(16), nullable=False, default="normal")
    last_study_date = db.Column(db.Date, nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=_utc_now_naive)

    progresses = db.relationship("UserWordProgress", backref="user", lazy="dynamic", cascade="all, delete-orphan")
    activities = db.relationship("DailyActivity", backref="user", lazy="dynamic", cascade="all, delete-orphan")

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return bool(self.password_hash) and check_password_hash(self.password_hash, raw_password)

    @property
    def is_admin(self) -> bool:
        return (self.role or "member") == "admin"

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)

    @property
    def has_google(self) -> bool:
        return bool(self.google_id)

    @property
    def active_streak(self) -> int:
        if not self.last_study_date:
            return 0
        today = date.today()
        if self.last_study_date >= today - timedelta(days=1):
            return int(self.streak_days or 0)
        return 0

    @property
    def level(self) -> int:
        return max(1, (self.xp or 0) // 100 + 1)

    @property
    def level_progress(self) -> int:
        return (self.xp or 0) % 100

    @property
    def initials(self) -> str:
        parts = [p[0].upper() for p in (self.full_name or "U").split() if p]
        return "".join(parts[:2]) or "U"

    def touch_streak(self, today: date | None = None) -> None:
        today = today or date.today()
        if self.last_study_date == today:
            return
        if self.last_study_date == today - timedelta(days=1):
            self.streak_days = (self.streak_days or 0) + 1
        else:
            self.streak_days = 1
        self.last_study_date = today
