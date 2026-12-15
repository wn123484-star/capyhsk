from datetime import datetime, date
import hashlib
import json
import re
import requests
from app.extensions import db
from app.models.community import AiGradeCache, PracticeLog
from app.services.settings_service import SettingsService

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
    ("llama-3.1-8b-instant", 1, "Nhanh, nhẹ & tiết kiệm token nhất (Khuyên dùng Free)"),
    ("qwen/qwen3-32b", 2, "Mạnh tiếng Trung & ngữ pháp HSK"),
    ("qwen-2.5", 3, "Tối ưu tiếng Trung"),
    ("gpt-oss-20b", 4, "Nhẹ, trả JSON ổn định"),
    ("gemma2-9b", 5, "Nhẹ & phản hồi nhanh"),
    ("llama3-8b", 6, "Nhẹ, tiết kiệm token"),
    ("llama-4-scout", 7, "Đời mới, cân bằng tốc độ & ngữ pháp"),
    ("llama-3.3-70b-versatile", 8, "Chấm ngữ pháp sâu (tốn hạn mức hơn bản 8B)"),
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


def _extract_json_object(raw_text: str) -> dict | None:
    text = (raw_text or "").strip()
    if not text:
        return None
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
    def discover_available_models(api_key: str | None = None) -> tuple[bool, list[dict], str]:
        key = (api_key or SettingsService.get_groq_api_key()).strip()
        if not key:
            return False, [], "Chưa cấu hình Groq API Key."

        try:
            resp = requests.get(
                f"{GROQ_BASE_URL}/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=12,
            )
        except requests.RequestException as exc:
            return False, [], f"Không kết nối được tới Groq API: {exc}"

        if resp.status_code == 401:
            return False, [], "Groq API Key không hợp lệ hoặc đã bị thu hồi (401)."
        if resp.status_code != 200:
            return False, [], f"Groq API trả mã lỗi {resp.status_code}: {resp.text[:160]}"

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

        return True, usable, f"Tìm thấy {len(usable)} mô hình khả dụng. Đã ưu tiên gợi ý: {usable[0]['id']}."

    @staticmethod
    def _normalize_result(parsed: dict, target_hanzi: str, sentence_zh: str, model_name: str, tokens_used: int, cached: bool) -> dict:
        sub = parsed.get("subscores") if isinstance(parsed.get("subscores"), dict) else {}
        s_word = _clamp_int(sub.get("word_usage"), 0, 30, 20)
        s_gram = _clamp_int(sub.get("grammar"), 0, 35, 25)
        s_spell = _clamp_int(sub.get("spelling"), 0, 20, 15)
        s_nat = _clamp_int(sub.get("naturalness"), 0, 15, 10)
        total = _clamp_int(parsed.get("score"), 0, 100, s_word + s_gram + s_spell + s_nat)
        if abs(total - (s_word + s_gram + s_spell + s_nat)) > 15:
            total = s_word + s_gram + s_spell + s_nat

        verdict = "Xuất sắc" if total >= 85 else ("Đạt (Khá)" if total >= 70 else "Cần chỉnh sửa")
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
            "feedback_vi": str(parsed.get("feedback_vi") or "Câu đã được chấm điểm.").strip()[:500],
            "corrected_zh": str(parsed.get("corrected_zh") or sentence_zh).strip()[:200],
            "corrected_pinyin": str(parsed.get("corrected_pinyin") or "").strip()[:260],
            "corrected_vi": str(parsed.get("corrected_vi") or "").strip()[:260],
            "target_word": target_hanzi,
            "model": model_name,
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
    ) -> dict:
        clean_sent = (sentence_zh or "").strip()
        clean_word = (target_hanzi or "").strip()

        # 1. Pre-check quy tac (0 token)
        if not clean_sent:
            return {"ok": False, "precheck": True, "tokens_used": 0, "error": "Hãy nhập câu tiếng Trung bạn tự đặt trước khi bấm chấm."}
        if len(clean_sent) > 120:
            return {"ok": False, "precheck": True, "tokens_used": 0, "error": "Câu quá dài (tối đa 120 ký tự để tối ưu chấm ngữ pháp)."}
        zh_chars = re.findall(r"[\u4e00-\u9fff]", clean_sent)
        if len(zh_chars) < 2:
            return {"ok": False, "precheck": True, "tokens_used": 0, "error": "Hãy gõ câu bằng chữ Hán (tối thiểu 2 chữ Hán)."}
        if clean_word and clean_word not in clean_sent:
            return {
                "ok": False,
                "precheck": True,
                "tokens_used": 0,
                "error": f"Câu bạn đặt chưa chứa từ mục tiêu “{clean_word}”. Hãy thêm từ này vào câu rồi chấm lại (chưa tốn token AI).",
            }

        api_key = SettingsService.get_groq_api_key()
        if not api_key:
            return {
                "ok": False,
                "error": "Quản trị viên chưa cấu hình Groq API Key trong trang Quản trị Admin. Bạn có thể chuyển sang tab 'Chép đúng câu mẫu' để luyện trước.",
            }

        model_name = SettingsService.get_groq_model()
        if not model_name:
            ok_disc, models, err_disc = AiService.discover_available_models(api_key)
            if not ok_disc or not models:
                return {"ok": False, "error": f"Chưa chọn được mô hình Groq khả dụng: {err_disc}"}
            model_name = models[0]["id"]

        # 2. Kiem tra bo nho dem AiGradeCache (0 token neu trung cau)
        norm_for_key = re.sub(r"\s+", "", clean_sent)
        cache_key = hashlib.sha256(f"{clean_word}|{norm_for_key}|{model_name}".encode("utf-8")).hexdigest()
        cached_row = AiGradeCache.query.filter_by(cache_key=cache_key).first()
        if cached_row:
            parsed_cache = _extract_json_object(cached_row.result_json)
            if parsed_cache:
                return AiService._normalize_result(parsed_cache, clean_word, clean_sent, model_name, tokens_used=0, cached=True)

        # 3. Kiem tra han muc ngay cua hoc vien (bo qua neu Admin dang test)
        if not is_admin_test and user and getattr(user, "is_authenticated", False) and not user.is_admin:
            limit = SettingsService.get_groq_daily_limit()
            start_of_day = datetime.combine(date.today(), datetime.min.time())
            used_today = PracticeLog.query.filter(
                PracticeLog.user_id == user.id,
                PracticeLog.mode == "ai_sentence",
                PracticeLog.created_at >= start_of_day,
            ).count()
            if used_today >= limit:
                return {
                    "ok": False,
                    "error": f"Bạn đã dùng hết {limit} lượt chấm câu AI hôm nay. Hãy quay lại ngày mai hoặc dùng chế độ Chép câu mẫu.",
                }

        # 4. Goi Groq API voi prompt sieu gon tiet kiem token
        system_prompt = (
            "Bạn là giáo viên tiếng Trung HSK 3 chấm câu học viên tự đặt. "
            "CHỈ trả về 1 JSON hợp lệ (không markdown) gồm đúng các khóa: "
            '{"score":0-100,"subscores":{"word_usage":0-30,"grammar":0-35,"spelling":0-20,"naturalness":0-15},'
            '"feedback_vi":"nhận xét tiếng Việt ngắn gọn <=45 từ chỉ rõ điểm tốt hoặc lỗi sai",'
            '"corrected_zh":"câu tiếng Trung chuẩn tự nhiên nhất (giữ nguyên nếu đã đúng)",'
            '"corrected_pinyin":"pinyin của corrected_zh","corrected_vi":"dịch tiếng Việt của corrected_zh"}.'
        )
        user_prompt = f"Từ mục tiêu: {clean_word} ({target_pinyin}: {target_meaning})."
        if grammar_focus:
            user_prompt += f" Trọng tâm bài: {grammar_focus[:90]}."
        user_prompt += f" Câu học viên đặt: {clean_sent}"

        req_body = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_completion_tokens": 300,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        try:
            resp = requests.post(f"{GROQ_BASE_URL}/chat/completions", headers=headers, json=req_body, timeout=20)
            if resp.status_code == 400 and "response_format" in (resp.text or "").lower():
                req_body.pop("response_format", None)
                resp = requests.post(f"{GROQ_BASE_URL}/chat/completions", headers=headers, json=req_body, timeout=20)
        except requests.RequestException as exc:
            return {"ok": False, "error": f"Kết nối Groq AI bị gián đoạn: {exc}"}

        if resp.status_code == 429:
            return {"ok": False, "error": "Groq đang tạm chạm hạn mức miễn phí theo phút (429). Vui lòng đợi vài giây rồi bấm chấm lại."}
        if resp.status_code == 401:
            return {"ok": False, "error": "Groq API Key không hợp lệ (401). Quản trị viên vui lòng kiểm tra lại khóa trong trang Admin."}
        if resp.status_code != 200:
            return {"ok": False, "error": f"Mô hình Groq trả lỗi ({resp.status_code}). Admin hãy bấm 'Quét mô hình khả dụng' để chọn mô hình khác."}

        data = resp.json() if resp.content else {}
        choices = data.get("choices") or []
        raw_content = choices[0].get("message", {}).get("content", "") if choices else ""
        usage = data.get("usage") or {}
        tokens_used = int(usage.get("total_tokens") or 0)

        parsed = _extract_json_object(raw_content)
        if not parsed:
            return {"ok": False, "error": "Mô hình trả về định dạng chưa chuẩn JSON. Vui lòng thử bấm chấm lại."}

        normalized = AiService._normalize_result(parsed, clean_word, clean_sent, model_name, tokens_used=tokens_used, cached=False)
        try:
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
