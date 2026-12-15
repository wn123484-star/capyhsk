from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_login import login_user, logout_user, login_required, current_user
from app.extensions import db, oauth
from app.services.auth_service import AuthService

auth_bp = Blueprint("auth", __name__)


def _is_google_configured() -> bool:
    cid = current_app.config.get("GOOGLE_CLIENT_ID") or ""
    csec = current_app.config.get("GOOGLE_CLIENT_SECRET") or ""
    return bool(cid and csec and not cid.startswith("your-google-client-id"))


@auth_bp.before_app_request
def enforce_active_session():
    if current_user.is_authenticated and not current_user.is_active:
        logout_user()
        flash("Phiên đăng nhập kết thúc vì tài khoản đã bị tạm khóa.", "danger")
        return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    if request.method == "POST":
        user, err = AuthService.login_with_password(request.form.get("email", ""), request.form.get("password", ""))
        if err:
            flash(err, "danger")
        else:
            login_user(user, remember=True)
            flash(f"Chào mừng {user.full_name} quay lại!", "success")
            return redirect(request.args.get("next") or url_for("main.index"))
    return render_template("login.html", google_enabled=_is_google_configured())


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if pw != request.form.get("confirm_password", ""):
            flash("Mật khẩu xác nhận không khớp.", "danger")
        else:
            user, err = AuthService.register_with_password(
                request.form.get("email", ""),
                request.form.get("full_name", ""),
                pw,
            )
            if err:
                flash(err, "danger")
            else:
                login_user(user, remember=True)
                flash("Tạo tài khoản thành công!", "success")
                return redirect(url_for("main.index"))
    return render_template("register.html", google_enabled=_is_google_configured())


@auth_bp.route("/auth/google")
def google_login():
    if not _is_google_configured():
        flash("Chưa cấu hình GOOGLE_CLIENT_ID và GOOGLE_CLIENT_SECRET trong tệp .env.", "warning")
        return redirect(url_for("auth.login"))
    return oauth.google.authorize_redirect(url_for("auth.google_callback", _external=True))


@auth_bp.route("/auth/google/callback")
def google_callback():
    if not _is_google_configured():
        return redirect(url_for("auth.login"))
    try:
        token = oauth.google.authorize_access_token()
        userinfo = token.get("userinfo") or oauth.google.userinfo()
    except Exception as exc:
        flash(f"Đăng nhập Google thất bại: {exc}", "danger")
        return redirect(url_for("auth.login"))

    user, err, linked = AuthService.login_or_link_google(
        google_id=userinfo.get("sub", ""),
        email=userinfo.get("email", ""),
        full_name=userinfo.get("name", ""),
        avatar_url=userinfo.get("picture"),
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("auth.login"))

    login_user(user, remember=True)
    flash(
        "Đã tự động đồng bộ Google với tài khoản hiện có!" if linked else f"Đăng nhập Google thành công! Xin chào {user.full_name}.",
        "success",
    )
    return redirect(url_for("main.index"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        if request.form.get("form_type") == "settings":
            full_name = (request.form.get("full_name") or "").strip()
            if full_name:
                current_user.full_name = full_name
            current_user.daily_goal = min(200, max(5, request.form.get("daily_goal", type=int) or 15))
            current_user.sound_enabled = request.form.get("sound_enabled") == "on"
            db.session.commit()
            flash("Đã lưu cài đặt hồ sơ.", "success")
        else:
            new_pw = request.form.get("new_password", "")
            if new_pw != request.form.get("confirm_password", ""):
                flash("Mật khẩu mới xác nhận không khớp.", "danger")
            else:
                ok, msg = AuthService.update_or_set_password(current_user, new_pw, request.form.get("current_password", ""))
                flash(msg, "success" if ok else "danger")
        return redirect(url_for("auth.profile"))
    return render_template("profile.html", google_enabled=_is_google_configured())


@auth_bp.route("/profile/unlink-google", methods=["POST"])
@login_required
def unlink_google():
    ok, msg = AuthService.unlink_google(current_user)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("auth.profile"))


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Bạn đã đăng xuất an toàn.", "info")
    return redirect(url_for("auth.login"))
