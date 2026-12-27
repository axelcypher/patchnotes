"""Teams, entries and day summaries in SQLite, with every rule for what an entry may hold.

Entries are never deleted: a correction keeps the former state in `revisions`, a withdrawn entry only
disappears from the page and the search.
"""
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from ...db import FIRST_YEAR, Database, Invalid, NotFound, clean_text, fold, number, parse_day, stamp, utc, web_address

LIMITS = {"team": 60, "title": 140, "text": 4000, "topic": 60, "agent": 80, "reason": 500, "summary": 600, "session": 120}
MAX_LINKS = 30
MAX_DAYS = 31
ENTRY_FIELDS = ("team", "kind", "title", "text", "topic", "links", "agent", "session", "at", "day")
log = logging.getLogger(__name__)

SCHEMA = [
    """
    CREATE TABLE teams (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE team_names (key TEXT PRIMARY KEY, team_id INTEGER NOT NULL REFERENCES teams(id));
    CREATE TABLE entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL REFERENCES teams(id),
        kind TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, topic TEXT NOT NULL, agent TEXT NOT NULL,
        client TEXT NOT NULL DEFAULT '', day TEXT NOT NULL, at TEXT, links TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT, withdrawn_at TEXT, withdrawn_reason TEXT);
    CREATE INDEX entries_day ON entries(day);
    CREATE TABLE revisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id INTEGER NOT NULL REFERENCES entries(id),
        replaced_at TEXT NOT NULL, state TEXT NOT NULL);
    CREATE TABLE summaries (day TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE summary_revisions (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, text TEXT NOT NULL, replaced_at TEXT NOT NULL);
    CREATE TABLE seeds (name TEXT PRIMARY KEY, imported_at TEXT NOT NULL);
    """,
    """
    ALTER TABLE entries ADD COLUMN session TEXT NOT NULL DEFAULT '';
    CREATE INDEX entries_session ON entries(session) WHERE session<>'';
    """,
]


def _text(name, value, required=False, limit=None, lines=False):
    return clean_text(name, value, limit or LIMITS[name], required, lines)


def session_id(value):
    """The id of the session an entry comes from. Claude Code writes cse_…, its links session_… for the same one."""
    value = _text("session", value)
    if not re.fullmatch(r"[A-Za-z0-9._:-]*", value):
        raise Invalid("session must be the plain id: letters, digits and . _ : - only")
    return "session_" + value[4:] if value.startswith("cse_") else value


def _links_text(links):
    """What the search looks at: labels and addresses, not the JSON around them."""
    return " ".join(f"{link['label']} {link['url']}" for link in json.loads(links))


def _links(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise Invalid("links must be a list")
    if len(value) > MAX_LINKS:
        raise Invalid(f"too many links, at most {MAX_LINKS}")
    links = []
    for item in value:
        if isinstance(item, str):
            item = {"url": item}
        if not isinstance(item, dict):
            raise Invalid("each link needs url and label")
        url = web_address("links.url", item.get("url"))
        parts = urlsplit(url)
        label = _text("links.label", item.get("label"), False, 200)
        if not label:
            pull = re.fullmatch(r"/[^/]+/([^/]+)/(?:pull|issues)/(\d+)/?", parts.path)
            label = f"{pull[1]} #{pull[2]}" if pull else parts.hostname + parts.path.rstrip("/")
            label = label[:200]
        links.append({"label": label, "url": url})
    return links


class Store(Database):
    SCHEMA = SCHEMA
    usage = None  # set when a counting service is configured, see usage.py
    usage_key = ""

    def __init__(self, path, tz, kinds, key=""):
        self.kinds = kinds
        super().__init__(path, tz, key)

    def _public(self, *values):
        super()._public(*values)
        if len(self.usage_key) >= 16 and any(self.usage_key in value for value in values if value):
            raise Invalid("the text contains a key of this server; remove it")

    def _functions(self, db):
        db.create_function("links_text", 1, _links_text, deterministic=True)

    # --- time

    def _when(self, at, day):
        """(day, at): a point in time if there is one, else only the day; without both it is now."""
        now = utc()
        if at not in (None, ""):
            try:
                if not isinstance(at, str) or "T" not in at.replace(" ", "T"):
                    raise ValueError
                moment = datetime.fromisoformat(at.strip())
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=self.tz)
                moment = moment.astimezone(timezone.utc)
                if moment.year <= FIRST_YEAR:
                    raise ValueError
            except (ValueError, OverflowError):
                raise Invalid("at must be a time like 2026-01-31T14:30 (local) or 2026-01-31T13:30:00Z") from None
            if moment > now + timedelta(minutes=10):
                raise Invalid("at lies in the future; entries describe finished work")
            local = moment.astimezone(self.tz).date()
            if day and parse_day(day) != local:
                raise Invalid(f"day {day} does not match at, which is on {local}")
            return local.isoformat(), stamp(moment)
        if day:
            value = parse_day(day)
            if value > self.today():
                raise Invalid("day lies in the future; entries describe finished work")
            return value.isoformat(), None
        return self.today().isoformat(), stamp(now)

    # --- teams

    def _team(self, db, name):
        name = _text("team", name, True)
        row = db.execute("SELECT t.* FROM team_names n JOIN teams t ON t.id=n.team_id WHERE n.key=?", (fold(name),)).fetchone()
        if row:
            return row
        known = ", ".join(row["name"] for row in db.execute("SELECT name FROM teams ORDER BY id")) or "none yet"
        raise Invalid(f"unknown team {name!r}. Known teams: {known}. Use add_team only if the team is really new")

    def _add_team(self, db, name):
        name = _text("team", name, True)
        self._public(name)
        if db.execute("SELECT 1 FROM team_names WHERE key=?", (fold(name),)).fetchone():
            return False
        team = db.execute("INSERT INTO teams(name, created_at) VALUES(?,?)", (name, stamp(utc()))).lastrowid
        db.execute("INSERT INTO team_names VALUES(?,?)", (fold(name), team))
        return True

    def add_team(self, name):
        with self.write() as db:
            added = self._add_team(db, name)
        return {"team": name, "added": added}

    def rename_team(self, team, new_name):
        with self.write() as db:
            row = self._team(db, team)
            new_name = _text("team", new_name, True)
            self._public(new_name)
            owner = db.execute("SELECT team_id FROM team_names WHERE key=?", (fold(new_name),)).fetchone()
            if owner and owner["team_id"] != row["id"]:
                raise Invalid(f"{new_name!r} is already the name, or a former name, of another team")
            db.execute("INSERT OR IGNORE INTO team_names VALUES(?,?)", (fold(new_name), row["id"]))
            db.execute("UPDATE teams SET name=? WHERE id=?", (new_name, row["id"]))
        return {"team": new_name, "former_name": row["name"]}

    def teams(self):
        with self._open() as db:
            return [dict(row) for row in db.execute(
                "SELECT t.id, t.name, COUNT(e.id) AS entries, MAX(e.day) AS last_day FROM teams t"
                " LEFT JOIN entries e ON e.team_id=t.id AND e.withdrawn_at IS NULL GROUP BY t.id ORDER BY t.id")]

    # --- entries

    def _kind(self, value):
        key = fold(value)
        for kind, shown in self.kinds.items():
            if key in (kind, fold(shown["label"])):
                return kind
        raise Invalid(f"kind must be one of: {', '.join(self.kinds)}")

    def _clean(self, data, only=None):
        """The usable values of an entry; with `only`, just those fields, as a correction leaves the others alone."""
        checks = {"kind": lambda: self._kind(data.get("kind")), "title": lambda: _text("title", data.get("title"), True),
                  "text": lambda: _text("text", data.get("text"), lines=True), "topic": lambda: _text("topic", data.get("topic")),
                  "agent": lambda: _text("agent", data.get("agent")), "session": lambda: session_id(data.get("session")), "links": lambda: json.dumps(_links(data.get("links")), ensure_ascii=False)}
        clean = {name: check() for name, check in checks.items() if only is None or name in only}
        if only is None or "at" in only or "day" in only:
            clean["day"], clean["at"] = self._when(data.get("at"), data.get("day"))
        self._public(*clean.values())
        return clean

    def _submit(self, db, data, client=""):
        if not isinstance(data, dict):
            raise Invalid("an entry must be an object")
        unknown = [str(name) for name in data if name not in ENTRY_FIELDS]
        if unknown:
            raise Invalid(f"unknown field: {', '.join(unknown)}")
        team = self._team(db, data.get("team"))
        clean = self._clean(data)
        same = db.execute("SELECT id FROM entries WHERE team_id=? AND day=? AND fold(title)=? AND withdrawn_at IS NULL",
                          (team["id"], clean["day"], fold(clean["title"]))).fetchone()
        if same:
            return self._entry(db, same["id"]), False
        names = ", ".join(clean)
        marks = ",".join("?" * len(clean))
        new = db.execute(f"INSERT INTO entries(team_id, created_at, client, {names}) VALUES(?,?,?,{marks})",
                         (team["id"], stamp(utc()), client, *clean.values())).lastrowid
        return self._entry(db, new), True

    def submit(self, entries, client=""):
        """All or none: with one unusable entry nothing is stored. Returns [(entry, is_new)].

        `client` is what a gateway says about the caller: kept as extra information, never a reason to refuse."""
        done = []
        try:
            client = _text("agent", client)
            self._public(client)
        except Invalid:
            client = ""
        with self.write() as db:
            for number, data in enumerate(entries, 1):
                try:
                    done.append(self._submit(db, data, client))
                except Invalid as error:
                    raise Invalid(f"entry {number}: {error}" if len(entries) > 1 else str(error)) from None
        return done

    def _own(self, db, entry_id, team):
        row = db.execute("SELECT * FROM entries WHERE id=?", (number("id", entry_id, 1),)).fetchone()
        if not row:
            raise Invalid(f"there is no entry {entry_id}")
        if row["team_id"] != self._team(db, team)["id"]:
            raise Invalid(f"entry {entry_id} belongs to another team; a team changes only its own entries")
        if row["withdrawn_at"]:
            raise Invalid(f"entry {entry_id} is withdrawn; submit it again instead")
        return row

    def _keep(self, db, row):
        db.execute("INSERT INTO revisions(entry_id, replaced_at, state) VALUES(?,?,?)",
                   (row["id"], stamp(utc()), json.dumps(dict(row), ensure_ascii=False)))

    def update(self, entry_id, team, changes):
        changes = {name: value for name, value in changes.items() if value is not None}  # null means: not given
        if not changes:
            raise Invalid("nothing to change was given")
        with self.write() as db:
            row = self._own(db, entry_id, team)
            if ("at" in changes or "day" in changes) and not changes.get("at") and not changes.get("day"):
                raise Invalid("give at or day a value")
            clean = self._clean(changes, only=changes)
            day, title = clean.get("day", row["day"]), clean.get("title", row["title"])
            same = db.execute("SELECT id FROM entries WHERE team_id=? AND day=? AND fold(title)=? AND withdrawn_at IS NULL AND id<>?",
                              (row["team_id"], day, fold(title), row["id"])).fetchone()
            if same:
                raise Invalid(f"entry {same['id']} of the same day already has this title")
            self._keep(db, row)
            fields = ", ".join(f"{name}=?" for name in clean)
            db.execute(f"UPDATE entries SET {fields}, updated_at=? WHERE id=?", (*clean.values(), stamp(utc()), row["id"]))
            return self._entry(db, row["id"])

    def withdraw(self, entry_id, team, reason):
        reason = _text("reason", reason, True)
        self._public(reason)
        with self.write() as db:
            row = self._own(db, entry_id, team)
            self._keep(db, row)
            db.execute("UPDATE entries SET withdrawn_at=?, withdrawn_reason=? WHERE id=?", (stamp(utc()), reason, row["id"]))
            return self._entry(db, row["id"])

    def _shape(self, row):
        entry = {name: row[name] for name in ("id", "team", "team_id", "kind", "title", "text", "topic", "agent", "session", "client", "day")}
        entry["time"] = None
        if row["at"]:
            entry["time"] = datetime.fromisoformat(row["at"]).astimezone(self.tz).strftime("%H:%M")
        entry.update(at=row["at"], links=json.loads(row["links"]), corrected=bool(row["updated_at"]))
        if row["withdrawn_at"]:
            entry.update(withdrawn=True, withdrawn_reason=row["withdrawn_reason"])
        return entry

    def _entry(self, db, entry_id):
        row = db.execute("SELECT e.*, t.name AS team FROM entries e JOIN teams t ON t.id=e.team_id WHERE e.id=?", (entry_id,)).fetchone()
        return self._shape(row) if row else None

    def entry(self, entry_id):
        with self._open() as db:
            entry = self._entry(db, number("id", entry_id, 1))
        if not entry:
            raise NotFound(f"there is no entry {entry_id}")
        return entry

    def search(self, query="", team=None, kind=None, first=None, last=None, limit=30, offset=0, session=None):
        limit, offset = number("limit", limit, 1, 200), number("offset", offset, 0)
        where, values = ["e.withdrawn_at IS NULL"], []
        words = fold(_text("query", query, limit=200)).split()
        if len(words) > 12:
            raise Invalid("too many words, at most 12")
        for word in words:
            where.append("instr(fold(e.title || ' ' || e.text || ' ' || e.topic || ' ' || e.agent || ' ' || links_text(e.links) || ' ' || t.name), ?) > 0")
            values.append(word)
        with self._open() as db:
            if team:
                where.append("e.team_id=?")
                values.append(self._team(db, team)["id"])
            if session:
                where.append("e.session=?")
                values.append(session_id(session))
            if kind:
                where.append("e.kind=?")
                values.append(self._kind(kind))
            for sign, bound, name in ((">=", first, "from"), ("<=", last, "to")):
                if bound:
                    where.append(f"e.day{sign}?")
                    values.append(parse_day(bound, name).isoformat())
            base = f"FROM entries e JOIN teams t ON t.id=e.team_id WHERE {' AND '.join(where)}"
            total = db.execute(f"SELECT COUNT(*) {base}", values).fetchone()[0]
            rows = db.execute(f"SELECT e.*, t.name AS team {base} ORDER BY e.day DESC, e.at IS NULL, e.at DESC, e.id LIMIT ? OFFSET ?",
                              (*values, limit, offset)).fetchall()
        return {"total": total, "entries": [self._shape(row) for row in rows]}

    # --- what the usage needs to know (see usage.py)

    def team_keys(self):
        """{folded name, also a former one: (id, name now)}"""
        with self._open() as db:
            return {row["key"]: (row["id"], row["name"]) for row in db.execute("SELECT n.key, t.id, t.name FROM team_names n JOIN teams t ON t.id=n.team_id")}

    def entry_keys(self, ids=None, sessions=(), first="", last=""):
        """What assigns entries to sessions: of the given entries, or of those of the sessions and those without a session id from `first` to `last`."""
        where, values = ("id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)) if ids is not None else (
            "(session<>'' AND session IN (SELECT value FROM json_each(?)) OR (session='' AND agent<>'' AND day BETWEEN ? AND ?))", (json.dumps(sorted(sessions)), first, last))
        with self._open() as db:
            return [dict(row) for row in db.execute(f"SELECT id, team_id, agent, session, day, at FROM entries WHERE withdrawn_at IS NULL AND {where}", values)]

    # --- days

    def set_summary(self, day, text):
        day = parse_day(day)
        if day > self.today():
            raise Invalid("day lies in the future")
        text = _text("summary", text)
        self._public(text)
        with self.write() as db:
            db.execute("INSERT INTO summary_revisions(day, text, replaced_at) SELECT day, text, ? FROM summaries WHERE day=?", (stamp(utc()), day.isoformat()))
            if text:
                db.execute("INSERT INTO summaries VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET text=excluded.text, updated_at=excluded.updated_at",
                           (day.isoformat(), text, stamp(utc())))
            else:
                db.execute("DELETE FROM summaries WHERE day=?", (day.isoformat(),))
        return {"day": day.isoformat(), "text": text}

    def window(self, last=None, days=15):
        """Everything the page needs for `days` days up to and including `last`."""
        days = number("days", days, 1, MAX_DAYS)
        today = self.today()
        last = min(parse_day(last, "end"), today) if last else today
        try:
            first = last - timedelta(days=days - 1)
        except OverflowError:
            raise Invalid("end is too early") from None
        bounds = (first.isoformat(), last.isoformat())
        with self._open() as db:
            rows = db.execute("SELECT e.*, t.name AS team FROM entries e JOIN teams t ON t.id=e.team_id WHERE e.withdrawn_at IS NULL"
                              " AND e.day BETWEEN ? AND ? ORDER BY e.day DESC, e.at IS NULL, e.at DESC, e.id", bounds).fetchall()
            summaries = {row["day"]: row["text"] for row in db.execute("SELECT * FROM summaries WHERE day BETWEEN ? AND ?", bounds)}
            before = db.execute("SELECT COUNT(*) AS n, MAX(day) AS last FROM entries WHERE withdrawn_at IS NULL AND day<?", bounds[:1]).fetchone()
        return {"today": today.isoformat(), "first": bounds[0], "last": bounds[1], "days": days, "teams": self.teams(), "kinds": self.kinds,
                "entries": [self._shape(row) for row in rows], "summaries": summaries,
                "older": {"count": before["n"], "last_day": before["last"]}}

    def seed(self, path):
        """First import from a JSON file {"name", "teams", "entries"}: once per name, never a second time."""
        try:
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            with self._open() as db:
                if not db.execute("SELECT 1 FROM seeds").fetchone():
                    raise
            log.warning("SEED_FILE %s is gone; an import has already run, so it is not needed", path)
            return 0
        with self.write() as db:
            if db.execute("SELECT 1 FROM seeds WHERE name=?", (data["name"],)).fetchone():
                return 0
            for team in data.get("teams", []):
                self._add_team(db, team)
            new = 0
            for number, entry in enumerate(data["entries"], 1):
                try:
                    stored, is_new = self._submit(db, entry)
                    new += is_new
                    if not is_new:
                        log.warning("%s, entry %s left out: entry %s has the same team, day and title", path, number, stored["id"])
                except Invalid as error:
                    raise Invalid(f"{path}, entry {number}: {error}") from None
            db.execute("INSERT INTO seeds VALUES(?,?)", (data["name"], stamp(utc())))
        return new
