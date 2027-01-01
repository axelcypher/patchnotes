"""World events told as the patch notes of a game, with a globe."""
from flask import Blueprint, current_app, jsonify, render_template, request

from .. import Site
from ...config import names, setting
from ...web import int_arg
from . import tools
from .store import Store

pages = Blueprint("reallife", __name__, template_folder="templates", static_folder="static", static_url_path="/site")


def settings():
    if setting("REVIEW_CLIENTS") and not setting("CLIENT_HEADER"):
        raise RuntimeError("REVIEW_CLIENTS needs CLIENT_HEADER, the header in which the gateway names the client")
    return {"REVIEW_CLIENTS": names(setting("REVIEW_CLIENTS"))}


@pages.get("/")
def page():
    return render_template("reallife/index.html", name=current_app.config["APP_NAME"], version=current_app.config["VERSION"])


@pages.get("/api/patch")
def patch():
    return jsonify(current_app.extensions["store"].patch(request.args.get("woche"), int_arg("eintrag", 0)))


SITE = Site(
    title="RealLife", server_name="reallife", instructions=tools.INSTRUCTIONS, settings=settings, tools=tools.tools, pages=pages, error_codes=True,
    store=lambda config: Store(config["DATABASE_PATH"], config["TZ"], config["API_KEY"]))
