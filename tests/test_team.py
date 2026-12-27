import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from patchnotes import create_app
from patchnotes.sites.team.config import DEFAULT_KINDS, parse_kinds
from patchnotes.sites.team.store import Invalid, Store

KEY = "k" * 40
KINDS = parse_kinds(DEFAULT_KINDS)
ZONE = ZoneInfo("Europe/Berlin")


@pytest.fixture
def client(tmp_path):
    app = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", PUBLIC_URL="https://notes.example.org")
    client = app.test_client()
    call(client, "add_team", name="Garten")
    call(client, "add_team", name="Küche")
    return client


def rpc(client, method, params=None, key=KEY, **more):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}, **more}, headers={"Authorization": f"Bearer {key}"})


def call(client, name, /, **args):
    result = rpc(client, "tools/call", {"name": name, "arguments": args}).json["result"]
    return result["content"][0]["text"] if result["isError"] else result["structuredContent"]


def entry(**more):
    return {"team": "Garten", "kind": "neu", "title": "Beet angelegt", "text": "Drei Reihen.", **more}


def test_key_is_needed(client):
    assert rpc(client, "ping", key="wrong").status_code == 401
    assert client.post("/mcp", json={}).status_code == 401
    assert client.post("/mcp", json={}, headers={"Authorization": "Bearer schlüssel"}).status_code == 401
    assert client.get("/mcp", headers={"Authorization": f"Bearer {KEY}"}).status_code == 405


def test_without_key_the_endpoint_is_off(tmp_path):
    client = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY="").test_client()
    assert client.post("/mcp", json={}, headers={"Authorization": "Bearer "}).status_code == 404
    assert client.get("/health").json["status"] == "ok"


def test_short_key_stops_the_start(monkeypatch):
    monkeypatch.setenv("API_KEY", "short")
    with pytest.raises(RuntimeError):
        create_app()


def test_protocol(client):
    result = rpc(client, "initialize", {"protocolVersion": "2025-06-18"}).json["result"]
    assert result["protocolVersion"] == "2025-06-18"
    tools = rpc(client, "tools/list").json["result"]["tools"]
    assert {"submit_entry", "update_entry", "withdraw_entry", "search_entries"} <= {tool["name"] for tool in tools}
    assert rpc(client, "nope").json["error"]["code"] == -32601
    assert rpc(client, "tools/call", {"name": "nope"}).json["error"]["code"] == -32602
    assert client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={"Authorization": f"Bearer {KEY}"}).status_code == 202
    assert client.post("/mcp", data="{", headers={"Authorization": f"Bearer {KEY}"}).status_code == 400


def test_submit_with_time_and_only_day(client):
    new = call(client, "submit_entry", **entry(agent="Thread A", links=["https://github.com/o/beet/pull/3"]))
    assert new["status"] == "stored" and new["time"] and new["url"] == f"https://notes.example.org/?eintrag={new['id']}"
    assert new["links"] == [{"label": "beet #3", "url": "https://github.com/o/beet/pull/3"}]
    old = call(client, "submit_entry", **entry(day="2026-01-02"))
    assert old["day"] == "2026-01-02" and old["time"] is None


def test_time_is_local(client):
    # 23:30 UTC is already the next day in Berlin
    new = call(client, "submit_entry", **entry(at="2026-01-02T23:30:00Z"))
    assert (new["day"], new["time"]) == ("2026-01-03", "00:30")
    new = call(client, "submit_entry", **entry(at="2026-07-02T08:00"))
    assert (new["day"], new["time"], new["at"]) == ("2026-07-02", "08:00", "2026-07-02T06:00:00Z")


def test_same_step_is_stored_once(client):
    first = call(client, "submit_entry", **entry())
    again = call(client, "submit_entry", **entry(title="beet  ANGELEGT"))
    assert again["id"] == first["id"] and again["status"].startswith("already")


@pytest.mark.parametrize("bad", [
    {"kind": "x"}, {"title": " "}, {"title": "x" * 141}, {"text": 5}, {"team": "Gartn"}, {"links": ["javascript:alert(1)"]},
    {"links": ["https://u:p@example.org/"]}, {"links": ["http://[x"]}, {"day": "2026-02-30"}, {"day": "2999-01-01"}, {"at": "morgen"}, {"at": "2999-01-01T10:00"},
    {"at": "2026-01-02T10:00", "day": "2026-01-03"}, {"text": "ghp_" + "a" * 36}, {"extra": 1}])
def test_unusable_entries(client, bad):
    assert isinstance(call(client, "submit_entry", **entry(**bad)), str)
    assert call(client, "search_entries")["total"] == 0


def test_unknown_team_names_the_known_ones(client):
    assert "Garten, Küche" in call(client, "submit_entry", **entry(team="Gartn"))


def test_batch_is_all_or_nothing(client):
    assert "entry 2" in call(client, "submit_entries", entries=[entry(), entry(kind="x")])
    assert call(client, "search_entries")["total"] == 0
    assert len(call(client, "submit_entries", entries=[entry(), entry(title="Zaun")])["entries"]) == 2


def test_only_the_own_team_changes(client):
    new = call(client, "submit_entry", **entry(day="2026-01-02"))
    assert "another team" in call(client, "update_entry", id=new["id"], team="Küche", title="x")
    changed = call(client, "update_entry", id=new["id"], team="garten", title="Zwei Beete")
    assert changed["title"] == "Zwei Beete" and changed["text"] == "Drei Reihen." and changed["corrected"] and changed["day"] == "2026-01-02"
    assert "nothing to change" in call(client, "update_entry", id=new["id"], team="Garten")
    assert "another team" in call(client, "withdraw_entry", id=new["id"], team="Küche", reason="x")
    assert call(client, "withdraw_entry", id=new["id"], team="Garten", reason="Irrtum")["withdrawn"]
    assert call(client, "search_entries")["total"] == 0
    assert client.get(f"/api/entries/{new['id']}").status_code == 404
    assert "withdrawn" in call(client, "update_entry", id=new["id"], team="Garten", title="x")
    assert call(client, "submit_entry", **entry(title="Zwei Beete", day="2026-01-02"))["status"] == "stored"


def test_update_keeps_the_former_state(client):
    new = call(client, "submit_entry", **entry())
    call(client, "update_entry", id=new["id"], team="Garten", text="Vier Reihen.")
    with client.application.extensions["store"]._open() as db:
        assert json.loads(db.execute("SELECT state FROM revisions").fetchone()[0])["text"] == "Drei Reihen."


def test_update_moves_between_time_and_day(client):
    new = call(client, "submit_entry", **entry())
    moved = call(client, "update_entry", id=new["id"], team="Garten", day="2026-01-05")
    assert (moved["day"], moved["time"]) == ("2026-01-05", None)
    moved = call(client, "update_entry", id=new["id"], team="Garten", at="2026-01-06T10:00")
    assert (moved["day"], moved["time"]) == ("2026-01-06", "10:00")


def test_rename_keeps_the_former_name(client):
    call(client, "rename_team", team="Garten", new_name="Hof")
    assert call(client, "submit_entry", **entry())["team"] == "Hof"
    assert "already" in call(client, "rename_team", team="Küche", new_name="Garten")


def test_search(client):
    call(client, "submit_entries", entries=[entry(topic="Übergang", day="2026-01-02"), entry(title="Zaun", kind="behoben", day="2026-01-04"), entry(team="Küche", title="Herd", day="2026-01-03")])
    assert [e["title"] for e in call(client, "search_entries")["entries"]] == ["Zaun", "Herd", "Beet angelegt"]
    assert call(client, "search_entries", query="ÜBERGANG beet")["total"] == 1
    assert call(client, "search_entries", team="Garten", kind="behoben")["total"] == 1
    assert call(client, "search_entries", **{"from": "2026-01-03", "to": "2026-01-03"})["total"] == 1
    page = call(client, "search_entries", limit=1, offset=1)
    assert page["total"] == 3 and page["entries"][0]["title"] == "Herd"
    assert isinstance(call(client, "search_entries", limit=0), str)


def test_window(client):
    today = datetime.now(ZONE).date()
    call(client, "submit_entries", entries=[entry(), entry(day=(today - timedelta(days=14)).isoformat()), entry(day=(today - timedelta(days=15)).isoformat())])
    call(client, "set_day_summary", day=today.isoformat(), text="Ein guter Tag.")
    data = client.get("/api/window").json
    assert len(data["entries"]) == 2 and data["older"]["count"] == 1 and data["summaries"] == {today.isoformat(): "Ein guter Tag."}
    assert [team["entries"] for team in data["teams"]] == [3, 0]
    assert client.get("/api/window?end=2999-01-01").json["last"] == today.isoformat()
    for bad in ("end=x", "days=0", "days=99", "days=x", "end=0001-01-01"):
        assert client.get("/api/window?" + bad).status_code == 400


def test_reading_needs_no_key_and_writing_has_no_other_way(client):
    rules = {(rule.rule, method) for rule in client.application.url_map.iter_rules() for method in rule.methods if method in ("POST", "PUT", "PATCH", "DELETE")}
    assert {rule for rule, _ in rules} == {"/mcp"}


def test_seed_runs_once(tmp_path):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"name": "first", "teams": ["Garten"], "entries": [entry(day="2026-01-02"), entry(day="2026-01-03")]}), encoding="utf-8")
    store = Store(tmp_path / "t.db", ZONE, KINDS)
    assert store.seed(seed) == 2
    store.withdraw(1, "Garten", "falsch")
    assert store.seed(seed) == 0
    assert store.search()["total"] == 1


def test_broken_seed_leaves_nothing(tmp_path):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"name": "first", "teams": ["Garten"], "entries": [entry(), entry(kind="x")]}), encoding="utf-8")
    store = Store(tmp_path / "t.db", ZONE, KINDS)
    with pytest.raises(Invalid):
        store.seed(seed)
    assert store.teams() == []


def test_parallel_writers(tmp_path):
    store = Store(tmp_path / "t.db", timezone.utc, KINDS)
    store.add_team("Garten")
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: store.submit([entry(title=f"Schritt {n % 20}")]), range(60)))
    assert store.search()["total"] == 20


def test_page(client):
    page = client.get("/")
    assert "script-src 'self'" in page.headers["Content-Security-Policy"] and "<title>Patchnotes</title>" in page.text


def test_kinds_come_from_the_settings(tmp_path):
    client = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, KINDS=parse_kinds("bug:Fehler:check, idee:Idee")).test_client()
    tools = {tool["name"]: tool for tool in rpc(client, "tools/list").json["result"]["tools"]}
    assert tools["submit_entry"]["inputSchema"]["properties"]["kind"]["enum"] == ["bug", "idee"]
    assert tools["submit_entries"]["inputSchema"]["properties"]["entries"]["items"]["properties"]["kind"]["enum"] == ["bug", "idee"]
    call(client, "add_team", name="Garten")
    assert call(client, "submit_entry", **entry(kind="Fehler"))["kind"] == "bug"
    for bad in ("x", "a:A:nope", "a:A,a:B", ","):
        with pytest.raises(RuntimeError):
            parse_kinds(bad)


def post(client, data):
    return client.post("/mcp", data=data, headers={"Authorization": f"Bearer {KEY}"})


def test_batches_are_never_cut(client):
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert len(post(client, json.dumps([ping] * 50)).json) == 50
    assert post(client, json.dumps([ping] * 51)).json["error"]["code"] == -32600
    assert post(client, "[]").json["error"]["code"] == -32600
    assert post(client, '{"jsonrpc": "2.0", "id": 1}').json["error"]["code"] == -32600
    assert post(client, '{"jsonrpc": "2.0", "id": 1, "result": {}}').status_code == 202


def test_broken_input_is_answered(client):
    assert post(client, "[" * 200000).status_code == 400
    assert post(client, '{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "\\ud83d"}}').status_code == 400
    for at in ("0500-01-01T10:00", "0001-01-01T00:00", "9999-12-31T23:59-10:00"):
        assert "at " in call(client, "submit_entry", **entry(at=at))
    assert "day must" in call(client, "submit_entry", **entry(day="0001-01-01"))
    assert client.get("/api/search?q=%ED%A0%BD").status_code in (200, 400)


def test_the_own_key_is_never_stored(client):
    assert "key" in call(client, "submit_entry", **entry(text=f"Schlüssel {KEY}"))
    assert "key" in call(client, "set_day_summary", day="2026-01-02", text=KEY)


def test_line_breaks_are_kept(client):
    assert call(client, "submit_entry", **entry(text="eins\r\nzwei"))["text"] == "eins\nzwei"


def test_search_ignores_the_json_around_links(client):
    call(client, "submit_entry", **entry(links=[{"label": "Plan", "url": "https://example.org/beet"}]))
    assert call(client, "search_entries", query="label")["total"] == 0
    assert call(client, "search_entries", query="plan example.org")["total"] == 1
    assert "too many" in call(client, "search_entries", query="a " * 13)


def test_correcting_survives_changed_settings(tmp_path):
    first = Store(tmp_path / "t.db", ZONE, KINDS)
    first.add_team("Garten")
    first.submit([entry(at="2026-01-02T23:30:00Z")])
    later = Store(tmp_path / "t.db", timezone.utc, parse_kinds("bug:Fehler"))
    changed = later.update(1, "Garten", {"title": "Neuer Titel"})
    assert (changed["title"], changed["kind"], changed["day"]) == ("Neuer Titel", "neu", "2026-01-03")


def test_summaries_keep_the_former_text(client):
    for text in ("eins", "zwei", ""):
        call(client, "set_day_summary", day="2026-01-02", text=text)
    with client.application.extensions["store"]._open() as db:
        assert [row["text"] for row in db.execute("SELECT text FROM summary_revisions ORDER BY id")] == ["eins", "zwei"]


def test_seed_checks_fields_and_may_disappear(tmp_path, caplog):
    seed, store = tmp_path / "seed.json", Store(tmp_path / "t.db", ZONE, KINDS)
    with pytest.raises(FileNotFoundError):
        store.seed(seed)
    seed.write_text(json.dumps({"name": "a", "teams": ["Garten"], "entries": [entry(date="2026-01-02")]}))
    with pytest.raises(Invalid):
        store.seed(seed)
    seed.write_text(json.dumps({"name": "a", "teams": ["Garten"], "entries": [entry(day="2026-01-02"), entry(day="2026-01-02", text="anders")]}))
    assert store.seed(seed) == 1 and "entry 2 left out" in caplog.text
    seed.unlink()
    assert store.seed(seed) == 0


def test_null_changes_nothing_and_empty_text_clears(client):
    new = call(client, "submit_entry", **entry(topic="Hof"))
    changed = call(client, "update_entry", id=new["id"], team="Garten", title="T2", text=None, topic=None, links=None)
    assert (changed["title"], changed["text"], changed["topic"]) == ("T2", "Drei Reihen.", "Hof")
    assert call(client, "update_entry", id=new["id"], team="Garten", topic="")["topic"] == ""


def test_the_own_key_is_no_team_and_no_reason(client):
    new = call(client, "submit_entry", **entry())
    for name, args in (("add_team", {"name": KEY}), ("rename_team", {"team": "Garten", "new_name": KEY}), ("withdraw_entry", {"id": new["id"], "team": "Garten", "reason": KEY})):
        assert "key" in call(client, name, **args)


def test_composed_and_decomposed_letters_are_the_same_team(client):
    assert call(client, "add_team", name="Ku\u0308che")["added"] is False


def test_details(client):
    assert "missing: text" in call(client, "submit_entry", **entry(text=" "))
    assert client.get("/api/entries/99").status_code == 404
    assert post(client, '{"jsonrpc": "2.0", "id": NaN, "method": "ping"}').json["error"]["code"] == -32600
    assert post(client, "x" * (1024 * 1024 + 1)).json["error"]


def test_client_header_is_extra_information(tmp_path):
    app = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", CLIENT_HEADER="X-Client")
    client = app.test_client()
    call(client, "add_team", name="Garten")

    def submit(title, value):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "submit_entry", "arguments": entry(title=title)}}
        return client.post("/mcp", json=body, headers={"Authorization": f"Bearer {KEY}", "X-Client": value}).json["result"]["structuredContent"]

    assert submit("Eins", "helper")["client"] == "helper"
    assert submit("Zwei", "x" * 500)["client"] == ""
    assert submit("Drei", KEY)["client"] == ""
    assert client.get("/api/entries/1").json["agent"] == ""


def test_client_header_is_ignored_unless_configured(client):
    assert call(client, "submit_entry", **entry())["client"] == ""


def test_session_of_an_entry(client):
    new = call(client, "submit_entry", **entry(session=" cse_01Ab "))
    assert new["session"] == "session_01Ab"  # both spellings are one session
    assert call(client, "submit_entry", **entry(title="Ohne"))["session"] == ""
    assert call(client, "update_entry", id=new["id"], team="Garten", session="run-7")["session"] == "run-7"
    for wrong in ("zwei Wörter", "https://a.example/x", "x" * 121):
        assert "session" in call(client, "submit_entry", **entry(title="Falsch", session=wrong))


def test_older_databases_get_the_session_column(tmp_path):
    class Old(Store):
        SCHEMA = Store.SCHEMA[:1]
    path = tmp_path / "old.db"
    with Old(path, ZONE, KINDS).write() as db:
        db.execute("INSERT INTO teams(name, created_at) VALUES('Garten', '')")
        db.execute("INSERT INTO entries(team_id, kind, title, text, topic, agent, day, links, created_at) VALUES(1, 'neu', 'Alt', '', '', '', '2026-01-02', '[]', '')")
    assert Store(path, ZONE, KINDS).entry(1)["session"] == ""
