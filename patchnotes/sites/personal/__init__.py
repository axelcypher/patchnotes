"""Personal matters and their deadlines: agents collect them over MCP, the person sees them on the page and can finish or put them off there.

The page has no login of its own. It belongs behind a proxy that only lets the person through."""
from flask import Blueprint, abort, current_app, jsonify, render_template, request

from .. import Site
from ...config import setting
from ...db import Invalid
from . import tools
from .store import PERSON, PERSON_SHOWN, STATUS, Store

pages = Blueprint("personal", __name__, template_folder="templates", static_folder="static", static_url_path="/site")


def settings():
    """CLIENT_NAMES, "importer:Assistant, other:Helper": what the page calls the clients that CLIENT_HEADER names."""
    found = {}
    for part in filter(None, (part.strip() for part in setting("CLIENT_NAMES").split(","))):
        client, _, name = (piece.strip() for piece in part.partition(":"))
        if not client or not name:
            raise RuntimeError("CLIENT_NAMES must look like client:Name, other:Name")
        if name.casefold() == PERSON_SHOWN:
            raise RuntimeError(f"CLIENT_NAMES: {PERSON_SHOWN} is the person on the page")
        found[client] = name
    return {"CLIENT_NAMES": found}


@pages.get("/")
def page():
    return render_template("personal/index.html", name=current_app.config["APP_NAME"], version=current_app.config["VERSION"])


@pages.get("/api/matters")
def matters():
    return jsonify(current_app.extensions["store"].matters() | {"namen": {**current_app.config["CLIENT_NAMES"], PERSON: PERSON_SHOWN}})


@pages.post("/api/status")
def status():
    """A decision of the person. Only JSON from this page: a form on another site can send neither."""
    if not request.is_json or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
        abort(403)
    try:
        data = request.get_json(silent=True)
    except RecursionError:
        data = None
    if not isinstance(data, dict):
        raise Invalid("the body must be an object")
    if data.get("status") not in STATUS:
        raise Invalid(f"status must be one of: {', '.join(STATUS)}")
    undo = data.get("zuruecknehmen", False)
    if not isinstance(undo, bool):
        raise Invalid("zuruecknehmen must be true or false")
    # an undo goes back to how it was, also without the protection a decision brings
    return jsonify(current_app.extensions["store"].set_status(data.get("id"), data.get("revision"), data.get("status"),
                                                               data.get("zurueckgestellt_bis"), not undo, undo, PERSON))


SITE = Site(
    title="Personal", server_name="personal", instructions=tools.INSTRUCTIONS, settings=settings, tools=tools.tools, pages=pages, private=True, error_codes=True,
    store=lambda config: Store(config["DATABASE_PATH"], config["TZ"], config["API_KEY"]))
