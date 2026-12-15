import hashlib
import json
import re
import requests
from app.extensions import db
from app.models.community import AiGradeCache, PracticeLog, GroqApiKey
from app.services.settings_service import SettingsService
from app.utils.time_utils import vn_start_of_today_utc_naive

GROQ_BASE_URL = "https://api.groq.com/openai/v1"

EXCLUDED_MODEL_TOKENS = (
    "whisper",
    "tts",
    "orpheus",
    "playai",
    "guard",
    "moderation",
    "safeguard",
    "embed",
    "rerank",
    "distil-whisper",
)

LOW_TOKEN_PRIORITY_PATTERNS = [
    ("llama-3.1-8b-instant", 1, "Siêu nhanh, ít token nhất (Khuyên dùng Free)"),
    ("llama-3.3-70b-versatile", 2, "Chấm ngữ pháp HSK chuẩn, không tốn token suy luận"),
    ("llama-4-scout", 3, "Đời mới, cân bằng tốc độ & ngữ pháp"),
    ("qwen-2.5", 4, "Tối ưu tiếng Trung"),
    ("gemma2-9b", 5, "Nhẹ & phản hồi nhanh"),
    ("llama3-8b", 6, "Nhẹ, tiết kiệm token"),
    ("gpt-oss-20b", 7, "Trả JSON ổn định (chế độ suy luận thấp)"),
    ("qwen/qwen3-32b", 8, "Mạnh tiếng Trung (mô hình suy luận)"),
    ("gpt-oss-120b", 9, "Mô hình lớn, chấm sâu"),
]


def _score_model_priority(model_id: str) -> tuple[int, str]:
    mid = (model_id or "").lower()
    for pat, rank, tag in LOW_TOKEN_PRIORITY_PATTERNS:
        if pat in mid:
            return rank, tag
    if "8b" in mid or "7b" in mid or "9b" in mid or "mini" in mid or "instant" in mid:
        return 10, "Nhẹ, ít token"
    return 50, "Mô hình chat khả dụng"


def _is_reasoning_model(model_id: str) -> bool:
    mid = (model_id or "").lower()
    return ("gpt-oss" in mid) or ("qwen3" in mid) or ("deepseek-r1" in mid)


def _contains_target_word(target_word: str, sentence: str) -> bool:
    clean_w = (target_word or "").strip()
    if not clean_w:
        return True
    if clean_w in sentence:
        return True
    hanzi_chars = [ch for ch in clean_w if "\u4e00" <= ch <= "\u9fff"]
    if len(hanzi_chars) >= 2:
        pos = 0
        for ch in hanzi_chars:
            found = sentence.find(ch, pos)
            if found == -1:
                return False
            pos = found + 1
        return True
    return False


def _extract_json_object(raw_text: str) -> dict | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError, ValueError):
            return None
    return None


def _clamp_int(val, lo: int, hi: int, default: int = 0) -> int:
    try:
        return min(hi, max(lo, int(round(float(val)))))
    except (TypeError, ValueError):
        return default


class AiService:
    @staticmethod
    def test_single_key(key_id: int) -> tuple[bool, str]:
        row = db.session.get(GroqApiKey, int(key_id))
        if not row:
            return False, "Không tìm thấy API Key."
        try:
            resp = requests.get(
                f"{GROQ_BASE_URL}/models",
                headers={"Authorization": f"Bearer {row.api_key}"},
                timeout=12,
            )
        except requests.RequestException as exc:
            SettingsService.mark_groq_key_result(row.id, ok=False, status_code=504, err_detail=str(exc))
            return False, f"{row.label}: Lỗi kết nối mạng ({exc})."

        if resp.status_code == 200:
            payload = resp.json() if resp.content else {}
            cnt = len(payload.get("data") or [])
            SettingsService.mark_groq_key_result(row.id, ok=True, status_code=200)
            return True, f"{row.label} hoạt động tốt ({cnt} mô hình khả dụng)."
        if resp.status_code == 401:
            SettingsService.mark_groq_key_result(row.id, ok=False, status_code=401, err_detail="Invalid API Key")
            return False, f"{row.label}: API Key không hợp lệ hoặc đã bị thu hồi (401)."
        if resp.status_code == 429:
            SettingsService.mark_groq_key_result(row.id, ok=False, status_code=429, err_detail="Rate limit")
            return False, f"{row.label}: Đang chạm hạn mức tần suất (429)."
        SettingsService.mark_groq_key_result(row.id, ok=False, status_code=resp.status_code, err_detail=resp.text[:120])
        return False, f"{row.label}: Groq trả mã {resp.status_code}."

    @staticmethod
    def discover_available_models(api_key: str | None = None) -> tuple[bool, list[dict], str]:
        candidates = (
            [{"id": None, "key": api_key.strip(), "label": "Key vừa nhập"}]
            if (api_key and api_key.strip())
            else SettingsService.pick_rotated_groq_keys()
        )
        if not candidates:
            return False, [], "Chưa có Groq API Key nào trong kho xoay vòng."

        last_err = "Không kết nối được tới Groq API."
        for key_entry in candidates:
            key = key_entry["key"]
            try:
                resp = requests.get(
                    f"{GROQ_BASE_URL}/models",
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=12,
                )
            except requests.RequestException as exc:
                if key_entry["id"] is not None:
                    SettingsService.mark_groq_key_result(key_entry["id"], ok=False, status_code=504, err_detail=str(exc))
                last_err = f"Lỗi mạng với {key_entry['label']}: {exc}"
                continue

            if resp.status_code != 200:
                if key_entry["id"] is not None:
                    SettingsService.mark_groq_key_result(
                        key_entry["id"], ok=False, status_code=resp.status_code, err_detail=resp.text[:120]
                    )
                last_err = f"{key_entry['label']} trả mã {resp.status_code}"
                continue

            payload = resp.json() if resp.content else {}
            raw_models = payload.get("data") or []
            usable: list[dict] = []

            for item in raw_models:
                mid = str(item.get("id") or "").strip()
                if not mid:
                    continue
                low = mid.lower()
                if any(bad in low for bad in EXCLUDED_MODEL_TOKENS):
                    continue
                if item.get("active") is False:
                    continue
                rank, note = _score_model_priority(mid)
                usable.append(
                    {
                        "id": mid,
                        "owned_by": str(item.get("owned_by") or "Groq"),
                        "context_window": int(item.get("context_window") or 0),
                        "priority": rank,
                        "note": note,
                    }
                )

            usable.sort(key=lambda x: (x["priority"], x["id"]))
            if not usable:
                return False, [], "Không tìm thấy mô hình chat khả dụng nào trên khóa Groq này."

            SettingsService.set("groq_models_cache", json.dumps(usable, ensure_ascii=False))
            cur_model = SettingsService.get_groq_model()
            usable_ids = {m["id"] for m in usable}
            if not cur_model or cur_model not in usable_ids:
                SettingsService.set("groq_model", usable[0]["id"])
            db.session.commit()
            return True, usable, f"Tìm thấy {len(usable)} mô hình (qua {key_entry['label']}). Ưu tiên gợi ý: {usable[0]['id']}."

        return False, [], f"Tất cả API Key đều không quét được mô hình ({last_err})."

    @staticmethod
    def _normalize_result(
        parsed: dict,
        target_hanzi: str,
        sentence_zh: str,
        model_name: str,
        tokens_used: int,
        cached: bool,
        key_label: str = "",
    ) -> dict:
        sub = parsed.get("subscores") if isinstance(parsed.get("subscores"), dict) else {}
        s_word = _clamp_int(sub.get("word_usage"), 0, 30, 20)
        s_gram = _clamp_int(sub.get("grammar"), 0, 35, 25)
        s_spell = _clamp_int(sub.get("spelling"), 0, 20, 15)
        s_nat = _clamp_int(sub.get("naturalness"), 0, 15, 10)
        total = _clamp_int(parsed.get("score"), 0, 100, s_word + s_gram + s_spell + s_nat)
        if abs(total - (s_word + s_gram + s_spell + s_nat)) > 15:
            total = s_word + s_gram + s_spell + s_nat

        verdict = "Xuất sắc" if total >= 85 else ("Đạt (Khá)" if total >= 70 else "Cần chỉnh sửa")
        raw_fb = (
            parsed.get("feedback_vi")
            or parsed.get("feedback")
            or parsed.get("comment")
            or parsed.get("explanation")
            or ""
        )
        feedback_vi = str(raw_fb).strip()[:500]
        if not feedback_vi:
            feedback_vi = (
                "Câu đúng ngữ pháp, dùng từ tự nhiên và rõ ý!"
                if total >= 85
                else (
                    "Câu cơ bản đúng ý, có thể tham khảo câu gợi ý bên dưới cho mượt hơn."
                    if total >= 70
                    else "Câu có lỗi ngữ pháp hoặc cách dùng từ, hãy xem câu sửa bên dưới."
                )
            )

        return {
            "ok": True,
            "score": total,
            "verdict": verdict,
            "subscores": {
                "word_usage": s_word,
                "grammar": s_gram,
                "spelling": s_spell,
                "naturalness": s_nat,
            },
            "feedback_vi": feedback_vi,
            "corrected_zh": str(parsed.get("corrected_zh") or sentence_zh).strip()[:200],
            "corrected_pinyin": str(parsed.get("corrected_pinyin") or "").strip()[:260],
            "corrected_vi": str(parsed.get("corrected_vi") or "").strip()[:260],
            "target_word": target_hanzi,
            "model": model_name,
            "key_label": key_label,
            "tokens_used": int(tokens_used or 0),
            "cached": cached,
        }

    @staticmethod
    def grade_sentence(
        user,
        target_hanzi: str,
        target_pinyin: str,
        target_meaning: str,
        sentence_zh: str,
        grammar_focus: str = "",
        is_admin_test: bool = False,
        bypass_cache: bool = False,
    ) -> dict:
        clean_sent = (sentence_zh or "").strip()
        clean_word = (target_hanzi or "").strip()

        if not clean_sent:
            return {"ok": False, "precheck": True, "http_status": 200, "tokens_used": 0, "error": "Hãy nhập câu tiếng Trung bạn tự đặt trước khi bấm chấm."}
        if len(clean_sent) > 120:
            return {"ok": False, "precheck": True, "http_status": 200, "tokens_used": 0, "error": "Câu quá dài (tối đa 120 ký tự)."}
        if len(re.findall(r"[\u4e00-\u9fff]", clean_sent)) < 2:
            return {"ok": False, "precheck": True, "http_status": 200, "tokens_used": 0, "error": "Hãy gõ câu bằng chữ Hán (tối thiểu 2 chữ Hán)."}
        if clean_word and not _contains_target_word(clean_word, clean_sent):
            return {
                "ok": False,
                "precheck": True,
                "http_status": 200,
                "tokens_used": 0,
                "error": f"Câu bạn đặt chưa chứa từ mục tiêu “{clean_word}” (chưa tốn token AI).",
            }

        rotated_keys = SettingsService.pick_rotated_groq_keys()
        if not rotated_keys:
            return {
                "ok": False,
                "http_status": 503,
                "error": "Quản trị viên chưa thêm Groq API Key nào trong trang Quản trị Admin. Bạn có thể chuyển sang tab 'Chép câu mẫu'.",
            }

        model_name = SettingsService.get_groq_model()
        if not model_name:
            ok_disc, models, err_disc = AiService.discover_available_models()
            if not ok_disc or not models:
                return {"ok": False, "http_status": 503, "error": f"Chưa chọn được mô hình Groq khả dụng: {err_disc}"}
            model_name = models[0]["id"]

        norm_for_key = re.sub(r"\s+", "", clean_sent)
        cache_key = hashlib.sha256(f"{clean_word}|{norm_for_key}|{model_name}".encode("utf-8")).hexdigest()
        if not bypass_cache and not is_admin_test:
            cached_row = AiGradeCache.query.filter_by(cache_key=cache_key).first()
            if cached_row:
                parsed_cache = _extract_json_object(cached_row.result_json)
                if parsed_cache:
                    return AiService._normalize_result(
                        parsed_cache, clean_word, clean_sent, model_name, tokens_used=0, cached=True, key_label="Cache"
                    )

        if not is_admin_test and user and getattr(user, "is_authenticated", False) and not user.is_admin:
            limit = SettingsService.get_groq_daily_limit()
            start_of_day_utc = vn_start_of_today_utc_naive()
            used_today = PracticeLog.query.filter(
                PracticeLog.user_id == user.id,
                PracticeLog.mode == "ai_sentence",
                PracticeLog.created_at >= start_of_day_utc,
            ).count()
            if used_today >= limit:
                return {
                    "ok": False,
                    "http_status": 429,
                    "error": f"Bạn đã dùng hết {limit} lượt chấm AI hôm nay. Hãy quay lại ngày mai hoặc dùng Chép câu mẫu.",
                }

        system_prompt = (
            "Bạn là giáo viên tiếng Trung HSK 3. Chấm câu học viên tự đặt theo 4 tiêu chí. "
            "CHỈ trả về 1 JSON hợp lệ (không markdown) với ĐẦY ĐỦ 7 khóa: "
            '{"score":0-100,"subscores":{"word_usage":0-30,"grammar":0-35,"spelling":0-20,"naturalness":0-15},'
            '"feedback_vi":"nhận xét tiếng Việt cụ thể 1-2 câu về ngữ pháp/từ vựng (bắt buộc không để trống)",'
            '"corrected_zh":"câu tiếng Trung chuẩn tự nhiên","corrected_pinyin":"pinyin chuẩn","corrected_vi":"dịch tiếng Việt"}.'
        )
        user_prompt = f"Từ mục tiêu: {clean_word} ({target_pinyin}: {target_meaning})."
        if grammar_focus:
            user_prompt += f" Trọng tâm bài: {grammar_focus[:90]}."
        user_prompt += f" Câu học viên đặt: {clean_sent}"

        base_body = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_completion_tokens": 520 if _is_reasoning_model(model_name) else 320,
            "response_format": {"type": "json_object"},
        }
        if _is_reasoning_model(model_name):
            base_body["reasoning_effort"] = "low"

        last_err = "Không nhận được phản hồi hợp lệ từ Groq."
        saw_rate_limit = False
        for key_entry in rotated_keys:
            req_body = dict(base_body)
            headers = {"Authorization": f"Bearer {key_entry['key']}", "Content-Type": "application/json"}
            try:
                resp = requests.post(f"{GROQ_BASE_URL}/chat/completions", headers=headers, json=req_body, timeout=20)
                if resp.status_code == 400 and (
                    "reasoning_effort" in (resp.text or "").lower() or "response_format" in (resp.text or "").lower()
                ):
                    req_body.pop("reasoning_effort", None)
                    req_body.pop("response_format", None)
                    resp = requests.post(f"{GROQ_BASE_URL}/chat/completions", headers=headers, json=req_body, timeout=20)
            except requests.RequestException as exc:
                SettingsService.mark_groq_key_result(key_entry["id"], ok=False, status_code=504, err_detail=str(exc))
                last_err = f"Gián đoạn kết nối ở {key_entry['label']}: {exc}"
                continue

            if resp.status_code == 429:
                saw_rate_limit = True
                SettingsService.mark_groq_key_result(key_entry["id"], ok=False, status_code=429, err_detail="429 Rate Limit")
                last_err = f"{key_entry['label']} tạm chạm hạn mức (429)."
                continue
            if resp.status_code in (401, 403):
                SettingsService.mark_groq_key_result(
                    key_entry["id"], ok=False, status_code=resp.status_code, err_detail=f"HTTP {resp.status_code}"
                )
                last_err = f"{key_entry['label']} bị từ chối ({resp.status_code})."
                continue
            if resp.status_code != 200:
                SettingsService.mark_groq_key_result(
                    key_entry["id"], ok=False, status_code=resp.status_code, err_detail=resp.text[:120]
                )
                last_err = f"Mô hình trả lỗi ({resp.status_code}) ở {key_entry['label']}."
                continue

            data = resp.json() if resp.content else {}
            choices = data.get("choices") or []
            raw_content = choices[0].get("message", {}).get("content", "") if choices else ""
            usage = data.get("usage") or {}
            tokens_used = int(usage.get("total_tokens") or 0)

            parsed = _extract_json_object(raw_content)
            if not parsed:
                last_err = "Mô hình trả định dạng chưa chuẩn JSON."
                continue

            SettingsService.mark_groq_key_result(key_entry["id"], ok=True, status_code=200)
            normalized = AiService._normalize_result(
                parsed,
                clean_word,
                clean_sent,
                model_name,
                tokens_used=tokens_used,
                cached=False,
                key_label=key_entry["label"],
            )
            if not is_admin_test:
                try:
                    old_cache = AiGradeCache.query.filter_by(cache_key=cache_key).first()
                    if old_cache:
                        old_cache.result_json = json.dumps(normalized, ensure_ascii=False)
                    else:
                        db.session.add(
                            AiGradeCache(
                                cache_key=cache_key,
                                target_word=clean_word[:60],
                                sentence_zh=clean_sent[:300],
                                model_name=model_name[:120],
                                result_json=json.dumps(normalized, ensure_ascii=False),
                            )
                        )
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            return normalized

        return {
            "ok": False,
            "http_status": 429 if saw_rate_limit else 503,
            "error": f"Toàn bộ {len(rotated_keys)} Key Groq đều tạm bận hoặc lỗi ({last_err}). Vui lòng thử lại sau ít giây.",
        }
