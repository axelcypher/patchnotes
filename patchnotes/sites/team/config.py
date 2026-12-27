"""Settings only the team page has."""
import re

from ...config import setting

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
    return {"KINDS": parse_kinds(setting("KINDS") or DEFAULT_KINDS)}
