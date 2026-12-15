"""Bot kiem thu tu dong 28 kich ban cho CapyHSK (V11: Dictation DOM, Default Auto-Speak OFF, Multi-Key Round-Robin & Failover)."""
import gc
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def extract_csrf(html_text: str) -> str:
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html_text)
    if m:
        return m.group(1)
    m2 = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    return m2.group(1) if m2 else ""


class _FakeResp:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.content = json.dumps(payload).encode("utf-8")
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def run_qa_suite() -> int:
    passed = 0
    failed = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"  [PASS] {name}")
        else:
            failed += 1
            print(f"  [FAIL] {name} -> {detail}")

    with tempfile.TemporaryDirectory(prefix="capyhsk_qa_", ignore_cleanup_errors=True) as tmpdir:
        tmp_root = Path(tmpdir)
        db_file = tmp_root / "qa_test.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
        os.environ["HTTPS_ENABLED"] = "0"
        os.environ["SECRET_KEY"] = "qa-bot-secret-key"
        os.environ["ADMIN_EMAIL"] = "qa_admin@capyhsk.local"
        os.environ["ADMIN_PASSWORD"] = "Admin@123456"

        from app import create_app
        from app.config import Config
        from app.extensions import db
        from app.models.user import User
        from app.models.curriculum import Lesson, VocabWord
        from app.models.community import Feedback, PracticeLog, AdminAuditLog
        from app.services.auth_service import AuthService

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file.as_posix()}"
            SESSION_COOKIE_SECURE = False
            REMEMBER_COOKIE_SECURE = False
            UPLOAD_ROOT = tmp_root / "uploads"
            PRIVATE_UPLOAD_ROOT = tmp_root / "private_uploads"
            BACKUP_DIR = tmp_root / "backups"

        app = create_app(TestConfig)
        admin_client = app.test_client()
        user_client = app.test_client()
        guest_client = app.test_client()

        print("=" * 78)
        print("  CAPYHSK AUTOMATED QA BOT - KIEM THU TOAN DIEN 28 KICH BAN (V11)")
        print("=" * 78)

        try:
            # 1-4: Public health, PWA, Login Gate, CSRF
            r_health = guest_client.get("/health")
            check("1. /health tra 200 OK JSON", r_health.status_code == 200 and r_health.get_json().get("status") == "ok")

            r_manifest = guest_client.get("/static/manifest.json")
            check("2. PWA manifest.json cong khai hop le", r_manifest.status_code == 200 and "CapyHSK" in r_manifest.get_data(as_text=True))

            r_guest_home = guest_client.get("/")
            r_guest_api = guest_client.get("/api/tts?text=你好")
            check("3. Cong dang nhap: Khach chuyen /login (302) & /api tra 401", r_guest_home.status_code == 302 and "/login" in (r_guest_home.location or "") and r_guest_api.status_code == 401)
            check("4. Bao ve CSRF chan POST thieu token (400)", guest_client.post("/api/checkin").status_code == 400)

            # 5-6: Admin login + Google link
            admin_csrf = extract_csrf(admin_client.get("/login").get_data(as_text=True))
            r_adm_login = admin_client.post(
                "/login",
                data={"csrf_token": admin_csrf, "email": "qa_admin@capyhsk.local", "password": "Admin@123456"},
                follow_redirects=True,
            )
            check("5. Dang nhap Admin thanh cong & Trang chu 200 OK", r_adm_login.status_code == 200 and "Quản trị" in r_adm_login.get_data(as_text=True))

            with app.app_context():
                adm_u = User.query.filter_by(email="qa_admin@capyhsk.local").first()
                adm_u.full_name = "Admin Tuy Chinh"
                db.session.commit()
                ok_link, _ = AuthService.link_google_to_user(adm_u, "gid_admin_001", "han.personal@gmail.com")
                u_back, err_back, _ = AuthService.login_or_link_google("gid_admin_001", "han.personal@gmail.com", "Ten Google Khac", None)
                check("6. Lien ket Google cho Admin giu nguyen role=admin & ten hien thi", ok_link and err_back is None and u_back.id == adm_u.id and u_back.is_admin and u_back.full_name == "Admin Tuy Chinh")

            # 7-8: JSON Dry-Run & Import + Audit Log
            sample_payload = {
                "course": {"code": "QA-HSK3", "title": "HSK 3 QA Course", "language": "Tiếng Trung"},
                "lessons": [
                    {
                        "lesson_number": 11,
                        "title_zh": "别忘了把空调关了",
                        "title_pinyin": "Bié wàng le bǎ kōngtiáo guān le",
                        "title_vi": "Đừng quên tắt điều hòa",
                        "grammar_focus": "Câu chữ 把",
                        "objectives": ["Nắm vững câu chữ 把"],
                        "cultural_note": "Mẹo giao tiếp",
                        "words": [
                            {"hanzi": "图书馆", "pinyin": "túshūguǎn", "meaning_vi": "thư viện", "example_zh": "我下午要去图书馆还两本书。", "example_pinyin": "Wǒ xiàwǔ yào qù túshūguǎn huán liǎng běn shū.", "example_vi": "Chiều tôi đi thư viện trả sách."},
                            {"hanzi": "空调", "pinyin": "kōngtiáo", "meaning_vi": "máy điều hòa", "example_zh": "别忘了把空调关了。", "example_pinyin": "Bié wàng le bǎ kōngtiáo guān le.", "example_vi": "Đừng quên tắt điều hòa."},
                            {"hanzi": "词典", "pinyin": "cídiǎn", "meaning_vi": "từ điển", "example_zh": "请把词典还给我。", "example_pinyin": "Qǐng bǎ cídiǎn huán gěi wǒ.", "example_vi": "Hãy trả từ điển cho tôi."},
                            {"hanzi": "地铁", "pinyin": "dìtiě", "meaning_vi": "tàu điện ngầm", "example_zh": "坐地铁去公司很快。", "example_pinyin": "Zuò dìtiě qù gōngsī hěn kuài.", "example_vi": "Đi tàu điện ngầm rất nhanh."},
                            {"hanzi": "习惯", "pinyin": "xíguàn", "meaning_vi": "thói quen", "example_zh": "我已经习惯这里了。", "example_pinyin": "Wǒ yǐjīng xíguàn zhèlǐ le.", "example_vi": "Tôi đã quen ở đây rồi."},
                        ],
                        "grammar_points": [{"title": "Câu chữ 把", "pattern": "A + 把 + B + V", "examples": [{"zh": "请把门关上。", "pinyin": "Qǐng bǎ mén guānshang.", "vi": "Đóng cửa lại."}]}],
                        "dialogue_sections": [{"title": "Bài khóa 1", "context": "Phòng học", "lines": [{"speaker": "A", "line_zh": "别忘了把空调关了。", "line_pinyin": "Bié wàng le bǎ kōngtiáo guān le.", "line_vi": "Đừng quên tắt điều hòa."}]}],
                    },
                    {
                        "lesson_number": 12,
                        "title_zh": "隐藏课程",
                        "title_vi": "Bài đang ẩn nháp",
                        "is_published": False,
                        "words": [{"hanzi": "护照", "pinyin": "hùzhào", "meaning_vi": "hộ chiếu"}],
                    },
                ],
            }
            admin_csrf = extract_csrf(admin_client.get("/manage/").get_data(as_text=True))
            r_prev = admin_client.post("/manage/api/import-preview", data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)})
            check("7. Trinh kiem tra JSON Dry-Run hoat dong chinh xac", r_prev.status_code == 200 and (r_prev.get_json() or {}).get("ok"))

            r_imp = admin_client.post("/manage/import", data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)}, follow_redirects=True)
            with app.app_context():
                audit_cnt = AdminAuditLog.query.filter_by(action="IMPORT_DATA").count()
                ls_pub = Lesson.query.filter_by(lesson_number=11).first()
                ls_hid = Lesson.query.filter_by(lesson_number=12).first()
                w1 = VocabWord.query.filter_by(hanzi="图书馆").first()
                ls_pub_id, ls_hid_id, w1_id = ls_pub.id, ls_hid.id, w1.id
            check("8. Nap JSON chinh thuc + ghi Audit Log", r_imp.status_code == 200 and audit_cnt >= 1)

            # 9-11: Member Register (default auto_speak=False) + RBAC
            reg_csrf = extract_csrf(user_client.get("/register").get_data(as_text=True))
            r_reg = user_client.post(
                "/register",
                data={"csrf_token": reg_csrf, "full_name": "Hoc Vien QA", "email": "student@capyhsk.local", "password": "User@123456", "confirm_password": "User@123456"},
                follow_redirects=True,
            )
            with app.app_context():
                stu = User.query.filter_by(email="student@capyhsk.local").first()
                stu_autospeak = bool(stu.auto_speak)
            check("9. Dang ky hoc vien moi thanh cong & mac dinh tat tu doc (auto_speak=False)", r_reg.status_code == 200 and stu_autospeak is False)
            check("10. RBAC: Hoc vien bi chan /admin (403) & /manage (403)", user_client.get("/admin/").status_code == 403 and user_client.get("/manage/").status_code == 403)
            check("11. RBAC: Hoc vien khong mo duoc bai dang an (404)", user_client.get(f"/lessons/{ls_hid_id}").status_code == 404)

            # 12-13: Default Feature Toggles OFF + Admin re-enable
            check(
                "12. Cong tac mac dinh TAT: Flashcard, Phan tich, Ghep cau tra 404",
                user_client.get("/practice/flashcards").status_code == 404 and user_client.get("/analytics").status_code == 404 and user_client.get("/practice/sentences").status_code == 404,
            )
            r_toggle = admin_client.post(
                "/admin/settings/features",
                data={"csrf_token": admin_csrf, "require_login": "on", "feat_listen": "on", "feat_dictation": "on", "feat_write": "on", "feat_ai_grading": "on", "feat_flashcards": "on", "feat_game": "on", "feat_exam": "on", "feat_history": "on", "feat_leaderboard": "on", "feat_worksheet": "on"},
                follow_redirects=True,
            )
            check("13. Admin bat lai Flashcard -> mo duoc (200), Phan tich van tat (404)", r_toggle.status_code == 200 and user_client.get("/practice/flashcards").status_code == 200 and user_client.get("/analytics").status_code == 404)

            # 14-18: Check-in, SRS, Exam, History/Worksheet/Search, Private Feedback + DB Backup
            u_csrf = extract_csrf(user_client.get("/").get_data(as_text=True))
            r_chk1 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
            r_chk2 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
            check("14. Diem danh that: +10 Xu lan 1, khong cong dup lan 2", r_chk1.get("ok") and not r_chk1.get("already") and r_chk1.get("coins_delta") == 10 and r_chk2.get("already") is True)

            r_prac = user_client.post("/api/progress/record", json={"word_id": w1_id, "mode": "write", "score": 95}, headers={"X-CSRF-Token": u_csrf}).get_json()
            with app.app_context():
                has_write_log = PracticeLog.query.filter_by(word_id=w1_id, mode="write").count() >= 1
            check("15. Ghi tien do SRS + tu dong luu PracticeLog", bool(r_prac.get("ok")) and has_write_log)

            r_exam = user_client.post(
                "/api/exam/submit",
                json={"title": "QA Exam", "lesson_id": ls_pub_id, "duration_seconds": 45, "items": [{"section": "Nghe", "type": "listen", "word_id": w1_id, "prompt": "图书馆", "answer": "thư viện", "user_answer": "thư viện"}, {"section": "Viết", "type": "write", "word_id": w1_id, "prompt": "túshūguǎn", "answer": "图书馆", "user_answer": "sai"}]},
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            r_rev = user_client.get(f"/practice/exam/{r_exam.get('attempt_id')}")
            check("16. Nop bai thi thu + luu ExamAttempt + xem ket qua", bool(r_exam.get("ok")) and r_exam.get("score_pct") == 50 and r_rev.status_code == 200)

            r_hist = user_client.get("/history")
            r_ws = user_client.get(f"/lessons/{ls_pub_id}/worksheet")
            r_srch = user_client.get("/api/search?q=图书馆").get_json()
            check("17. Lich su, Phieu in A4 & Tim nhanh Ctrl+K", r_hist.status_code == 200 and r_ws.status_code == 200 and len(r_srch.get("words", [])) == 1)

            r_fb = user_client.post("/feedback/submit", data={"csrf_token": u_csrf, "category": "content_error", "subject": "Test", "message": "Tep rieng tu", "attachment": (io.BytesIO(b"hello-qa"), "proof.txt")}, content_type="multipart/form-data", follow_redirects=True)
            with app.app_context():
                fb_id = Feedback.query.order_by(Feedback.id.desc()).first().id
            r_guest_fb = guest_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_fb = admin_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_backup = admin_client.get("/admin/backup-db")
            fb_ok = r_fb.status_code == 200 and r_guest_fb.status_code in (302, 403) and r_adm_fb.status_code == 200 and r_adm_backup.status_code == 200
            r_adm_fb.close()
            r_adm_backup.close()
            check("18. Tep phan hoi rieng tu + Sao luu CSDL .db", fb_ok)

            # 19-21: Listen Studio, Dictation Studio DOM safety, RBAC, TTS
            r_listen = user_client.get(f"/practice/listen?lesson_id={ls_pub_id}")
            r_dict = user_client.get(f"/practice/dictation?lesson_id={ls_pub_id}")
            dict_html = r_dict.get_data(as_text=True)
            check("19. Phong Luyen Nghe & Nghe Chep tai 200 OK co du lieu", r_listen.status_code == 200 and "别忘了把空调关了" in r_listen.get_data(as_text=True) and r_dict.status_code == 200 and "图书馆" in dict_html)
            check("20. Dictation Studio tach rieng #dictEmptyState (khong ghi de workspace)", 'id="dictEmptyState"' in dict_html and "ws.innerHTML =" not in dict_html)
            check("21. RBAC Nghe chep & TTS an toan", "护照" not in user_client.get(f"/practice/dictation?lesson_id={ls_hid_id}").get_data(as_text=True) and "护照" in admin_client.get(f"/practice/dictation?lesson_id={ls_hid_id}").get_data(as_text=True) and user_client.get("/api/tts").status_code == 400)

            # 22-28: Multi-Key Groq Pool, Model Scan, Pre-check, AI Grading, Cache, Round-Robin Rotation & 429 Failover
            r_add_keys = admin_client.post(
                "/admin/settings/groq/keys/add",
                data={"csrf_token": admin_csrf, "groq_api_keys_bulk": "gsk_pool_key_alpha_1111\ngsk_pool_key_beta_2222", "key_label": "Pool"},
                follow_redirects=True,
            )
            check("22. Admin them dong thoi 2 Groq API Key vao kho xoay vong", r_add_keys.status_code == 200 and "Pool #1" in r_add_keys.get_data(as_text=True) and "Pool #2" in r_add_keys.get_data(as_text=True))

            fake_models = {"data": [{"id": "whisper-large-v3", "active": True}, {"id": "llama-3.1-8b-instant", "active": True}, {"id": "openai/gpt-oss-20b", "active": True}]}
            with patch("app.services.ai_service.requests.get", return_value=_FakeResp(200, fake_models)):
                r_scan = admin_client.post("/admin/api/groq/discover-models", json={}, headers={"X-CSRF-Token": admin_csrf})
            m_ids = [m["id"] for m in (r_scan.get_json() or {}).get("models", [])]
            check("23. Quet mo hinh loc bo whisper & uu tien llama-3.1-8b-instant", r_scan.status_code == 200 and "whisper-large-v3" not in m_ids and m_ids[0] == "llama-3.1-8b-instant")

            r_pre = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我今天很高兴"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("24. Pre-check AI (0 token) chan cau thieu tu muc tieu", r_pre.get("ok") is False and r_pre.get("precheck") is True and r_pre.get("tokens_used") == 0)

            used_auth_headers = []
            def _mock_groq_post(url, headers=None, json=None, timeout=20):
                used_auth_headers.append((headers or {}).get("Authorization", ""))
                return _FakeResp(200, {
                    "choices": [{"message": {"content": '{"score":96,"subscores":{"word_usage":30,"grammar":34,"spelling":18,"naturalness":14},"feedback_vi":"Câu rất tự nhiên và đúng ngữ pháp!","corrected_zh":"我喜欢去图书馆看书。","corrected_pinyin":"Wǒ xǐhuan qù túshūguǎn kànshū.","corrected_vi":"Tôi thích đến thư viện đọc sách."}'}}],
                    "usage": {"total_tokens": 260},
                })

            with patch("app.services.ai_service.requests.post", side_effect=_mock_groq_post):
                r_ai1 = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"}, headers={"X-CSRF-Token": u_csrf}).get_json()
                r_ai_diff = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我每天都在图书馆学习"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("25. Cham cau Groq AI 4 tieu chi co nhan xet tieng Viet day du", r_ai1.get("ok") and r_ai1.get("score") == 96 and "tự nhiên" in r_ai1.get("feedback_vi", ""))
            check("26. Xoay vong Round-Robin: 2 luot cham lien tiep dung 2 Key khac nhau", len(used_auth_headers) == 2 and used_auth_headers[0] != used_auth_headers[1], f"used={used_auth_headers}")

            r_ai_cached = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("27. AiGradeCache tra ket qua ngay lan 2 (cached=True, 0 token)", r_ai_cached.get("ok") and r_ai_cached.get("cached") is True and r_ai_cached.get("tokens_used") == 0)

            call_seq = {"n": 0}
            def _mock_failover_post(url, headers=None, json=None, timeout=20):
                call_seq["n"] += 1
                if call_seq["n"] == 1:
                    return _FakeResp(429, {"error": {"message": "Rate limit"}})
                return _FakeResp(200, {
                    "choices": [{"message": {"content": '{"score":90,"subscores":{"word_usage":30,"grammar":30,"spelling":18,"naturalness":12},"feedback_vi":"Chấm thành công sau khi nhảy dự phòng Key!","corrected_zh":"图书馆很大。","corrected_pinyin":"Túshūguǎn hěn dà.","corrected_vi":"Thư viện rất lớn."}'}}],
                    "usage": {"total_tokens": 210},
                })
            with patch("app.services.ai_service.requests.post", side_effect=_mock_failover_post):
                r_fo = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "图书馆很大"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("28. Tu dong Failover: Key 1 dinh 429 -> nhay sang Key 2 cham thanh cong", r_fo.get("ok") and call_seq["n"] == 2 and r_fo.get("score") == 90, f"calls={call_seq['n']}, res={r_fo}")
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
            gc.collect()

        print("-" * 78)
        print(f"  KET QUA BOT KIEM THU: {passed} DAT / {failed} LOI (TONG {passed + failed} KICH BAN)")
        print("=" * 78)
        return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_qa_suite())
