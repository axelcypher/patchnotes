import json
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

from patchnotes import create_app
from patchnotes.sites.team import config
from patchnotes.sites.team.usage import Source, Unavailable
from test_team import KEY, call, entry, rpc

ZONE = ZoneInfo("Europe/Berlin")
NOW = datetime.now(timezone.utc)
TODAY = NOW.astimezone(ZONE).date()
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


class Counter(ThreadingHTTPServer):
    """A small stand-in for the counting service: [(moment, session, cost, fields)]."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.used, self.asked, self.broken = [], [], ""

    def add(self, moment, session, cost, **fields):
        self.used.append((moment, {"session": session, "model": "large", "kind": "thread", "project": "Garten", "title": None, "routine": None, **fields}, cost))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url, server = urlsplit(self.path), self.server
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        server.asked.append((query, self.headers["Authorization"]))
        if server.broken:
            self.send_response(302 if server.broken == "redirect" else 200)
            self.send_header("Location", f"http://127.0.0.1:{server.server_port}/elsewhere")
            self.end_headers()
            self.wfile.write(b"<html>")
            return
        first, last = (datetime.fromisoformat(query[name]) for name in ("from", "to"))
        rows = defaultdict(float)
        for moment, fields, cost in server.used:
            if first <= moment < last and query.get("session", fields["session"]) == fields["session"]:
                local = moment.astimezone(ZONE)
                times = {"day": local.strftime("%Y-%m-%d"), "hour": local.strftime("%Y-%m-%dT%H:00")}
                rows[tuple((by, {**fields, **times}[by]) for by in query["by"].split(","))] += cost
        body = json.dumps({"rows": [{**dict(key), "requests": 1, **dict.fromkeys(TOKENS, 10), "cost_usd": cost} for key, cost in rows.items()]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def counter():
    server = Counter()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


@pytest.fixture
def client(tmp_path, counter):
    app = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", USAGE_URL=f"http://127.0.0.1:{counter.server_port}/api/",
                     USAGE_KEY="reader", USAGE_TEAMS={"kochen": "Küche"}, USAGE_WEEK_START=(1, 3))
    client = app.test_client()
    call(client, "add_team", name="Garten")
    call(client, "add_team", name="Küche")
    return client


def noon(days_ago=1, minute=0):
    day = TODAY - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, 12, minute, tzinfo=ZONE)


def submit(client, minute=0, days_ago=1, **more):
    more = {"title": f"Schritt {minute} {more.get('agent')}", **more}
    return call(client, "submit_entry", **entry(at=noon(days_ago, minute).isoformat(), **more))["id"]


def used(client, *ids):
    found = client.get("/api/usage/entries?ids=" + ",".join(map(str, ids))).json
    return [found[str(entry_id)] and found[str(entry_id)]["cost_usd"] for entry_id in ids]


def day(client, days_ago=1, **more):
    return client.get("/api/usage", query_string={"day": (TODAY - timedelta(days=days_ago)).isoformat(), **more}).json


def test_an_entry_stands_for_the_time_since_the_one_before(client, counter):
    counter.add(noon(3), "session_a", 1)  # also what came days before the first entry
    for minute, cost in ((5, 2), (15, 4), (25, 8)):
        counter.add(noon(minute=minute), "session_a", cost)
        counter.add(noon(minute=minute), "session_b", 100)
    first, second = submit(client, 10, session="cse_a"), submit(client, 20, session="session_a")
    assert used(client, first, second) == [3, 4]
    assert counter.asked[0][1] == "Bearer reader"
    assert call(client, "get_entry_usage", ids=[second])["entries"][0]["usage"]["requests"] == 1


def test_entries_of_the_same_moment_share_their_amount(client, counter):
    counter.add(noon(minute=5), "session_a", 2)
    one, two = submit(client, 10, session="session_a", title="Eins"), submit(client, 10, session="session_a", title="Zwei")
    found = client.get(f"/api/usage/entries?ids={one},{two}").json
    assert [found[str(entry_id)]["together"] for entry_id in (one, two)] == [2, 2]
    assert used(client, one, two) == [2, 2]


def test_entries_without_a_session_are_matched_by_name_only_when_it_is_clear(client, counter):
    counter.add(noon(minute=5), "session_a", 2, title="Beete planen")
    counter.add(noon(minute=5), "session_k", 3, title="Suppe", project="Kochen")
    for session in ("session_1", "session_2"):
        counter.add(noon(minute=5), session, 5, title="Doppelt")
    old = submit(client, 10, agent="beete  planen")
    assert used(client, old, submit(client, 11, agent="Doppelt"), submit(client, 12, agent="Suppe"), submit(client, 13), submit(client, 10, days_ago=2, agent="Beete planen")) \
        == [2, None, None, None, None]
    assert used(client, submit(client, 14, team="Küche", agent="Suppe")) == [3]
    counter.add(noon(minute=15), "session_a", 7, title="Beete planen")
    assert used(client, submit(client, 20, agent="Beete planen", session="session_a")) == [7]  # starts at the older entry without an id


def test_entries_without_a_time_or_counted_usage_have_none(client):
    only_day = call(client, "submit_entry", **entry(day="2026-01-02", session="session_a"))["id"]
    assert used(client, only_day, submit(client, session="session_x"), 999) == [None, None, None]


def test_the_parts_of_a_day_add_up(client, counter):
    counter.add(noon(minute=5), "session_a", 2, title="Beete planen")
    counter.add(noon(minute=25), "session_a", 1, title="Beete planen", model="small")
    for run in range(3):
        counter.add(noon(minute=run), f"session_r{run}", 1, kind="alarm", routine="Wache", project="Neu")
    counter.add(noon(minute=30), "session_k", 4, title="Suppe", project="Kochen")
    submit(client, 10, session="session_a")
    submit(client, 40, team="Küche", session="session_k")
    seen = day(client)
    assert seen["total"]["cost_usd"] == 10
    assert {name: part["cost_usd"] for name, part in seen["parts"].items()} == {"entries": 6, "after_last_entry": 1, "without_entry": 3}
    assert [(item["name"], item["entries"], item["after_last_entry_usd"]) for item in seen["threads"]] == [("Suppe", 1, 0), ("Beete planen", 1, 1)]
    assert [(item["name"], item["runs"], item["cost_usd"], item["team"], item["team_id"]) for item in seen["without_entry"]] == [("Wache", 3, 3, "Neu", None)]
    assert [(item["team"], item["share"]) for item in seen["teams"]] == [("Küche", .4), ("Garten", .3), ("Neu", .3)]
    assert sum(slot["cost_usd"] for slot in seen["slots"]) == 10 and len(seen["slots"]) in (23, 24, 25)
    small = day(client, model="small")
    assert small["total"]["cost_usd"] == 1 and small["parts"]["after_last_entry"]["cost_usd"] == 1 and len(small["models"]) == 2
    assert day(client, team="garten")["total"]["cost_usd"] == 3
    assert {name: value for name, value in day(client).items() if name != "team_order"} == call(client, "get_usage", day=(TODAY - timedelta(days=1)).isoformat())


def test_an_entry_of_a_later_day_still_counts_as_one(client, counter):
    counter.add(noon(2), "session_a", 2, title="Beete planen")
    submit(client, 10, session="session_a")
    seen = day(client, 2)
    assert not seen["without_entry"] and seen["parts"]["entries"]["cost_usd"] == 2


def test_the_week_starts_when_the_setting_says(client):
    usage = client.application.extensions["store"].usage
    first, end, unit = usage.period(week="2026-12-28")  # a Monday still belongs to the week before
    assert (first.isoformat(), end.isoformat(), unit) == ("2026-12-22T03:00:00+01:00", "2026-12-29T03:00:00+01:00", "day")
    first, end, _ = usage.period(week="2026-03-24")  # the clocks change inside it
    assert (first.isoformat(), end.isoformat()) == ("2026-03-24T03:00:00+01:00", "2026-03-31T03:00:00+02:00")
    assert len(usage._slots(first, end, "day")) == 8
    assert client.get("/api/usage").json["current"]
    assert client.get("/api/usage?week=2999-01-01").json["first"] == client.get("/api/usage").json["first"]
    assert client.get("/api/usage?week=x").status_code == 400
    assert client.get("/api/usage?day=2026-01-01&week=2026-01-01").status_code == 400
    assert client.get("/api/usage/entries?ids=x").status_code == 400
    assert client.get("/api/usage/entries?ids=" + ",".join(["1"] * 51)).status_code == 400


@pytest.mark.parametrize("broken", ["redirect", "no json"])
def test_a_broken_source_leaves_the_rest_alone(client, counter, broken):
    counter.broken = broken
    new = submit(client, session="session_a")
    assert client.get("/api/usage").status_code == 503
    assert client.get(f"/api/usage/entries?ids={new}").status_code == 503
    assert "cannot be read" in call(client, "get_usage")
    assert len(counter.asked) == 1  # not followed, and not asked again at once
    assert client.get("/").status_code == 200 and client.get("/verbrauch").status_code == 200


def test_the_cache_stays_small(counter):
    source = Source(f"http://127.0.0.1:{counter.server_port}/", "reader", size=5)
    for minute in range(9):
        source.summary("2026-01-01T00:00:00Z", f"2026-01-02T00:0{minute}:00Z", ("session",))
    assert len(source.cache) <= 5
    source.summary("2026-01-01T00:00:00Z", "2026-01-02T00:08:00Z", ("session",))
    assert len(counter.asked) == 9
    source.url = "http://127.0.0.1:1/"
    with pytest.raises(Unavailable):
        source.summary("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", ("session",))


def test_off_without_a_source(tmp_path):
    client = create_app(DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="").test_client()
    for address in ("/verbrauch", "/api/usage", "/api/usage/entries?ids=1"):
        assert client.get(address).status_code == 404
    assert "verbrauch" not in client.get("/").text
    assert "get_usage" not in {tool["name"] for tool in rpc(client, "tools/list").json["result"]["tools"]}


def test_settings(monkeypatch):
    assert config.load_usage()["USAGE_URL"] == ""
    monkeypatch.setenv("USAGE_URL", "https://usage.example/api/v1")
    with pytest.raises(RuntimeError):
        config.load_usage()
    monkeypatch.setenv("USAGE_KEY", "reader")
    monkeypatch.setenv("USAGE_TEAMS", "Web Apps=Apps, Haus = Zuhause")
    monkeypatch.setenv("USAGE_WEEK_START", "1 3")
    assert config.load_usage() == {"USAGE_URL": "https://usage.example/api/v1/", "USAGE_KEY": "reader", "USAGE_TEAMS": {"web apps": "Apps", "haus": "Zuhause"}, "USAGE_WEEK_START": (1, 3)}
    for name, wrong in (("USAGE_WEEK_START", "7 0"), ("USAGE_TEAMS", "Haus"), ("USAGE_URL", "usage.example")):
        with monkeypatch.context() as patch:
            patch.setenv(name, wrong)
            with pytest.raises(RuntimeError):
                config.load_usage()


def test_a_name_that_returns_belongs_to_the_run_of_that_day(client, counter):
    counter.add(noon(20), "session_old", 5, title="Bericht")
    counter.add(noon(minute=5), "session_new", 2, title="Bericht")
    new = submit(client, 10, agent="Bericht")
    assert used(client, new) == [2]
    assert [item["session"] for item in day(client)["threads"]] == ["session_new"]
    before = day(client, 20)
    assert not before["threads"] and before["parts"]["without_entry"]["cost_usd"] == 5


def test_an_unclear_entry_is_not_the_one_before(client, counter):
    for session in ("session_a", "session_b"):
        counter.add(noon(minute=5), session, 7, title="Wache")
    counter.add(noon(minute=15), "session_a", 2, title="Wache")
    submit(client, 10, agent="Wache")
    assert used(client, submit(client, 20, agent="Wache", session="session_a")) == [9]
    assert day(client)["parts"]["entries"]["cost_usd"] == 9


def test_an_entry_with_only_a_day_makes_its_session_one_with_entries(client, counter):
    counter.add(noon(minute=5), "session_a", 2)
    call(client, "submit_entry", **entry(day=(TODAY - timedelta(days=1)).isoformat(), session="session_a"))
    seen = day(client)
    assert seen["parts"]["without_entry"]["cost_usd"] == 0 and seen["threads"][0]["entries_in_period"] == 1


def test_entries_of_the_period_and_of_the_session(client, counter):
    counter.add(noon(2), "session_a", 2)
    submit(client, 1, days_ago=2, session="session_a", title="Eins")
    submit(client, 1, session="session_a", title="Zwei")
    thread = day(client, 2)["threads"][0]
    assert (thread["entries"], thread["entries_in_period"]) == (2, 1)
    submit(client, 2, title="Fremd")
    assert client.get("/api/search?thread=cse_a").json["total"] == call(client, "search_entries", session="session_a")["total"] == 2


def test_the_bars_add_up_in_another_time_zone(client, counter):
    client.application.extensions["store"].tz = ZoneInfo("Etc/GMT-12")
    for hour in range(48):
        counter.add(noon(2) + timedelta(hours=hour), "session_a", 1)
    seen = day(client, 1)
    assert sum(slot["cost_usd"] for slot in seen["slots"]) == seen["total"]["cost_usd"] == 24


def test_ids_as_text_and_the_key_in_a_text(client, counter):
    counter.add(noon(minute=5), "session_a", 2)
    new = submit(client, 10, session="session_a")
    assert call(client, "get_entry_usage", ids=[str(new)])["entries"][0]["usage"]["cost_usd"] == 2
    client.application.extensions["store"].usage_key = "reader-key-of-the-source"
    assert "key of this server" in call(client, "submit_entry", **entry(title="reader-key-of-the-source"))


def test_long_lists_are_cut_for_the_tool(client, counter):
    for run in range(5):
        counter.add(noon(minute=run), f"session_{run}", run + 1, title=f"Lauf {run}")
    seen = call(client, "get_usage", day=(TODAY - timedelta(days=1)).isoformat(), limit=2)
    assert len(seen["without_entry"]) == 2 and seen["without_entry_left_out"] == {"count": 3, "cost_usd": 6}


def test_many_old_entries_do_not_slow_it_down(client, counter):
    store = client.application.extensions["store"]
    with store.write() as db:
        db.executemany("INSERT INTO entries(team_id, kind, title, text, topic, agent, day, at, links, created_at) VALUES(1, 'neu', ?, '', '', ?, ?, ?, '[]', '')",
                       [(str(n), f"Name {n % 40}", noon(n % 9).date().isoformat(), noon(n % 9).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")) for n in range(5000)])
    start = datetime.now()
    client.get("/api/usage/entries?ids=" + ",".join(map(str, range(1, 51))))
    assert datetime.now() - start < timedelta(seconds=3)


def test_the_request_that_writes_the_entry_belongs_to_it(client, counter):
    counter.add(noon(minute=10) + timedelta(milliseconds=200), "session_a", 5)
    first = submit(client, 10, session="session_a")
    counter.add(noon(minute=10) + timedelta(seconds=1), "session_a", 1)
    assert used(client, first, submit(client, 11, session="session_a")) == [5, 1]
    assert day(client)["parts"]["after_last_entry"]["cost_usd"] == 0


def test_rows_without_a_session_are_refused(client, counter):
    counter.add(noon(minute=5), None, 1)
    assert client.get("/api/usage", query_string={"day": (TODAY - timedelta(days=1)).isoformat()}).status_code == 503


def test_only_a_few_evaluations_at_once(client):
    running = client.application.extensions["store"].usage.running
    while running.acquire(blocking=False):
        pass
    assert client.get("/api/usage").status_code == 503
