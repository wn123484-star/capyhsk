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

    exit_code = 1
    with tempfile.TemporaryDirectory(prefix="capyhsk_qa_", ignore_cleanup_errors=True) as tmpdir:
        tmp_root = Path(tmpdir)
        db_file = tmp_root / "qa_test.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
        os.environ["HTTPS_ENABLED"] = "0"
        os.environ["SECRET_KEY"] = "qa-bot-secret-key"
        os.environ["ADMIN_EMAIL"] = "qa_admin@capyhsk.local"
        os.environ["ADMIN_PASSWORD"] = "Admin@123456"
        os.environ["GROQ_API_KEY"] = "gsk_env_initial_seed_key_0001"

        from app import create_app
        from app.config import Config
        from app.extensions import db
        from app.models.user import User
        from app.models.curriculum import Course, Lesson, VocabWord, UserWordProgress
        from app.models.community import Feedback, PracticeLog, AdminAuditLog, GroqApiKey, AiGradeCache
        from app.services.auth_service import AuthService
        from app.services.settings_service import SettingsService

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
        print("  CAPYHSK AUTOMATED QA BOT - KIEM THU TOAN DIEN 45 KICH BAN (V15)")
        print("=" * 78)

        try:
            trash_hits = []
            for p in (ROOT / "app").rglob("*"):
                if p.suffix in (".py", ".html", ".js", ".css") and p.is_file():
                    if "END_CODE" in p.read_text(encoding="utf-8", errors="ignore"):
                        trash_hits.append(str(p.relative_to(ROOT)))
            check("1. Khong con rac === END_CODE trong toan bo thu muc app/", len(trash_hits) == 0, f"hits={trash_hits}")

            missing_csrf_forms = []
            for p in (ROOT / "app" / "templates").rglob("*.html"):
                html_txt = p.read_text(encoding="utf-8", errors="ignore")
                for fm in re.findall(r'<form\b[^>]*method=["\']?POST["\']?[^>]*>.*?</form>', html_txt, flags=re.I | re.S):
                    if "csrf_token" not in fm:
                        missing_csrf_forms.append(str(p.relative_to(ROOT)))
            check("2. 100% form method=POST trong templates deu co csrf_token", len(missing_csrf_forms) == 0, f"missing={missing_csrf_forms}")

            r_health = guest_client.get("/health")
            r_manifest = guest_client.get("/static/manifest.json")
            check("3. /health & PWA manifest.json hoat dong 200 OK", r_health.status_code == 200 and r_manifest.status_code == 200)

            r_guest_home = guest_client.get("/")
            r_guest_api = guest_client.get("/api/tts?text=你好")
            check("4. Cong dang nhap chan khach (302 /login & 401 API)", r_guest_home.status_code == 302 and r_guest_api.status_code == 401)

            r_adm_api_400 = guest_client.post("/admin/api/groq/discover-models", json={})
            r_mng_api_400 = guest_client.post("/manage/api/import-preview")
            check(
                "5. Loi CSRF 400 tren /admin/api/* & /manage/api/* tra JSON chuan (khong tra HTML)",
                r_adm_api_400.status_code == 400 and r_adm_api_400.is_json and r_mng_api_400.status_code == 400 and r_mng_api_400.is_json,
            )

            r_login_page = admin_client.get("/login")
            login_html = r_login_page.get_data(as_text=True)
            admin_csrf = extract_csrf(login_html)
            r_adm_login = admin_client.post(
                "/login",
                data={"csrf_token": admin_csrf, "email": "qa_admin@capyhsk.local", "password": "Admin@123456"},
                follow_redirects=True,
            )
            home_html = r_adm_login.get_data(as_text=True)
            check("6. Dang nhap Admin thanh cong & Trang chu 200 OK", r_adm_login.status_code == 200 and "Quản trị" in home_html)

            with app.app_context():
                adm_u = User.query.filter_by(email="qa_admin@capyhsk.local").first()
                adm_u.full_name = "Admin Tuy Chinh"
                db.session.commit()
                ok_link, _ = AuthService.link_google_to_user(adm_u, "gid_admin_001", "han.personal@gmail.com")
                u_back, err_back, _ = AuthService.login_or_link_google("gid_admin_001", "han.personal@gmail.com", "Ten Google Khac", None)
                check("7. Lien ket Google cho Admin giu nguyen role & ten hien thi", ok_link and err_back is None and u_back.is_admin and u_back.full_name == "Admin Tuy Chinh")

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
                            {"hanzi": "见面", "pinyin": "jiànmiàn", "meaning_vi": "gặp mặt", "example_zh": "我们明天在学校见面吧。", "example_pinyin": "Wǒmen míngtiān zài xuéxiào jiànmiàn ba.", "example_vi": "Ngày mai chúng ta gặp nhau ở trường nhé."},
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
                        "grammar_points": [{"title": "Ngữ pháp ẩn", "pattern": "Ẩn", "examples": [{"zh": "请把护照给我看一下。", "pinyin": "Qǐng bǎ hùzhào gěi wǒ kàn yíxià.", "vi": "Cho tôi xem hộ chiếu."}]}],
                    },
                ],
            }
            admin_csrf = extract_csrf(admin_client.get("/manage/").get_data(as_text=True))
            r_prev = admin_client.post("/manage/api/import-preview", data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)})
            check("8. Trinh kiem tra JSON Dry-Run hoat dong chinh xac", r_prev.status_code == 200 and (r_prev.get_json() or {}).get("ok"))

            r_imp = admin_client.post("/manage/import", data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)}, follow_redirects=True)
            with app.app_context():
                audit_cnt = AdminAuditLog.query.filter_by(action="IMPORT_DATA").count()
                ls_pub = Lesson.query.filter_by(lesson_number=11).first()
                ls_hid = Lesson.query.filter_by(lesson_number=12).first()
                w1 = VocabWord.query.filter_by(hanzi="图书馆").first()
                w_sep = VocabWord.query.filter_by(hanzi="见面").first()
                ls_pub_id, ls_hid_id, w1_id, w_sep_id = ls_pub.id, ls_hid.id, w1.id, w_sep.id
            check("9. Nap JSON chinh thuc + ghi Audit Log", r_imp.status_code == 200 and audit_cnt >= 1)

            reg_csrf = extract_csrf(user_client.get("/register").get_data(as_text=True))
            r_reg = user_client.post(
                "/register",
                data={"csrf_token": reg_csrf, "full_name": "Hoc Vien QA", "email": "student@capyhsk.local", "password": "User@123456", "confirm_password": "User@123456"},
                follow_redirects=True,
            )
            with app.app_context():
                stu = User.query.filter_by(email="student@capyhsk.local").first()
                stu_id = stu.id
                stu_autospeak = bool(stu.auto_speak)
            check("10. Dang ky hoc vien moi & mac dinh tat tu doc (auto_speak=False)", r_reg.status_code == 200 and stu_autospeak is False)
            check("11. RBAC: Hoc vien bi chan /admin (403) & /manage (403)", user_client.get("/admin/").status_code == 403 and user_client.get("/manage/").status_code == 403)
            check("12. RBAC: Hoc vien khong mo duoc bai dang an (404)", user_client.get(f"/lessons/{ls_hid_id}").status_code == 404)

            check(
                "13. Cong tac mac dinh TAT: Flashcard, Phan tich, Ghep cau tra 404",
                user_client.get("/practice/flashcards").status_code == 404 and user_client.get("/analytics").status_code == 404 and user_client.get("/practice/sentences").status_code == 404,
            )
            r_toggle = admin_client.post(
                "/admin/settings/features",
                data={
                    "csrf_token": admin_csrf,
                    "require_login": "on",
                    "feat_listen": "on",
                    "feat_dictation": "on",
                    "feat_write": "on",
                    "feat_ai_grading": "on",
                    "feat_flashcards": "on",
                    "feat_sentences": "on",
                    "feat_game": "on",
                    "feat_exam": "on",
                    "feat_history": "on",
                    "feat_leaderboard": "on",
                    "feat_worksheet": "on",
                },
                follow_redirects=True,
            )
            check("14. Admin bat Flashcard & Ghep cau -> 200 OK, Phan tich van tat (404)", r_toggle.status_code == 200 and user_client.get("/practice/flashcards").status_code == 200 and user_client.get("/practice/sentences").status_code == 200 and user_client.get("/analytics").status_code == 404)

            r_sent_hid = user_client.get(f"/practice/sentences?lesson_id={ls_hid_id}")
            sent_hid_html = r_sent_hid.get_data(as_text=True)
            check("15. RBAC Ghep cau: Hoc vien khong xem trom duoc ngu phap bai dang an", r_sent_hid.status_code == 200 and "请把护照给我看一下" not in sent_hid_html and "\\u62a4\\u7167" not in sent_hid_html)

            u_csrf = extract_csrf(user_client.get("/").get_data(as_text=True))
            r_chk1 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
            r_chk2 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
            check("16. Diem danh VN TZ: +10 Xu lan 1, khong cong dup lan 2", r_chk1.get("ok") and not r_chk1.get("already") and r_chk1.get("coins_delta") == 10 and r_chk2.get("already") is True)

            r_prac = user_client.post("/api/progress/record", json={"word_id": w1_id, "mode": "write", "score": 95}, headers={"X-CSRF-Token": u_csrf}).get_json()
            with app.app_context():
                has_write_log = PracticeLog.query.filter_by(word_id=w1_id, mode="write").count() >= 1
            check("17. Ghi tien do SRS tu vung + tu dong luu PracticeLog", bool(r_prac.get("ok")) and has_write_log)

            r_dl_prac = user_client.post(
                "/api/progress/record",
                json={"word_id": 0, "lesson_id": ls_pub_id, "mode": "dictation", "score": 100, "item_label": "Bài khóa: 别忘了把空调关了。"},
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            with app.app_context():
                has_dl_log = PracticeLog.query.filter_by(user_id=stu_id, lesson_id=ls_pub_id, mode="dictation", word_id=None).count() >= 1
            check("18. Nghe chep Bai khoa (word_id=0) van cong XP/Xu & luu PracticeLog", bool(r_dl_prac.get("ok")) and has_dl_log)

            r_exam = user_client.post(
                "/api/exam/submit",
                json={
                    "title": "QA Exam",
                    "lesson_id": ls_pub_id,
                    "duration_seconds": 45,
                    "items": [
                        {"section": "Nghe hiểu", "type": "listen", "word_id": w1_id, "prompt": "图书馆", "answer": "gia_mao", "user_answer": "thư viện"},
                        {"section": "Viết Hán tự", "type": "write", "word_id": w1_id, "prompt": "túshūguǎn", "answer": "hack_dap_an", "user_answer": "hack_dap_an"},
                    ],
                },
                headers={"X-CSRF-Token": u_csrf},
            ).get_json()
            with app.app_context():
                uwp_exam = UserWordProgress.query.filter_by(user_id=stu_id, word_id=w1_id).first()
                srs_updated = uwp_exam is not None and (uwp_exam.wrong_count or 0) >= 1
            check("19. Thi thu cham phia server chong gia mao dap an + cap nhat SRS", bool(r_exam.get("ok")) and r_exam.get("score_pct") == 50 and srs_updated, f"res={r_exam}")

            r_rev = user_client.get(f"/practice/exam/{r_exam.get('attempt_id')}")
            check("20. Xem lai ket qua bai thi thu (200 OK)", r_rev.status_code == 200)

            r_hist = user_client.get("/history")
            r_ws = user_client.get(f"/lessons/{ls_pub_id}/worksheet")
            r_srch = user_client.get("/api/search?q=图书馆").get_json()
            check("21. Lich su, Phieu in A4 & Tim nhanh Ctrl+K", r_hist.status_code == 200 and r_ws.status_code == 200 and len(r_srch.get("words", [])) == 1)

            r_fb = user_client.post(
                "/feedback/submit",
                data={"csrf_token": u_csrf, "lesson_id": "999999", "category": "content_error", "subject": "Test", "message": "Tep rieng tu", "attachment": (io.BytesIO(b"hello-qa"), "proof.txt")},
                content_type="multipart/form-data",
                follow_redirects=True,
            )
            with app.app_context():
                fb_obj = Feedback.query.order_by(Feedback.id.desc()).first()
                fb_id = fb_obj.id
                fb_lid = fb_obj.lesson_id
            r_guest_fb = guest_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_fb = admin_client.get(f"/uploads/feedback/{fb_id}")
            r_adm_backup = admin_client.get("/admin/backup-db")
            fb_ok = r_fb.status_code == 200 and fb_lid is None and r_guest_fb.status_code in (302, 403) and r_adm_fb.status_code == 200 and r_adm_backup.status_code == 200
            r_adm_fb.close()
            r_adm_backup.close()
            check("22. Phan hoi chan lesson_id rac + Tep rieng tu + Sao luu .db", fb_ok)

            with app.app_context():
                pub_w = db.session.get(VocabWord, w1_id)
                pub_w.owner_user_id = stu_id
                pub_w.is_custom = False
                db.session.commit()
            r_edit_pub = user_client.post(f"/words/{w1_id}/edit", data={"csrf_token": u_csrf, "hanzi": "Hack"})
            r_del_pub = user_client.post(f"/words/{w1_id}/delete", data={"csrf_token": u_csrf})
            check("23. RBAC edit/delete_word chan member sua/xoa tu cong khai (403)", r_edit_pub.status_code == 403 and r_del_pub.status_code == 403)

            r_listen = user_client.get(f"/practice/listen?lesson_id={ls_pub_id}&tab=quiz")
            r_dict = user_client.get(f"/practice/dictation?lesson_id={ls_pub_id}&level=words")
            listen_html = r_listen.get_data(as_text=True)
            dict_html = r_dict.get_data(as_text=True)
            check("24. Listen & Dictation giu tab/level, tach #dictEmptyState, dung lcsDiffHtml", r_listen.status_code == 200 and 'id="listenFilterTab"' in listen_html and r_dict.status_code == 200 and 'id="dictEmptyState"' in dict_html and "lcsDiffHtml(" in dict_html)

            u_hid_html = user_client.get(f"/practice/dictation?lesson_id={ls_hid_id}").get_data(as_text=True)
            a_hid_html = admin_client.get(f"/practice/dictation?lesson_id={ls_hid_id}").get_data(as_text=True)
            tts_status = user_client.get("/api/tts").status_code
            check(
                "25. RBAC Nghe chep & TTS an toan",
                "护照" not in u_hid_html and "护照" in a_hid_html and tts_status == 400,
                f"user_has={'护照' in u_hid_html}, admin_has={'护照' in a_hid_html}, tts={tts_status}",
            )

            with app.app_context():
                env_row = GroqApiKey.query.filter_by(api_key="gsk_env_initial_seed_key_0001").first()
                env_row_id = env_row.id if env_row else 0
            r_del_env = admin_client.post(f"/admin/settings/groq/keys/{env_row_id}/delete", data={"csrf_token": admin_csrf}, follow_redirects=True)
            with app.app_context():
                SettingsService.migrate_legacy_groq_keys_once()
                count_after_del = GroqApiKey.query.count()
            check("26. Bang SQL GroqApiKey: Xoa Key ENV khong bi hoi sinh (het Zombie Key)", r_del_env.status_code == 200 and env_row_id > 0 and count_after_del == 0)

            r_add_keys = admin_client.post(
                "/admin/settings/groq/keys/add",
                data={"csrf_token": admin_csrf, "groq_api_keys_bulk": "gsk_pool_key_alpha_1111\ngsk_pool_key_beta_2222", "key_label": "Pool"},
                follow_redirects=True,
            )
            with app.app_context():
                pool_rows = GroqApiKey.query.order_by(GroqApiKey.id.asc()).all()
                k1_id = pool_rows[0].id if len(pool_rows) >= 2 else 0
            check("27. Admin them 2 Groq API Key vao bang SQL thanh cong (khong loi 400)", r_add_keys.status_code == 200 and len(pool_rows) == 2 and "Pool #1" in r_add_keys.get_data(as_text=True) and "Pool #2" in r_add_keys.get_data(as_text=True))

            r_tog_off = admin_client.post(f"/admin/settings/groq/keys/{k1_id}/toggle", data={"csrf_token": admin_csrf}, follow_redirects=True)
            r_tog_on = admin_client.post(f"/admin/settings/groq/keys/{k1_id}/toggle", data={"csrf_token": admin_csrf}, follow_redirects=True)
            with patch("app.services.ai_service.requests.get", return_value=_FakeResp(200, {"data": [{"id": "llama-3.1-8b-instant"}]})):
                r_test_k1 = admin_client.post(f"/admin/api/groq/keys/{k1_id}/test", headers={"X-CSRF-Token": admin_csrf})
            check("28. Bat/tat & Test rieng tung Key Groq hoat dong 200 OK", r_tog_off.status_code == 200 and r_tog_on.status_code == 200 and r_test_k1.status_code == 200 and (r_test_k1.get_json() or {}).get("ok"))

            fake_models = {"data": [{"id": "whisper-large-v3", "active": True}, {"id": "llama-3.1-8b-instant", "active": True}, {"id": "openai/gpt-oss-20b", "active": True}]}
            with patch("app.services.ai_service.requests.get", return_value=_FakeResp(200, fake_models)):
                r_scan = admin_client.post("/admin/api/groq/discover-models", json={}, headers={"X-CSRF-Token": admin_csrf})
            m_ids = [m["id"] for m in (r_scan.get_json() or {}).get("models", [])]
            check("29. Quet mo hinh loc bo whisper & uu tien llama-3.1-8b-instant", r_scan.status_code == 200 and "whisper-large-v3" not in m_ids and m_ids[0] == "llama-3.1-8b-instant")

            r_bypass = user_client.post("/api/ai/grade-sentence", json={"sentence": "我喜欢去图书馆看书"}, headers={"X-CSRF-Token": u_csrf})
            check("30. RBAC AI: Chan hoc vien gui thieu word_id de vuot han muc ngay (400)", r_bypass.status_code == 400 and (r_bypass.get_json() or {}).get("ok") is False)

            r_pre = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我今天很高兴"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("31. Pre-check AI (0 token) chan cau thieu tu muc tieu", r_pre.get("ok") is False and r_pre.get("precheck") is True and r_pre.get("tokens_used") == 0)

            with patch(
                "app.services.ai_service.requests.post",
                return_value=_FakeResp(
                    200,
                    {
                        "choices": [{"message": {"content": '{"score":94,"subscores":{"word_usage":30,"grammar":32,"spelling":18,"naturalness":14},"feedback_vi":"Dùng động từ ly hợp 见面 rất chuẩn!","corrected_zh":"我们明天见一次面吧。","corrected_pinyin":"Wǒmen míngtiān jiàn yí cì miàn ba.","corrected_vi":"Ngày mai chúng ta gặp nhau một lần nhé."}'}}],
                        "usage": {"total_tokens": 240},
                    },
                ),
            ):
                r_sep = user_client.post("/api/ai/grade-sentence", json={"word_id": w_sep_id, "sentence": "我们明天见一次面吧"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("32. Pre-check ho tro dong tu ly hop HSK 3 (见面 -> 见一次面)", r_sep.get("ok") is True and r_sep.get("score") == 94)

            used_auth_headers = []
            def _mock_groq_post(url, headers=None, json=None, timeout=20):
                used_auth_headers.append((headers or {}).get("Authorization", ""))
                return _FakeResp(
                    200,
                    {
                        "choices": [{"message": {"content": '{"score":96,"subscores":{"word_usage":30,"grammar":34,"spelling":18,"naturalness":14},"feedback_vi":"Câu rất tự nhiên và đúng ngữ pháp!","corrected_zh":"我喜欢去图书馆看书。","corrected_pinyin":"Wǒ xǐhuan qù túshūguǎn kànshū.","corrected_vi":"Tôi thích đến thư viện đọc sách."}'}}],
                        "usage": {"total_tokens": 260},
                    },
                )

            with patch("app.services.ai_service.requests.post", side_effect=_mock_groq_post):
                r_ai1 = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"}, headers={"X-CSRF-Token": u_csrf}).get_json()
                r_ai2 = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我每天都在图书馆学习"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("33. Xoay vong LRU SQL: 2 luot cham lien tiep dung 2 Key khac nhau", r_ai1.get("ok") and r_ai2.get("ok") and len(used_auth_headers) == 2 and used_auth_headers[0] != used_auth_headers[1], f"used={used_auth_headers}")

            r_ai_cached = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "我喜欢去图书馆看书"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("34. AiGradeCache tra ket qua ngay lan 2 (cached=True, 0 token)", r_ai_cached.get("ok") and r_ai_cached.get("cached") is True and r_ai_cached.get("tokens_used") == 0)

            call_seq = {"n": 0}
            def _mock_failover_post(url, headers=None, json=None, timeout=20):
                call_seq["n"] += 1
                if call_seq["n"] == 1:
                    return _FakeResp(429, {"error": {"message": "Rate limit"}})
                return _FakeResp(
                    200,
                    {
                        "choices": [{"message": {"content": '{"score":90,"subscores":{"word_usage":30,"grammar":30,"spelling":18,"naturalness":12},"feedback_vi":"Chấm thành công sau khi nhảy dự phòng Key!","corrected_zh":"图书馆很大。","corrected_pinyin":"Túshūguǎn hěn dà.","corrected_vi":"Thư viện rất lớn."}'}}],
                        "usage": {"total_tokens": 210},
                    },
                )

            with patch("app.services.ai_service.requests.post", side_effect=_mock_failover_post):
                r_fo = user_client.post("/api/ai/grade-sentence", json={"word_id": w1_id, "sentence": "图书馆很大"}, headers={"X-CSRF-Token": u_csrf}).get_json()
            check("35. Tu dong Failover: Key 1 dinh 429 -> nhay sang Key 2 cham thanh cong", r_fo.get("ok") and call_seq["n"] == 2 and r_fo.get("score") == 90, f"calls={call_seq['n']}, res={r_fo}")

            r_api_add = admin_client.post(
                "/admin/api/groq/keys/add",
                json={"raw_keys": 'GROQ_API_KEY="gsk_clean_gamma_333333"\nBearer gsk_short\ninvalid_key_format', "label": "Gamma"},
                headers={"X-CSRF-Token": admin_csrf},
            )
            add_json = r_api_add.get_json() or {}
            check(
                "36. API them Key lam sach GROQ_API_KEY=/ngoac kep & bao ly do bo qua",
                r_api_add.status_code == 200 and add_json.get("added") == 1 and add_json.get("skipped") == 2 and len(add_json.get("reasons", [])) == 2,
                f"res={add_json}",
            )

            r_save_with_key = admin_client.post(
                "/admin/settings/groq",
                data={"csrf_token": admin_csrf, "groq_model": "llama-3.1-8b-instant", "groq_daily_limit": "55", "groq_api_keys_bulk": "gsk_save_delta_444444", "key_label": "Delta"},
                follow_redirects=True,
            )
            with app.app_context():
                delta_row = GroqApiKey.query.filter_by(api_key="gsk_save_delta_444444").first()
                delta_id = delta_row.id if delta_row else 0
                delta_lbl = delta_row.label if delta_row else ""
            check("37. Nut Luu cau hinh luu luon Key + Nhan vua dan", r_save_with_key.status_code == 200 and delta_id > 0 and delta_lbl == "Delta")

            r_ren = admin_client.post(f"/admin/api/groq/keys/{delta_id}/rename", json={"label": "Delta VIP"}, headers={"X-CSRF-Token": admin_csrf}).get_json()
            r_rst = admin_client.post(f"/admin/api/groq/keys/{k1_id}/reset", headers={"X-CSRF-Token": admin_csrf}).get_json()
            check("38. API Doi nhan (Rename) & Mo lai ngay (Reset 429) hoat dong", bool(r_ren.get("ok")) and bool(r_rst.get("ok")))

            with patch("app.services.ai_service.requests.get", return_value=_FakeResp(200, fake_models)):
                r_scan_lbl = admin_client.post(
                    "/admin/api/groq/discover-models",
                    json={"api_key": "gsk_scan_eps_55555555", "key_label": "Epsilon"},
                    headers={"X-CSRF-Token": admin_csrf},
                ).get_json()
            with app.app_context():
                eps_row = GroqApiKey.query.filter_by(api_key="gsk_scan_eps_55555555").first()
                eps_ok = eps_row is not None and eps_row.label == "Epsilon"
            check("39. Quet mo hinh giu dung nhan key_label & tra pool_info dong bo", bool(r_scan_lbl.get("ok")) and eps_ok and "pool_info" in r_scan_lbl)

            with app.app_context():
                cache_before = AiGradeCache.query.count()
            with patch("app.services.ai_service.requests.post", side_effect=_mock_groq_post):
                r_adm_test = admin_client.post(
                    "/admin/api/groq/test-grade",
                    json={"target": "图书馆", "sentence": "我每天早上都去图书馆看中文书。"},
                    headers={"X-CSRF-Token": admin_csrf},
                ).get_json()
            with app.app_context():
                cache_after = AiGradeCache.query.count()
            check("40. Admin Cham thu KHONG ghi ban vao AiGradeCache & tra pool_info", bool(r_adm_test.get("ok")) and cache_after == cache_before and "pool_info" in r_adm_test, f"before={cache_before}, after={cache_after}")

            r_fav = guest_client.get("/favicon.ico")
            manifest_txt = r_manifest.get_data(as_text=True)
            logo_ok = (
                r_fav.status_code == 200
                and "image/png" in (r_fav.content_type or "")
                and "mascot-logo.png" in manifest_txt
                and "favicon.svg" not in manifest_txt
                and "mascot-logo.png" in home_html
                and "favicon.svg" not in home_html
                and "mascot-logo.png" in login_html
                and "favicon.svg" not in login_html
            )
            r_fav.close()
            check("41. Dong bo 100% Logo & Favicon dung chung mascot-logo.png (bo favicon.svg)", logo_ok, f"fav_ct={r_fav.content_type}")

            bad_onclicks = []
            for p in (ROOT / "app" / "templates").rglob("*.html"):
                t_html = p.read_text(encoding="utf-8", errors="ignore")
                for ln_no, ln_txt in enumerate(t_html.splitlines(), 1):
                    if re.search(r'onclick="[^"]*(\|\s*tojson|JSON\.stringify)', ln_txt) or re.search(r"onclick='[^']*JSON\.stringify", ln_txt):
                        bad_onclicks.append(f"{p.relative_to(ROOT)}:{ln_no}")
            check("42. Khong con loi xung dot ngoac kep onclick + tojson/JSON.stringify", len(bad_onclicks) == 0, f"bad={bad_onclicks}")

            with app.app_context():
                c_qa = Course.query.filter_by(code="QA-HSK3").first()
                c_qa_id = c_qa.id if c_qa else 0
            admin_client.post(f"/manage/courses/{c_qa_id}/toggle-publish", data={"csrf_token": admin_csrf}, follow_redirects=True)
            stu_hidden_home = user_client.get("/").get_data(as_text=True)
            adm_manage_warn = admin_client.get("/manage/").get_data(as_text=True)
            adm_home_badge = admin_client.get("/").get_data(as_text=True)
            r_pub_all = admin_client.post("/manage/publish-all", data={"csrf_token": admin_csrf}, follow_redirects=True)
            stu_restored_home = user_client.get("/").get_data(as_text=True)
            check(
                "43. Khoa cha an -> canh bao ro cho Admin & nut Cong khai tat ca khoi phuc hoc vien",
                "Chưa có lộ trình học nào" in stu_hidden_home
                and "Khóa cha đang ẩn" in adm_manage_warn
                and "Khóa cha ẩn" in adm_home_badge
                and r_pub_all.status_code == 200
                and "别忘了把空调关了" in stu_restored_home,
            )

            with app.app_context():
                from app.services.study_service import StudyService
                ls_pub_obj = db.session.get(Lesson, ls_pub_id)
                ls_pub_obj.course_id = None
                db.session.commit()
                vis_words_no_course = StudyService.get_visible_words(stu_id, lesson_id=ls_pub_id, include_hidden=False)
            check("44. Bai hoc khong gan khoa (hoac khoa mo coi) van tra du tu vung cho hoc vien", len(vis_words_no_course) >= 5)

            null_pub_payload = {
                "course": {"code": "QA-NULL", "title": "QA Null Pub"},
                "lessons": [{"lesson_number": 99, "title_zh": "测试九十九", "title_vi": "Bài 99", "is_published": None, "words": [{"hanzi": "测试", "pinyin": "cèshì", "meaning_vi": "kiểm thử"}]}],
            }
            admin_client.post("/manage/import", data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(null_pub_payload)}, follow_redirects=True)
            with app.app_context():
                ls99 = Lesson.query.filter_by(lesson_number=99).first()
                ls99_pub = bool(ls99 and ls99.is_published)
            check("45. Import JSON voi is_published=null mac dinh cong khai (True) cho hoc vien", ls99_pub)
            exit_code = 0 if failed == 0 else 1
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
            gc.collect()

        print("-" * 78)
        print(f"  KET QUA BOT KIEM THU: {passed} DAT / {failed} LOI (TONG {passed + failed} KICH BAN)")
        print("=" * 78)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(run_qa_suite())
