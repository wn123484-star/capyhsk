from pathlib import Path
import uuid
from flask import current_app
from werkzeug.datastructures import FileStorage

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".txt"}
ALLOWED_EXTS = IMAGE_EXTS | DOC_EXTS


def save_uploaded_file(file_obj: FileStorage | None, subfolder: str) -> tuple[str | None, str | None, str | None]:
    if not file_obj or not file_obj.filename:
        return None, None, None

    orig_name = Path(file_obj.filename).name.strip()
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError("Định dạng tệp chưa hỗ trợ. Chỉ nhận ảnh (PNG, JPG, WEBP, GIF) hoặc tài liệu (PDF, Word, Excel, TXT).")

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    target_dir = upload_root / subfolder
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex}{ext}"
    file_obj.save(target_dir / stored_name)

    rel_static_path = f"uploads/{subfolder}/{stored_name}"
    file_kind = "image" if ext in IMAGE_EXTS else "doc"
    return rel_static_path, orig_name[:180], file_kind
