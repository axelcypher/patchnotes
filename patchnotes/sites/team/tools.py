"""The MCP tools of the team page. All agents share the key, so the team named in a change is a guard against
mistakes, not against a liar."""
from flask import current_app

from ... import mcp
from ...db import number
from ...mcp import ADD, CHANGE, MAX_BATCH, READ, schema, text
from .store import LIMITS, Invalid
from .usage import MAX_IDS

INSTRUCTIONS = (
    "Changelog of the teams (one team = one project). After every finished step submit one entry with submit_entry: "
    "what changed, in words a reader understands without knowing the code. "
    "One entry per step, no plans, no progress reports. Never include secrets, passwords or internal addresses."
)


TEAM = text("Name of your team as list_teams shows it", maxLength=LIMITS["team"])
ID = {"type": "integer", "minimum": 1, "description": "Number of the entry"}
FIELDS = {
    "kind": text("Kind of change"),  # the configured kinds are added by tools()
    "title": text("What changed, one line, understandable on its own", maxLength=LIMITS["title"]),
    "text": text("One to three sentences: what it does now and why it matters. Line breaks are kept, no Markdown", maxLength=LIMITS["text"]),
    "topic": text("App or area, short, e.g. the app's name", maxLength=LIMITS["topic"]),
    "links": {"type": "array", "maxItems": 30, "description": "Pull requests, releases, documents. Label a pull request with its title",
              "items": {"type": "object", "properties": {"label": text("Shown text"), "url": text("http(s) address")}, "required": ["url"], "additionalProperties": False}},
    "agent": text("Who did it: the thread's title or the agent's name", maxLength=LIMITS["agent"]),
    "session": text("Id of the session that did it, as its environment names it (Claude Code in the cloud: the variable CLAUDE_CODE_REMOTE_SESSION_ID). Leave out if there is none",
                    maxLength=LIMITS["session"]),
    "at": text("When it was finished, ISO 8601; without an offset it is local time. Leave out for now"),
    "day": text("Only if the time of day is unknown: YYYY-MM-DD instead of at"),
}
ENTRY = {"type": "object", "properties": {"team": TEAM, **FIELDS}, "required": ["team", "kind", "title", "text"], "additionalProperties": False}


def _public(entry):
    out = {name: value for name, value in entry.items() if name != "team_id"}
    base = current_app.config["PUBLIC_URL"]
    if base:
        out["url"] = f"{base}/?eintrag={entry['id']}"
    return out


def _need_text(entry):
    if not str(entry["text"]).strip():
        raise Invalid("missing: text")


def _submit(store, args):
    _need_text(args)
    return _submitted(store.submit([args], mcp.client()))[0]


def _submitted(done):
    out = []
    for entry, new in done:
        entry = {"status": "stored" if new else "already there, nothing stored", **_public(entry)}
        out.append(entry)
    return out


def _submit_many(store, args):
    entries = args["entries"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_BATCH:
        raise Invalid(f"entries must be a list of 1 to {MAX_BATCH}")
    for entry in entries:
        mcp.check(ENTRY, entry)
        _need_text(entry)
    return {"entries": [{"status": e["status"], "id": e["id"], "title": e["title"]} for e in _submitted(store.submit(entries, mcp.client()))]}


def _search(store, args):
    found = store.search(args.get("query", ""), args.get("team"), args.get("kind"), args.get("from"), args.get("to"),
                         args.get("limit", 30), args.get("offset", 0), args.get("session"))
    return {"total": found["total"], "entries": [_public(entry) for entry in found["entries"]]}


TOOLS = {
    "list_teams": ("All teams with the number of entries and the last day", schema(), READ,
                   lambda s, a: {"teams": [{k: v for k, v in t.items() if k != "id"} for t in s.teams()]}),
    "submit_entry": ("Add one finished step of your team to the changelog. The same title of the same team on the same day is stored once", ENTRY, ADD,
                     _submit),
    "submit_entries": (f"Add several finished steps at once, up to {MAX_BATCH}; if one is unusable, none is stored",
                       schema({"entries": {"type": "array", "minItems": 1, "maxItems": MAX_BATCH, "items": ENTRY}}, ["entries"]), ADD, _submit_many),
    "update_entry": ("Correct an entry of your own team; only the given fields change, an empty text clears a field, the former state is kept",
                     schema({"id": ID, "team": TEAM, **FIELDS}, ["id", "team"]), CHANGE,
                     lambda s, a: _public(s.update(a["id"], a["team"], {k: v for k, v in a.items() if k not in ("id", "team")}))),
    "withdraw_entry": ("Take back an entry of your own team that is wrong; it disappears from the page",
                       schema({"id": ID, "team": TEAM, "reason": text("Why", maxLength=LIMITS["reason"])}, ["id", "team", "reason"]), CHANGE,
                       lambda s, a: _public(s.withdraw(a["id"], a["team"], a["reason"]))),
    "get_entry": ("One entry by its number", schema({"id": ID}, ["id"]), READ, lambda s, a: _public(s.entry(a["id"]))),
    "search_entries": ("Search or list entries, newest first; every word must occur",
                       schema({"query": text("Words", maxLength=200), "team": TEAM, "kind": FIELDS["kind"], "from": text("First day, YYYY-MM-DD"), "to": text("Last day, YYYY-MM-DD"), "session": text("Only entries of this session id"),
                                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30}, "offset": {"type": "integer", "minimum": 0, "default": 0}}), READ, _search),
    "set_day_summary": ("Set the opening sentences of one day, across all teams (one to three sentences); empty text removes them",
                        schema({"day": text("YYYY-MM-DD"), "text": text("The sentences", maxLength=LIMITS["summary"])}, ["day", "text"]), CHANGE,
                        lambda s, a: s.set_summary(a["day"], a["text"])),
    "add_team": ("Add a team that is really new; check list_teams first", schema({"name": TEAM}, ["name"]), ADD, lambda s, a: s.add_team(a["name"])),
    "rename_team": ("Rename a team everywhere; the former name keeps working when submitting", schema({"team": TEAM, "new_name": TEAM}, ["team", "new_name"]), CHANGE,
                    lambda s, a: s.rename_team(a["team"], a["new_name"])),
}


def _usage(store, args):
    limit = number("limit", args.get("limit", 40), 1, 1000)
    seen = store.usage.overview(**{name: value for name, value in args.items() if name != "limit"})
    for name in ("threads", "without_entry"):
        rest = seen[name][limit:]
        seen[name] = seen[name][:limit]
        if rest:
            seen[f"{name}_left_out"] = {"count": len(rest), "cost_usd": round(sum(item["cost_usd"] for item in rest), 4)}
    return seen


PERIOD_FILTER = " Without: everything; - stands for unknown"
USAGE_TOOLS = {
    "get_usage": ("What the sessions used in a day or a week, at list prices in US dollars, by time, team, model and kind of run, with the sessions that have entries and "
                  "those without. The same numbers as on the usage page. A filter does not shorten the list of its own field: total and parts are what is chosen",
                  schema({"week": text("Any day of the week, YYYY-MM-DD; without week and day it is the current week"), "day": text("One day instead, YYYY-MM-DD"),
                          "team": text("Only this team, or project without a team." + PERIOD_FILTER), "kind": text("Only this kind of run, e.g. thread." + PERIOD_FILTER),
                          "model": text("Only this model." + PERIOD_FILTER),
                          "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 40, "description": "At most this many threads and groups without an entry, the largest first"}}), READ, _usage),
    "get_entry_usage": ("What was used for entries: by the session of each entry since its entry before; null where nothing was counted",
                        schema({"ids": {"type": "array", "minItems": 1, "maxItems": MAX_IDS, "items": ID}}, ["ids"]), READ,
                        lambda s, a: {"entries": [{"id": entry_id, "usage": sums} for entry_id, sums in s.usage.of_entries(a["ids"]).items()]}),
}


def tools(config):
    """The tools with the kinds of this installation filled in, and those for the usage if it is counted."""
    kinds = config["KINDS"]
    shown = {"type": "string", "enum": list(kinds), "description": "Kind of change: " + ", ".join(f"{key} = {kind['label']}" for key, kind in kinds.items())}

    def fill(value):
        if isinstance(value, list):
            return [fill(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {name: shown if item is FIELDS["kind"] else fill(item) for name, item in value.items()}

    return {name: (about, fill(expected), hints, run) for name, (about, expected, hints, run) in {**TOOLS, **(USAGE_TOOLS if config["USAGE_URL"] else {})}.items()}
