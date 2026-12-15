from app.extensions import db
from app.models.community import AdminAuditLog


class AuditService:
    @staticmethod
    def log(admin_user, action: str, target: str = "", detail: str = "", commit: bool = False) -> None:
        entry = AdminAuditLog(
            admin_id=admin_user.id if admin_user and getattr(admin_user, "id", None) else None,
            admin_email=getattr(admin_user, "email", "system") or "system",
            action=str(action or "")[:80],
            target=str(target or "")[:200],
            detail=str(detail or "")[:400],
        )
        db.session.add(entry)
        if commit:
            db.session.commit()
