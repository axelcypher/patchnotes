"""Personal matters and their deadlines. The page follows later, until then agents read and write over MCP only."""
from flask import Blueprint, current_app, render_template

from .. import Site
from . import tools
from .store import Store

pages = Blueprint("personal", __name__, template_folder="templates")


@pages.get("/")
def page():
    return render_template("personal/index.html", name=current_app.config["APP_NAME"])


SITE = Site(
    title="Personal", server_name="personal", instructions=tools.INSTRUCTIONS, settings=dict, tools=tools.tools, pages=pages, private=True, error_codes=True,
    store=lambda config: Store(config["DATABASE_PATH"], config["TZ"], config["API_KEY"]))
