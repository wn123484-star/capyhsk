import json
import os
import re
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


def _clean_single_groq_token(raw_token: str) -> str:
    s = (raw_token or "").strip()
    if not s:
        return ""
    s = re.sub(r"^(?:export\s+)?[A-Za-z0-9_]*key[A-Za-z0-9_]*\s*=\s*", "", s, flags=re.IGNORECASE).strip()
    s = s.strip("\"'` ")
    if s.lower().startswith("bearer "):
        s = s[7:].strip()
    s = s.strip("\"'` ")
    return s


def _parse_groq_key_tokens(raw_keys_text: str) -> list[str]:
    parts = re.split(r"[\r\n,;]+", raw_keys_text or "")
    out: list[str] = []
    for part in parts:
        cleaned = _clean_single_groq_token(part)
        if cleaned:
            out.append(cleaned)
    return out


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
                            kval = _clean_single_groq_token(str(item.get("key") or ""))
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
                                        last_used_at=0,
                                    )
                                )
                except (json.JSONDecodeError, TypeError, ValueError):
                    pass

            single_legacy = _clean_single_groq_token(SettingsService.get("groq_api_key", ""))
            if len(single_legacy) >= 12 and not GroqApiKey.query.filter_by(api_key=single_legacy).first():
                db.session.add(GroqApiKey(label="Key #1", api_key=single_legacy, is_enabled=True, last_used_at=0))

            SettingsService.set("groq_pool_sql_migrated", "1")
            SettingsService.set("groq_api_keys", "")
            SettingsService.set("groq_api_key", "")
            db.session.commit()

        if SettingsService.get("groq_env_migrated", "0") != "1":
            env_key = _clean_single_groq_token(os.getenv("GROQ_API_KEY") or "")
            if len(env_key) >= 12 and not GroqApiKey.query.filter_by(api_key=env_key).first():
                db.session.add(GroqApiKey(label="Key ENV", api_key=env_key, is_enabled=True, last_used_at=0))
            SettingsService.set("groq_env_migrated", "1", commit=True)

    @staticmethod
    def list_groq_keys() -> list[GroqApiKey]:
        return GroqApiKey.query.order_by(GroqApiKey.id.asc()).all()

    @staticmethod
    def serialize_groq_pool() -> dict:
        now_ts = int(time.time())
        key_rows = SettingsService.list_groq_keys()
        pool = []
        for row in key_rows:
            cd_until = int(row.cooldown_until or 0)
            cd_rem = max(0, cd_until - now_ts)
            pool.append(
                {
                    "id": row.id,
                    "label": row.label,
                    "masked": SettingsService.mask_secret(row.api_key),
                    "enabled": bool(row.is_enabled),
                    "uses": int(row.uses_count or 0),
                    "errors": int(row.errors_count or 0),
                    "cooling": cd_rem > 0,
                    "cooldown_remaining": cd_rem,
                    "last_status": row.last_status or "ready",
                    "last_error": row.last_error or "",
                }
            )
        return {
            "active_count": sum(1 for x in pool if x["enabled"]),
            "total_count": len(pool),
            "pool": pool,
        }

    @staticmethod
    def add_groq_keys_detailed(raw_keys_text: str, custom_label: str = "") -> tuple[int, int, list[str]]:
        tokens = _parse_groq_key_tokens(raw_keys_text)
        if not tokens:
            return 0, 0, ["Chưa nhập khóa API nào."]

        existing_keys = {row.api_key for row in GroqApiKey.query.all()}
        base_count = len(existing_keys)
        added = 0
        skipped = 0
        reasons: list[str] = []
        base_label = (custom_label or "").strip()[:45]

        for idx, tok in enumerate(tokens, start=1):
            preview = SettingsService.mask_secret(tok) if len(tok) >= 8 else tok
            if not tok.startswith("gsk_"):
                skipped += 1
                reasons.append(f"Mục #{idx} ({preview}): không bắt đầu bằng gsk_.")
                continue
            if len(tok) < 16:
                skipped += 1
                reasons.append(f"Mục #{idx} ({preview}): quá ngắn (cần tối thiểu 16 ký tự).")
                continue
            if tok in existing_keys:
                skipped += 1
                reasons.append(f"Mục #{idx} ({preview}): đã tồn tại trong kho.")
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
                    last_used_at=0,
                )
            )
            added += 1

        if added > 0:
            db.session.commit()
        return added, skipped, reasons

    @staticmethod
    def add_groq_keys(raw_keys_text: str, custom_label: str = "") -> tuple[int, int]:
        added, skipped, _ = SettingsService.add_groq_keys_detailed(raw_keys_text, custom_label)
        return added, skipped

    @staticmethod
    def rename_groq_key(key_id: int, new_label: str) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key cần đổi nhãn."
        clean_lbl = (new_label or "").strip()[:60]
        if not clean_lbl:
            return False, "Nhãn mới không được để trống."
        old_lbl = row.label
        row.label = clean_lbl
        db.session.commit()
        return True, f"Đã đổi nhãn '{old_lbl}' thành '{clean_lbl}'."

    @staticmethod
    def reset_groq_key(key_id: int) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key cần đặt lại."
        row.is_enabled = True
        row.cooldown_until = 0
        row.errors_count = 0
        row.last_error = ""
        row.last_status = "ready"
        db.session.commit()
        return True, f"Đã mở lại ngay và xóa trạng thái lỗi cho {row.label}."

    @staticmethod
    def toggle_groq_key(key_id: int) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key cần thay đổi."
        row.is_enabled = not bool(row.is_enabled)
        row.cooldown_until = 0
        if row.is_enabled and row.last_status in ("disabled", "rate_limit", "auth_error"):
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
    def _next_lru_stamp() -> int:
        now_ms = int(time.time() * 1000)
        max_existing = db.session.query(db.func.max(GroqApiKey.last_used_at)).scalar() or 0
        return max(now_ms, int(max_existing) + 1)

    @staticmethod
    def pick_rotated_groq_keys() -> list[dict]:
        now = int(time.time())
        result: list[dict] = []
        with _RR_LOCK:
            enabled_rows = (
                GroqApiKey.query.filter_by(is_enabled=True)
                .order_by(GroqApiKey.last_used_at.asc(), GroqApiKey.id.asc())
                .all()
            )
            if enabled_rows:
                ready = [r for r in enabled_rows if int(r.cooldown_until or 0) <= now]
                candidates = (
                    ready
                    if ready
                    else sorted(enabled_rows, key=lambda x: (int(x.cooldown_until or 0), int(x.last_used_at or 0), x.id))
                )
                candidates[0].last_used_at = SettingsService._next_lru_stamp()
                db.session.commit()
                result = [{"id": r.id, "key": r.api_key, "label": r.label} for r in candidates]
        return result

    @staticmethod
    def mark_groq_key_result(key_id: int, ok: bool, status_code: int = 200, err_detail: str = "") -> None:
        now = int(time.time())
        with _RR_LOCK:
            row = db.session.get(GroqApiKey, int(key_id))
            if not row:
                return
            row.last_used_at = SettingsService._next_lru_stamp()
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
        limit = 40
        try:
            val = int(SettingsService.get("groq_daily_limit", "40") or "40")
            limit = min(500, max(5, val))
        except (TypeError, ValueError):
            limit = 40
        return limit

    @staticmethod
    def get_cached_groq_models() -> list[dict]:
        raw = SettingsService.get("groq_models_cache", "[]")
        models: list[dict] = []
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                models = data
        except (json.JSONDecodeError, TypeError, ValueError):
            models = []
        return models
