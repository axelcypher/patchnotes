"""Changelog of teams whose work is done by agents."""
from flask import Blueprint, abort, current_app, jsonify, render_template, request

from .. import Site
from ...db import Invalid
from ...web import int_arg
from . import config, tools
from .store import Store
from .usage import Unavailable, Usage

pages = Blueprint("team", __name__, template_folder="templates", static_folder="static", static_url_path="/site")


def _store():
    return current_app.extensions["store"]


@pages.get("/")
def page():
    return render_template("team/index.html", name=current_app.config["APP_NAME"], version=current_app.config["VERSION"], usage=bool(_store().usage))


@pages.get("/api/window")
def window():
    return jsonify(_store().window(request.args.get("end"), int_arg("days", 15)))


@pages.get("/api/search")
def search():
    args = request.args
    return jsonify(_store().search(args.get("q", ""), args.get("team"), args.get("kind"), limit=int_arg("limit", 60), offset=int_arg("offset", 0), session=args.get("thread")))


@pages.get("/api/entries/<int:entry_id>")
def entry(entry_id):
    found = _store().entry(entry_id)
    return (jsonify(error="withdrawn"), 404) if found.get("withdrawn") else jsonify(found)


def _usage():
    """Without a counting service there is no usage: neither page nor data."""
    return _store().usage or abort(404)


@pages.errorhandler(Unavailable)
def unavailable(error):
    return jsonify(error=str(error)), 503


@pages.get("/verbrauch")
def usage_page():
    _usage()
    return render_template("team/usage.html", name=current_app.config["APP_NAME"], version=current_app.config["VERSION"], usage=True)


@pages.get("/api/usage")
def usage_overview():
    wanted = {name: request.args.get(name) for name in ("day", "week", "team", "kind", "model")}
    return jsonify({**_usage().overview(**wanted), "team_order": [team["id"] for team in _store().teams()]})


@pages.get("/api/usage/entries")
def usage_entries():
    ids = request.args.get("ids", "").split(",")
    if not all(part.isascii() and part.isdigit() and len(part) < 17 for part in ids):
        raise Invalid("ids must be numbers, separated by commas")
    return jsonify(_usage().of_entries([int(part) for part in ids]))


def _open(settings):
    store = Store(settings["DATABASE_PATH"], settings["TZ"], settings["KINDS"], settings["API_KEY"])
    if settings["USAGE_URL"]:
        store.usage_key = settings["USAGE_KEY"]
        store.usage = Usage(store, settings["USAGE_URL"], settings["USAGE_KEY"], settings["USAGE_TEAMS"], settings["USAGE_WEEK_START"])
    return store


SITE = Site(
    title="Patchnotes", server_name="patchnotes", instructions=tools.INSTRUCTIONS, settings=config.load, tools=tools.tools, pages=pages, store=_open)
