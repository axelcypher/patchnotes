"""The sites this app can be. One installation is one site with its own database, chosen with SITE.

A site is a package here with a `SITE` of the class below. It shares the database helpers (db.py), the MCP protocol
(mcp.py), the fonts and the theme switch (static/), and brings its own rules, tools, page and look.
"""
from dataclasses import dataclass
from importlib import import_module
from typing import Callable

from flask import Blueprint

NAMES = ("team", "reallife", "personal")


@dataclass(frozen=True)
class Site:
    title: str  # shown unless APP_NAME is set
    server_name: str  # how the MCP server names itself
    instructions: str  # what the agents are told on connecting
    settings: Callable  # () -> dict of the settings only this site has
    store: Callable  # (config) -> store; the store has ping() and seed(path)
    tools: Callable  # (config) -> {name: (description, schema, hints, run)}
    pages: Blueprint  # page, read API and static files under /site/
    private: bool = False  # keeps contents out of the log
    error_codes: bool = False  # answers errors as `code: message`


def find(name):
    if name not in NAMES:
        raise RuntimeError(f"SITE={name} is unknown, use one of: {', '.join(NAMES)}")
    return import_module(f"{__name__}.{name}").SITE
