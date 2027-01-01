"""The MCP tools of the RealLife page. Field names are German, they are the editor's contract."""
from flask import current_app

from ... import mcp
from ...categories import SYMBOLS
from ...mcp import ADD, CHANGE, PAGING, READ, each, page_of, schema, text
from .dates import FORMS
from .store import KINDS, LIMITS, MAX_SOURCES, MAX_STEPS, PLACES, RELATIONS, STATUS, Invalid

INSTRUCTIONS = (
    "World events as patch notes, one patch per week, named like 2026.KW53 (ISO week, Monday to Sunday). Call find_similar before every new story: a known event gets a step with add_event, not a second story. "
    "Every step that has happened needs a source. Clear and harmless reports go online directly; war, casualties, diseases, accusations against people and "
    "contradicting sources go to review (status pruefung with pruefgrund). A date that is reached never turns a planned step into one that has happened. "
    "Daily: get_reviews, get_due_events, then the news. Changes need the current revision."
)

STORY = {"type": "integer", "minimum": 1, "description": "Id of the story"}
REVISION = {"type": "integer", "minimum": 1, "description": "The revision you have read; an outdated one is refused"}
STEP_ID = {"type": "integer", "minimum": 1, "description": "Id of a step of this story"}
REQUEST = text("Your own id of this request, 8 to 80 characters. Repeating it with the same content does nothing twice", minLength=8, maxLength=80)
LAT, LON = ({"type": ["number", "null"], "minimum": -size, "maximum": size, "description": f"{name}, only to override the lookup; lat and lon together"} for size, name in ((90, "Latitude"), (180, "Longitude")))
SOURCES = {"type": "array", "maxItems": MAX_SOURCES, "description": "At least one for a step that has happened", "items": schema({
    "url": text("http(s) address, the original source if possible"), "herausgeber": text("Publisher", maxLength=LIMITS["herausgeber"]),
    "veroeffentlicht_am": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
    "belegstelle": {"type": ["string", "null"], "maxLength": LIMITS["belegstelle"], "description": "Short quote that proves the step; internal, never shown on the page"}}, ["url", "herausgeber"])}
DATE = text(f"Day or vague period: {FORMS}")
STEPS = {"type": "array", "minItems": 1, "maxItems": MAX_STEPS, "description": "The whole course. When changing it send all steps, existing ones with their schritt_id", "items": schema({
    "schritt_id": STEP_ID, "datum": DATE, "text": text("What happened or is planned, one short sentence", maxLength=LIMITS["schritt"]),
    "stand": {"type": "string", "enum": ["passiert", "geplant", "abgesagt"]}, "quellen": SOURCES}, ["datum", "text", "stand"])}
MAYBE = ["string", "null"]
FIELDS = {
    "titel": text("A short sentence, about 25 to 50 characters", maxLength=LIMITS["titel"]),
    "kurzname": text("One or two words for globe and timeline", maxLength=LIMITS["kurzname"]),
    "art": {"type": "string", "enum": list(KINDS), "description": "neu = exists for the first time, geaendert = a value, rule or office changed, behoben = a problem is solved, offen = still going on"},
    "kategorie": text("Name of a category, see list_categories"),
    "text": text("Two to four sentences", maxLength=LIMITS["text"]),
    "alt": {"type": MAYBE, "maxLength": LIMITS["alt"], "description": "Value before, together with neu"},
    "neu": {"type": MAYBE, "maxLength": LIMITS["neu"], "description": "Value now"},
    "alt_neu_hinweis": {"type": MAYBE, "maxLength": LIMITS["alt_neu_hinweis"], "description": "Shown before the two values, e.g. Gilt bis"},
    "skala_ende": {"type": ["number", "null"], "description": "Upper end of a scale from 0; draws alt and neu as a bar if both contain a number"},
    "lage": {"type": "string", "enum": list(PLACES), "description": "ort (default), weltweit or all (in space)"},
    "ort": {"type": MAYBE, "maxLength": LIMITS["ort"], "description": "Name of the place in German; it is looked up, the answer names the find in ort_gefunden. Ambiguous: Paris, USA. With lage all any label"},
    "lat": LAT, "lon": LON,
    "zweiter_ort": {"type": MAYBE, "maxLength": LIMITS["zweiter_ort"], "description": "Second place, joined with a line"},
    "zweiter_lat": LAT, "zweiter_lon": LON,
    "umlaufbahn": {"type": "boolean", "description": "Draws an orbit around the globe"},
    "hervorheben": {"type": "boolean", "description": "Important entry, its name has priority on the globe"},
    "suchworte": {"type": MAYBE, "maxLength": LIMITS["suchworte"], "description": "Further words the search should find"},
    "schritte": STEPS,
}
STATE = {"type": "string", "enum": list(STATUS), "description": "entwurf, pruefung (needs pruefgrund) or online"}
WHY = {"type": MAYBE, "maxLength": LIMITS["pruefgrund"], "description": f"What has to be checked, at most {LIMITS['pruefgrund']} characters; only with status pruefung"}
ENTRY = schema({"client_request_id": REQUEST, **FIELDS, "status": STATE, "pruefgrund": WHY}, ["client_request_id", "titel", "kurzname", "art", "kategorie", "text", "schritte", "status"])
HUE = {"type": "integer", "minimum": 0, "maximum": 359, "description": "Hue in degrees; the page derives the colours for dark and light"}
RANK = {"type": ["integer", "null"], "minimum": 1, "maximum": 99, "description": "Place on the page: categories with a rang come first, 1 at the top. null: by the newest story again"}
SYMBOL = {"type": "string", "enum": list(SYMBOLS)}


def _link(answer):
    base = current_app.config["PUBLIC_URL"]
    if base and answer.get("online_revision"):
        answer["url"] = f"{base}/?eintrag={answer['story_id']}"
    return answer


def _submit(store, args):
    mcp.check(ENTRY, args)
    return _link(store.submit(args, mcp.client()))


def _update(store, args):
    changes = {name: args[name] for name in args if name in FIELDS}
    return _link(store.update(args["story_id"], args["revision"], changes, args.get("status"), args.get("pruefgrund"), mcp.client()))


def _add_event(store, args):
    event = {name: args[name] for name in ("datum", "text", "stand", "quellen") if name in args}
    return _link(store.add_event(args["story_id"], args["revision"], args["client_request_id"], event, args.get("schritt_id"), args.get("bezug"),
                                 args.get("neues_datum"), args.get("neuer_text"), mcp.client()))


def _decide(store, args):
    allowed = current_app.config["REVIEW_CLIENTS"]
    if allowed and mcp.client() not in allowed:
        raise Invalid("decide_review belongs to the reviewer, not to this client", "gesperrt")
    return _link(store.decide(args["story_id"], args["revision"], args["ergebnis"], args.get("hinweis")))


TOOLS = {
    "search_entries": ("Search or list stories, newest first; every word must occur. von and bis match any step", schema({
        "text": text("Words", maxLength=200), "von": text("First day, YYYY-MM-DD"), "bis": text("Last day, YYYY-MM-DD"), "kategorie": FIELDS["kategorie"], "status": STATE, **PAGING}), READ,
        lambda s, a: page_of(s.search(a.get("text", ""), a.get("von"), a.get("bis"), a.get("kategorie"), a.get("status")), a, "eintraege")),
    "get_entry": ("One story with its history; revision shows a former state", schema({"story_id": STORY, "revision": {**REVISION, "description": "A former revision; leave out for the newest"}}, ["story_id"]), READ,
                  lambda s, a: _link(s.entry(a["story_id"], a.get("revision")))),
    "find_similar": ("Stories of all weeks that may tell the same event. Call it before every new story", schema({
        "thema": text("What it is about", maxLength=300), "beteiligte": text("People, countries, organisations", maxLength=300), "ort": text("Place", maxLength=80),
        "quellen": {"type": "array", "items": {"type": "string"}, "description": "Addresses of the sources"}, **PAGING}, ["thema"]), READ,
        lambda s, a: page_of(s.similar(a["thema"], a.get("beteiligte"), a.get("ort"), a.get("quellen") or ()), a, "treffer")),
    "submit_entry": ("Add a new story", ENTRY, ADD, _submit),
    "submit_entries": (f"Add several stories, up to {mcp.MAX_BATCH}; the answer tells the result of each", schema({"eintraege": {"type": "array", "minItems": 1, "maxItems": mcp.MAX_BATCH, "items": ENTRY}}, ["eintraege"]), ADD,
                       lambda s, a: {"eintraege": each(a["eintraege"], lambda item: _submit(s, item))}),
    "update_entry": ("Change a story; only the given fields change, null empties a field. A story that was in review once goes there again when its content changes",
                     schema({"story_id": STORY, "revision": REVISION, **FIELDS, "status": STATE, "pruefgrund": WHY}, ["story_id", "revision"]), CHANGE, _update),
    "add_event": ("Add a step to a story. For news about a planned step add its schritt_id and bezug: eingetreten replaces it, verschoben moves it to neues_datum, abgesagt ends it", schema({
        "story_id": STORY, "revision": REVISION, "client_request_id": REQUEST, "datum": DATE, "text": STEPS["items"]["properties"]["text"],
        "stand": {"type": "string", "enum": ["passiert", "geplant"]}, "quellen": SOURCES, "schritt_id": STEP_ID, "bezug": {"type": "string", "enum": list(RELATIONS)},
        "neues_datum": DATE, "neuer_text": STEPS["items"]["properties"]["text"]}, ["story_id", "revision", "client_request_id", "datum", "text", "stand"]), ADD, _add_event),
    "withdraw_entry": ("Take a wrong story off the page, in all weeks; its history is kept", schema({"story_id": STORY, "revision": REVISION, "grund": text("Why", maxLength=LIMITS["grund"])}, ["story_id", "revision", "grund"]), CHANGE,
                       lambda s, a: s.withdraw(a["story_id"], a["revision"], a["grund"])),
    "list_categories": ("The categories with their number of stories, and the symbols to choose from", schema(PAGING), READ,
                        lambda s, a: page_of(s.categories(), a, "kategorien") | {"symbole": SYMBOLS}),
    "create_category": ("Add a category if none of the existing ones fits", schema({"name": text("Name", maxLength=40), "farbton": HUE, "symbol": SYMBOL}, ["name", "farbton", "symbol"]), ADD,
                        lambda s, a: s.add_category(a["name"], a["farbton"], a["symbol"])),
    "update_category": ("Change name, hue, symbol or place of a category", schema({"name": text("Present name"), "neuer_name": text("New name", maxLength=40), "farbton": HUE, "symbol": SYMBOL, "rang": RANK}, ["name"]), CHANGE,
                        lambda s, a: s.change_category(a["name"], a.get("neuer_name"), a.get("farbton"), a.get("symbol"), a.get("rang", ...))),
    "get_reviews": ("Reviews that are waiting (offen), have a question (rueckfrage) or were approved (freigegeben) and not acknowledged yet", schema(PAGING), READ,
                    lambda s, a: page_of(s.reviews(), a, "pruefungen")),
    "ack_review": ("Acknowledge a decided review; it leaves the list, the story does not change", schema({"review_id": {"type": "integer", "minimum": 1}}, ["review_id"]), ADD,
                   lambda s, a: s.ack_review(a["review_id"])),
    "decide_review": ("For the reviewer only: approve the revision or ask back with a concrete hint", schema({
        "story_id": STORY, "revision": REVISION, "ergebnis": {"type": "string", "enum": ["freigegeben", "rueckfrage"]}, "hinweis": text("What is wrong or was checked", maxLength=LIMITS["hinweis"])},
        ["story_id", "revision", "ergebnis"]), CHANGE, _decide),
    "get_due_events": ("Planned steps whose day is reached or whose period has begun: happened, moved or cancelled?", schema({"tage_voraus": {"type": "integer", "minimum": 0, "maximum": 400, "default": 0}, **PAGING}), READ,
                       lambda s, a: page_of(s.due(a.get("tage_voraus", 0)), a, "schritte")),
    "set_recheck": ("Look at a due step again only from this day on; neither its date nor the revision changes", schema({
        "story_id": STORY, "schritt_id": STEP_ID, "erneut_pruefen_am": {"type": MAYBE, "description": "YYYY-MM-DD, null removes it"}}, ["story_id", "schritt_id"]), ADD,
        lambda s, a: s.recheck(a["story_id"], a["schritt_id"], a.get("erneut_pruefen_am"))),
    "update_patch": ("The sentence about a week: it opens the page and later stands in the list of older patches. Patches are weekly", schema({
        "woche": text("JJJJ.KWnn, the ISO week, e.g. 2026.KW53"), "monat": text("Former name of woche, takes the same week; only for clients that do not know woche yet"), "satz": text("One to three short sentences", maxLength=LIMITS["satz"])}, ["satz"]), CHANGE,
                     lambda s, a: s.set_patch(a.get("woche") or a.get("monat"), a["satz"])),
}


def tools(_):
    return TOOLS
