"""Bot kiem thu tu dong 25 kich ban cho CapyHSK (Login Gate, Feature Toggles, Listen/Dictation, Groq AI Grading & Cache)."""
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

        print("=" * 76)
        print("  CAPYHSK AUTOMATED QA BOT - KIEM THU TOAN DIEN 25 KICH BAN (V10)")
        print("=" * 76)

        try:
            # 1-5: Public health/manifest + Login Gate for guests + CSRF
            r_health = guest_client.get("/health")
            check("1. /health tra 200 OK JSON", r_health.status_code == 200 and r_health.get_json().get("status") == "ok")

            r_manifest = guest_client.get("/static/manifest.json")
            check("2. PWA manifest.json cong khai hop le", r_manifest.status_code == 200 and "CapyHSK" in r_manifest.get_data(as_text=True))

            r_guest_home = guest_client.get("/")
            r_guest_api = guest_client.get("/api/tts?text=你好")
            check(
                "3. Cong bat buoc dang nhap: Khach bi chuyen /login (302) & /api tra 401",
                r_guest_home.status_code == 302 and "/login" in (r_guest_home.location or "") and r_guest_api.status_code == 401,
                f"home={r_guest_home.status_code}, api={r_guest_api.status_code}",
            )

            r_no_csrf = guest_client.post("/api/checkin")
            check("4. Bao ve CSRF chan POST thieu token (400)", r_no_csrf.status_code == 400)

            # 5-6: Admin login + Google link keeps admin role & custom name
            admin_csrf = extract_csrf(admin_client.get("/login").get_data(as_text=True))
            r_adm_login = admin_client.post(
                "/login",
                data={"csrf_token": admin_csrf, "email": "qa_admin@capyhsk.local", "password": "Admin@123456"},
                follow_redirects=True,
            )
            check("5. Dang nhap Admin thanh cong & tai Trang chu 200 (khong loi 500)", r_adm_login.status_code == 200 and "Quản trị" in r_adm_login.get_data(as_text=True))

            with app.app_context():
                adm_u = User.query.filter_by(email="qa_admin@capyhsk.local").first()
                adm_u.full_name = "Admin Tuy Chinh"
                db.session.commit()
                ok_link, _ = AuthService.link_google_to_user(adm_u, "gid_admin_001", "han.personal@gmail.com")
                u_back, err_back, _ = AuthService.login_or_link_google("gid_admin_001", "han.personal@gmail.com", "Ten Google Khac", None)
                check(
                    "6. Lien ket Google cho Admin giu nguyen role=admin & ten hien thi",
                    ok_link and err_back is None and u_back.id == adm_u.id and u_back.is_admin and u_back.full_name == "Admin Tuy Chinh",
                )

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
                        "cultural_note": "Mẹo giao tiếp đời sống",
                        "words": [
                            {"hanzi": "图书馆", "pinyin": "túshūguǎn", "meaning_vi": "thư viện", "example_zh": "我下午要去图书馆还两本书。", "example_pinyin": "Wǒ xiàwǔ yào qù túshūguǎn huán liǎng běn shū.", "example_vi": "Chiều tôi đi thư viện trả sách."},
                            {"hanzi": "空调", "pinyin": "kōngtiáo", "meaning_vi": "máy điều hòa", "example_zh": "别忘了把空调关了。", "example_pinyin": "Bié wàng le bǎ kōngtiáo guān le.", "example_vi": "Đừng quên tắt điều hòa."},
                            {"hanzi": "词典", "pinyin": "cídiǎn", "meaning_vi": "từ điển", "example_zh": "请把词典还给我。", "example_pinyin": "Qǐng bǎ cídiǎn huán gěi wǒ.", "example_vi": "Hãy trả từ điển cho tôi."},
                            {"hanzi": "地铁", "pinyin": "dìtiě", "meaning_vi": "tàu điện ngầm", "example_zh": "坐地铁去公司很快。", "example_pinyin": "Zuò dìtiě qù gōngsī hěn kuài.", "example_vi": "Đi tàu điện ngầm rất nhanh."},
                            {"hanzi": "习惯", "pinyin": "xíguàn", "meaning_vi": "thói quen", "example_zh": "我已经习惯这里了。", "example_pinyin": "Wǒ yǐjīng xíguàn zhèlǐ le.", "example_vi": "Tôi đã quen ở đây rồi."},
                        ],
                        "grammar_points": [
                            {"title": "Câu chữ 把", "pattern": "A + 把 + B + V", "examples": [{"zh": "请把门关上。", "pinyin": "Qǐng bǎ mén guānshang.", "vi": "Đóng cửa lại."}]}
                        ],
                        "dialogue_sections": [
                            {"title": "Bài khóa 1", "context": "Phòng học", "lines": [{"speaker": "A", "line_zh": "别忘了把空调关了。", "line_pinyin": "Bié wàng le bǎ kōngtiáo guān le.", "line_vi": "Đừng quên tắt điều hòa."}]}
                        ],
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
            r_prev = admin_client.post(
                "/manage/api/import-preview",
                data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)},
            )
            check("7. Trinh kiem tra JSON Dry-Run hoat dong chinh xac", r_prev.status_code == 200 and (r_prev.get_json() or {}).get("ok"))

            r_imp = admin_client.post(
                "/manage/import",
                data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)},
                follow_redirects=True,
            )
            with app.app_context():
                audit_cnt = AdminAuditLog.query.filter_by(action="IMPORT_DATA").count()
                ls_pub = Lesson.query.filter_by(lesson_number=11).first()
                ls_hid = Lesson.query.filter_by(lesson_number=12).first()
                w1 = VocabWord.query.filter_by(hanzi="图书馆").first()
                ls_pub_id, ls_hid_id, w1_id = ls_pub.id, ls_hid.id, w1.id
            check("8. Nap JSON chinh thuc + ghi Audit Log", r_imp.status_code == 200 and audit_cnt >= 1)

            # 9-11: Member Register + RBAC
            reg_csrf = extract_csrf(user_client.get("/register").get_data(as_text=True))
            r_reg = user_client.post(
                "/register",
                data={"csrf_token": reg_csrf, "full_name": "Hoc Vien QA", "email": "student@capyhsk.local", "password": "User@123456", "confirm_password": "User@123456"},
                follow_redirects=True,
            )
            check("9. Dang ky hoc vien moi thanh cong & vao thang Trang chu", r_reg.status_code == 200 and "Hoc Vien QA" in r_reg.get_data(as_text=True))
            check("10. RBAC: Hoc vien bi chan /admin (403) & /manage (403)", user_client.get("/admin/").status_code == 403 and user_client.get("/manage/").status_code == 403)
            check("11. RBAC: Hoc vien khong mo duoc bai dang an (404)", user_client.get(f"/lessons/{ls_hid_id}").status_code == 404)

            # 12-13: Default Feature Toggles OFF (Flashcard, Analytics, Sentences) + Admin re-enable test
            check(
                "12. Cong tac mac dinh TAT: Flashcard, Phan tich, Ghep cau tra 404",
                user_client.get("/practice/flashcards").status_code == 404
                and user_client.get("/analytics").status_code == 404
                and user_client.get("/practice/sentences").status_code == 404,
            )
            r_toggle_on = admin_client.post(
                "/admin/settings/features",
                data={
                    "csrf_token": admin_csrf,
                    "require_login": "on",
                    "feat_listen": "on",
                    "feat_dictation": "on",
                    "feat_write": "on",
                    "feat_ai_grading": "on",
                    "feat_flashcards": "on",
                    "feat_game": "on",
                    "feat_exam": "on",
                    "feat_history": "on",
                    "feat_leaderboard": "on",
                    "feat_worksheet": "on",
                },
                follow_redirects=True,
            )
            check("13. Admin bat lai Flashcard -> mo duoc ngay (200), Phan tich van tat (404)", r_toggle_on.status_code == 200 and user_client.get("/practice/flashcards").status_code == 200 and user_client.get("/analytics").status_code == 404)

            # 14-18: Check-in, SRS + PracticeLog, Exam, History, Worksheet, Search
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
                json={
                    "title": "QA Mock Exam",
                    "lesson_id": ls_pub_id,
                    "duration_seconds": 45,
                    "items": [
                        {"section": "Nghe", "type": "listen", "word_id": w1_id, "prompt": "图书馆", "answer": "thư viện", "user_answer": "thư viện"},
                        {"section": "Viết", "type": "write", "word_id": w1_id, "prompt": "túshūguǎn", "answer": "图书馆", "user_answer": "sai"},
                    ],
                },
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            att_id = r_exam.get("attempt_id")
            r_rev = user_client.get(f"/practice/exam/{att_id}")
            check("16. Nop bai thi thu + luu ExamAttempt + xem ket qua", bool(r_exam.get("ok")) and r_exam.get("score_pct") == 50 and r_rev.status_code == 200)

            r_hist = user_client.get("/history")
            r_ws = user_client.get(f"/lessons/{ls_pub_id}/worksheet")
            r_srch = user_client.get("/api/search?q=图书馆").get_json()
            check("17. Lich su, Phieu in A4 & Tim nhanh Ctrl+K", r_hist.status_code == 200 and r_ws.status_code == 200 and len(r_srch.get("words", [])) == 1)

            # 18: Private Feedback + Notifications + DB Backup
            r_fb = user_client.post(
                "/feedback/submit",
                data={"csrf_token": u_csrf, "category": "content_error", "subject": "Test", "message": "Tep rieng tu", "attachment": (io.BytesIO(b"hello-qa"), "proof.txt")},
                content_type="multipart/form-data",
                follow_redirects=True,
            )
            with app.app_context():
                fb_obj = Feedback.query.order_by(Feedback.id.desc()).first()
                fb_id = fb_obj.id if fb_obj else 0
            r_guest_fb = guest_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_fb = admin_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_backup = admin_client.get("/admin/backup-db")
            fb_ok = r_fb.status_code == 200 and fb_id > 0 and r_guest_fb.status_code in (302, 403) and r_adm_fb.status_code == 200 and r_adm_backup.status_code == 200
            r_adm_fb.close()
            r_adm_backup.close()
            check("18. Tep phan hoi rieng tu + Sao luu CSDL .db", fb_ok)

            # 19-21: Listen Studio, Dictation Studio, RBAC & TTS validation
            r_listen = user_client.get(f"/practice/listen?lesson_id={ls_pub_id}")
            r_dict = user_client.get(f"/practice/dictation?lesson_id={ls_pub_id}")
            listen_html = r_listen.get_data(as_text=True)
            dict_html = r_dict.get_data(as_text=True)
            has_listen_txt = ("别忘了把空调关了" in listen_html) or ("\\u522b\\u5fd8\\u4e86" in listen_html)
            check(
                "19. Phong Luyen Nghe & Nghe Chep tai 200 OK co du lieu",
                r_listen.status_code == 200 and has_listen_txt and r_dict.status_code == 200 and "Gõ Pinyin" in dict_html,
                f"listen={r_listen.status_code}, dict={r_dict.status_code}, has_txt={has_listen_txt}",
            )

            r_u_hid = user_client.get(f"/practice/dictation?lesson_id={ls_hid_id}")
            r_a_hid = admin_client.get(f"/practice/dictation?lesson_id={ls_hid_id}")
            u_hid_html = r_u_hid.get_data(as_text=True)
            a_hid_html = r_a_hid.get_data(as_text=True)
            u_sees_hidden = ("护照" in u_hid_html) or ("\\u62a4\\u7167" in u_hid_html)
            a_sees_hidden = ("护照" in a_hid_html) or ("\\u62a4\\u7167" in a_hid_html)
            check(
                "20. RBAC Nghe chep: Hoc vien khong thay bai an, Admin nghe thu duoc",
                r_u_hid.status_code == 200 and r_a_hid.status_code == 200 and (not u_sees_hidden) and a_sees_hidden,
                f"u_code={r_u_hid.status_code}, a_code={r_a_hid.status_code}, u_sees={u_sees_hidden}, a_sees={a_sees_hidden}",
            )

            r_tts_bad = user_client.get("/api/tts")
            check("21. Endpoint Google TTS (/api/tts) kiem tra tham so an toan (400)", r_tts_bad.status_code == 400)

            # 22-25: Groq AI Model Discovery, Pre-check 0 token, AI Grading + Cache 0 token
            fake_models = {
                "data": [
                    {"id": "whisper-large-v3", "owned_by": "OpenAI", "active": True},
                    {"id": "playai-tts", "owned_by": "PlayAI", "active": True},
                    {"id": "llama-3.3-70b-versatile", "owned_by": "Meta", "active": True, "context_window": 131072},
                    {"id": "llama-3.1-8b-instant", "owned_by": "Meta", "active": True, "context_window": 131072},
                ]
            }
            with patch("app.services.ai_service.requests.get", return_value=_FakeResp(200, fake_models)):
                r_scan = admin_client.post(
                    "/admin/api/groq/discover-models",
                    json={"api_key": "gsk_test_mock_key_123456"},
                    headers={"X-CSRF-Token": admin_csrf},
                )
            scan_data = r_scan.get_json() or {}
            model_ids = [m["id"] for m in scan_data.get("models", [])]
            check(
                "22. Groq Quet mo hinh loc bo whisper/tts & uu tien llama-3.1-8b-instant",
                r_scan.status_code == 200 and "whisper-large-v3" not in model_ids and model_ids[0] == "llama-3.1-8b-instant",
                f"models={model_ids}",
            )

            # Pre-check 0 token (thieu tu muc tieu)
            r_pre = user_client.post(
                "/api/ai/grade-sentence",
                json={"word_id": w1_id, "sentence": "我今天很高兴"},
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            check("23. Pre-check AI (0 token) chan cau thieu tu muc tieu", r_pre.get("ok") is False and r_pre.get("precheck") is True and r_pre.get("tokens_used") == 0)

            # Cham AI gia lap + kiem tra Cache lan 2 = 0 token
            fake_groq_reply = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "score": 96,
                                    "subscores": {"word_usage": 30, "grammar": 34, "spelling": 18, "naturalness": 14},
                                    "feedback_vi": "Câu hoàn toàn đúng ngữ pháp và tự nhiên!",
                                    "corrected_zh": "我喜欢去图书馆看书。",
                                    "corrected_pinyin": "Wǒ xǐhuan qù túshūguǎn kànshū.",
                                    "corrected_vi": "Tôi thích đến thư viện đọc sách.",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ],
                "usage": {"total_tokens": 285},
            }
            with patch("app.services.ai_service.requests.post", return_value=_FakeResp(200, fake_groq_reply)):
                r_ai1 = user_client.post(
                    "/api/ai/grade-sentence",
                    json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"},
                    headers={"X-CSRF-Token": u_csrf},
                ).get_json()
            check("24. Cham cau tu dat bang Groq AI 4 tieu chi + luu lich su", r_ai1.get("ok") and r_ai1.get("score") == 96 and r_ai1.get("tokens_used") == 285 and r_ai1.get("cached") is False)

            r_ai2 = user_client.post(
                "/api/ai/grade-sentence",
                json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"},
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            check("25. AiGradeCache tra ket qua ngay lan 2 (cached=True, 0 token)", r_ai2.get("ok") and r_ai2.get("cached") is True and r_ai2.get("tokens_used") == 0)
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
            gc.collect()

        print("-" * 76)
        print(f"  KET QUA BOT KIEM THU: {passed} DAT / {failed} LOI (TONG {passed + failed} KICH BAN)")
        print("=" * 76)
        return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_qa_suite())
