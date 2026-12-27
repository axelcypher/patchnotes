"""Patch notes: a page to read and an MCP endpoint for the agents that write it. SITE chooses which page it is."""
import logging
from pathlib import Path

from flask import Flask, jsonify, request

from . import config, mcp, sites
from .db import Invalid, NotFound

VERSION = (Path(__file__).parent.parent / "VERSION").read_text(encoding="utf-8").strip()
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"


def create_app(**overrides):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    settings = config.load()
    site = app.extensions["site"] = sites.find(overrides.get("SITE", settings["SITE"]))
    app.config.update(settings, **site.settings(), VERSION=VERSION, MAX_CONTENT_LENGTH=1024 * 1024)
    app.config.update(overrides)
    app.config["APP_NAME"] = app.config["APP_NAME"] or site.title
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    store = app.extensions["store"] = site.store(app.config)
    app.extensions["tools"] = site.tools(app.config)
    if app.config["SEED_FILE"]:
        app.logger.info("seed: %s entries imported", store.seed(app.config["SEED_FILE"]))
    if not app.config["API_KEY"]:
        app.logger.warning("No API_KEY is set: the MCP endpoint is off, nobody can add entries")
    app.register_blueprint(mcp.bp)
    app.register_blueprint(site.pages)

    @app.get("/health")
    def health():
        store.ping()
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
        if not request.path.startswith(("/static/", "/site/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
