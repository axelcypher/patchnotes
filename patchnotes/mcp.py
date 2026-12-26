"""MCP endpoint (streamable HTTP, stateless, plain JSON answers): the only way to write entries.

Every call needs `Authorization: Bearer <API_KEY>`. Without a configured key the endpoint does not exist.
All agents share the key, so the team named in a change is a guard against mistakes, not against a liar.
"""
import hmac
import json
import logging

from flask import Blueprint, Response, current_app, jsonify, request

from .store import LIMITS, Invalid

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BATCH = 50
log = logging.getLogger(__name__)
bp = Blueprint("mcp", __name__)

INSTRUCTIONS = (
    "Changelog of the teams (one team = one project). After every finished step submit one entry with submit_entry: "
    "what changed, in words a reader understands without knowing the code. "
    "One entry per step, no plans, no progress reports. Never include secrets, passwords or internal addresses."
)


def _s(description, **more):
    return {"type": "string", "description": description, **more}


TEAM = _s("Name of your team as list_teams shows it", maxLength=LIMITS["team"])
ID = {"type": "integer", "minimum": 1, "description": "Number of the entry"}
FIELDS = {
    "kind": _s("Kind of change"),  # the configured kinds are added by tools()
    "title": _s("What changed, one line, understandable on its own", maxLength=LIMITS["title"]),
    "text": _s("One to three sentences: what it does now and why it matters. Line breaks are kept, no Markdown", maxLength=LIMITS["text"]),
    "topic": _s("App or area, short, e.g. the app's name", maxLength=LIMITS["topic"]),
    "links": {"type": "array", "maxItems": 30, "description": "Pull requests, releases, documents. Label a pull request with its title",
              "items": {"type": "object", "properties": {"label": _s("Shown text"), "url": _s("http(s) address")}, "required": ["url"], "additionalProperties": False}},
    "agent": _s("Who did it: the thread's title or the agent's name", maxLength=LIMITS["agent"]),
    "at": _s("When it was finished, ISO 8601; without an offset it is local time. Leave out for now"),
    "day": _s("Only if the time of day is unknown: YYYY-MM-DD instead of at"),
}
ENTRY = {"type": "object", "properties": {"team": TEAM, **FIELDS}, "required": ["team", "kind", "title", "text"], "additionalProperties": False}


def _schema(properties=None, required=()):
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


def _public(entry):
    out = {name: value for name, value in entry.items() if name != "team_id"}
    base = current_app.config["PUBLIC_URL"]
    if base:
        out["url"] = f"{base}/?eintrag={entry['id']}"
    return out


def _submitted(done):
    out = []
    for entry, new in done:
        entry = {"status": "stored" if new else "already there, nothing stored", **_public(entry)}
        out.append(entry)
    return out


def _client():
    """The caller as a gateway in front names it, if a header for that is configured."""
    header = current_app.config["CLIENT_HEADER"]
    return request.headers.get(header, "") if header else ""


def _submit_many(store, args):
    entries = args["entries"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_BATCH:
        raise Invalid(f"entries must be a list of 1 to {MAX_BATCH}")
    for entry in entries:
        _check(ENTRY, entry)
    return {"entries": [{"status": e["status"], "id": e["id"], "title": e["title"]} for e in _submitted(store.submit(entries, _client()))]}


def _search(store, args):
    found = store.search(args.get("query", ""), args.get("team"), args.get("kind"), args.get("from"), args.get("to"),
                         args.get("limit", 30), args.get("offset", 0))
    return {"total": found["total"], "entries": [_public(entry) for entry in found["entries"]]}


READ = {"readOnlyHint": True}
ADD = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}
CHANGE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}
TOOLS = {
    "list_teams": ("All teams with the number of entries and the last day", _schema(), READ,
                   lambda s, a: {"teams": [{k: v for k, v in t.items() if k != "id"} for t in s.teams()]}),
    "submit_entry": ("Add one finished step of your team to the changelog. The same title of the same team on the same day is stored once", ENTRY, ADD,
                     lambda s, a: _submitted(s.submit([a], _client()))[0]),
    "submit_entries": (f"Add several finished steps at once, up to {MAX_BATCH}; if one is unusable, none is stored",
                       _schema({"entries": {"type": "array", "minItems": 1, "maxItems": MAX_BATCH, "items": ENTRY}}, ["entries"]), ADD, _submit_many),
    "update_entry": ("Correct an entry of your own team; only the given fields change, an empty text clears a field, the former state is kept",
                     _schema({"id": ID, "team": TEAM, **FIELDS}, ["id", "team"]), CHANGE,
                     lambda s, a: _public(s.update(a["id"], a["team"], {k: v for k, v in a.items() if k not in ("id", "team")}))),
    "withdraw_entry": ("Take back an entry of your own team that is wrong; it disappears from the page",
                       _schema({"id": ID, "team": TEAM, "reason": _s("Why", maxLength=LIMITS["reason"])}, ["id", "team", "reason"]), CHANGE,
                       lambda s, a: _public(s.withdraw(a["id"], a["team"], a["reason"]))),
    "get_entry": ("One entry by its number", _schema({"id": ID}, ["id"]), READ, lambda s, a: _public(s.entry(a["id"]))),
    "search_entries": ("Search or list entries, newest first; every word must occur",
                       _schema({"query": _s("Words", maxLength=200), "team": TEAM, "kind": FIELDS["kind"], "from": _s("First day, YYYY-MM-DD"), "to": _s("Last day, YYYY-MM-DD"),
                                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30}, "offset": {"type": "integer", "minimum": 0, "default": 0}}), READ, _search),
    "set_day_summary": ("Set the opening sentences of one day, across all teams (one to three sentences); empty text removes them",
                        _schema({"day": _s("YYYY-MM-DD"), "text": _s("The sentences", maxLength=LIMITS["summary"])}, ["day", "text"]), CHANGE,
                        lambda s, a: s.set_summary(a["day"], a["text"])),
    "add_team": ("Add a team that is really new; check list_teams first", _schema({"name": TEAM}, ["name"]), ADD, lambda s, a: s.add_team(a["name"])),
    "rename_team": ("Rename a team everywhere; the former name keeps working when submitting", _schema({"team": TEAM, "new_name": TEAM}, ["team", "new_name"]), CHANGE,
                    lambda s, a: s.rename_team(a["team"], a["new_name"])),
}


def tools(kinds):
    """The tool list with the kinds of this installation filled in."""
    shown = {"type": "string", "enum": list(kinds), "description": "Kind of change: " + ", ".join(f"{key} = {kind['label']}" for key, kind in kinds.items())}

    def fill(schema):
        if isinstance(schema, list):
            return [fill(item) for item in schema]
        if not isinstance(schema, dict):
            return schema
        return {name: shown if value is FIELDS["kind"] else fill(value) for name, value in schema.items()}

    return [{"name": name, "description": text, "inputSchema": fill(schema), "annotations": {**hints, "openWorldHint": False}}
            for name, (text, schema, hints, _) in TOOLS.items()]


def _check(schema, args):
    if not isinstance(args, dict):
        raise Invalid("arguments must be an object")
    unknown = [name for name in args if name not in schema["properties"]]
    if unknown:
        raise Invalid(f"unknown field: {', '.join(map(str, unknown))}. Known: {', '.join(schema['properties']) or 'none'}")
    missing = [name for name in schema["required"] if args.get(name) is None or name == "text" and "kind" in schema["required"] and not str(args[name]).strip()]
    if missing:
        raise Invalid(f"missing: {', '.join(missing)}")


def _call(params):
    name, args = params.get("name"), params.get("arguments")
    if not isinstance(name, str) or name not in TOOLS:
        raise KeyError(name)
    _, schema, _, run = TOOLS[name]
    try:
        args = {} if args is None else args
        _check(schema, args)
        result = run(current_app.extensions["store"], args)
    except Invalid as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    log.info("tool %s ok", name)
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result, "isError": False}


def _answer(message):
    """The JSON-RPC answer, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "method" not in message and ("result" in message or "error" in message):
        return None  # an answer to a request this server never sends
    if not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None  # a notification
    if isinstance(message["id"], bool) or not isinstance(message["id"], (str, int)):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request: id must be a string or a whole number"}}
    method, params, out = message["method"], message.get("params"), {"jsonrpc": "2.0", "id": message["id"]}
    params = params if isinstance(params, dict) else {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        out["result"] = {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                         "serverInfo": {"name": "patchnotes", "title": current_app.config["APP_NAME"], "version": current_app.config["VERSION"]},
                         "instructions": (INSTRUCTIONS + " " + current_app.config["WRITING_RULES"]).strip()}
    elif method == "ping":
        out["result"] = {}
    elif method == "tools/list":
        out["result"] = {"tools": tools(current_app.config["KINDS"])}
    elif method == "tools/call":
        try:
            out["result"] = _call(params)
        except KeyError as error:
            out["error"] = {"code": -32602, "message": f"Unknown tool: {error.args[0]}"}
        except Exception:
            log.exception("tool failed")
            out["error"] = {"code": -32603, "message": "Internal error, nothing was stored"}
    else:
        out["error"] = {"code": -32601, "message": f"Method not found: {method}"}
    return out


@bp.route("/mcp", methods=["GET", "POST", "DELETE"])
def mcp():
    key = current_app.config["API_KEY"]
    if not key:
        return jsonify(error="The MCP endpoint is off: no API_KEY is set"), 404
    given = request.headers.get("Authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {key}".encode()):
        return jsonify(error="Missing or wrong key"), 401, {"WWW-Authenticate": "Bearer"}
    if request.method != "POST":  # no sessions and no server-sent events
        return Response(status=405, headers={"Allow": "POST"})
    try:
        message = json.loads(request.get_data())
        json.dumps(message, ensure_ascii=False).encode()  # half characters cannot be answered or stored
    except (ValueError, RecursionError):
        return jsonify(jsonrpc="2.0", id=None, error={"code": -32700, "message": "Parse error"}), 400
    if isinstance(message, list):  # batches, allowed up to protocol version 2025-03-26
        if not 1 <= len(message) <= MAX_BATCH:
            return jsonify(jsonrpc="2.0", id=None, error={"code": -32600, "message": f"A batch holds 1 to {MAX_BATCH} messages"}), 400
        answers = [answer for answer in map(_answer, message) if answer]
        return jsonify(answers) if answers else Response(status=202)
    answer = _answer(message)
    return jsonify(answer) if answer else Response(status=202)
