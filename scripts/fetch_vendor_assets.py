from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "app" / "static" / "vendor"

ASSETS = [
    (
        "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css",
        VENDOR / "bootstrap-icons" / "bootstrap-icons.min.css",
    ),
    (
        "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/fonts/bootstrap-icons.woff2",
        VENDOR / "bootstrap-icons" / "fonts" / "bootstrap-icons.woff2",
    ),
    (
        "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/fonts/bootstrap-icons.woff",
        VENDOR / "bootstrap-icons" / "fonts" / "bootstrap-icons.woff",
    ),
    (
        "https://cdn.jsdelivr.net/npm/hanzi-writer@3.5/dist/hanzi-writer.min.js",
        VENDOR / "hanzi-writer" / "hanzi-writer.min.js",
    ),
]


def fetch_all() -> None:
    (ROOT / "app" / "static" / "icons" / "brand").mkdir(parents=True, exist_ok=True)
    for url, dest in ASSETS:
        if dest.exists() and dest.stat().st_size > 0:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "VocaPyStudio/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                dest.write_bytes(resp.read())
            print(f"      [OK] Da tai offline: {dest.relative_to(ROOT)}")
        except Exception as exc:
            print(f"      [CANH BAO] Chua tai duoc {dest.name} (se dung CDN du phong): {exc}")


if __name__ == "__main__":
    fetch_all()
