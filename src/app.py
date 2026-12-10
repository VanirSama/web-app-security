from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from flask_talisman import Talisman
from urllib.parse import urlparse
import markdown, bleach, logging, os

from logging.handlers import RotatingFileHandler

from src.config import Config
from src.models import db, UserModel, NoteModel
from src.forms import RegistrationForm, LoginForm, NoteForm, DeleteNoteForm


LOG_DIR = os.getenv("LOG_DIR", "logs")
os.makedirs(LOG_DIR, exist_ok=True)

handler = RotatingFileHandler(os.path.join(LOG_DIR, "app.log"), maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
handler.setFormatter(logging.Formatter( "%(asctime)s %(levelname)s %(name)s %(message)s"))

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)

app.logger.addHandler(handler)
app.logger.setLevel(logging.INFO)

csp = {
    "default-src": ["'self'"],
    "script-src":  ["'self'"],
    "style-src":   ["'self'"],
    "img-src":     ["'self'", "data:"],
    "font-src":    ["'self'"],
    "connect-src": ["'self'"],
    "frame-ancestors": ["'none'"],
    "base-uri":    ["'self'"],
    "form-action": ["'self'"],
}

Talisman(
    app,
    force_https=Config.FORCE_HTTPS,
    session_cookie_secure=Config.FORCE_HTTPS,
    strict_transport_security=True,
    strict_transport_security_max_age=31536000,
    content_security_policy=csp,
    frame_options="DENY",
    x_content_type_options=True,
    referrer_policy="strict-origin-when-cross-origin",
)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Пожалуйста, войдите для доступа к заметкам."
login_manager.login_message_category = "error"
with app.app_context(): db.create_all()


@login_manager.user_loader
def load_user(user_id): return db.session.get(UserModel, int(user_id))

@app.template_filter("markdown")
def render_markdown(text):
    if not text: return ""

    allowed_tags = [
        "p", "b", "i", "strong", "em", "a", "code", "pre", "blockquote",
        "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "br", "u",
        "table", "thead", "tbody", "tr", "th", "td", "del", "ins", "sub", "sup"
    ]
    allowed_attrs = {
        "a": ["href", "title", "target", "rel"],
        "code": ["class"]
    }
    raw_html = markdown.markdown(text, extensions=["fenced_code", "tables", "nl2br"])
    clean_html = bleach.clean(raw_html, tags=allowed_tags, attributes=allowed_attrs, strip=True)
    clean_html = bleach.linkify(clean_html, skip_tags=["pre"])

    return clean_html


@app.route("/")
def index():
    if current_user.is_authenticated:
        notes = NoteModel.query.filter_by(user_id=current_user.id).order_by(NoteModel.created_at.desc()).all()
        form = NoteForm()
        delete_form = DeleteNoteForm()

        return render_template("index.html", notes=notes, form=form, delete_form=delete_form)

    return render_template("index.html", notes=None, form=None, delete_form=None)


@app.route("/register", methods=["GET", 'POST'])
def register():
    if current_user.is_authenticated: return redirect(url_for("index"))
    form = RegistrationForm()

    if form.validate_on_submit():
        user = UserModel(username=form.username.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Вы успешно зарегистрировались. Войдите в систему.", "success")

        return redirect(url_for("login"))

    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated: return redirect(url_for("index"))

    form = LoginForm()
    if form.validate_on_submit():
        user = UserModel.query.filter_by(username=form.username.data).first()

        if user and user.check_password(form.password.data):
            login_user(user)
            next_page = request.args.get('next')

            if next_page and not urlparse(next_page).netloc and next_page.startswith('/') and not next_page.startswith('//'):
                return redirect(next_page)

            return redirect(url_for("index"))
        ip = request.headers.get("X-Forwarded-For", request.remote_addr)
        app.logger.warning("AUTH_FAIL ip=%s username=%s path=/login", ip, form.username.data)
        flash("Неверное имя пользователя или пароль", "error")

    return render_template("login.html", form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))


@app.route('/note/create', methods=['POST'])
@login_required
def create_note():
    form = NoteForm()

    if form.validate_on_submit():
        note = NoteModel(title=form.title.data, content=form.content.data, user_id=current_user.id)
        db.session.add(note)
        db.session.commit()
        flash("Заметка создана.", "success")

    else:
        for field, errors in form.errors.items():
            for error in errors: flash(error, "error")

    return redirect(url_for("index"))


@app.route("/note/<int:note_id>/edit", methods=["GET", "POST"])
@login_required
def edit_note(note_id):
    note = db.session.get(NoteModel, note_id) or abort(404)

    if note.user_id != current_user.id: abort(403)

    form = NoteForm()
    if request.method == "GET":
        form.title.data = note.title
        form.content.data = note.content

    elif form.validate_on_submit():
        note.title = form.title.data
        note.content = form.content.data
        db.session.commit()
        flash("Заметка обновлена.", "success")

        return redirect(url_for("index"))

    else:
        for field, errors in form.errors.items():
            for error in errors: flash(error, "error")

    return render_template("edit.html", form=form, note=note)


@app.route("/note/<int:note_id>/delete", methods=["POST"])
@login_required
def delete_note(note_id):
    form = DeleteNoteForm()

    if not form.validate_on_submit():
        flash('Ошибка проверки CSRF-токена.', 'error')
        return redirect(url_for('index'))

    note = db.session.get(NoteModel, note_id) or abort(404)

    if note.user_id != current_user.id: abort(403)

    db.session.delete(note)
    db.session.commit()
    flash("Заметка удалена.", "success")

    return redirect(url_for("index"))


@app.errorhandler(403)
def forbidden(e):
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    app.logger.warning("ACCESS_DENIED ip=%s path=%s code=403", ip, request.path)
    return render_template("error.html", code=403, message="Request Forbidden"), 403

@app.errorhandler(404)
def not_found(e):
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    if request.path.startswith(("/admin", "/api/")): app.logger.warning("SUSPICIOUS_PROBE ip=%s path=%s code=404", ip, request.path) # пример
    return render_template("error.html", code=404, message="Page Not Found"), 404

@app.errorhandler(500)
def server_error(e): return render_template("error.html", code=500, message="Internal Server Error"), 500