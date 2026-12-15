import hashlib
import importlib.util
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parent.parent
REQ_FILE = ROOT / "requirements.txt"
HASH_STAMP = ROOT / ".venv" / ".req_hash"
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"

REQUIRED_MODULES = [
    "flask",
    "flask_sqlalchemy",
    "flask_login",
    "authlib",
    "dotenv",
    "requests",
]

DEFAULT_ENV_PAIRS = [
    ("APP_NAME", "CapyHSK"),
    ("FLASK_ENV", "development"),
    ("FLASK_DEBUG", "1"),
    ("HTTPS_ENABLED", "0"),
    ("HOST_PORT", "5089"),
    ("SECRET_KEY", ""),
    ("DATABASE_URL", ""),
    ("ADMIN_EMAIL", "admin@capyhsk.local"),
    ("ADMIN_PASSWORD", "Admin@123456"),
    ("ADMIN_NAME", "Quan tri vien"),
    ("GOOGLE_CLIENT_ID", ""),
    ("GOOGLE_CLIENT_SECRET", ""),
]


def _req_hash() -> str:
    if not REQ_FILE.exists():
        return ""
    return hashlib.sha256(REQ_FILE.read_bytes()).hexdigest()


def cmd_check_deps() -> int:
    if sys.version_info < (3, 10):
        print("[LOI] Can Python tu ban 3.10 tro len.")
        return 2
    for mod in REQUIRED_MODULES:
        if importlib.util.find_spec(mod) is None:
            return 1
    if not HASH_STAMP.exists():
        return 1
    if HASH_STAMP.read_text(encoding="utf-8").strip() != _req_hash():
        return 1
    return 0


def cmd_mark_deps() -> int:
    HASH_STAMP.parent.mkdir(parents=True, exist_ok=True)
    HASH_STAMP.write_text(_req_hash(), encoding="utf-8")
    return 0


def cmd_setup_env() -> int:
    (ROOT / "app" / "static" / "uploads" / "feedback").mkdir(parents=True, exist_ok=True)
    (ROOT / "app" / "static" / "uploads" / "materials").mkdir(parents=True, exist_ok=True)
    (ROOT / "app" / "static" / "uploads" / "notifications").mkdir(parents=True, exist_ok=True)
    (ROOT / "backups").mkdir(parents=True, exist_ok=True)

    if not ENV_FILE.exists():
        if ENV_EXAMPLE.exists():
            txt = ENV_EXAMPLE.read_text(encoding="utf-8")
            txt = txt.replace("change-this-secret-key-in-production", secrets.token_hex(32))
            ENV_FILE.write_text(txt, encoding="utf-8")
        else:
            lines = []
            for key, val in DEFAULT_ENV_PAIRS:
                actual = secrets.token_hex(32) if key == "SECRET_KEY" else val
                lines.append(f"{key}={actual}")
            ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("      Da tao tep cau hinh .env moi.")
        return 0

    txt = ENV_FILE.read_text(encoding="utf-8")
    updated = False
    if "APP_NAME=VocaPy Studio" in txt:
        txt = txt.replace("APP_NAME=VocaPy Studio", "APP_NAME=CapyHSK")
        updated = True

    additions = []
    for key, val in DEFAULT_ENV_PAIRS:
        if f"{key}=" not in txt:
            actual = secrets.token_hex(32) if key == "SECRET_KEY" else val
            additions.append(f"{key}={actual}")
    if additions:
        sep = "" if (not txt or txt.endswith("\n")) else "\n"
        txt = txt + sep + "\n".join(additions) + "\n"
        updated = True

    if updated:
        ENV_FILE.write_text(txt, encoding="utf-8")
        print("      Da cap nhat ten thuong hieu va khoa con thieu vao .env.")
    else:
        print("      Tep cau hinh .env da day du.")
    return 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "check_deps":
        return cmd_check_deps()
    if cmd == "mark_deps":
        return cmd_mark_deps()
    if cmd == "setup_env":
        return cmd_setup_env()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
