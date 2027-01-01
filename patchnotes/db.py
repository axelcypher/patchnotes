"""What every site shares: a SQLite file with migrations, and the checks for texts, days and addresses.

A site brings its own schema and rules (see sites/). Its data stays in its own file.
"""
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

FIRST_YEAR = 1970

# Obvious secrets only: this is a safety net, not a scanner.
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|\bAKIA[0-9A-Z]{16}\b"
    r"|\bsk-[A-Za-z0-9_-]{24,}|\bhvs\.[A-Za-z0-9_-]{20,}|\bxox[abpr]-[A-Za-z0-9-]{20,}|\bBearer [A-Za-z0-9._~+/-]{24,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")


class Invalid(ValueError):
    """The caller's data cannot be used; the message says what to change. `code` is for sites with error codes."""
    code = "ungueltig"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code or self.code


class NotFound(Invalid):
    """There is no such entry."""
    code = "nicht_gefunden"


def fold(value):
    return " ".join(unicodedata.normalize("NFC", str(value or "")).casefold().split())


def utc():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(name, value, limit, required=False, lines=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Invalid(f"{name} must be text")
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n"))
    value = value.strip() if lines else " ".join(value.split())
    if any(ord(char) < 32 and char not in "\n\t" or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise Invalid(f"{name} contains control characters or broken characters")
    if required and not value:
        raise Invalid(f"{name} is missing")
    if len(value) > limit:
        raise Invalid(f"{name} is too long: {len(value)} characters, at most {limit}")
    if SECRET.search(value):
        raise Invalid(f"{name} looks like it contains a secret (key, token or password); remove it")
    return value


def parse_day(value, name="day"):
    try:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        day = date.fromisoformat(value)
        if day.year < FIRST_YEAR:
            raise ValueError
        return day
    except ValueError:
        raise Invalid(f"{name} must be a date like 2026-01-31") from None


def web_address(name, value, limit=600):
    url = clean_text(name, value, limit, True)
    try:
        parts = urlsplit(url)
        fine = parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password
    except ValueError:
        fine = False
    if not fine or " " in url:
        raise Invalid(f"{name}: not a usable http(s) address")
    return url


def number(name, value, low, high=2**53):
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) < 17:
        value = int(value)  # clients that do not know a field's type yet send the digits as text
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Invalid(f"{name} must be a whole number from {low}" + (f" to {high}" if high < 2**53 else ""))
    return value


class Database:
    """One SQLite file. SCHEMA is a list of scripts, one per version, only ever extended at the end. A function instead of a script gets the connection."""
    SCHEMA = []
    MARK = 0  # says in the file which site it belongs to; files from before the marks have 0 and belong to the team site

    def _functions(self, db):
        """Extra SQL functions of a site."""

    def __init__(self, path, tz, key=""):
        self.path, self.tz, self.key = str(path), tz, key
        with self._open() as db:
            db.execute("PRAGMA journal_mode=WAL")
        with self.write() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            mark = db.execute("PRAGMA application_id").fetchone()[0]
            if mark != self.MARK and (mark or version):
                raise RuntimeError("The database belongs to another site; check SITE and DATABASE_PATH")
            if version > len(self.SCHEMA):
                raise RuntimeError(f"The database is newer (schema {version}) than this version (schema {len(self.SCHEMA)})")
            db.execute(f"PRAGMA application_id={self.MARK}")
            for number, script in enumerate(self.SCHEMA[version:], version + 1):
                if callable(script):
                    script(db)
                for statement in () if callable(script) else script.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute(f"PRAGMA user_version={number}")

    @contextmanager
    def _open(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.create_function("fold", 1, fold, deterministic=True)
            self._functions(db)
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self):
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _public(self, *values):
        """Refuses the server's own key in anything the page or a tool could show."""
        if self.key and any(self.key in value for value in values if value):
            raise Invalid("the text contains the key of this server; remove it")

    def ping(self):
        with self._open() as db:
            db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()

    def today(self):
        return utc().astimezone(self.tz).date()
