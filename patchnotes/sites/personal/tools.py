"""The MCP tools of the personal site."""
from ... import mcp
from ...categories import SYMBOLS
from ...mcp import ADD, CHANGE, PAGING, READ, each, page_of, schema, text
from .store import FIELDS, LIMITS, MOMENTS, PERSON, PERSON_SHOWN, PRIORITIES, SOURCE_TYPES, STATUS

INSTRUCTIONS = (
    "Personal matters: bills, contracts, dates, authorities. Store only what is needed (who, what, until when, how much), never the text of a mail. "
    "Before a change read the item for its revision. When the person says something is done, dropped or should come back later, find the item with search_items and call set_status with manuell: true, "
    "so that no later import overwrites it; do the same with correct_item for other decisions of the person. Imports never use manuell. Closed items stay as history; delete_item only when the person asks for it in so many words. "
    "Moments without an offset are local time. All answers are private: do not repeat them anywhere else.")

MAYBE = ["string", "null"]
ID = {"type": "integer", "minimum": 1, "description": "id of the item"}
REVISION = {"type": "integer", "minimum": 1, "description": "The revision you read. If the item changed since, nothing is stored"}
BY_HAND = {"type": "boolean", "description": "true when this is the word of the person: protects these fields from imports"}
WHEN = "a day like 2027-02-08 (all day) or a moment like 2027-02-08T12:00"
SOURCES = {"type": "array", "minItems": 1, "maxItems": 40, "description": "Where it comes from", "items": schema({
    "typ": {"type": "string", "enum": list(SOURCE_TYPES)}, "quellen_id": text("Id of the message or event", maxLength=LIMITS["quellen_id"]),
    "teil_id": {"type": MAYBE, "description": "Part of the source, when one message holds several matters"}, "privater_link": {"type": MAYBE, "description": "Link to the source"}}, ["typ", "quellen_id"])}


def client():
    """The calling client; the name of the page stays with the page."""
    name = mcp.client()
    return "" if name.strip().casefold() in (PERSON, PERSON_SHOWN) else name


def _maybe(about, **more):
    return {"type": MAYBE, "description": about, **more}


VALUES = {
    "externer_schluessel": text("Stable key of the matter; a new yearly cycle gets a new one", maxLength=LIMITS["externer_schluessel"]),
    "titel": text("Title", maxLength=LIMITS["titel"]), "fakten": text("The facts in short, never the text of the mail", maxLength=LIMITS["fakten"]),
    "kategorie": text("Name of an existing category"), "quellen": SOURCES,
    "prioritaet": {"type": "string", "enum": list(PRIORITIES), "description": "normal unless given"}, "status": {"type": "string", "enum": list(STATUS), "description": "offen unless given"},
    "zurueckgestellt_bis": _maybe(f"Only with status zurueckgestellt, there required: {WHEN}"), "naechste_aktion": _maybe("What to do next", maxLength=LIMITS["naechste_aktion"]),
    "humor": _maybe("A dry remark", maxLength=LIMITS["humor"]), "ereignisdatum": _maybe(f"Date of the event: {WHEN}"), "handlungsfrist": _maybe(f"Deadline to act: {WHEN}"),
    "betrag": {"type": ["string", "number", "null"], "description": "Amount like 48.90, with waehrung"}, "waehrung": _maybe("Code like EUR"),
    "wiederholung": _maybe("Rule like FREQ=YEARLY, only stored"), "zuletzt_geprueft": _maybe("When the sources were checked; now unless given")}
assert set(VALUES) == set(FIELDS)
ITEM = schema({**VALUES, "revision": {**REVISION, "description": "Required when the item exists and something changes"},
               "trotzdem_anlegen": {"type": "boolean", "description": "Create it although a similar item exists (grund aehnlich); never passes a source that is taken"}}, ["externer_schluessel"])


def _upsert(store, args):
    mcp.check(ITEM, args)
    return store.upsert(args, client())


def _search(store, a):
    return page_of(store.search(a.get("text", ""), a.get("datumsfeld"), a.get("von"), a.get("bis"), a.get("status"), a.get("kategorie"), a.get("quelle_typ"), a.get("quellen_id"),
                                a.get("externer_schluessel"), a.get("nur_ueberfaellig")), a, "vorgaenge")


TOOLS = {
    "upsert_item": ("Create an item, or change the one with this externer_schluessel. Missing fields stay, null empties, new sources are added. "
                    "ergebnis: angelegt, geaendert, unveraendert, or moeglich_doppelt with grund quelle or aehnlich (then nothing is stored). geschuetzt names fields the person decided", ITEM, ADD, _upsert),
    "upsert_items": (f"upsert_item for several items, up to {mcp.MAX_BATCH}; the answer tells the result of each", schema({"vorgaenge": {"type": "array", "minItems": 1, "maxItems": mcp.MAX_BATCH, "items": ITEM}}, ["vorgaenge"]), ADD,
                     lambda s, a: {"vorgaenge": each(a["vorgaenge"], lambda item: _upsert(s, item))}),
    "search_items": ("Search or list items, sorted by datumsfeld; every word must occur", schema({
        "text": text("Words", maxLength=200), "datumsfeld": {"type": "string", "enum": list(MOMENTS), "default": "handlungsfrist", "description": "The date that von and bis mean"},
        "von": text("First day, YYYY-MM-DD"), "bis": text("Last day, YYYY-MM-DD"), "status": {"type": "array", "items": {"type": "string", "enum": list(STATUS)}}, "kategorie": VALUES["kategorie"],
        "quelle_typ": {"type": "string", "enum": list(SOURCE_TYPES)}, "quellen_id": text("Id of the message or event"), "externer_schluessel": text("The key of the matter"),
        "nur_ueberfaellig": {"type": "boolean", "default": False}, **PAGING}), READ, _search),
    "get_item": ("One item with its history: what changed, when and by which agent", schema({"id": ID, "externer_schluessel": text("Instead of id")}), READ, lambda s, a: s.item(a.get("id"), a.get("externer_schluessel"))),
    "set_status": ("Finish (erledigt), drop (verworfen), put off (zurueckgestellt with zurueckgestellt_bis), wait (wartet) or reopen (offen). Use manuell: true when the person said so", schema({
        "id": ID, "revision": REVISION, "status": VALUES["status"], "zurueckgestellt_bis": VALUES["zurueckgestellt_bis"], "manuell": BY_HAND,
        "schutz_aufheben": {"type": "boolean", "description": "Lift the protection of status, imports may change it again"}}, ["id", "revision", "status"]), CHANGE,
        lambda s, a: s.set_status(a["id"], a["revision"], a["status"], a.get("zurueckgestellt_bis"), a.get("manuell"), a.get("schutz_aufheben"), client())),
    "correct_item": ("Correct fields of an item. quellen replaces the whole list", schema({"id": ID, "revision": REVISION, **VALUES, "manuell": BY_HAND,
        "schutz_aufheben": {"type": "array", "items": {"type": "string", "enum": list(FIELDS)}, "description": "Fields that imports may change again"}}, ["id", "revision"]), CHANGE,
        lambda s, a: s.correct(a["id"], a["revision"], {name: a[name] for name in FIELDS if name in a}, a.get("manuell"), a.get("schutz_aufheben"), client())),
    "get_due": ("What needs attention: ueberfaellig, wiedervorlage (put off until now), faellig (deadline within tage), termin (event within tage), each with the most urgent reminder reached. Send it only if senden is true, then call confirm_reminder",
                schema({"tage": {"type": "integer", "minimum": 0, "maximum": 400, "default": 14}, **PAGING}), READ, lambda s, a: page_of(s.due(a.get("tage", 14)), a, "vorgaenge")),
    "confirm_reminder": ("Note that a reminder was delivered. Repeating changes nothing; after a new deadline or once the item is closed the answer is veraltet", schema({"erinnerungs_id": text("From get_due")}, ["erinnerungs_id"]), ADD,
                         lambda s, a: s.confirm(a["erinnerungs_id"])),
    "list_categories": ("The categories with their number of items, and the symbols to choose from", schema(PAGING), READ, lambda s, a: page_of(s.categories(), a, "kategorien") | {"symbole": SYMBOLS}),
    "create_category": ("Add a category if none of the existing ones fits", schema({
        "name": text("Name", maxLength=40), "farbton": {"type": "integer", "minimum": 0, "maximum": 359, "description": "Hue"}, "symbol": {"type": "string", "enum": list(SYMBOLS)}}, ["name", "farbton", "symbol"]), ADD,
        lambda s, a: s.add_category(a["name"], a["farbton"], a["symbol"])),
    "delete_item": ("Delete an item with its history for good. Only when the person asks for it in so many words; else set_status erledigt or verworfen. A later import of the same source would create it again", schema({"id": ID, "revision": REVISION}, ["id", "revision"]), CHANGE,
                    lambda s, a: s.delete(a["id"], a["revision"])),
}


def tools(_):
    return TOOLS
