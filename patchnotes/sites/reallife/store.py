"""World events as patch notes: stories with steps, sources, revisions and a review for delicate ones.

A story is one JSON state per revision. `head` is the newest revision, `live` the one the page shows; they differ
while a change waits for its review. `published` keeps the last public revision per week: a story stands in the week
of its last step that has happened, and a week that is over keeps its version when the story goes on.
"""
import hashlib
import json
from datetime import timedelta

from ...categories import TABLE as CATEGORIES
from ...categories import Categories
from ...db import Database, Invalid, NotFound, clean_text, fold, number, parse_day, stamp, utc, web_address
from . import places
from .dates import days_of, parse, parse_week, week_of, weeks_of_month

KINDS = {"neu": "Neu", "geaendert": "Geändert", "behoben": "Behoben", "offen": "Offen"}
STATUS = ("entwurf", "pruefung", "online")
PLACES = ("ort", "weltweit", "all")
RELATIONS = ("eingetreten", "verschoben", "abgesagt")
LIMITS = {"titel": 90, "kurzname": 24, "text": 1200, "alt": 40, "neu": 40, "alt_neu_hinweis": 40, "ort": 80, "zweiter_ort": 80, "suchworte": 300,
          "schritt": 200, "pruefgrund": 300, "hinweis": 1000, "grund": 300, "satz": 400, "herausgeber": 60, "belegstelle": 600}
MAX_STEPS, MAX_SOURCES = 40, 8
FIELDS = ("titel", "kurzname", "art", "kategorie", "text", "alt", "neu", "alt_neu_hinweis", "skala_ende", "lage", "ort", "lat", "lon", "zweiter_ort",
          "zweiter_lat", "zweiter_lon", "umlaufbahn", "hervorheben", "suchworte", "schritte")
STEP_FIELDS = ("schritt_id", "datum", "text", "stand", "quellen", "fruehere_termine")
SOURCE_FIELDS = ("url", "herausgeber", "veroeffentlicht_am", "belegstelle")
# Changing only these never needs a new review: they say nothing about the event itself.
LOOKS = ("kategorie", "skala_ende", "lat", "lon", "zweiter_lat", "zweiter_lon", "ort_gefunden", "zweiter_ort_gefunden", "umlaufbahn", "hervorheben", "suchworte", "naechste_schritt_id")
WORD = 4


def happened(state):
    return [step for step in state["schritte"] if step["stand"] == "passiert"]


def planned(state):
    return [step for step in state["schritte"] if step["stand"] == "geplant"]


def day_of(state):
    """The day of an entry is that of its last step that has happened; None while all of it is planned."""
    return max((step["von"] for step in happened(state)), default=None)


def _into_week(db, story_id, revision, state, at):
    """Makes a public revision the version of the week of its last step."""
    day = day_of(state)
    week = week_of(day) if day else ""
    # a corrected date can leave a week in which nothing of the story has happened
    first = min((week_of(step["von"]) for step in happened(state)), default="")
    db.execute("DELETE FROM published WHERE story_id=? AND (week>? OR week<?)", (story_id, week, first))
    if day:
        db.execute("INSERT INTO published VALUES(?,?,?,?) ON CONFLICT(story_id, week) DO UPDATE SET revision=excluded.revision, at=excluded.at", (story_id, week, revision, at))


def _weekly(db):
    """Patches were monthly before. The weeks are built from all revisions that were public; the sentences about months stay."""
    db.execute("DROP TABLE published")
    db.execute("CREATE TABLE published (story_id INTEGER NOT NULL REFERENCES stories(id), week TEXT NOT NULL, revision INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY (story_id, week))")
    db.execute("ALTER TABLE patches RENAME TO month_patches")
    db.execute("CREATE TABLE patches (week TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT NOT NULL)")
    db.execute("ALTER TABLE patch_revisions RENAME COLUMN month TO patch")
    rows = db.execute("SELECT r.*, (SELECT MAX(v.decided_at) FROM reviews v WHERE v.story_id=r.story_id AND v.revision=r.revision) AS decided"
                      " FROM revisions r WHERE r.status='online' ORDER BY r.story_id, r.revision").fetchall()
    for row in rows:
        _into_week(db, row["story_id"], row["revision"], json.loads(row["state"]), row["decided"] or row["created_at"])


SCHEMA = [CATEGORIES + """;
    CREATE TABLE stories (
        id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT NOT NULL, critical INTEGER NOT NULL DEFAULT 0,
        head INTEGER NOT NULL, live INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, withdrawn_at TEXT, withdrawn_reason TEXT);
    CREATE TABLE revisions (
        story_id INTEGER NOT NULL REFERENCES stories(id), revision INTEGER NOT NULL, state TEXT NOT NULL, status TEXT NOT NULL,
        client TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, PRIMARY KEY (story_id, revision));
    CREATE TABLE published (
        story_id INTEGER NOT NULL REFERENCES stories(id), month TEXT NOT NULL, revision INTEGER NOT NULL, at TEXT NOT NULL,
        PRIMARY KEY (story_id, month));
    CREATE TABLE reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT, story_id INTEGER NOT NULL REFERENCES stories(id), revision INTEGER NOT NULL,
        reason TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, decided_at TEXT, done_at TEXT);
    CREATE TABLE requests (key TEXT PRIMARY KEY, content TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE rechecks (story_id INTEGER NOT NULL, step_id INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (story_id, step_id));
    CREATE TABLE patches (month TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE patch_revisions (id INTEGER PRIMARY KEY AUTOINCREMENT, month TEXT NOT NULL, text TEXT NOT NULL, replaced_at TEXT NOT NULL);
    CREATE TABLE seeds (name TEXT PRIMARY KEY, imported_at TEXT NOT NULL)
    """,
    "ALTER TABLE categories ADD COLUMN place INTEGER",  # set by the editor: these come first on the page
    _weekly]


def _text(name, value, required=False, lines=False):
    return clean_text(name, value, LIMITS[name], required, lines)


def _one_of(name, value, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise Invalid(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _flag(name, value):
    if value is None:
        return False
    if not isinstance(value, bool):
        raise Invalid(f"{name} must be true or false")
    return value


def _decimal(name, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise Invalid(f"{name} must be a number from {low} to {high}")
    return round(float(value), 4)


def _only(name, value, known):
    if not isinstance(value, dict):
        raise Invalid(f"{name} must be an object")
    unknown = [str(key) for key in value if key not in known]
    if unknown:
        raise Invalid(f"{name}: unknown field {', '.join(unknown)}. Known: {', '.join(known)}")


def _sources(value, needed):
    value = [] if value is None else value
    if not isinstance(value, list) or len(value) > MAX_SOURCES:
        raise Invalid(f"quellen must be a list of at most {MAX_SOURCES}")
    if needed and not value:
        raise Invalid("quellen: a step that has happened needs at least one source")
    out = []
    for item in value:
        _only("quellen", item, SOURCE_FIELDS)
        day = item.get("veroeffentlicht_am")
        out.append({"url": web_address("quellen.url", item.get("url"), 1000), "herausgeber": _text("herausgeber", item.get("herausgeber"), True),
                    "veroeffentlicht_am": parse_day(day, "veroeffentlicht_am").isoformat() if day else None, "belegstelle": _text("belegstelle", item.get("belegstelle"))})
    return out


def _words(*texts):
    return {word for text in texts for word in places.key(text).split() if len(word) >= WORD}


def _address(url):
    return url.split("#")[0].split("?")[0].rstrip("/").removeprefix("https://").removeprefix("http://").removeprefix("www.")


class Store(Categories, Database):
    SCHEMA = SCHEMA
    MARK = 0x504E0002

    # --- checking what comes in

    def _step(self, data, old, next_id):
        """A usable step. `old` maps the ids that exist; a step without an id gets the next one."""
        _only("schritte", data, STEP_FIELDS)
        known = data.get("schritt_id")
        if known is not None and (isinstance(known, bool) or not isinstance(known, int) or known not in old):
            raise Invalid("schritte: this schritt_id does not exist in the story; leave it out for a new step", "nicht_gefunden")
        before = old.get(known, {})
        stand = _one_of("stand", data.get("stand"), ("passiert", "geplant", "abgesagt"))
        when = parse(data.get("datum"))
        if stand == "passiert" and when["von"] > self.today().isoformat():
            raise Invalid("datum lies in the future; such a step is geplant")
        return {"schritt_id": known or next_id, **when, "text": clean_text("schritte.text", data.get("text"), LIMITS["schritt"], True), "stand": stand,
                "quellen": _sources(data.get("quellen"), stand == "passiert"), "fruehere_termine": before.get("fruehere_termine", [])}

    def _steps(self, value, before):
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_STEPS:
            raise Invalid(f"schritte must be a list of 1 to {MAX_STEPS}")
        old, next_id, steps = {step["schritt_id"]: step for step in before.get("schritte", [])}, before.get("naechste_schritt_id", 1), []
        for item in value:
            step = self._step(item, old, next_id)
            next_id += step["schritt_id"] == next_id
            if step["schritt_id"] in [other["schritt_id"] for other in steps]:
                raise Invalid("schritte: a schritt_id occurs twice")
            steps.append(step)
        return self._sorted(steps), next_id

    @staticmethod
    def _sorted(steps):
        return sorted(steps, key=lambda step: (step["von"], step["bis"], step["schritt_id"]))

    def _place(self, state, changed, before, name, lat, lon, found):
        """Fills in the coordinates: the given ones, else those of the bundled list."""
        if state[name] is None:
            state.update({lat: None, lon: None, found: None})
            return
        if lat in changed or lon in changed:
            if state[lat] is not None and state[lon] is not None:
                state.update({lat: _decimal(lat, state[lat], -90, 90), lon: _decimal(lon, state[lon], -180, 180), found: "eigene Koordinaten"})
                return
            if (state[lat] is None) != (state[lon] is None):
                raise Invalid(f"{lat} and {lon} belong together")
        elif state[name] == before.get(name) and state[found]:
            return
        place = places.find(state[name])
        if not place:
            raise Invalid(f"{name} is not in the bundled list of places; add {lat} and {lon}, or name the country too, like Paris, USA")
        state.update({lat: place["lat"], lon: place["lon"], found: place["name"]})

    def _state(self, db, changes, before=None):
        """The whole state after `changes`. None empties a field."""
        fresh = before is None
        before = before or {}
        state = {name: None for name in (*FIELDS, "ort_gefunden", "zweiter_ort_gefunden")} | {"lage": "ort"} | before | {key: value for key, value in changes.items()}
        for name in ("titel", "kurzname"):
            state[name] = _text(name, state[name], True)
        state["text"] = _text("text", state["text"], True, lines=True)
        for name in ("alt", "neu", "alt_neu_hinweis", "suchworte", "ort", "zweiter_ort"):
            state[name] = _text(name, state[name]) or None
        if (state["alt"] is None) != (state["neu"] is None):
            raise Invalid("alt and neu belong together")
        if state["skala_ende"] is not None:
            state["skala_ende"] = _decimal("skala_ende", state["skala_ende"], 0.0001, 1e15)
        state["art"] = _one_of("art", state["art"], KINDS)
        if fresh or "kategorie" in changes:
            state["kategorie"] = self._category(db, state["kategorie"])["id"]
        for name in ("umlaufbahn", "hervorheben"):
            state[name] = _flag(name, state[name])
        state["lage"] = _one_of("lage", state["lage"] or "ort", PLACES)
        if state["lage"] == "ort" and not changes.get("lage") and places.key(state["ort"] or "") in ("weltweit", "im all"):
            state["lage"] = "weltweit" if places.key(state["ort"]) == "weltweit" else "all"
        if state["lage"] == "ort":
            if not state["ort"]:
                raise Invalid("ort is missing; for events without a place set lage to weltweit or all")
            self._place(state, changes, before, "ort", "lat", "lon", "ort_gefunden")
            self._place(state, changes, before, "zweiter_ort", "zweiter_lat", "zweiter_lon", "zweiter_ort_gefunden")
        else:
            state.update(ort=state["ort"] or {"weltweit": "Weltweit", "all": "Im All"}[state["lage"]], lat=None, lon=None, ort_gefunden=None,
                         zweiter_ort=None, zweiter_lat=None, zweiter_lon=None, zweiter_ort_gefunden=None)
        if fresh or "schritte" in changes:
            state["schritte"], state["naechste_schritt_id"] = self._steps(state["schritte"], before)
        self._public(json.dumps(state, ensure_ascii=False))
        return state

    # --- reading rows

    @staticmethod
    def _load(db, story_id, revision):
        row = db.execute("SELECT state FROM revisions WHERE story_id=? AND revision=?", (story_id, revision)).fetchone()
        return json.loads(row["state"])

    @staticmethod
    def _story(db, story_id):
        row = db.execute("SELECT * FROM stories WHERE id=?", (number("story_id", story_id, 1),)).fetchone()
        if not row:
            raise NotFound("there is no story with this story_id")
        return row

    def _open_story(self, db, story_id, revision):
        row = self._story(db, story_id)
        if row["withdrawn_at"]:
            raise Invalid("the story is withdrawn; submit it again instead", "gesperrt")
        if number("revision", revision, 1) != row["head"]:
            raise Invalid(f"the story is at revision {row['head']} by now; read it with get_entry and try again", "revision_veraltet")
        return row

    def _heads(self, db, live=False):
        """(row, state) of every story that is not withdrawn, the newest state or the public one."""
        column = "live" if live else "head"
        rows = db.execute(f"SELECT s.*, r.state AS state FROM stories s JOIN revisions r ON r.story_id=s.id AND r.revision=s.{column} WHERE s.withdrawn_at IS NULL ORDER BY s.id")
        return [(row, json.loads(row["state"])) for row in rows]

    def _names(self, db):
        return {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM categories")}

    def _out(self, db, row, state, short=False):
        out = {"story_id": row["id"], "revision": row["head"], "status": "zurueckgezogen" if row["withdrawn_at"] else row["status"], "online_revision": row["live"],
               "geprueft_wird": bool(row["critical"]), "datum": day_of(state)}
        shown = {name: state[name] for name in FIELDS} | {"kategorie": self._names(db)[state["kategorie"]]}
        if short:
            return out | {name: shown[name] for name in ("titel", "kurzname", "art", "kategorie", "ort")}
        checks = {row["step_id"]: row["day"] for row in db.execute("SELECT step_id, day FROM rechecks WHERE story_id=?", (row["id"],))}
        shown["schritte"] = [{**step, "erneut_pruefen_am": checks.get(step["schritt_id"])} for step in state["schritte"]]
        return out | shown | {"ort_gefunden": state["ort_gefunden"], "zweiter_ort_gefunden": state["zweiter_ort_gefunden"]}

    # --- writing

    def _publish(self, db, story_id, revision, state):
        db.execute("UPDATE stories SET live=?, status='online' WHERE id=?", (revision, story_id))
        db.execute("UPDATE revisions SET status='online' WHERE story_id=? AND revision=?", (story_id, revision))
        _into_week(db, story_id, revision, state, stamp(utc()))

    @staticmethod
    def _content(state):
        return {name: value for name, value in state.items() if name not in LOOKS}

    def _save(self, db, row, state, status, reason, client):
        """Stores a new revision and decides what happens to it. A story that was in review once goes there again
        with every change of its content; the approved version stays online meanwhile."""
        now, revision = stamp(utc()), row["head"] + 1
        critical, live = row["critical"] or status == "pruefung", self._load(db, row["id"], row["live"]) if row["live"] else None
        if status == "online" and critical and (live is None or self._content(live) != self._content(state)):
            status = "pruefung"
        if status == "pruefung":
            last = db.execute("SELECT reason FROM reviews WHERE story_id=? ORDER BY id DESC", (row["id"],)).fetchone()
            reason = reason or (last["reason"] if last else "Änderung an einer geprüften Meldung" if row["critical"] else "")
            if not reason:
                raise Invalid("pruefgrund is missing: say what has to be checked")
        db.execute("INSERT INTO revisions(story_id, revision, state, status, client, created_at) VALUES(?,?,?,?,?,?)",
                   (row["id"], revision, json.dumps(state, ensure_ascii=False), status, client, now))
        db.execute("UPDATE stories SET head=?, status=?, critical=?, updated_at=? WHERE id=?", (revision, status, int(critical), now, row["id"]))
        db.execute("UPDATE reviews SET state='erledigt', done_at=? WHERE story_id=? AND state<>'erledigt'", (now, row["id"]))
        if status == "pruefung":
            db.execute("INSERT INTO reviews(story_id, revision, reason, state, created_at) VALUES(?,?,?,'offen',?)", (row["id"], revision, reason, now))
        if status == "online":
            self._publish(db, row["id"], revision, state)

    def _answer(self, db, story_id, result, asked=None, **more):
        row = self._story(db, story_id)
        state, notes = self._load(db, story_id, row["head"]), []
        if asked == "online" and row["status"] == "pruefung":
            notes.append("Die Story war schon einmal in Prüfung, die Änderung geht deshalb wieder dorthin. Die freigegebene Fassung bleibt online.")
        if any(not source["belegstelle"] for step in happened(state) for source in step["quellen"]):
            notes.append("Mindestens eine Quelle hat keine belegstelle.")
        return {"ergebnis": result, "story_id": story_id, "revision": row["head"], "status": row["status"], "online_revision": row["live"], "titel": state["titel"],
                "schritt_ids": [step["schritt_id"] for step in state["schritte"]], "ort_gefunden": state["ort_gefunden"], "zweiter_ort_gefunden": state["zweiter_ort_gefunden"],
                "hinweise": notes, **more}

    def _once(self, db, key, content, run):
        """Runs a request once: the same client_request_id with the same content gets the first answer again."""
        key = clean_text("client_request_id", key, 80, True)
        if len(key) < 8:
            raise Invalid("client_request_id needs 8 to 80 characters")
        self._public(key)
        content = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        known = db.execute("SELECT * FROM requests WHERE key=?", (key,)).fetchone()
        if known:
            if known["content"] != content:
                raise Invalid("this client_request_id was used for something else; take a new one", "doppelt")
            return {**json.loads(known["answer"]), "wiederholt": True}
        answer = {**run(), "wiederholt": False}
        db.execute("INSERT INTO requests VALUES(?,?,?,?)", (key, content, json.dumps(answer, ensure_ascii=False), stamp(utc())))
        return answer

    def _create(self, db, data, status, reason, client, checked=False):
        _one_of("status", status, STATUS)
        reason = _text("pruefgrund", reason)
        if reason and status != "pruefung":
            raise Invalid("pruefgrund belongs to status pruefung")
        self._public(reason)
        state, now = self._state(db, data), stamp(utc())
        for row, other in self._heads(db):
            if fold(other["titel"]) == fold(state["titel"]) and day_of(other) == day_of(state):
                raise Invalid(f"story {row['id']} already has this titel and date; change it or add a step", "doppelt")
        story = db.execute("INSERT INTO stories(status, critical, head, created_at, updated_at) VALUES('entwurf', 0, 0, ?, ?)", (now, now)).lastrowid
        self._save(db, self._story(db, story), state, status, reason, client)
        if checked:
            db.execute("UPDATE stories SET critical=1 WHERE id=?", (story,))
        return story

    def submit(self, data, client=""):
        data = dict(data)
        key, status, reason = data.pop("client_request_id", None), data.pop("status", None), data.pop("pruefgrund", None)
        with self.write() as db:
            return self._once(db, key, [data, status, reason], lambda: self._answer(db, self._create(db, data, status, reason, client), "angelegt"))

    def _wanted(self, db, row, status):
        """What a change is meant to become when nothing is said: what the story was, and after a question a new review."""
        if status is not None:
            return _one_of("status", status, STATUS)
        if row["status"] == "entwurf":
            asked = db.execute("SELECT state FROM reviews WHERE story_id=? AND revision=? AND state='rueckfrage'", (row["id"], row["head"])).fetchone()
            return "pruefung" if asked else "entwurf"
        return row["status"]

    def update(self, story_id, revision, changes, status=None, reason=None, client=""):
        reason = _text("pruefgrund", reason)
        self._public(reason)
        with self.write() as db:
            row = self._open_story(db, story_id, revision)
            before = self._load(db, row["id"], row["head"])
            state, wanted = self._state(db, changes, before), self._wanted(db, row, status)
            if reason and wanted != "pruefung":
                raise Invalid("pruefgrund belongs to status pruefung")
            if state == before and wanted == row["status"]:
                return self._answer(db, row["id"], "unveraendert")
            self._save(db, row, state, wanted, reason, client)
            dates = {step["schritt_id"]: step["datum"] for step in planned(before)}
            for step in state["schritte"]:
                if dates.get(step["schritt_id"], step["datum"]) != step["datum"]:  # a new date starts without the old recheck
                    db.execute("DELETE FROM rechecks WHERE story_id=? AND step_id=?", (row["id"], step["schritt_id"]))
            return self._answer(db, row["id"], "geaendert", wanted)

    def add_event(self, story_id, revision, key, event, step_id=None, relation=None, new_date=None, new_text=None, client=""):
        with self.write() as db:
            return self._once(db, key, [story_id, revision, event, step_id, relation, new_date, new_text],
                              lambda: self._add_event(db, story_id, revision, event, step_id, relation, new_date, new_text, client))

    def _add_event(self, db, story_id, revision, event, step_id, relation, new_date, new_text, client):
        row = self._open_story(db, story_id, revision)
        state = self._load(db, row["id"], row["head"])
        steps, new_id = [dict(step) for step in state["schritte"]], state["naechste_schritt_id"]
        if event.get("stand") not in ("passiert", "geplant"):
            raise Invalid("stand must be one of: passiert, geplant")
        if (step_id is None) != (relation is None):
            raise Invalid("schritt_id and bezug belong together")
        if (new_date or new_text) and relation != "verschoben":
            raise Invalid("neues_datum and neuer_text belong to bezug verschoben")
        step = self._step(event, {}, new_id)
        if relation:
            _one_of("bezug", relation, RELATIONS)
            plan = next((item for item in steps if item["schritt_id"] == step_id and item["stand"] == "geplant"), None)
            if not plan:
                raise Invalid("schritt_id is not a planned step of this story", "nicht_gefunden")
            if step["stand"] != "passiert":
                raise Invalid("with bezug the step is the news itself: stand must be passiert")
            if relation == "eingetreten":
                steps.remove(plan)
            elif relation == "abgesagt":
                plan["stand"] = "abgesagt"
            else:
                moved = parse(new_date, "neues_datum")
                if moved["datum"] == plan["datum"]:
                    raise Invalid("neues_datum is the date the step already has")
                plan.update(moved, fruehere_termine=[*plan["fruehere_termine"], plan["datum"]], text=clean_text("neuer_text", new_text, LIMITS["schritt"]) or plan["text"])
            db.execute("DELETE FROM rechecks WHERE story_id=? AND step_id=?", (row["id"], step_id))
        steps.append(step)
        if len(steps) > MAX_STEPS:
            raise Invalid(f"a story has at most {MAX_STEPS} steps")
        state = {**state, "schritte": self._sorted(steps), "naechste_schritt_id": new_id + 1}
        self._public(json.dumps(state, ensure_ascii=False))
        wanted = self._wanted(db, row, None)
        self._save(db, row, state, wanted, "", client)
        return self._answer(db, row["id"], "ergaenzt", wanted, schritt_id=new_id)

    def withdraw(self, story_id, revision, reason):
        reason = _text("grund", reason, True)
        self._public(reason)
        with self.write() as db:
            row, now = self._open_story(db, story_id, revision), stamp(utc())
            db.execute("UPDATE stories SET withdrawn_at=?, withdrawn_reason=?, updated_at=? WHERE id=?", (now, reason, now, row["id"]))
            db.execute("UPDATE reviews SET state='erledigt', done_at=? WHERE story_id=? AND state<>'erledigt'", (now, row["id"]))
            return {"ergebnis": "zurueckgezogen", "story_id": row["id"], "revision": row["head"]}

    # --- review

    def reviews(self):
        with self._open() as db:
            rows = db.execute("SELECT v.*, r.state AS story FROM reviews v JOIN revisions r ON r.story_id=v.story_id AND r.revision=v.revision WHERE v.state<>'erledigt' ORDER BY v.id").fetchall()
        return [{"review_id": row["id"], "story_id": row["story_id"], "revision": row["revision"], "titel": json.loads(row["story"])["titel"], "stand": row["state"],
                 "pruefgrund": row["reason"], "hinweis": row["note"], "eingereicht": row["created_at"], "entschieden": row["decided_at"]} for row in rows]

    def _review(self, db, review_id):
        row = db.execute("SELECT * FROM reviews WHERE id=?", (number("review_id", review_id, 1),)).fetchone()
        if not row:
            raise NotFound("there is no review with this review_id")
        return row

    def ack_review(self, review_id):
        with self.write() as db:
            row = self._review(db, review_id)
            if row["state"] == "offen":
                raise Invalid("this review is still waiting for its decision", "gesperrt")
            db.execute("UPDATE reviews SET state='erledigt', done_at=COALESCE(done_at, ?) WHERE id=?", (stamp(utc()), row["id"]))
        return {"ergebnis": "erledigt", "review_id": row["id"]}

    def decide(self, story_id, revision, result, note):
        _one_of("ergebnis", result, ("freigegeben", "rueckfrage"))
        note = _text("hinweis", note, result == "rueckfrage", lines=True)
        self._public(note)
        with self.write() as db:
            row = self._open_story(db, story_id, revision)
            if row["status"] != "pruefung":
                raise Invalid("this story does not wait for a review", "gesperrt")
            db.execute("UPDATE reviews SET state=?, note=?, decided_at=? WHERE story_id=? AND revision=? AND state='offen'", (result, note, stamp(utc()), row["id"], row["head"]))
            if result == "freigegeben":
                self._publish(db, row["id"], row["head"], self._load(db, row["id"], row["head"]))
            else:
                db.execute("UPDATE stories SET status='entwurf' WHERE id=?", (row["id"],))
                db.execute("UPDATE revisions SET status='entwurf' WHERE story_id=? AND revision=?", (row["id"], row["head"]))
            return self._answer(db, row["id"], result)

    # --- due steps

    def due(self, ahead=0):
        today = self.today()
        until = today.toordinal() + number("tage_voraus", ahead, 0, 400)
        out = []
        with self._open() as db:
            checks = {(row["story_id"], row["step_id"]): row["day"] for row in db.execute("SELECT * FROM rechecks")}
            for row, state in self._heads(db):
                for step in planned(state):
                    check = checks.get((row["id"], step["schritt_id"]))
                    if max(parse_day(step["von"]), parse_day(check or step["von"])).toordinal() > until:
                        continue
                    first, last = step["von"], step["bis"]
                    reason = "termin_kommt" if first > today.isoformat() else "termin_erreicht" if first == last else "zeitraum_laeuft" if last >= today.isoformat() else "zeitraum_vorbei"
                    out.append({"story_id": row["id"], "revision": row["head"], "titel": state["titel"], "schritt_id": step["schritt_id"], "datum": step["datum"], "text": step["text"],
                                "grund": reason, "erneut_pruefen_am": check, "faellig_seit": max(first, check or first)})
        return sorted(out, key=lambda item: (item["faellig_seit"], item["story_id"]))

    def recheck(self, story_id, step_id, day):
        day = parse_day(day, "erneut_pruefen_am").isoformat() if day else None
        with self.write() as db:
            row = self._story(db, story_id)
            state = self._load(db, row["id"], row["head"])
            if row["withdrawn_at"] or step_id not in [step["schritt_id"] for step in planned(state)]:
                raise Invalid("schritt_id is not a planned step of this story", "nicht_gefunden")
            db.execute("DELETE FROM rechecks WHERE story_id=? AND step_id=?", (row["id"], step_id))
            if day:
                db.execute("INSERT INTO rechecks VALUES(?,?,?)", (row["id"], step_id, day))
        return {"ergebnis": "gespeichert", "story_id": row["id"], "schritt_id": step_id, "erneut_pruefen_am": day}

    # --- reading

    def entry(self, story_id, revision=None):
        with self._open() as db:
            row = self._story(db, story_id)
            history = [{"revision": item["revision"], "status": item["status"], "gespeichert": item["created_at"], "client": item["client"], "state": json.loads(item["state"])}
                       for item in db.execute("SELECT * FROM revisions WHERE story_id=? ORDER BY revision", (row["id"],))]
            before = {}
            for item in history:
                state = item.pop("state")
                item["geaendert"] = [name for name in FIELDS if state[name] != before.get(name)] if before else []
                before = state
            wanted = row["head"] if revision is None else number("revision", revision, 1)
            if wanted > row["head"]:
                raise NotFound("there is no such revision")
            out = self._out(db, row, self._load(db, row["id"], wanted)) | {"gezeigte_revision": wanted, "historie": history}
            out["wochenstaende"] = {item["week"]: item["revision"] for item in db.execute("SELECT week, revision FROM published WHERE story_id=? ORDER BY week", (row["id"],))}
            if row["withdrawn_at"]:
                out["zurueckgezogen_weil"] = row["withdrawn_reason"]
            return out

    def _haystack(self, state, names):
        steps = [part for step in state["schritte"] for part in (step["text"], step["datum"], *(value for source in step["quellen"] for value in (source["herausgeber"], source["url"], source["belegstelle"])))]
        return places.key(" ".join(filter(None, (state["titel"], state["kurzname"], state["text"], state["ort"], state["zweiter_ort"], state["suchworte"], names[state["kategorie"]], *steps))))

    def search(self, text="", first=None, last=None, category=None, status=None):
        words = places.key(clean_text("text", text, 200)).split()
        first = parse_day(first, "von").isoformat() if first else ""
        last = parse_day(last, "bis").isoformat() if last else "9999"
        if status is not None:
            _one_of("status", status, STATUS)
        with self._open() as db:
            names, wanted = self._names(db), self._category(db, category)["id"] if category else None
            found = [(row, state) for row, state in self._heads(db)
                     if (wanted is None or state["kategorie"] == wanted) and (status is None or row["status"] == status or status == "online" and row["live"])
                     and any(step["von"] <= last and step["bis"] >= first for step in state["schritte"])
                     and all(word in self._haystack(state, names) for word in words)]
            found.sort(key=lambda item: (day_of(item[1]) or "9999", item[0]["id"]), reverse=True)
            return [self._out(db, row, state, short=True) for row, state in found]

    def similar(self, topic, people="", place="", sources=()):
        """Stories that may tell the same event, over all weeks: same source, same place, common words."""
        if not isinstance(sources, (list, tuple)) or not all(isinstance(url, str) for url in sources):
            raise Invalid("quellen must be a list of addresses")
        words = _words(clean_text("thema", topic, 300, True), clean_text("beteiligte", people, 300))
        spot, urls = places.find(clean_text("ort", place, 80)) if place else None, {_address(url) for url in sources}
        out = []
        with self._open() as db:
            heads = self._heads(db)
            texts = [_words(self._haystack(state, self._names(db))) for _, state in heads]
            for (row, state), text in zip(heads, texts):
                score, why = 0, []
                same = [source["url"] for step in state["schritte"] for source in step["quellen"] if _address(source["url"]) in urls]
                if same:
                    score, why = 10, ["gleiche Quelle"]
                if place and places.key(place) == places.key(state["ort"] or "") or spot and state["lat"] is not None and abs(spot["lat"] - state["lat"]) < 1 and abs(spot["lon"] - state["lon"]) < 1:
                    score += 1.5
                    why.append("gleicher Ort")
                common = [word for word in words if any(word == other or min(len(word), len(other)) >= 5 and (other.startswith(word) or word.startswith(other)) for other in text)]
                # a word many stories share says little
                score += sum(3 / sum(word in other for other in texts) if any(word in other for other in texts) else 1.5 for word in common)
                if common:
                    why.append("gemeinsame Wörter: " + ", ".join(sorted(common)))
                if score >= 1.5 and (same or common):
                    out.append((score, self._out(db, row, state, short=True) | {"treffer": why, "letzter_schritt": state["schritte"][-1]["text"]}))
        return [item for _, item in sorted(out, key=lambda pair: -pair[0])]

    @staticmethod
    def _category_out(row):
        return {**Categories._category_out(row), "rang": row["place"]}

    def change_category(self, name, new_name=None, hue=None, symbol=None, place=...):
        """Categories with a place come first on the page, smallest first; the others follow by their newest story. None takes the place away."""
        if place is ...:
            return super().change_category(name, new_name, hue, symbol)
        place = None if place is None else number("rang", place, 1, 99)
        answer = super().change_category(name, new_name, hue, symbol)
        with self.write() as db:
            db.execute("UPDATE categories SET place=? WHERE key=?", (place, fold(answer["name"])))
        return answer | {"rang": place}

    def categories(self):
        with self._open() as db:
            count = {}
            for _, state in self._heads(db):
                count[state["kategorie"]] = count.get(state["kategorie"], 0) + 1
            return [{**self._category_out(row), "eintraege": count.get(row["id"], 0)} for row in db.execute("SELECT * FROM categories ORDER BY id")]

    def _set_patch(self, db, week, text):
        week, text = parse_week(week), _text("satz", text)
        if week > week_of(self.today().isoformat()):
            raise Invalid("woche lies in the future")
        self._public(text)
        db.execute("INSERT INTO patch_revisions(patch, text, replaced_at) SELECT week, text, ? FROM patches WHERE week=?", (stamp(utc()), week))
        db.execute("INSERT INTO patches VALUES(?,?,?) ON CONFLICT(week) DO UPDATE SET text=excluded.text, updated_at=excluded.updated_at", (week, text, stamp(utc())))
        return {"ergebnis": "gespeichert", "woche": week, "satz": text}

    def set_patch(self, week, text):
        with self.write() as db:
            return self._set_patch(db, week, text)

    # --- the page

    @staticmethod
    def _shown(row, state):
        """What the page gets: no quoted passages. The search words are in it, they serve the search of the page."""
        out = {name: state[name] for name in FIELDS if name != "schritte"} | {"id": row["id"], "tag": day_of(state)}
        out["schritte"] = [{**{name: step[name] for name in ("datum", "von", "bis", "text", "stand", "fruehere_termine")},
                            "quellen": [{name: source[name] for name in ("url", "herausgeber", "veroeffentlicht_am")} for source in step["quellen"]]} for step in state["schritte"]]
        return out

    def patch(self, week=None, story_id=None):
        """Everything the page needs for one week. Without a week it is the current one, or the last one with
        entries while the new week is still empty."""
        today = self.today().isoformat()
        now = week_of(today)
        with self._open() as db:
            counts = {row["week"]: row["n"] for row in db.execute("SELECT p.week, COUNT(*) AS n FROM published p JOIN stories s ON s.id=p.story_id WHERE s.withdrawn_at IS NULL GROUP BY p.week")}
            texts = {row["week"]: row["text"] for row in db.execute("SELECT week, text FROM patches WHERE text<>''")}
            newest = now if now in counts or not counts else max(counts)
            month = weeks_of_month(week) if week else None
            if month:  # an old address: the last week of that month with entries
                week = max((item for item in counts if month[0] <= item <= month[1]), default=month[1])
            elif week:
                week = parse_week(week)
            elif story_id:
                row = db.execute("SELECT MAX(p.week) AS week FROM published p JOIN stories s ON s.id=p.story_id WHERE s.id=? AND s.withdrawn_at IS NULL", (story_id,)).fetchone()
                week = row["week"]
            week = week or newest
            rows = db.execute("SELECT s.*, r.state AS state, p.at AS at FROM published p JOIN stories s ON s.id=p.story_id JOIN revisions r ON r.story_id=p.story_id AND r.revision=p.revision"
                              " WHERE p.week=? AND s.withdrawn_at IS NULL ORDER BY s.id", (week,)).fetchall()
            entries = [self._shown(row, json.loads(row["state"])) for row in rows]
            coming = [] if week != newest else sorted(
                ({"id": row["id"], "kurzname": state["kurzname"], "titel": state["titel"], "kategorie": state["kategorie"], "story": state["text"], "passiert": bool(happened(state)),
                  "woche": week_of(day_of(state)) if day_of(state) else None, **{name: step[name] for name in ("datum", "von", "bis", "text")},
                  "quellen": [{name: source[name] for name in ("url", "herausgeber")} for source in step["quellen"]]}
                 for row, state in self._heads(db, live=True) for step in planned(state) if step["bis"] >= today or not happened(state)), key=lambda item: (item["bis"], item["von"], item["id"]))
            used = {entry["kategorie"] for entry in entries} | {item["kategorie"] for item in coming}
            categories = {row["id"]: self._category_out(row) for row in db.execute("SELECT * FROM categories") if row["id"] in used}
            months = [{"monat": row["month"], "satz": row["text"]} for row in db.execute("SELECT month, text FROM month_patches WHERE text<>'' ORDER BY month DESC")]
        first, last = days_of(week)
        return {"heute": today, "woche": week, "von": first, "bis": last, "folgende": week_of((parse_day(last) + timedelta(days=1)).isoformat()), "aktuell": newest, "stand": max((row["at"] for row in rows), default=None), "satz": texts.get(week, ""),
                "kategorien": categories, "eintraege": entries, "naechste": coming,
                "wochen": [dict(zip(("von", "bis"), days_of(item)), woche=item, satz=texts.get(item, ""), eintraege=counts.get(item, 0)) for item in sorted(set(counts) | set(texts), reverse=True)],
                "monate": months}  # sentences from the time of the monthly patches

    # --- first import

    def seed(self, path):
        """{"name", "kategorien", "eintraege", "patches"}: once per name. `geprueft` marks a delicate story as checked."""
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        with self.write() as db:
            if db.execute("SELECT 1 FROM seeds WHERE name=?", (data["name"],)).fetchone():
                return 0
            for item in data.get("kategorien", []):
                self._add_category(db, item["name"], item["farbton"], item["symbol"])
            for place, item in enumerate(data["eintraege"], 1):
                item = dict(item)
                checked = item.pop("geprueft", False)
                unknown = [name for name in item if name not in FIELDS]
                try:
                    if unknown:
                        raise Invalid(f"unknown field: {', '.join(unknown)}")
                    self._create(db, item, "online", "", "", checked)
                except Invalid as error:
                    raise Invalid(f"{path}, entry {place}: {error}") from None
            for item in data.get("patches", []):
                if "monat" in item:  # a file from the time of the monthly patches
                    db.execute("INSERT OR IGNORE INTO month_patches VALUES(?,?,?)", (item["monat"].replace("-", "."), _text("satz", item["satz"]), stamp(utc())))
                else:
                    self._set_patch(db, item["woche"], item["satz"])
            db.execute("INSERT INTO seeds VALUES(?,?)", (data["name"], stamp(utc())))
        return len(data["eintraege"])
