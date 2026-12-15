import json
import os
from app.extensions import db
from app.models.community import SystemSetting

FEATURE_META = [
    {
        "key": "require_login",
        "label": "Bắt buộc đăng nhập mới xem & học được nội dung",
        "group": "Truy cập & Bảo mật",
        "default": True,
        "desc": "Chuyển khách chưa đăng nhập sang trang /login và khóa các API công khai.",
    },
    {
        "key": "feat_listen",
        "label": "Phòng Luyện Nghe (Google TTS)",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Đài nghe rảnh tay, nghe phản xạ 4 đáp án và nghe bài khóa ẩn phụ đề.",
    },
    {
        "key": "feat_dictation",
        "label": "Phòng Nghe Chép Chính Tả",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Nghe chép từ, câu ví dụ, bài khóa (gõ Hán tự, Pinyin hoặc ghép 1 tay).",
    },
    {
        "key": "feat_write",
        "label": "Phòng Luyện Viết Nét & Tự Đặt Câu",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Ô Mễ tự cách chấm thứ tự nét kết hợp tự đặt câu chấm ngữ pháp AI.",
    },
    {
        "key": "feat_ai_grading",
        "label": "Chấm ngữ pháp câu tự đặt bằng Groq AI",
        "group": "Trí tuệ nhân tạo",
        "default": True,
        "desc": "Cho phép học viên tự nghĩ câu với từ đang học và nhận chấm điểm 4 tiêu chí.",
    },
    {
        "key": "feat_flashcards",
        "label": "Flashcard 3D SRS",
        "group": "Tính năng mở rộng (mặc định tắt)",
        "default": False,
        "desc": "Thẻ lật 3D ôn tập theo lịch SM-2.",
    },
    {
        "key": "feat_analytics",
        "label": "Phân tích & Từ khó",
        "group": "Tính năng mở rộng (mặc định tắt)",
        "default": False,
        "desc": "Biểu đồ thống kê 7 ngày và phân bổ cấp độ từ vựng.",
    },
    {
        "key": "feat_sentences",
        "label": "Ghép câu HSK 3 (连词成句)",
        "group": "Tính năng mở rộng (mặc định tắt)",
        "default": False,
        "desc": "Phòng luyện sắp xếp cụm từ thành câu và điền chữ Hán theo Pinyin.",
    },
    {
        "key": "feat_game",
        "label": "Game phản xạ",
        "group": "Tính năng bổ trợ",
        "default": True,
        "desc": "Trò chơi chọn nghĩa nhanh luyện phản xạ.",
    },
    {
        "key": "feat_exam",
        "label": "Phòng Thi thử HSK 3",
        "group": "Tính năng bổ trợ",
        "default": True,
        "desc": "Đề kiểm tra tổng hợp 3 phần Nghe – Đọc – Viết có lưu lịch sử.",
    },
    {
        "key": "feat_history",
        "label": "Lịch sử học tập & Điểm danh tháng",
        "group": "Tính năng bổ trợ",
        "default": True,
        "desc": "Xem lại nhật ký luyện tập, câu sai và lịch chuyên cần theo tháng.",
    },
    {
        "key": "feat_leaderboard",
        "label": "Bảng xếp hạng",
        "group": "Tính năng bổ trợ",
        "default": True,
        "desc": "Xếp hạng XP và chuỗi ngày học giữa các học viên.",
    },
    {
        "key": "feat_worksheet",
        "label": "In phiếu tập viết Mễ tự cách A4",
        "group": "Tính năng bổ trợ",
        "default": True,
        "desc": "Nút tạo phiếu luyện viết giấy A4 / lưu PDF trong từng bài học.",
    },
]

DEFAULT_FEATURES = {item["key"]: item["default"] for item in FEATURE_META}


class SettingsService:
    @staticmethod
    def ensure_defaults() -> None:
        existing = {row.key for row in SystemSetting.query.all()}
        changed = False
        for key, default_val in DEFAULT_FEATURES.items():
            if key not in existing:
                db.session.add(SystemSetting(key=key, value="1" if default_val else "0"))
                changed = True
        if "groq_daily_limit" not in existing:
            db.session.add(SystemSetting(key="groq_daily_limit", value="40"))
            changed = True
        if changed:
            db.session.commit()

    @staticmethod
    def get(key: str, default: str = "") -> str:
        row = db.session.get(SystemSetting, key)
        if row is None:
            return default
        return row.value if row.value is not None else default

    @staticmethod
    def set(key: str, value: str, commit: bool = False) -> None:
        row = db.session.get(SystemSetting, key)
        if row is None:
            row = SystemSetting(key=key, value=str(value))
            db.session.add(row)
        else:
            row.value = str(value)
        if commit:
            db.session.commit()

    @staticmethod
    def is_feature_enabled(key: str) -> bool:
        default_val = DEFAULT_FEATURES.get(key, True)
        raw = SettingsService.get(key, "1" if default_val else "0").strip().lower()
        return raw in ("1", "true", "yes", "on")

    @staticmethod
    def get_all_features() -> dict[str, bool]:
        rows = {row.key: row.value for row in SystemSetting.query.filter(SystemSetting.key.in_(list(DEFAULT_FEATURES.keys()))).all()}
        out: dict[str, bool] = {}
        for key, default_val in DEFAULT_FEATURES.items():
            if key in rows:
                out[key] = (rows[key] or "").strip().lower() in ("1", "true", "yes", "on")
            else:
                out[key] = default_val
        return out

    @staticmethod
    def get_groq_api_key() -> str:
        stored = SettingsService.get("groq_api_key", "").strip()
        if stored:
            return stored
        return (os.getenv("GROQ_API_KEY") or "").strip()

    @staticmethod
    def get_groq_model() -> str:
        return SettingsService.get("groq_model", "").strip()

    @staticmethod
    def get_groq_daily_limit() -> int:
        try:
            val = int(SettingsService.get("groq_daily_limit", "40") or "40")
            return min(500, max(5, val))
        except (TypeError, ValueError):
            return 40

    @staticmethod
    def get_cached_groq_models() -> list[dict]:
        raw = SettingsService.get("groq_models_cache", "[]")
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

    @staticmethod
    def mask_secret(secret: str) -> str:
        s = (secret or "").strip()
        if not s:
            return ""
        if len(s) <= 10:
            return s[:2] + "••••" + s[-2:]
        return s[:6] + "••••••••" + s[-4:]
