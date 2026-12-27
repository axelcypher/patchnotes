"""Settings only the team page has."""
import re

from ...config import setting
from ...db import fold
from ...secret_files import secret

ICONS = ("plus", "swap", "check", "flag", "dot")
DEFAULT_KINDS = "neu:Neu:plus, geaendert:Geändert:swap, behoben:Behoben:check, entschieden:Entschieden:flag"


def parse_kinds(text):
    """KINDS is a list `key:Label:icon`; the key is stored and used over MCP, label and icon are shown."""
    kinds = {}
    for item in filter(None, (part.strip() for part in text.split(","))):
        key, _, rest = item.partition(":")
        label, _, icon = rest.partition(":")
        key, label, icon = key.strip(), label.strip(), icon.strip() or "dot"
        if not re.fullmatch(r"[a-z0-9_-]{1,30}", key) or not label or icon not in ICONS or key in kinds:
            raise RuntimeError(f"KINDS: {item!r} is not key:Label:icon with one of the icons {', '.join(ICONS)}")
        kinds[key] = {"label": label, "icon": icon}
    if not kinds:
        raise RuntimeError("KINDS is empty")
    return kinds


def load():
    return {"KINDS": parse_kinds(setting("KINDS") or DEFAULT_KINDS), **load_usage()}


def load_usage():
    """USAGE_URL switches the usage on: the page, the amount at the entries and the tools."""
    url, key = setting("USAGE_URL"), secret("USAGE_KEY").strip()
    if url and not url.startswith(("https://", "http://")):
        raise RuntimeError("USAGE_URL must be an http(s) address")
    if url and not key:
        raise RuntimeError("USAGE_URL needs USAGE_KEY or USAGE_KEY_FILE")
    teams = {}
    for item in filter(None, (part.strip() for part in setting("USAGE_TEAMS").split(","))):
        project, sign, team = item.partition("=")
        if not sign or not project.strip() or not team.strip():
            raise RuntimeError(f"USAGE_TEAMS: {item!r} is not Project=Team")
        teams[fold(project)] = team.strip()
    start = re.fullmatch(r"([0-6]) ([01]?\d|2[0-3])", setting("USAGE_WEEK_START") or "0 0")
    if not start:
        raise RuntimeError("USAGE_WEEK_START is weekday and hour, Monday = 0, e.g. 0 0")
    return {"USAGE_URL": url and url.rstrip("/") + "/", "USAGE_KEY": key, "USAGE_TEAMS": teams, "USAGE_WEEK_START": (int(start[1]), int(start[2]))}
