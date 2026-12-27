"""Settings from the environment. Nothing about a site is built in: names, zone and key come from outside."""
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .secret_files import secret

MIN_KEY_LENGTH = 32


def setting(name):
    return os.environ.get(name, "").strip()


def names(value):
    return frozenset(filter(None, (part.strip() for part in value.split(","))))


def load():
    """What every site needs; a site adds its own settings (see sites/)."""
    zone = setting("TIMEZONE") or "UTC"
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise RuntimeError(f"TIMEZONE={zone} is not a known time zone") from error
    key = secret("API_KEY").strip()
    if key and len(key) < MIN_KEY_LENGTH:
        raise RuntimeError(f"API_KEY is too short, it needs at least {MIN_KEY_LENGTH} characters")
    return {
        "SITE": setting("SITE") or "team",
        "APP_NAME": setting("APP_NAME"),
        "PUBLIC_URL": setting("PUBLIC_URL").rstrip("/"),
        "DATABASE_PATH": setting("DATABASE_PATH") or "patchnotes.db",
        "SEED_FILE": setting("SEED_FILE"),
        "TZ": tz,
        "CLIENT_HEADER": setting("CLIENT_HEADER"),
        "WRITING_RULES": setting("WRITING_RULES"),
        "API_KEY": key,
    }
