import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_database_uri() -> str:
    raw_url = (os.getenv("DATABASE_URL") or "").strip()
    if raw_url:
        if raw_url.startswith("postgres://"):
            return raw_url.replace("postgres://", "postgresql://", 1)
        return raw_url
    instance_dir = BASE_DIR / "instance"
    instance_dir.mkdir(parents=True, exist_ok=True)
    db_path = instance_dir / "hsk3_app.db"
    return f"sqlite:///{db_path.as_posix()}"


def _is_https_enabled() -> bool:
    flag = (os.getenv("HTTPS_ENABLED") or "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return (os.getenv("FLASK_ENV") or "").strip().lower() == "production"


class Config:
    APP_NAME = (os.getenv("APP_NAME") or "CapyHSK").strip()
    SECRET_KEY = os.getenv("SECRET_KEY") or "dev-secret-key-change-me"
    SQLALCHEMY_DATABASE_URI = _resolve_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    GOOGLE_CLIENT_ID = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    GOOGLE_CLIENT_SECRET = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    ADMIN_EMAIL = (os.getenv("ADMIN_EMAIL") or "admin@capyhsk.local").strip().lower()
    ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "Admin@123456").strip()
    ADMIN_NAME = (os.getenv("ADMIN_NAME") or "Quản trị viên").strip()
    UPLOAD_ROOT = BASE_DIR / "app" / "static" / "uploads"
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _is_https_enabled()
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = _is_https_enabled()
    PREFERRED_URL_SCHEME = "https" if _is_https_enabled() else "http"
