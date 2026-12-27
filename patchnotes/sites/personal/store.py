"""Personal matters as an agent collects them: bills, contracts, dates, with sources, deadlines and reminders.

A matter is one JSON state with a revision; `history` keeps every one. What the person decided is protected: a later
import leaves those fields alone. Nothing in here ever puts a value into an error message, only the name of the field.
"""
import json
import re
from datetime import datetime, time, timedelta
from decimal import Decimal

from ...categories import TABLE as CATEGORIES
from ...categories import Categories
from ...db import Database, Invalid, NotFound, clean_text, fold, number, parse_day, stamp, utc, web_address

STATUS = ("offen", "wartet", "zurueckgestellt", "erledigt", "verworfen")
DONE = ("erledigt", "verworfen")
PRIORITIES = ("dringend", "hoch", "normal", "niedrig")
SOURCE_TYPES = ("gmail", "kalender", "sonstige")
STAGES = ("14_tage", "7_tage", "24_stunden", "ueberfaellig")
GROUPS = ("ueberfaellig", "wiedervorlage", "faellig", "termin")
LIMITS = {"externer_schluessel": 200, "titel": 140, "fakten": 1500, "naechste_aktion": 300, "humor": 300, "wiederholung": 200, "quellen_id": 300, "teil_id": 100}
FIELDS = ("externer_schluessel", "titel", "fakten", "kategorie", "quellen", "prioritaet", "status", "zurueckgestellt_bis", "naechste_aktion", "humor", "ereignisdatum",
          "handlungsfrist", "betrag", "waehrung", "wiederholung", "zuletzt_geprueft")
NEEDED = ("titel", "fakten", "kategorie", "quellen")
MOMENTS = ("ereignisdatum", "handlungsfrist", "zurueckgestellt_bis", "zuletzt_geprueft")
SOURCE_FIELDS = ("typ", "quellen_id", "teil_id", "privater_link")
SNOOZE = {"status", "zurueckgestellt_bis"}  # always protected together
MONEY = {"betrag", "waehrung"}
FREE = {"externer_schluessel", "zuletzt_geprueft"}  # bookkeeping of the import, never protected
MAX_SOURCES = 40
LAST_YEAR = 2199
PERSON, PERSON_SHOWN = "seite", "du"  # how the history and the page name a change made on the page; no client may call itself that

SCHEMA = [CATEGORIES + """;
    CREATE TABLE items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE history (
        item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, revision INTEGER NOT NULL, state TEXT NOT NULL,
        client TEXT NOT NULL DEFAULT '', saved_at TEXT NOT NULL, PRIMARY KEY (item_id, revision));
    CREATE TABLE sources (
        item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, kind TEXT NOT NULL, source_id TEXT NOT NULL, part TEXT NOT NULL,
        PRIMARY KEY (kind, source_id, part)) WITHOUT ROWID;
    CREATE TABLE confirmed (
        item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, reminder TEXT NOT NULL PRIMARY KEY, at TEXT NOT NULL) WITHOUT ROWID;
    INSERT INTO categories(name, key, hue, symbol, created_at) VALUES
        ('Rechnungen', 'rechnungen', 32, 'muenze', ''), ('Verträge & Abos', 'verträge & abos', 258, 'vertrag', ''), ('Versicherungen', 'versicherungen', 180, 'schild', ''),
        ('Termine', 'termine', 306, 'kalender', ''), ('Behörden', 'behörden', 226, 'saeulen', ''), ('Bestellungen & Retouren', 'bestellungen & retouren', 84, 'paket', ''),
        ('Kontosicherheit', 'kontosicherheit', 4, 'schloss', ''), ('Sonstiges', 'sonstiges', 148, 'etikett', '')
    """]


def _one_of(name, value, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise Invalid(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _flag(name, value):
    if value is not None and not isinstance(value, bool):
        raise Invalid(f"{name} must be true or false")
    return bool(value)


def _money(value):
    shown = str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value
    if not isinstance(shown, str) or not re.fullmatch(r"-?\d{1,12}([.,]\d{1,2})?", shown.strip()):
        raise Invalid("betrag must be an amount like 48.90")
    return f"{Decimal(shown.strip().replace(',', '.')):.2f}"


def _sources(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SOURCES:
        raise Invalid(f"quellen must be a list of 1 to {MAX_SOURCES}")
    out = []
    for item in value:
        if not isinstance(item, dict) or any(key not in SOURCE_FIELDS for key in item):
            raise Invalid(f"quellen: every source is an object with {', '.join(SOURCE_FIELDS)}")
        link = item.get("privater_link")
        source = {"typ": _one_of("quellen.typ", item.get("typ"), SOURCE_TYPES), "quellen_id": clean_text("quellen.quellen_id", item.get("quellen_id"), LIMITS["quellen_id"], True),
                  "teil_id": clean_text("quellen.teil_id", item.get("teil_id"), LIMITS["teil_id"]) or None, "privater_link": web_address("quellen.privater_link", link, 1000) if link else None}
        if any(_same(source, other) for other in out):
            raise Invalid("quellen: the same source occurs twice; several parts of one message need a teil_id each")
        out.append(source)
    return out


def _same(one, other):
    """The same source: also when only one of them says which part of the message it means."""
    return (one["typ"], one["quellen_id"]) == (other["typ"], other["quellen_id"]) and (not one["teil_id"] or not other["teil_id"] or one["teil_id"] == other["teil_id"])


def _merge(old, new):
    """The known sources plus the new ones. A new one can add a missing teil_id or link to a known one."""
    out = [dict(source) for source in old]
    for source in new:
        known = next((other for other in out if other["teil_id"] == source["teil_id"] and _same(other, source)), None) or next((other for other in out if _same(other, source)), None)
        if known:
            known.update({name: source[name] for name in ("teil_id", "privater_link") if source[name]})
        else:
            out.append(source)
    if len(out) > MAX_SOURCES:
        raise Invalid(f"quellen: at most {MAX_SOURCES}")
    return out


class Store(Categories, Database):
    SCHEMA = SCHEMA
    MARK = 0x504E0003

    def _functions(self, db):
        db.execute("PRAGMA secure_delete=ON")  # a deleted matter is really gone from the file

    def now(self):
        return utc().astimezone(self.tz)

    # --- days and moments

    def _moment(self, name, value):
        """A day (2027-02-08, all day) or a moment in the local zone with its offset."""
        if isinstance(value, str) and value[:4].isdecimal() and int(value[:4]) > LAST_YEAR:
            raise Invalid(f"{name}: the year must be at most {LAST_YEAR}; leave out a date without an end")
        if isinstance(value, str) and "T" in value:
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?", value):
                    raise ValueError
                parse_day(value[:10], name)
                when = datetime.fromisoformat(value)
                return (when if when.tzinfo else when.replace(tzinfo=self.tz)).astimezone(utc().tzinfo).astimezone(self.tz).isoformat(timespec="seconds")
            except (ValueError, OverflowError):
                raise Invalid(f"{name} must be a day like 2027-02-08 or a moment like 2027-02-08T12:00") from None
        return parse_day(value, name).isoformat()

    def _start(self, value):
        """The moment something begins to count; for a day its first minute."""
        return datetime.fromisoformat(value) if "T" in value else datetime.combine(datetime.fromisoformat(value), time(), self.tz)

    def _end(self, value):
        """The moment a deadline is over; for a day the end of that day."""
        return datetime.fromisoformat(value) if "T" in value else datetime.combine(datetime.fromisoformat(value) + timedelta(days=1), time(), self.tz)

    def _overdue(self, state, now):
        return bool(state["handlungsfrist"]) and state["status"] not in DONE and now >= self._end(state["handlungsfrist"])

    def _waits(self, state, now):
        """Put off, and that time is not over yet."""
        return state["status"] == "zurueckgestellt" and now < self._start(state["zurueckgestellt_bis"])

    def _stage(self, state, now):
        """The most urgent reminder that is reached, or None."""
        until = state["handlungsfrist"]
        if not until or state["status"] in DONE:
            return None
        if now >= self._end(until):
            return "ueberfaellig"
        if now >= (self._start(until) if "T" not in until else self._end(until) - timedelta(days=1)):
            return "24_stunden"
        days = (parse_day(until[:10]) - now.date()).days
        return "7_tage" if days <= 7 else "14_tage" if days <= 14 else None

    # --- checking what comes in

    def _clean(self, db, data):
        """The given fields in their stored form. None empties a field that may be empty."""
        out = {}
        for name, value in data.items():
            if name not in FIELDS:
                raise Invalid(f"unknown field. Known: {', '.join(FIELDS)}")
            if name == "kategorie":
                out[name] = self._category(db, value)["id"]
            elif name == "quellen":
                out[name] = _sources(value)
            elif name in ("externer_schluessel", "titel", "fakten"):
                out[name] = clean_text(name, value, LIMITS[name], True, lines=name == "fakten")
            elif name == "prioritaet":
                out[name] = _one_of(name, value or "normal", PRIORITIES)
            elif name == "status":
                out[name] = _one_of(name, value or "offen", STATUS)
            elif name == "zuletzt_geprueft":
                out[name] = self._moment(name, value) if value else self.now().isoformat(timespec="seconds")
            elif value is None or value == "":
                out[name] = None
            elif name in MOMENTS:
                out[name] = self._moment(name, value)
            elif name == "betrag":
                out[name] = _money(value)
            elif name == "waehrung":
                if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
                    raise Invalid("waehrung must be a code like EUR")
                out[name] = value
            else:
                out[name] = clean_text(name, value, LIMITS[name])
                if name == "wiederholung" and not re.fullmatch(r"(RRULE:)?FREQ=[A-Z]+(;[A-Z]+=[A-Z0-9,+-]+)*", out[name]):
                    raise Invalid("wiederholung must be a rule like FREQ=YEARLY")
        self._public(json.dumps(out, ensure_ascii=False))
        return out

    @staticmethod
    def _joined(before, changes):
        """The new state, with the rules that tie fields together."""
        state = before | changes
        if state["status"] != "zurueckgestellt":
            if changes.get("zurueckgestellt_bis"):
                raise Invalid("zurueckgestellt_bis belongs to status zurueckgestellt")
            state["zurueckgestellt_bis"] = None
        elif not state["zurueckgestellt_bis"]:
            raise Invalid("zurueckgestellt_bis is missing for status zurueckgestellt")
        if (state["betrag"] is None) != (state["waehrung"] is None):
            raise Invalid("betrag and waehrung belong together")
        if state["handlungsfrist"] != before["handlungsfrist"]:
            state["frist_version"] = before["frist_version"] + 1
        return state

    # --- rows

    def _row(self, db, item_id=None, key=None):
        if (item_id is None) == (key is None):
            raise Invalid("give either id or externer_schluessel")
        if key is None:
            row = db.execute("SELECT * FROM items WHERE id=?", (number("id", item_id, 1),)).fetchone()
        else:
            row = db.execute("SELECT * FROM items WHERE key=?", (clean_text("externer_schluessel", key, LIMITS["externer_schluessel"], True),)).fetchone()
        if not row:
            raise NotFound("there is no such item")
        return row

    @staticmethod
    def _current(row, revision):
        if revision is None:
            raise Invalid(f"revision is missing; the item is at revision {row['revision']}")
        if number("revision", revision, 1) != row["revision"]:
            raise Invalid(f"the item is at revision {row['revision']} by now; read it with get_item and try again", "revision_veraltet")

    def _names(self, db):
        return {row["id"]: row["name"] for row in db.execute("SELECT id, name FROM categories")}

    def _out(self, db, row, names=None):
        state = json.loads(row["state"])
        shown = {name: state[name] for name in FIELDS} | {"kategorie": (names or self._names(db))[state["kategorie"]]}
        return {"id": row["id"], "revision": row["revision"], **shown, "ueberfaellig": self._overdue(state, self.now()), "manuell_gesetzt": state["manuell"], "zeitzone": str(self.tz)}

    def _taken(self, db, item_id, sources):
        """The id of another item that already has one of these sources."""
        for source in sources:
            for row in db.execute("SELECT * FROM sources WHERE kind=? AND source_id=? AND item_id<>?", (source["typ"], source["quellen_id"], item_id or 0)):
                if not source["teil_id"] or not row["part"] or source["teil_id"] == row["part"]:
                    return row["item_id"]
        return None

    def _alike(self, db, state):
        for row in db.execute("SELECT id, state FROM items ORDER BY id DESC"):
            other = json.loads(row["state"])
            bill = state["betrag"] and state["handlungsfrist"] and all(other[name] == state[name] for name in ("betrag", "waehrung", "handlungsfrist"))
            if bill or fold(other["titel"]) == fold(state["titel"]):
                return row["id"]
        return None

    def _store(self, db, item_id, state, client):
        """Saves the state as the next revision, or as a new item without `item_id`."""
        now, text = stamp(utc()), json.dumps(state, ensure_ascii=False)
        if db.execute("SELECT 1 FROM items WHERE key=? AND id<>?", (state["externer_schluessel"], item_id or 0)).fetchone():
            raise Invalid("externer_schluessel belongs to another item", "doppelt")
        if item_id:
            db.execute("UPDATE items SET key=?, revision=revision+1, state=?, updated_at=? WHERE id=?", (state["externer_schluessel"], text, now, item_id))
        else:
            item_id = db.execute("INSERT INTO items(key, revision, state, created_at, updated_at) VALUES(?,1,?,?,?)", (state["externer_schluessel"], text, now, now)).lastrowid
        revision = db.execute("SELECT revision FROM items WHERE id=?", (item_id,)).fetchone()[0]
        db.execute("INSERT INTO history(item_id, revision, state, client, saved_at) VALUES(?,?,?,?,?)", (item_id, revision, text, client, now))
        db.execute("DELETE FROM sources WHERE item_id=?", (item_id,))
        db.executemany("INSERT INTO sources VALUES(?,?,?,?)", [(item_id, source["typ"], source["quellen_id"], source["teil_id"] or "") for source in state["quellen"]])
        return {"id": item_id, "revision": revision}

    @staticmethod
    def _double(reason, row):
        return {"ergebnis": "moeglich_doppelt", "grund": reason, "id": row["id"], "revision": row["revision"], "externer_schluessel": row["key"]}

    # --- writing

    def upsert(self, data, client=""):
        data = dict(data)
        revision, anyway = data.pop("revision", None), _flag("trotzdem_anlegen", data.pop("trotzdem_anlegen", None))
        with self.write() as db:
            changes = {"zuletzt_geprueft": self.now().isoformat(timespec="seconds")} | self._clean(db, data)
            if "externer_schluessel" not in changes:
                raise Invalid("externer_schluessel is missing")
            row = db.execute("SELECT * FROM items WHERE key=?", (changes["externer_schluessel"],)).fetchone()
            return self._change_import(db, row, revision, changes, client) if row else self._create(db, revision, changes, anyway, client)

    def _create(self, db, revision, changes, anyway, client):
        if revision is not None:
            raise NotFound("there is no item with this externer_schluessel; leave revision out to create it")
        missing = [name for name in NEEDED if name not in changes]
        if missing:
            raise Invalid(f"missing: {', '.join(missing)}")
        empty = dict.fromkeys(FIELDS) | {"prioritaet": "normal", "status": "offen", "manuell": [], "frist_version": 1}
        state = self._joined(empty, changes) | {"frist_version": 1}
        other = self._taken(db, None, state["quellen"])
        if other:
            return self._double("quelle", self._row(db, other))
        other = None if anyway else self._alike(db, state)
        if other:
            return self._double("aehnlich", self._row(db, other))
        return {"ergebnis": "angelegt", **self._store(db, None, state, client), "geschuetzt": []}

    def _change_import(self, db, row, revision, changes, client):
        before = json.loads(row["state"])
        if "quellen" in changes:
            changes["quellen"] = _merge(before["quellen"], changes["quellen"])
        kept = sorted(name for name in changes if name in before["manuell"] and changes[name] != before[name])
        state = self._joined(before, {name: value for name, value in changes.items() if name not in before["manuell"]})
        same = {**state, "zuletzt_geprueft": None} == {**before, "zuletzt_geprueft": None}
        if revision is not None or not same:  # an import repeated after a timeout does not know the revision yet
            self._current(row, revision)
        if same:
            db.execute("UPDATE items SET state=? WHERE id=?", (json.dumps(state, ensure_ascii=False), row["id"]))
            return {"ergebnis": "unveraendert", "id": row["id"], "revision": row["revision"], "geschuetzt": kept}
        other = self._taken(db, row["id"], state["quellen"])
        if other:
            return self._double("quelle", self._row(db, other))
        return {"ergebnis": "geaendert", **self._store(db, row["id"], state, client), "geschuetzt": kept}

    def _correct(self, item_id, revision, data, by_hand, unlock, client):
        by_hand = _flag("manuell", by_hand)
        with self.write() as db:
            row = self._row(db, item_id)
            self._current(row, revision)
            before, changes = json.loads(row["state"]), self._clean(db, data)
            touched = self._pairs(changes)
            guarded = sorted(touched & set(before["manuell"]) - unlock)
            if guarded and not by_hand:
                raise Invalid(f"protected by a decision of the person: {', '.join(guarded)}. Use manuell: true if the person says so, or schutz_aufheben", "geschuetzt")
            state = self._joined(before, changes)
            state["manuell"] = sorted(set(before["manuell"]) - unlock | (touched - FREE if by_hand else set()))
            if state == before:
                return {"ergebnis": "unveraendert", "id": row["id"], "revision": row["revision"], "manuell_gesetzt": state["manuell"]}
            if self._taken(db, row["id"], state["quellen"]):
                raise Invalid("quellen: one of them belongs to another item", "doppelt")
            return {"ergebnis": "geaendert", **self._store(db, row["id"], state, client), "manuell_gesetzt": state["manuell"]}

    @staticmethod
    def _pairs(names):
        names = set(names)
        for pair in (SNOOZE, MONEY):
            names |= pair if names & pair else set()
        return names

    def set_status(self, item_id, revision, status, until=None, by_hand=False, unlock=False, client=""):
        data = {"status": status} | ({"zurueckgestellt_bis": until} if until else {})
        return self._correct(item_id, revision, data, by_hand, SNOOZE if _flag("schutz_aufheben", unlock) else set(), client)

    def correct(self, item_id, revision, data, by_hand=False, unlock=None, client=""):
        unlock = [] if unlock is None else unlock
        if not isinstance(unlock, list) or any(name not in FIELDS for name in unlock):
            raise Invalid("schutz_aufheben must be a list of field names")
        return self._correct(item_id, revision, data, by_hand, self._pairs(unlock), client)

    def delete(self, item_id, revision):
        with self.write() as db:
            row = self._row(db, item_id)
            self._current(row, revision)
            db.execute("DELETE FROM items WHERE id=?", (row["id"],))
        with self._open() as db:
            busy = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]  # the log beside the file still holds the old pages
        return {"ergebnis": "geloescht", "id": item_id, "hinweise": ["The file was being read; the last traces go with the next change."] if busy else []}

    # --- reading

    def item(self, item_id=None, key=None):
        with self._open() as db:
            row, names, before, history = self._row(db, item_id, key), self._names(db), None, []
            for old in db.execute("SELECT * FROM history WHERE item_id=? ORDER BY revision", (row["id"],)):
                state = json.loads(old["state"])
                shown = state | {"kategorie": names[state["kategorie"]]}
                changed = [{"feld": name, "alt": before[name], "neu": shown[name]} for name in (*FIELDS, "manuell") if before and before[name] != shown[name] and name != "zuletzt_geprueft"]
                history.append({"revision": old["revision"], "gespeichert": old["saved_at"], "client": old["client"], "geaendert": changed})
                before = shown
            return self._out(db, row, names) | {"verlauf": history}

    def search(self, words="", field=None, first=None, last=None, status=None, category=None, kind=None, source_id=None, key=None, overdue=None):
        field = _one_of("datumsfeld", field or "handlungsfrist", MOMENTS)
        first, last = first and parse_day(first, "von").isoformat(), last and parse_day(last, "bis").isoformat()
        words = fold(clean_text("text", words, 200)).split()
        if status is not None and (not isinstance(status, list) or any(item not in STATUS for item in status)):
            raise Invalid(f"status must be a list of: {', '.join(STATUS)}")
        if kind is not None:
            _one_of("quelle_typ", kind, SOURCE_TYPES)
        overdue, now, out = _flag("nur_ueberfaellig", overdue), self.now(), []
        with self._open() as db:
            category, names = self._category(db, category)["id"] if category else None, self._names(db)
            for row in db.execute("SELECT * FROM items ORDER BY id DESC"):
                state = json.loads(row["state"])
                day = (state[field] or "")[:10]
                text = fold(" ".join(str(state[name] or "") for name in ("titel", "fakten", "naechste_aktion", "humor", "externer_schluessel", "betrag")) + " " + names[state["kategorie"]])
                if (all(word in text for word in words) and (not (first or last) or day and (not first or day >= first) and (not last or day <= last))
                        and (status is None or state["status"] in status) and category in (None, state["kategorie"]) and key in (None, state["externer_schluessel"])
                        and (kind is None and source_id is None or any(kind in (None, source["typ"]) and source_id in (None, source["quellen_id"]) for source in state["quellen"]))
                        and (not overdue or self._overdue(state, now))):
                    out.append((day or "9999", self._out(db, row, names)))
        return [item for _, item in sorted(out, key=lambda pair: pair[0])]

    def categories(self):
        with self._open() as db:
            counts = {}
            for row in db.execute("SELECT state FROM items"):
                number_ = json.loads(row["state"])["kategorie"]
                counts[number_] = counts.get(number_, 0) + 1
            return [{**self._category_out(row), "vorgaenge": counts.get(row["id"], 0)} for row in db.execute("SELECT * FROM categories ORDER BY id")]

    # --- the page

    def matters(self):
        """Everything the page shows. The history says per change who made it and whether it was the word of the person."""
        now, out = self.now(), []
        with self._open() as db:
            db.execute("BEGIN")  # items and history of the same moment
            names, history = self._names(db), {}
            for row in db.execute("SELECT * FROM history ORDER BY item_id, revision"):
                history.setdefault(row["item_id"], []).append(row)
            for row in db.execute("SELECT * FROM items ORDER BY id"):
                state, steps, before, closed = json.loads(row["state"]), [], None, None
                for old in history[row["id"]]:
                    after = json.loads(old["state"])
                    fields = [name for name in FIELDS if name not in FREE and before and before[name] != after[name]]
                    closed = None if after["status"] not in DONE else closed if before and before["status"] == after["status"] else old["saved_at"]
                    if not before or fields:
                        shown = {name: [before[name], after[name]] for name in fields if name not in ("quellen", "fakten", "kategorie", "humor")}
                        steps.append({"am": self._local(old["saved_at"]), "client": old["client"], "von_hand": bool(set(fields) & set(after["manuell"])), "neu": not before, "felder": fields, "werte": shown,
                                      "waehrung": [(before or after)["waehrung"], after["waehrung"]]})
                    before = after
                shown = {name: state[name] for name in FIELDS if name not in ("externer_schluessel", "quellen")}
                out.append({"id": row["id"], "revision": row["revision"], **shown, "wartet_noch": self._waits(state, now), "ueberfaellig": self._overdue(state, now), "geschuetzt": "status" in state["manuell"],
                            "angelegt": self._local(row["created_at"]), "geschlossen": closed and self._local(closed),
                            "quellen": [{"typ": source["typ"], "link": source["privater_link"]} for source in state["quellen"]], "verlauf": steps})
            categories = {row["id"]: self._category_out(row) for row in db.execute("SELECT * FROM categories") if row["id"] in {item["kategorie"] for item in out}}
        return {"jetzt": now.isoformat(timespec="seconds"), "kategorien": categories, "vorgaenge": out}

    def _local(self, saved):
        return datetime.fromisoformat(saved).astimezone(self.tz).isoformat(timespec="seconds")

    # --- deadlines and reminders

    def due(self, days=14):
        days, now, out = number("tage", days, 0, 400), self.now(), []
        limit = (now.date() + timedelta(days=days)).isoformat()
        with self._open() as db:
            names, confirmed = self._names(db), {row["reminder"] for row in db.execute("SELECT reminder FROM confirmed")}
            for row in db.execute("SELECT * FROM items ORDER BY id"):
                state = json.loads(row["state"])
                if state["status"] in DONE:
                    continue
                waits, until, event = self._waits(state, now), (state["handlungsfrist"] or "")[:10], (state["ereignisdatum"] or "")[:10]
                if self._overdue(state, now):
                    group = "ueberfaellig"
                elif state["status"] == "zurueckgestellt" and not waits:
                    group = "wiedervorlage"
                elif until and until <= limit:
                    group = "faellig"
                elif event and now.date().isoformat() <= event <= limit:
                    group = "termin"
                else:
                    continue
                stage, reminder = self._stage(state, now), None
                if stage:
                    name = f"{row['id']}:{state['frist_version']}:{stage}"
                    reminder = {"erinnerungs_id": name, "stufe": stage, "bestaetigt": name in confirmed, "senden": name not in confirmed and not waits}
                out.append((GROUPS.index(group), until or event or "9999", {"gruppe": group, **self._out(db, row, names), "erinnerung": reminder}))
        return [item for _, _, item in sorted(out, key=lambda entry: entry[:2])]

    def confirm(self, reminder):
        found = re.fullmatch(r"(\d{1,15}):(\d{1,9}):([a-z0-9_]+)", reminder) if isinstance(reminder, str) else None
        if not found or found[3] not in STAGES:
            raise Invalid("erinnerungs_id must be one from get_due")
        with self.write() as db:
            state = json.loads(self._row(db, int(found[1]))["state"])
            if int(found[2]) != state["frist_version"] or state["status"] in DONE:
                raise Invalid("this reminder is out of date: the deadline changed or the item is closed", "veraltet")
            stage = self._stage(state, self.now())
            if not stage or STAGES.index(found[3]) > STAGES.index(stage):
                raise Invalid("this reminder is not due yet")
            new = db.execute("INSERT OR IGNORE INTO confirmed VALUES(?,?,?)", (int(found[1]), reminder, stamp(utc()))).rowcount
        return {"ergebnis": "bestaetigt" if new else "unveraendert", "erinnerungs_id": reminder}

    def seed(self, _):
        raise Invalid("this site has no import from a file")
