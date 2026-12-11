import os

from dotenv import load_dotenv

load_dotenv()

from flask import Flask, render_template, redirect, url_for, g, request, jsonify
from flask_wtf.csrf import CSRFProtect, CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

import db, auth, admin, staff, student, api

csrf = CSRFProtect()

# Values from .env.example that must never be used as a real secret.
PLACEHOLDER_SECRETS = {"", "dev-only-change-me", "change-me-to-a-long-random-string"}


def build_config():
    """Read settings from the environment. APP_ENV=production turns on the safety checks."""
    production = os.getenv("APP_ENV", "development").lower() == "production"
    cfg = dict(
        PRODUCTION=production,
        SECRET_KEY=os.getenv("SECRET_KEY") or "dev-only-change-me",
        DB_HOST=os.getenv("DB_HOST", "localhost"),
        DB_PORT=int(os.getenv("DB_PORT", "3306")),
        DB_USER=os.getenv("DB_USER", "root"),
        DB_PASSWORD=os.getenv("DB_PASSWORD", ""),
        DB_NAME=os.getenv("DB_NAME", "attendance_db"),
        LOW_ATTENDANCE=int(os.getenv("LOW_ATTENDANCE_THRESHOLD", "75")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Secure cookies are always on in production (the site must be served over HTTPS).
        SESSION_COOKIE_SECURE=production or os.getenv("SESSION_COOKIE_SECURE") == "1",
        TRUST_PROXY=os.getenv("TRUST_PROXY") == "1",
    )
    if production:
        problems = []
        if cfg["SECRET_KEY"] in PLACEHOLDER_SECRETS or len(cfg["SECRET_KEY"]) < 32:
            problems.append("SECRET_KEY must be a unique random value of at least 32 characters "
                            "(generate one with: python -c \"import secrets; print(secrets.token_hex(32))\")")
        if cfg["DB_USER"].lower() == "root":
            problems.append("DB_USER must be a dedicated MySQL account, not root (see deploy/create_db_user.sql)")
        if not cfg["DB_PASSWORD"]:
            problems.append("DB_PASSWORD must be set")
        if problems:
            raise RuntimeError("Refusing to start in production:\n  - " + "\n  - ".join(problems))
    return cfg


def api_error(status, message):
    return jsonify(error={"status": status, "message": message}), status


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(build_config())
    app.config.update(overrides or {})
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    csrf.init_app(app)
    app.teardown_appcontext(db.close_db)
    for module in (auth, admin, staff, student, api):
        app.register_blueprint(module.bp)

    th = app.config["LOW_ATTENDANCE"]

    @app.template_filter("tone")
    def tone(p):  # attendance colour
        if p is None:
            return "none"
        return "bad" if p < th else "warn" if p < th + 10 else "ok"

    @app.template_filter("mtone")
    def mtone(p):  # marks colour
        if p is None:
            return "none"
        return "bad" if p < 40 else "warn" if p < 60 else "ok"

    @app.context_processor
    def inject():
        return {"threshold": th}

    @app.route("/")
    def index():
        if g.user:
            return redirect(url_for(auth.HOME[g.user["role"]]))
        return redirect(url_for("auth.login"))

    def is_api():
        return request.path.startswith("/api/")

    @app.errorhandler(401)
    def unauthorized(_e):
        return api_error(401, "Sign in to use the API.")

    @app.errorhandler(403)
    def forbidden(_e):
        if is_api():
            return api_error(403, "You don't have access to this resource.")
        return render_template("error.html", code=403, message="You don't have access to this page."), 403

    @app.errorhandler(404)
    def missing(_e):
        if is_api():
            return api_error(404, "That resource doesn't exist.")
        return render_template("error.html", code=404, message="We couldn't find that page."), 404

    @app.errorhandler(405)
    def bad_method(_e):
        if is_api():
            return api_error(405, "That method isn't allowed here.")
        return render_template("error.html", code=405, message="That action isn't allowed here."), 405

    @app.errorhandler(CSRFError)
    def csrf_failed(_e):
        return render_template("error.html", code=400,
                               message="Your session expired. Reload the page and try again."), 400

    @app.errorhandler(500)
    def server_error(_e):
        if is_api():
            return api_error(500, "Something went wrong on our side.")
        return render_template("error.html", code=500,
                               message="Something went wrong on our side. Please try again."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1" and not app.config["PRODUCTION"])
