"""Changelog of the teams: a page to read and an MCP endpoint for the agents that write it."""
import logging
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from . import config, mcp
from .store import Invalid, NotFound, Store

VERSION = (Path(__file__).parent.parent / "VERSION").read_text(encoding="utf-8").strip()
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"


def create_app(**overrides):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.config.update(config.load(), VERSION=VERSION, MAX_CONTENT_LENGTH=1024 * 1024)
    app.config.update(overrides)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    store = app.extensions["store"] = Store(app.config["DATABASE_PATH"], app.config["TZ"], app.config["KINDS"], app.config["API_KEY"])
    if app.config["SEED_FILE"]:
        app.logger.info("seed: %s entries imported", store.seed(app.config["SEED_FILE"]))
    if not app.config["API_KEY"]:
        app.logger.warning("No API_KEY is set: the MCP endpoint is off, nobody can add entries")
    app.register_blueprint(mcp.bp)

    @app.get("/")
    def page():
        return render_template("index.html", name=app.config["APP_NAME"], version=VERSION)

    @app.get("/api/window")
    def window():
        return jsonify(store.window(request.args.get("end"), _int("days", 15)))

    @app.get("/api/search")
    def search():
        args = request.args
        return jsonify(store.search(args.get("q", ""), args.get("team"), args.get("kind"), limit=_int("limit", 60), offset=_int("offset", 0)))

    @app.get("/api/entries/<int:entry_id>")
    def entry(entry_id):
        found = store.entry(entry_id)
        return (jsonify(error="withdrawn"), 404) if found.get("withdrawn") else jsonify(found)

    @app.get("/health")
    def health():
        store.teams()
        return jsonify(status="ok", version=VERSION)

    @app.errorhandler(Invalid)
    def invalid(error):
        return jsonify(error=str(error)), 404 if isinstance(error, NotFound) else 400

    @app.errorhandler(413)
    def too_large(_):
        return jsonify(error="The request is larger than 1 MiB"), 413

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    return app


def _int(name, default):
    try:
        return int(request.args.get(name, default))
    except ValueError:
        raise Invalid(f"{name} must be a whole number") from None
