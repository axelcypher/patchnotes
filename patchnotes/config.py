"""Settings from the environment. Nothing about a site is built in: names, zone and key come from outside."""
import os
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .secret_files import secret

MIN_KEY_LENGTH = 32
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
    zone = os.environ.get("TIMEZONE", "").strip() or "UTC"
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise RuntimeError(f"TIMEZONE={zone} is not a known time zone") from error
    key = secret("API_KEY").strip()
    if key and len(key) < MIN_KEY_LENGTH:
        raise RuntimeError(f"API_KEY is too short, it needs at least {MIN_KEY_LENGTH} characters")
    return {
        "APP_NAME": os.environ.get("APP_NAME", "").strip() or "Patchnotes",
        "PUBLIC_URL": os.environ.get("PUBLIC_URL", "").strip().rstrip("/"),
        "DATABASE_PATH": os.environ.get("DATABASE_PATH", "").strip() or "patchnotes.db",
        "SEED_FILE": os.environ.get("SEED_FILE", "").strip(),
        "TZ": tz,
        "KINDS": parse_kinds(os.environ.get("KINDS", "").strip() or DEFAULT_KINDS),
        "CLIENT_HEADER": os.environ.get("CLIENT_HEADER", "").strip(),
        "WRITING_RULES": os.environ.get("WRITING_RULES", "").strip(),
        "API_KEY": key,
    }
