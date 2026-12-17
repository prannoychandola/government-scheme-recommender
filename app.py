from __future__ import annotations

import hmac
import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request, session

from backend import database
from backend.chatbot import handle_chat
from backend.recommender import normalise_profile, recommend_schemes

BASE_DIR = Path(__file__).resolve().parent


def persistent_secret(instance):
    """Stable local signing key; deployment should supply SECRET_KEY via environment."""
    path = Path(instance) / ".session-key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            handle.write(secrets.token_hex(32))
            temp = Path(handle.name)
        try:
            os.link(temp, path)  # atomic publication; workers share the first generated key
        except FileExistsError:
            pass
        finally:
            temp.unlink(missing_ok=True)
    return path.read_text(encoding="utf-8").strip()


def create_app(data_path: str | Path | None = None, config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SCHEME_DATA_PATH=Path(data_path) if data_path else BASE_DIR / "data/government_schemes.csv",
        DATABASE_PATH=os.environ.get("DATABASE_PATH", str(Path(app.instance_path) / "sarkari.sqlite3")),
        MAX_CONTENT_LENGTH=16 * 1024,
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(days=database.RETENTION_DAYS),
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"]:
        app.config["SECRET_KEY"] = persistent_secret(app.instance_path)
    database.initialize(app.config["DATABASE_PATH"], app.config["SCHEME_DATA_PATH"])
    app.teardown_appcontext(database.close_db)

    def schemes() -> list[dict[str, str]]:
        return database.all_schemes(database.db())

    @app.after_request
    def secure_response(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        count = database.db().execute("SELECT COUNT(*) FROM schemes WHERE active=1").fetchone()[0]
        return jsonify({"status": "ready", "schemes": count, "storage": "sqlite"})

    @app.errorhandler(413)
    def payload_too_large(_error):
        return jsonify({"error": "Request body exceeds 16 KB."}), 413

    def json_body() -> dict[str, Any] | None:
        payload = request.get_json(silent=True)
        return payload if isinstance(payload, dict) else None

    @app.get("/")
    def home():
        return render_template("index.html")

    @app.get("/api/categories")
    def categories():
        items = database.get_categories(database.db())
        return jsonify({"categories": items, "total": sum(item["count"] for item in items)})

    @app.get("/api/schemes")
    def list_schemes():
        category = request.args.get("category", "").strip()
        query = request.args.get("q", "").strip()
        sort = request.args.get("sort", "catalogue")
        if len(query) > 120 or len(category) > 120 or sort not in {"catalogue", "name"}:
            return jsonify({"error": "Invalid catalogue filter."}), 400
        page, limit = None, None
        if "page" in request.args or "limit" in request.args:
            try:
                page, limit = int(request.args.get("page", "1")), int(request.args.get("limit", "12"))
                if not 1 <= page <= 10000 or not 1 <= limit <= 50:
                    raise ValueError
            except ValueError:
                return jsonify({"error": "Page must be 1–10000 and limit 1–50."}), 400
        return jsonify(database.browse(database.db(), query, category, sort, page, limit))

    @app.post("/api/recommend")
    def recommend():
        payload = json_body()
        if payload is None or not isinstance(payload.get("profile"), dict):
            return jsonify({"error": "Send a JSON object with a profile object."}), 400
        try:
            results = recommend_schemes(schemes(), payload["profile"])
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"count": len(results), "recommendations": results})

    @app.post("/api/chat")
    def chat():
        payload = json_body()
        if payload is None:
            return jsonify({"error": "Send a valid JSON object."}), 400
        message = payload.get("message", "")
        profile = payload.get("profile", {})
        stage = payload.get("stage", "interest")
        if not isinstance(message, str) or len(message) > 500:
            return jsonify({"error": "Message must be text with at most 500 characters."}), 400
        if not isinstance(profile, dict) or not isinstance(stage, str):
            return jsonify({"error": "Profile must be an object and stage must be text."}), 400
        try:
            result = handle_chat(message, normalise_profile(profile), stage, schemes())
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify(result)

    @app.get("/api/scheme/<scheme_id>")
    def scheme_detail(scheme_id):
        item = database.get_scheme(database.db(), scheme_id)
        if item is None:
            return jsonify({"error": "Scheme not found."}), 404
        return jsonify({"scheme": item})

    @app.get("/api/compare")
    def compare():
        ids = request.args.getlist("id")
        if not 2 <= len(ids) <= 3 or len(set(ids)) != len(ids) or any(len(i) > 80 for i in ids):
            return jsonify({"error": "Choose two or three different schemes."}), 400
        items = [database.get_scheme(database.db(), i) for i in ids]
        if any(item is None for item in items):
            return jsonify({"error": "One or more schemes are unavailable."}), 404
        return jsonify({"schemes": items})

    def workspace_identity():
        if "workspace_id" not in session:
            session["workspace_id"] = secrets.token_urlsafe(24)
            session["csrf_token"] = secrets.token_urlsafe(24)
            session.permanent = True
        return session["workspace_id"]

    def valid_csrf():
        expected = session.get("csrf_token")
        received = request.headers.get("X-CSRF-Token", "")
        return bool(expected and received.isascii() and len(received) <= 128 and hmac.compare_digest(expected, received))

    def workspace_response():
        return jsonify({**database.list_saved(database.db(), workspace_identity()), "csrf_token": session["csrf_token"]})

    @app.get("/api/workspace")
    def workspace():
        return workspace_response()

    @app.put("/api/workspace/schemes/<scheme_id>")
    def save_scheme(scheme_id):
        if not valid_csrf():
            return jsonify({"error": "Refresh your shortlist and retry."}), 403
        if not database.save(database.db(), workspace_identity(), scheme_id):
            return jsonify({"error": "Scheme not found."}), 404
        return workspace_response()

    @app.patch("/api/workspace/schemes/<scheme_id>")
    def update_scheme(scheme_id):
        if not valid_csrf():
            return jsonify({"error": "Refresh your shortlist and retry."}), 403
        payload = json_body()
        if payload is None or set(payload) != {"status"} or payload["status"] not in database.STATUSES:
            return jsonify({"error": "Choose a valid tracking status."}), 400
        if not database.change_status(database.db(), workspace_identity(), scheme_id, payload["status"]):
            return jsonify({"error": "Saved scheme not found."}), 404
        return workspace_response()

    @app.delete("/api/workspace/schemes/<scheme_id>")
    def delete_scheme(scheme_id):
        if not valid_csrf():
            return jsonify({"error": "Refresh your shortlist and retry."}), 403
        database.remove(database.db(), workspace_identity(), scheme_id)
        return workspace_response()

    @app.delete("/api/workspace")
    def clear_workspace():
        if not valid_csrf():
            return jsonify({"error": "Refresh your shortlist and retry."}), 403
        database.clear(database.db(), workspace_identity())
        session.clear()
        return workspace_response()

    @app.errorhandler(500)
    def internal_error(_error):
        return jsonify({"error": "The request could not be completed. Please try again."}), 500

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", debug=False)
