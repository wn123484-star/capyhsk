from pathlib import Path
import uuid
from flask import current_app
from werkzeug.datastructures import FileStorage

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".txt"}
ALLOWED_EXTS = IMAGE_EXTS | DOC_EXTS


def _private_upload_root() -> Path:
    custom = current_app.config.get("PRIVATE_UPLOAD_ROOT")
    root = Path(custom) if custom else (Path(current_app.root_path).parent / "instance" / "private_uploads")
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_uploaded_file(
    file_obj: FileStorage | None,
    subfolder: str,
    private: bool = False,
) -> tuple[str | None, str | None, str | None]:
    if not file_obj or not file_obj.filename:
        return None, None, None

    orig_name = Path(file_obj.filename).name.strip()
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError("Định dạng tệp chưa hỗ trợ. Chỉ nhận ảnh (PNG, JPG, WEBP, GIF) hoặc tài liệu (PDF, Word, Excel, TXT).")

    stored_name = f"{uuid.uuid4().hex}{ext}"
    file_kind = "image" if ext in IMAGE_EXTS else "doc"

    if private:
        target_dir = _private_upload_root() / subfolder
        target_dir.mkdir(parents=True, exist_ok=True)
        file_obj.save(target_dir / stored_name)
        return f"private:{subfolder}/{stored_name}", orig_name[:180], file_kind

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    target_dir = upload_root / subfolder
    target_dir.mkdir(parents=True, exist_ok=True)
    file_obj.save(target_dir / stored_name)
    return f"uploads/{subfolder}/{stored_name}", orig_name[:180], file_kind


def resolve_uploaded_file(stored_path: str | None) -> Path | None:
    if not stored_path:
        return None
    if stored_path.startswith("private:"):
        rel = stored_path.split("private:", 1)[1].lstrip("/\\")
        base = _private_upload_root().resolve()
        candidate = (base / rel).resolve()
        if candidate.is_relative_to(base) and candidate.is_file():
            return candidate
        return None
    base = Path(current_app.static_folder).resolve()
    candidate = (base / stored_path.lstrip("/\\")).resolve()
    if candidate.is_relative_to(base) and candidate.is_file():
        return candidate
    return None


def delete_uploaded_file(stored_path: str | None) -> None:
    path = resolve_uploaded_file(stored_path)
    if path and path.is_file():
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
