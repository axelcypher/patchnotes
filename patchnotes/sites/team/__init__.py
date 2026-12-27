"""Changelog of teams whose work is done by agents."""
from flask import Blueprint, current_app, jsonify, render_template, request

from .. import Site
from ...web import int_arg
from . import config, tools
from .store import Store

pages = Blueprint("team", __name__, template_folder="templates", static_folder="static", static_url_path="/site")


def _store():
    return current_app.extensions["store"]


@pages.get("/")
def page():
    return render_template("team/index.html", name=current_app.config["APP_NAME"], version=current_app.config["VERSION"])


@pages.get("/api/window")
def window():
    return jsonify(_store().window(request.args.get("end"), int_arg("days", 15)))


@pages.get("/api/search")
def search():
    args = request.args
    return jsonify(_store().search(args.get("q", ""), args.get("team"), args.get("kind"), limit=int_arg("limit", 60), offset=int_arg("offset", 0)))


@pages.get("/api/entries/<int:entry_id>")
def entry(entry_id):
    found = _store().entry(entry_id)
    return (jsonify(error="withdrawn"), 404) if found.get("withdrawn") else jsonify(found)


SITE = Site(
    title="Patchnotes", server_name="patchnotes", instructions=tools.INSTRUCTIONS, settings=config.load, tools=tools.tools, pages=pages,
    store=lambda settings: Store(settings["DATABASE_PATH"], settings["TZ"], settings["KINDS"], settings["API_KEY"]))
