from pathlib import Path
import secrets
from flask import Flask, render_template, request, jsonify, send_from_directory, session, abort, redirect, url_for
from flask_login import current_user
from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Engine
from werkzeug.middleware.proxy_fix import ProxyFix
from app.config import Config
from app.extensions import db, login_manager, oauth
from app.utils.decorators import is_api_request

PUBLIC_ENDPOINTS = {
    "auth.login",
    "auth.register",
    "auth.google_login",
    "auth.google_callback",
    "auth.logout",
    "health_check",
    "favicon_route",
    "static",
}


@event.listens_for(Engine, "connect")
def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def _auto_migrate_sqlite_schema() -> None:
    inspector = inspect(db.engine)
    table_names = set(inspector.get_table_names())
    migrations = {
        "users": [
            ("role", "VARCHAR(20) NOT NULL DEFAULT 'member'"),
            ("is_active", "BOOLEAN NOT NULL DEFAULT 1"),
            ("google_email", "VARCHAR(160)"),
            ("last_login_at", "DATETIME"),
            ("xp", "INTEGER NOT NULL DEFAULT 0"),
            ("daily_goal", "INTEGER NOT NULL DEFAULT 15"),
            ("sound_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
            ("auto_speak", "BOOLEAN NOT NULL DEFAULT 0"),
            ("speech_rate", "FLOAT NOT NULL DEFAULT 0.9"),
            ("hanzi_size", "VARCHAR(16) NOT NULL DEFAULT 'normal'"),
        ],
        "lessons": [
            ("course_id", "INTEGER"),
            ("objectives", "TEXT NOT NULL DEFAULT ''"),
            ("cultural_note", "TEXT NOT NULL DEFAULT ''"),
            ("estimated_minutes", "INTEGER NOT NULL DEFAULT 25"),
            ("is_published", "BOOLEAN NOT NULL DEFAULT 1"),
            ("owner_user_id", "INTEGER"),
            ("created_at", "DATETIME"),
        ],
        "vocab_words": [
            ("components", "VARCHAR(200) NOT NULL DEFAULT ''"),
            ("usage_note", "VARCHAR(300) NOT NULL DEFAULT ''"),
            ("created_at", "DATETIME"),
        ],
        "grammar_points": [
            ("examples_json", "TEXT NOT NULL DEFAULT ''"),
            ("common_mistakes", "TEXT NOT NULL DEFAULT ''"),
        ],
        "dialogue_lines": [
            ("section_title", "VARCHAR(120) NOT NULL DEFAULT 'Bài khóa 1'"),
            ("context_note", "VARCHAR(250) NOT NULL DEFAULT ''"),
        ],
        "user_word_progress": [
            ("mastery_level", "INTEGER NOT NULL DEFAULT 0"),
            ("ease_factor", "FLOAT NOT NULL DEFAULT 2.5"),
            ("interval_days", "INTEGER NOT NULL DEFAULT 0"),
            ("next_review_at", "DATETIME"),
            ("wrong_count", "INTEGER NOT NULL DEFAULT 0"),
            ("is_bookmarked", "BOOLEAN NOT NULL DEFAULT 0"),
        ],
            "daily_activities": [
                ("correct_answers", "INTEGER NOT NULL DEFAULT 0"),
                ("xp_earned", "INTEGER NOT NULL DEFAULT 0"),
                ("checked_in", "BOOLEAN NOT NULL DEFAULT 0"),
                ("checked_in_at", "DATETIME"),
            ],
            "groq_api_keys": [
                ("last_used_at", "BIGINT NOT NULL DEFAULT 0"),
            ],
        }
    changed = False
    for table, columns in migrations.items():
        if table not in table_names:
            continue
        existing = {col["name"] for col in inspector.get_columns(table)}
        for col_name, col_ddl in columns:
            if col_name not in existing:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}"))
                changed = True
    if changed:
        db.session.commit()


def _ensure_admin_account(app: Flask) -> None:
    from app.models.user import User

    admin_email = (app.config.get("ADMIN_EMAIL") or "").strip().lower()
    if not admin_email:
        return
    admin = User.query.filter_by(email=admin_email).first()
    if not admin:
        admin = User(
            email=admin_email,
            full_name=app.config.get("ADMIN_NAME") or "Quản trị viên",
            role="admin",
            is_active=True,
        )
        admin.set_password(app.config.get("ADMIN_PASSWORD") or "Admin@123456")
        db.session.add(admin)
        db.session.commit()
    elif admin.role != "admin" or not admin.is_active:
        admin.role = "admin"
        admin.is_active = True
        db.session.commit()


def _get_csrf_token() -> str:
    session.permanent = True
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def _register_error_handlers(app: Flask) -> None:
    def _respond(status_code: int, title: str, message: str, icon: str, hint: str):
        if is_api_request():
            return jsonify({"ok": False, "code": status_code, "error": title, "message": message}), status_code
        return render_template("errors/error.html", code=status_code, title=title, message=message, icon=icon, hint=hint), status_code

    @app.errorhandler(400)
    def bad_request_error(_err):
        return _respond(
            400,
            "Yêu cầu không hợp lệ hoặc phiên đã hết hạn",
            "Mã bảo mật phiên làm việc (CSRF) không khớp hoặc dữ liệu gửi lên bị thiếu. Hãy tải lại trang rồi thử lại.",
            "bi-shield-exclamation",
            "Hãy tải lại trang rồi thực hiện lại thao tác vừa rồi.",
        )

    @app.errorhandler(403)
    def forbidden_error(_err):
        return _respond(
            403,
            "Không có quyền truy cập",
            "Khu vực này chỉ dành cho Quản trị viên hoặc chủ sở hữu hợp lệ.",
            "bi-shield-lock-fill",
            "Đăng nhập bằng tài khoản Quản trị viên nếu bạn cần truy cập mục này.",
        )

    @app.errorhandler(404)
    def not_found_error(_err):
        return _respond(
            404,
            "Không tìm thấy trang yêu cầu",
            "Đường dẫn không tồn tại, bài học đang ẩn hoặc tính năng đang được Quản trị viên tạm tắt.",
            "bi-compass-fill",
            "Kiểm tra lại đường dẫn hoặc quay về Trang chủ để tiếp tục học tập.",
        )

    @app.errorhandler(413)
    def payload_too_large(_err):
        return _respond(
            413,
            "Tệp tải lên vượt quá dung lượng",
            "Hệ thống chỉ tiếp nhận tệp đính kèm tối đa 10 MB.",
            "bi-file-earmark-x-fill",
            "Hãy nén nhỏ ảnh hoặc chọn tệp nhẹ hơn rồi thử gửi lại.",
        )

    @app.errorhandler(500)
    def internal_error(err):
        app.logger.exception("Unhandled 500 error on %s %s", request.method, request.path, exc_info=err)
        db.session.rollback()
        return _respond(
            500,
            "Hệ thống gặp sự cố tạm thời",
            "Máy chủ vừa gặp ngoại lệ bất ngờ khi xử lý yêu cầu.",
            "bi-exclamation-triangle-fill",
            "Vui lòng tải lại trang hoặc kiểm tra nhật ký chạy máy chủ (docker logs capyhsk_web).",
        )


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.json.ensure_ascii = False
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Vui lòng đăng nhập để truy cập nội dung học tập và lưu tiến độ."
    login_manager.login_message_category = "info"

    oauth.init_app(app)
    oauth.register(
        name="google",
        client_id=app.config.get("GOOGLE_CLIENT_ID"),
        client_secret=app.config.get("GOOGLE_CLIENT_SECRET"),
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

    from app.models.user import User
    from app.models.community import Notification, Feedback
    from app.services.settings_service import SettingsService

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @app.before_request
    def _csrf_and_login_gate():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = session.get("_csrf_token")
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
            if not sent and request.is_json:
                json_body = request.get_json(silent=True)
                if isinstance(json_body, dict):
                    sent = json_body.get("csrf_token")
            if not expected or not sent or not secrets.compare_digest(str(expected), str(sent)):
                reason = "missing_session_token" if not expected else ("missing_sent_token" if not sent else "mismatch")
                app.logger.warning("CSRF 400 on %s %s (%s)", request.method, request.path, reason)
                abort(400)

        endpoint = request.endpoint or ""
        if endpoint in PUBLIC_ENDPOINTS or request.path.startswith("/static/") or request.path in ("/health", "/favicon.ico"):
            return None

        if not current_user.is_authenticated and SettingsService.is_feature_enabled("require_login"):
            if is_api_request():
                return jsonify({"ok": False, "error": "Vui lòng đăng nhập để sử dụng tính năng này."}), 401
            next_path = request.full_path.rstrip("?")
            return redirect(url_for("auth.login", next=next_path))
        return None

    @app.route("/health")
    def health_check():
        return jsonify({"status": "ok", "app": app.config.get("APP_NAME", "CapyHSK")})

    @app.route("/favicon.ico")
    def favicon_route():
        static_root = Path(app.static_folder)
        for rel in (
            "icons/brand/mascot-logo.png",
            "icons/brand/mascot-logo.webp",
            "icons/brand/favicon.ico",
            "icons/brand/favicon.svg",
        ):
            target = static_root / rel
            if target.exists():
                resp = send_from_directory(target.parent, target.name)
                resp.headers["Cache-Control"] = "public, max-age=86400"
                return resp
        return ("", 204)

    @app.context_processor
    def inject_ui_assets():
        static_root = Path(app.static_folder)
        mascot_file = None
        for candidate in (
            "icons/brand/mascot-logo.png",
            "icons/brand/mascot-logo.webp",
            "icons/brand/mascot-logo.svg",
            "icons/brand/favicon.svg",
        ):
            if (static_root / candidate).exists():
                mascot_file = candidate
                break

        favicon_file = mascot_file
        favicon_mime = "image/png"
        if favicon_file:
            if favicon_file.endswith(".png"):
                favicon_mime = "image/png"
            elif favicon_file.endswith(".webp"):
                favicon_mime = "image/webp"
            elif favicon_file.endswith(".ico"):
                favicon_mime = "image/x-icon"
            elif favicon_file.endswith(".svg"):
                favicon_mime = "image/svg+xml"

        unread_count = 0
        recent_notifs = []
        pending_fb_count = 0
        if current_user.is_authenticated:
            unread_count = Notification.query.filter_by(recipient_id=current_user.id, is_read=False).count()
            recent_notifs = (
                Notification.query.filter_by(recipient_id=current_user.id)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(8)
                .all()
            )
            if current_user.is_admin:
                pending_fb_count = Feedback.query.filter(Feedback.status.in_(["pending", "reviewing"])).count()

        return {
            "app_name": app.config.get("APP_NAME", "CapyHSK"),
            "csrf_token": _get_csrf_token(),
            "features": SettingsService.get_all_features(),
            "mascot_file": mascot_file,
            "favicon_file": favicon_file,
            "favicon_mime": favicon_mime,
            "has_offline_icons": (static_root / "vendor/bootstrap-icons/bootstrap-icons.min.css").exists(),
            "has_offline_hanzi": (static_root / "vendor/hanzi-writer/hanzi-writer.min.js").exists(),
            "unread_notif_count": unread_count,
            "recent_notifs": recent_notifs,
            "pending_fb_count": pending_fb_count,
        }

    from app.blueprints.auth import auth_bp
    from app.blueprints.main import main_bp
    from app.blueprints.practice import practice_bp
    from app.blueprints.manage import manage_bp
    from app.blueprints.admin import admin_bp
    from app.blueprints.community import community_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(practice_bp)
    app.register_blueprint(manage_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(community_bp)

    _register_error_handlers(app)

    with app.app_context():
        db.create_all()
        _auto_migrate_sqlite_schema()
        _ensure_admin_account(app)
        SettingsService.ensure_defaults()

    return app
