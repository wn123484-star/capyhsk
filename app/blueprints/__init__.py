from app.blueprints.auth import auth_bp
from app.blueprints.main import main_bp
from app.blueprints.practice import practice_bp
from app.blueprints.manage import manage_bp
from app.blueprints.admin import admin_bp
from app.blueprints.community import community_bp

__all__ = ["auth_bp", "main_bp", "practice_bp", "manage_bp", "admin_bp", "community_bp"]
