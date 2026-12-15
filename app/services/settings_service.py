import json
import os
import threading
import time
from app.extensions import db
from app.models.community import SystemSetting, GroqApiKey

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
        "label": "Luyện Nghe",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Đài nghe rảnh tay, nghe phản xạ 4 đáp án và nghe bài khóa ẩn phụ đề.",
    },
    {
        "key": "feat_dictation",
        "label": "Nghe Chép",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Nghe chép từ, câu ví dụ, bài khóa (gõ Hán tự, Pinyin hoặc ghép 1 tay).",
    },
    {
        "key": "feat_write",
        "label": "Luyện Viết & Đặt Câu",
        "group": "Tính năng trọng tâm",
        "default": True,
        "desc": "Ô Mễ tự cách chấm thứ tự nét kết hợp tự đặt câu chấm ngữ pháp AI.",
    },
    {
        "key": "feat_ai_grading",
        "label": "Trợ lý AI chấm ngữ pháp",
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
        SettingsService.migrate_legacy_groq_keys_once()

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
        rows = {
            row.key: row.value
            for row in SystemSetting.query.filter(SystemSetting.key.in_(list(DEFAULT_FEATURES.keys()))).all()
        }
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

    @staticmethod
    def migrate_legacy_groq_keys_once() -> None:
        migrated_flag = SettingsService.get("groq_pool_sql_migrated", "0")
        if migrated_flag != "1":
            raw_json = SettingsService.get("groq_api_keys", "").strip()
            if raw_json:
                try:
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, list):
                        for idx, item in enumerate(parsed, start=1):
                            if not isinstance(item, dict):
                                continue
                            kval = str(item.get("key") or "").strip()
                            if len(kval) >= 12 and not GroqApiKey.query.filter_by(api_key=kval).first():
                                db.session.add(
                                    GroqApiKey(
                                        label=str(item.get("label") or f"Key #{idx}").strip()[:60],
                                        api_key=kval,
                                        is_enabled=bool(item.get("enabled", True)),
                                        uses_count=int(item.get("uses") or 0),
                                        errors_count=int(item.get("errors") or 0),
                                        cooldown_until=int(item.get("cooldown_until") or 0),
                                        last_status=str(item.get("last_status") or "ready")[:40],
                                    )
                                )
                except (json.JSONDecodeError, TypeError, ValueError):
                    pass

            single_legacy = SettingsService.get("groq_api_key", "").strip()
            if len(single_legacy) >= 12 and not GroqApiKey.query.filter_by(api_key=single_legacy).first():
                db.session.add(GroqApiKey(label="Key #1", api_key=single_legacy, is_enabled=True))

            SettingsService.set("groq_pool_sql_migrated", "1")
            SettingsService.set("groq_api_keys", "")
            SettingsService.set("groq_api_key", "")
            db.session.commit()

        if SettingsService.get("groq_env_migrated", "0") != "1":
            env_key = (os.getenv("GROQ_API_KEY") or "").strip()
            if len(env_key) >= 12 and not GroqApiKey.query.filter_by(api_key=env_key).first():
                db.session.add(GroqApiKey(label="Key ENV", api_key=env_key, is_enabled=True))
            SettingsService.set("groq_env_migrated", "1", commit=True)

    @staticmethod
    def list_groq_keys() -> list[GroqApiKey]:
        return GroqApiKey.query.order_by(GroqApiKey.id.asc()).all()

    @staticmethod
    def add_groq_keys(raw_keys_text: str, custom_label: str = "") -> tuple[int, int]:
        tokens = [
            part.strip()
            for line in (raw_keys_text or "").splitlines()
            for part in line.split(",")
            if part.strip()
        ]
        existing_keys = {row.api_key for row in GroqApiKey.query.all()}
        base_count = len(existing_keys)
        added = 0
        skipped = 0
        base_label = (custom_label or "").strip()[:45]

        for tok in tokens:
            if len(tok) < 12 or tok in existing_keys:
                skipped += 1
                continue
            existing_keys.add(tok)
            seq = base_count + added + 1
            lbl = f"{base_label} #{seq}" if (base_label and len(tokens) > 1) else (base_label or f"Key #{seq}")
            db.session.add(
                GroqApiKey(
                    label=lbl[:60],
                    api_key=tok,
                    is_enabled=True,
                    last_status="ready",
                )
            )
            added += 1

        if added > 0:
            db.session.commit()
        return added, skipped

    @staticmethod
    def toggle_groq_key(key_id: int) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key cần thay đổi."
        row.is_enabled = not bool(row.is_enabled)
        row.cooldown_until = 0
        if row.is_enabled and row.last_status == "disabled":
            row.last_status = "ready"
        db.session.commit()
        return True, f"Đã {'bật' if row.is_enabled else 'tạm tắt'} {row.label}."

    @staticmethod
    def delete_groq_key(key_id: int) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key cần xóa."
        lbl = row.label
        db.session.delete(row)
        db.session.commit()
        return True, f"Đã xóa {lbl} khỏi kho xoay vòng."

    @staticmethod
    def pick_rotated_groq_keys() -> list[dict]:
        now = int(time.time())
        with _RR_LOCK:
            enabled_rows = GroqApiKey.query.filter_by(is_enabled=True).order_by(GroqApiKey.id.asc()).all()
            if not enabled_rows:
                return []

            ready = [r for r in enabled_rows if int(r.cooldown_until or 0) <= now]
            candidates = ready if ready else sorted(enabled_rows, key=lambda x: int(x.cooldown_until or 0))

            try:
                cur_idx = int(SettingsService.get("groq_rr_index", "0") or "0")
            except (TypeError, ValueError):
                cur_idx = 0

            start = cur_idx % len(candidates)
            rotated_rows = candidates[start:] + candidates[:start]
            SettingsService.set("groq_rr_index", str((cur_idx + 1) % max(1, len(candidates))), commit=True)

            return [{"id": r.id, "key": r.api_key, "label": r.label} for r in rotated_rows]

    @staticmethod
    def mark_groq_key_result(key_id: int, ok: bool, status_code: int = 200, err_detail: str = "") -> None:
        now = int(time.time())
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return
        if ok:
            row.uses_count = int(row.uses_count or 0) + 1
            row.cooldown_until = 0
            row.last_status = "ok"
            row.last_error = ""
        else:
            row.errors_count = int(row.errors_count or 0) + 1
            row.last_error = str(err_detail or f"HTTP {status_code}")[:200]
            if status_code == 429:
                row.cooldown_until = now + 65
                row.last_status = "rate_limit"
            elif status_code in (401, 403):
                row.cooldown_until = now + 300
                row.last_status = "auth_error"
            else:
                row.last_status = f"err_{status_code}"
        db.session.commit()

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
