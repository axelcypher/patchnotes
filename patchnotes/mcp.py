"""MCP endpoint (streamable HTTP, stateless, plain JSON answers): the only way for agents to write.

This is the protocol; the tools come from the site. A tool is (description, input schema, hints, run) with
run(store, arguments). Every call needs `Authorization: Bearer <API_KEY>`. Without a configured key the endpoint
does not exist.
"""
import hmac
import json
import logging

from flask import Blueprint, Response, current_app, jsonify, request

from .db import Invalid, number

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BATCH = 50
READ = {"readOnlyHint": True}
ADD = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}
CHANGE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}
PAGING = {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}, "offset": {"type": "integer", "minimum": 0, "default": 0}}
log = logging.getLogger(__name__)
bp = Blueprint("mcp", __name__)


def text(description, **more):
    return {"type": "string", "description": description, **more}


def schema(properties=None, required=()):
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}


def client():
    """The caller as a gateway in front names it, if a header for that is configured."""
    header = current_app.config["CLIENT_HEADER"]
    return request.headers.get(header, "") if header else ""


def page_of(items, args, name):
    """One page of a list: {"gesamt", name: [...]}. The schema side is PAGING."""
    limit, offset = number("limit", args.get("limit", 50), 1, 200), number("offset", args.get("offset", 0), 0)
    return {"gesamt": len(items), name: items[offset:offset + limit]}


def each(items, run):
    """Runs every item on its own and reports per item: a mistake in one does not hold up the others."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_BATCH:
        raise Invalid(f"give a list of 1 to {MAX_BATCH}")
    done = []
    for place, item in enumerate(items, 1):
        try:
            done.append({"nummer": place, **run(item)})
        except Invalid as error:
            done.append({"nummer": place, "ergebnis": "fehler", "fehler": {"code": error.code, "text": str(error)}})
        except Exception as error:
            _log_failure("batch item", error)
            done.append({"nummer": place, "ergebnis": "fehler", "fehler": {"code": "intern", "text": "Internal error, this one was not stored"}})
    return done


def _log_failure(what, error):
    """A private site keeps contents out of the log; a traceback can carry them."""
    if current_app.extensions["site"].private:
        log.error("%s failed: %s", what, type(error).__name__)
    else:
        log.exception("%s failed", what)


def _tools():
    return current_app.extensions["tools"]


def check(expected, args):
    if not isinstance(args, dict):
        raise Invalid("arguments must be an object")
    unknown = [name for name in args if name not in expected["properties"]]
    if unknown:
        names = "" if current_app.extensions["site"].private else f": {', '.join(map(str, unknown))}"  # could be contents in the wrong place
        raise Invalid(f"unknown field{names}. Known: {', '.join(expected['properties']) or 'none'}")
    missing = [name for name in expected["required"] if args.get(name) is None]
    if missing:
        raise Invalid(f"missing: {', '.join(missing)}")


def _call(params):
    name, args = params.get("name"), params.get("arguments")
    if not isinstance(name, str) or name not in _tools():
        raise KeyError(name)
    _, expected, _, run = _tools()[name]
    try:
        args = {} if args is None else args
        check(expected, args)
        result = run(current_app.extensions["store"], args)
    except Invalid as error:
        shown = f"{error.code}: {error}" if current_app.extensions["site"].error_codes else str(error)
        return {"content": [{"type": "text", "text": shown}], "isError": True}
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
        site = current_app.extensions["site"]
        asked = params.get("protocolVersion")
        out["result"] = {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                         "serverInfo": {"name": site.server_name, "title": current_app.config["APP_NAME"], "version": current_app.config["VERSION"]},
                         "instructions": (site.instructions + " " + current_app.config["WRITING_RULES"]).strip()}
    elif method == "ping":
        out["result"] = {}
    elif method == "tools/list":
        out["result"] = {"tools": [{"name": name, "description": about, "inputSchema": expected, "annotations": {**hints, "openWorldHint": False}}
                                   for name, (about, expected, hints, _) in _tools().items()]}
    elif method == "tools/call":
        try:
            out["result"] = _call(params)
        except KeyError as error:
            out["error"] = {"code": -32602, "message": f"Unknown tool: {error.args[0]}"}
        except Exception as error:
            _log_failure(f"tool {params['name']}", error)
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
