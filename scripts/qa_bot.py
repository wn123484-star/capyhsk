"""Bot kiem thu tu dong toan dien cho CapyHSK (chay tren CSDL tam co lap, an toan 100%)."""
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def extract_csrf(html_text: str) -> str:
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html_text)
    if m:
        return m.group(1)
    m2 = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    return m2.group(1) if m2 else ""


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

    with tempfile.TemporaryDirectory(prefix="capyhsk_qa_") as tmpdir:
        db_file = Path(tmpdir) / "qa_test.db"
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
        from app.models.community import PracticeLog, ExamAttempt, AdminAuditLog
        from app.services.auth_service import AuthService

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file.as_posix()}"
            SESSION_COOKIE_SECURE = False
            REMEMBER_COOKIE_SECURE = False
            UPLOAD_ROOT = Path(tmpdir) / "uploads"

        app = create_app(TestConfig)
        admin_client = app.test_client()
        user_client = app.test_client()
        guest_client = app.test_client()

        print("=" * 72)
        print("  CAPYHSK AUTOMATED QA BOT - KIEM THU TOAN DIEN HE THONG")
        print("=" * 72)

        # 1. Health, PWA Manifest, Favicon & Error Pages
        r_health = guest_client.get("/health")
        check("1. /health tra 200 OK JSON", r_health.status_code == 200 and r_health.get_json().get("status") == "ok")

        r_manifest = guest_client.get("/static/manifest.json")
        check("2. PWA manifest.json ton tai va hop le", r_manifest.status_code == 200 and "CapyHSK" in r_manifest.get_data(as_text=True))

        r_404 = guest_client.get("/duong-dan-khong-ton-tai")
        check("3. Trang loi 404 HTML chuyen nghiep", r_404.status_code == 404 and "404" in r_404.get_data(as_text=True))

        r_api_404 = guest_client.get("/api/khong-ton-tai")
        check("4. API 404 tra JSON dung chuan", r_api_404.status_code == 404 and r_api_404.is_json)

        # 2. CSRF protection
        r_no_csrf = guest_client.post("/api/checkin")
        check("5. Bao ve CSRF chan POST thieu token (400)", r_no_csrf.status_code == 400)

        # 3. Admin Login & Google Link Service (keeps Admin role + custom name!)
        r_login_get = admin_client.get("/login")
        admin_csrf = extract_csrf(r_login_get.get_data(as_text=True))
        r_adm_login = admin_client.post(
            "/login",
            data={"csrf_token": admin_csrf, "email": "qa_admin@capyhsk.local", "password": "Admin@123456"},
            follow_redirects=True,
        )
        check("6. Dang nhap Admin thanh cong", r_adm_login.status_code == 200 and "Quản trị" in r_adm_login.get_data(as_text=True))

        with app.app_context():
            adm_u = User.query.filter_by(email="qa_admin@capyhsk.local").first()
            adm_u.full_name = "Admin Tuy Chinh"
            db.session.commit()
            ok_link, _msg = AuthService.link_google_to_user(adm_u, "gid_admin_001", "han.personal@gmail.com")
            u_back, err_back, _ = AuthService.login_or_link_google("gid_admin_001", "han.personal@gmail.com", "Ten Google Khac", None)
            check(
                "7. Lien ket Google cho Admin giu nguyen role=admin & ten hien thi",
                ok_link and err_back is None and u_back.id == adm_u.id and u_back.is_admin and u_back.full_name == "Admin Tuy Chinh",
                f"role={getattr(u_back, 'role', None)}, name={getattr(u_back, 'full_name', None)}",
            )

        # 4. Smart JSON Dry-Run Preview & Import (Words + Grammar + Dialogues)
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
                        {"hanzi": "空调", "pinyin": "kōngtiáo", "meaning_vi": "máy điều hòa", "example_zh": "别忘了把空调关了。", "example_vi": "Đừng quên tắt điều hòa."},
                        {"hanzi": "图书馆", "pinyin": "túshūguǎn", "meaning_vi": "thư viện", "example_zh": "我去图书馆借书。", "example_vi": "Tôi đi thư viện mượn sách."},
                        {"hanzi": "词典", "pinyin": "cídiǎn", "meaning_vi": "từ điển", "example_zh": "请把词典还给我。", "example_vi": "Hãy trả từ điển cho tôi."},
                        {"hanzi": "地铁", "pinyin": "dìtiě", "meaning_vi": "tàu điện ngầm", "example_zh": "坐地铁去公司很快。", "example_vi": "Đi tàu điện ngầm rất nhanh."},
                        {"hanzi": "习惯", "pinyin": "xíguàn", "meaning_vi": "thói quen", "example_zh": "我已经习惯这里了。", "example_vi": "Tôi đã quen ở đây rồi."},
                    ],
                    "grammar_points": [
                        {"title": "Câu chữ 把", "pattern": "A + 把 + B + V", "examples": [{"zh": "请把门关上。", "pinyin": "Qǐng bǎ mén guānshang.", "vi": "Đóng cửa lại."}]}
                    ],
                    "dialogue_sections": [
                        {"title": "Bài khóa 1", "context": "Phòng học", "lines": [{"speaker": "A", "line_zh": "别忘了把空调关了。", "line_vi": "Đừng quên tắt điều hòa."}]}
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
        prev_json = r_prev.get_json() or {}
        check("8. Trinh kiem tra JSON Dry-Run hoat dong chinh xac", r_prev.status_code == 200 and prev_json.get("ok") and prev_json["stats"]["words_new"] == 6)

        r_imp = admin_client.post(
            "/manage/import",
            data={"csrf_token": admin_csrf, "format": "json", "conflict_mode": "update", "raw_data": json.dumps(sample_payload)},
            follow_redirects=True,
        )
        check("9. Nap JSON chinh thuc + ghi Audit Log", r_imp.status_code == 200 and AdminAuditLog.query.filter_by(action="IMPORT_DATA").count() >= 1 if app.app_context().__enter__() else False)

        with app.app_context():
            ls_pub = Lesson.query.filter_by(lesson_number=11).first()
            ls_hid = Lesson.query.filter_by(lesson_number=12).first()
            w1 = VocabWord.query.filter_by(hanzi="空调").first()
            ls_pub_id, ls_hid_id, w1_id = ls_pub.id, ls_hid.id, w1.id

        # 5. Member Register, RBAC Enforcement, Check-in, SRS + PracticeLog, Exam, History, Worksheet, Search
        reg_csrf = extract_csrf(user_client.get("/register").get_data(as_text=True))
        r_reg = user_client.post(
            "/register",
            data={"csrf_token": reg_csrf, "full_name": "Hoc Vien QA", "email": "student@capyhsk.local", "password": "User@123456", "confirm_password": "User@123456"},
            follow_redirects=True,
        )
        check("10. Dang ky hoc vien moi thanh cong", r_reg.status_code == 200 and "Hoc Vien QA" in r_reg.get_data(as_text=True))

        check("11. RBAC: Hoc vien bi chan /admin (403) & /manage (403)", user_client.get("/admin/").status_code == 403 and user_client.get("/manage/").status_code == 403)
        check("12. RBAC: Hoc vien khong mo duoc bai dang an (404)", user_client.get(f"/lessons/{ls_hid_id}").status_code == 404)

        u_csrf = extract_csrf(user_client.get("/").get_data(as_text=True))
        r_chk1 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
        r_chk2 = user_client.post("/api/checkin", headers={"X-CSRF-Token": u_csrf}).get_json()
        check("13. Diem danh that: +10 Xu lan 1, khong cong dup lan 2", r_chk1.get("ok") and not r_chk1.get("already") and r_chk1.get("coins_delta") == 10 and r_chk2.get("already") is True)

        r_prac = user_client.post(
            "/api/progress/record",
            json={"word_id": w1_id, "mode": "write", "score": 95},
            headers={"X-CSRF-Token": u_csrf},
        ).get_json()
        with app.app_context():
            has_log = PracticeLog.query.filter_by(word_id=w1_id, mode="write").count() >= 1
        check("14. Ghi tien do SRS + tu dong luu PracticeLog", bool(r_prac.get("ok")) and has_log)

        r_exam = user_client.post(
            "/api/exam/submit",
            json={
                "title": "QA Mock Exam",
                "lesson_id": ls_pub_id,
                "duration_seconds": 45,
                "items": [
                    {"section": "Nghe", "type": "listen", "word_id": w1_id, "prompt": "空调", "answer": "máy điều hòa", "user_answer": "máy điều hòa"},
                    {"section": "Viết", "type": "write", "word_id": w1_id, "prompt": "kōngtiáo", "answer": "空调", "user_answer": "sai"},
                ],
            },
            headers={"X-CSRF-Token": u_csrf},
        ).get_json()
        att_id = r_exam.get("attempt_id")
        r_rev = user_client.get(f"/practice/exam/{att_id}")
        check("15. Nop bai thi thu + luu ExamAttempt + xem ket qua", bool(r_exam.get("ok")) and r_exam.get("score_pct") == 50 and r_rev.status_code == 200)

        r_hist = user_client.get("/history")
        r_ws = user_client.get(f"/lessons/{ls_pub_id}/worksheet")
        r_srch = user_client.get("/api/search?q=空调").get_json()
        check(
            "16. Trang Lich su, Phieu in A4 & Tim nhanh Ctrl+K (co loc RBAC)",
            r_hist.status_code == 200 and r_ws.status_code == 200 and len(r_srch.get("words", [])) == 1,
        )

        # 6. Private Feedback Attachment RBAC + Admin Notification + Admin User Detail + DB Backup
        r_fb = user_client.post(
            "/feedback/submit",
            data={
                "csrf_token": u_csrf,
                "category": "content_error",
                "subject": "Test dinh kem",
                "message": "Kiem tra tep rieng tu",
                "attachment": (io.BytesIO(b"hello-qa-file"), "proof.txt"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        r_guest_fb = guest_client.get("/uploads/feedback/1")
        r_adm_fb = admin_client.get("/uploads/feedback/1")
        r_adm_notifs = admin_client.get("/notifications")
        r_adm_backup = admin_client.get("/admin/backup-db")
        check(
            "17. Tep phan hoi rieng tu (khach bi chan, Admin xem duoc) + Kho thong bao + Sao luu .db",
            r_fb.status_code == 200 and r_guest_fb.status_code in (302, 403) and r_adm_fb.status_code == 200 and r_adm_notifs.status_code == 200 and r_adm_backup.status_code == 200,
        )

        # 7. Google TTS Endpoint Validation
        r_tts_bad = guest_client.get("/api/tts")
        check("18. Endpoint Google TTS (/api/tts) kiem tra tham so an toan", r_tts_bad.status_code == 400)

        print("-" * 72)
        print(f"  KET QUA BOT KIEM THU: {passed} DAT / {failed} LOI (TONG {passed + failed} KICH BAN)")
        print("=" * 72)
        return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run_qa_suite())
