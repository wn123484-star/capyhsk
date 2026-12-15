import json
import os
import threading
import time
import uuid
from app.extensions import db
from app.models.community import SystemSetting

_RR_LOCK = threading.Lock()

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
        SettingsService.get_groq_key_pool()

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
    def mask_secret(secret: str) -> str:
        s = (secret or "").strip()
        if not s:
            return ""
        if len(s) <= 10:
            return s[:2] + "••••" + s[-2:]
        return s[:6] + "••••••••" + s[-4:]

    # --- KHO NHIEU GROQ API KEY XOAY VONG (ROUND-ROBIN POOL) ---
    @staticmethod
    def get_groq_key_pool() -> list[dict]:
        raw = SettingsService.get("groq_api_keys", "").strip()
        pool: list[dict] = []
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and str(item.get("key") or "").strip():
                            pool.append(
                                {
                                    "id": str(item.get("id") or uuid.uuid4().hex[:10]),
                                    "key": str(item.get("key")).strip(),
                                    "label": str(item.get("label") or "Key Groq").strip()[:40],
                                    "enabled": bool(item.get("enabled", True)),
                                    "uses": int(item.get("uses") or 0),
                                    "errors": int(item.get("errors") or 0),
                                    "cooldown_until": int(item.get("cooldown_until") or 0),
                                    "last_status": str(item.get("last_status") or "ready"),
                                }
                            )
            except (json.JSONDecodeError, TypeError, ValueError):
                pool = []

        # Tu dong di tru key don cu (tu ban 10 hoac .env) sang pool neu pool dang trong
        if not pool:
            legacy = SettingsService.get("groq_api_key", "").strip() or (os.getenv("GROQ_API_KEY") or "").strip()
            if legacy:
                pool = [
                    {
                        "id": uuid.uuid4().hex[:10],
                        "key": legacy,
                        "label": "Key #1",
                        "enabled": True,
                        "uses": 0,
                        "errors": 0,
                        "cooldown_until": 0,
                        "last_status": "ready",
                    }
                ]
                SettingsService.save_groq_key_pool(pool, commit=True)
        return pool

    @staticmethod
    def save_groq_key_pool(pool: list[dict], commit: bool = True) -> None:
        SettingsService.set("groq_api_keys", json.dumps(pool, ensure_ascii=False), commit=commit)

    @staticmethod
    def add_groq_keys(raw_keys_text: str, custom_label: str = "") -> tuple[int, int]:
        tokens = [
            part.strip()
            for line in (raw_keys_text or "").splitlines()
            for part in line.split(",")
            if part.strip()
        ]
        pool = SettingsService.get_groq_key_pool()
        existing_keys = {item["key"] for item in pool}
        added = 0
        skipped = 0
        base_label = (custom_label or "").strip()[:32]

        for tok in tokens:
            if len(tok) < 12 or tok in existing_keys:
                skipped += 1
                continue
            existing_keys.add(tok)
            idx_num = len(pool) + 1
            lbl = f"{base_label} #{idx_num}" if (base_label and len(tokens) > 1) else (base_label or f"Key #{idx_num}")
            pool.append(
                {
                    "id": uuid.uuid4().hex[:10],
                    "key": tok,
                    "label": lbl[:40],
                    "enabled": True,
                    "uses": 0,
                    "errors": 0,
                    "cooldown_until": 0,
                    "last_status": "ready",
                }
            )
            added += 1

        if added > 0:
            SettingsService.save_groq_key_pool(pool, commit=True)
        return added, skipped

    @staticmethod
    def toggle_groq_key(key_id: str) -> tuple[bool, str]:
        pool = SettingsService.get_groq_key_pool()
        for item in pool:
            if item["id"] == key_id:
                item["enabled"] = not bool(item["enabled"])
                item["cooldown_until"] = 0
                SettingsService.save_groq_key_pool(pool, commit=True)
                return True, f"Đã {'bật' if item['enabled'] else 'tạm tắt'} {item['label']}."
        return False, "Không tìm thấy API Key cần thay đổi."

    @staticmethod
    def delete_groq_key(key_id: str) -> tuple[bool, str]:
        pool = SettingsService.get_groq_key_pool()
        new_pool = [item for item in pool if item["id"] != key_id]
        if len(new_pool) == len(pool):
            return False, "Không tìm thấy API Key cần xóa."
        SettingsService.save_groq_key_pool(new_pool, commit=False)
        if not new_pool:
            SettingsService.set("groq_api_key", "", commit=False)
        db.session.commit()
        return True, "Đã xóa API Key khỏi kho xoay vòng."

    @staticmethod
    def pick_rotated_groq_keys() -> list[dict]:
        """Tra ve danh sach Key dang bat theo dung thu tu xoay vong Round-Robin (bo qua key dang nghi 429 neu con key khac)."""
        now = int(time.time())
        with _RR_LOCK:
            pool = SettingsService.get_groq_key_pool()
            enabled = [k for k in pool if k.get("enabled")]
            if not enabled:
                return []

            ready = [k for k in enabled if int(k.get("cooldown_until") or 0) <= now]
            candidates = ready if ready else sorted(enabled, key=lambda x: int(x.get("cooldown_until") or 0))

            try:
                cur_idx = int(SettingsService.get("groq_rr_index", "0") or "0")
            except (TypeError, ValueError):
                cur_idx = 0

            start = cur_idx % len(candidates)
            rotated = candidates[start:] + candidates[:start]
            SettingsService.set("groq_rr_index", str((cur_idx + 1) % max(1, len(candidates))), commit=True)
            return rotated

    @staticmethod
    def mark_groq_key_result(key_id: str, ok: bool, status_code: int = 200) -> None:
        now = int(time.time())
        with _RR_LOCK:
            pool = SettingsService.get_groq_key_pool()
            changed = False
            for item in pool:
                if item["id"] == key_id:
                    if ok:
                        item["uses"] = int(item.get("uses") or 0) + 1
                        item["cooldown_until"] = 0
                        item["last_status"] = "ok"
                    else:
                        item["errors"] = int(item.get("errors") or 0) + 1
                        if status_code == 429:
                            item["cooldown_until"] = now + 65
                            item["last_status"] = "rate_limit"
                        elif status_code in (401, 403):
                            item["cooldown_until"] = now + 300
                            item["last_status"] = "auth_error"
                        else:
                            item["last_status"] = f"err_{status_code}"
                    changed = True
                    break
            if changed:
                SettingsService.save_groq_key_pool(pool, commit=True)

    @staticmethod
    def get_groq_api_key() -> str:
        rotated = SettingsService.pick_rotated_groq_keys()
        return rotated[0]["key"] if rotated else ""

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
