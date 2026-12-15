from functools import wraps
from flask import abort, jsonify, request
from flask_login import current_user
from app.services.settings_service import SettingsService


def is_api_request() -> bool:
    path = request.path or ""
    accept = request.headers.get("Accept", "")
    return "/api/" in path or request.is_json or "application/json" in accept


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_active or not current_user.is_admin:
            abort(403)
        return view_func(*args, **kwargs)

    return wrapped


def feature_required(feature_key: str):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not SettingsService.is_feature_enabled(feature_key):
                if is_api_request():
                    return jsonify({"ok": False, "error": "Tính năng này hiện đang được Quản trị viên tạm ẩn."}), 404
                abort(404)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
