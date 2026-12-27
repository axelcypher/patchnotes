import json
from datetime import date
from zoneinfo import ZoneInfo

import pytest

from patchnotes import create_app
from patchnotes.config import links
from patchnotes.sites.reallife import places
from patchnotes.sites.reallife.dates import parse
from patchnotes.sites.reallife.store import Store

KEY, ZONE = "k" * 40, ZoneInfo("Europe/Berlin")
SOURCE = {"url": "https://example.org/a", "herausgeber": "Beispiel", "veroeffentlicht_am": "2026-05-04", "belegstelle": "Zitat"}


class Clock:
    day = date(2026, 5, 20)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(Store, "today", lambda self: clock.day)
    return clock


@pytest.fixture
def client(tmp_path, clock):
    app = create_app(SITE="reallife", DATABASE_PATH=tmp_path / "r.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", PUBLIC_URL="https://news.example.org",
                     CLIENT_HEADER="X-Client", REVIEW_CLIENTS=frozenset({"checker"}))
    client = app.test_client()
    call(client, "create_category", name="Natur", farbton=120, symbol="blatt")
    return client


def call(client, name, /, who="editor", **args):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    result = client.post("/mcp", json=body, headers={"Authorization": f"Bearer {KEY}", "X-Client": who}).json["result"]
    return result["content"][0]["text"] if result["isError"] else result["structuredContent"]


def step(datum="2026-05-04", stand="passiert", text="Etwas geschieht", **more):
    return {"datum": datum, "stand": stand, "text": text, **({"quellen": [SOURCE]} if stand == "passiert" else {}), **more}


count = iter(range(10**6))


def story(**more):
    return {"client_request_id": f"request-{next(count):06}", "titel": "Ein See taucht wieder auf", "kurzname": "See", "art": "neu", "kategorie": "Natur", "text": "Der See ist zurück.",
            "ort": "Frankfurt", "schritte": [step()], "status": "online", **more}


def page(client, **args):
    return client.get("/api/patch", query_string=args).json


def test_a_story_goes_online(client):
    new = call(client, "submit_entry", **story())
    assert new["ergebnis"] == "angelegt" and new["revision"] == 1 and new["status"] == "online" and new["url"].endswith("?eintrag=1")
    assert "Deutschland" in new["ort_gefunden"] and new["hinweise"] == []
    shown = page(client)
    assert shown["monat"] == "2026.05" and shown["eintraege"][0]["titel"] == "Ein See taucht wieder auf"
    assert "belegstelle" not in json.dumps(shown) and "Zitat" not in json.dumps(shown)


def test_a_repeated_request_changes_nothing(client):
    data = story()
    first, again = call(client, "submit_entry", **data), call(client, "submit_entry", **data)
    assert again == {**first, "wiederholt": True}
    assert call(client, "submit_entry", **{**data, "titel": "Anders"}).startswith("doppelt:")
    event = {"story_id": 1, "revision": 1, "client_request_id": "event-0001", **step("2026-05-10")}
    first, again = call(client, "add_event", **event), call(client, "add_event", **event)
    assert first["schritt_id"] == again["schritt_id"] == 2 and again["wiederholt"] and call(client, "get_entry", story_id=1)["revision"] == 2


@pytest.mark.parametrize("bad", [
    {"art": "x"}, {"kategorie": "Nichts"}, {"ort": "Nirgendwoheim"}, {"ort": None}, {"alt": "1"}, {"schritte": []}, {"schritte": [step(quellen=[])]}, {"schritte": [step("2026-06-01")]},
    {"schritte": [step("demnächst", "geplant")]}, {"titel": "x" * 91}, {"lat": 5}, {"lat": 95, "lon": 5}, {"status": "pruefung"}, {"status": "x"}, {"pruefgrund": "x"}, {"client_request_id": "kurz"},
    {"schritte": [step(quellen=[{"url": "javascript:x", "herausgeber": "x"}])]}, {"hervorheben": "ja"}, {"skala_ende": "5"}, {"schritte": [step(schritt_id=7)]}, {"extra": 1}, {"text": KEY}])
def test_unusable_stories(client, bad):
    assert isinstance(call(client, "submit_entry", **story(**bad)), str)
    assert call(client, "search_entries")["gesamt"] == 0


def test_a_batch_reports_every_item(client):
    done = call(client, "submit_entries", eintraege=[story(), story(ort="Nirgendwoheim"), story(titel="Zweiter")])["eintraege"]
    assert [item["ergebnis"] for item in done] == ["angelegt", "fehler", "angelegt"] and done[1]["fehler"]["code"] == "ungueltig" and done[2]["story_id"] == 2


def test_an_outdated_revision_is_refused(client):
    call(client, "submit_entry", **story())
    assert call(client, "update_entry", story_id=1, revision=1, text="Neu.")["revision"] == 2
    for name, args in (("update_entry", {"text": "x"}), ("withdraw_entry", {"grund": "x"}), ("add_event", {"client_request_id": "event-0002", **step()})):
        assert call(client, name, story_id=1, revision=1, **args).startswith("revision_veraltet:")
    assert call(client, "update_entry", story_id=1, revision=2, text="Neu.")["ergebnis"] == "unveraendert"
    assert call(client, "get_entry", story_id=1, revision=1)["text"] == "Der See ist zurück."
    assert call(client, "get_entry", story_id=1)["historie"][1]["geaendert"] == ["text"]
    assert call(client, "update_entry", story_id=9, revision=1, text="x").startswith("nicht_gefunden:")


def test_delicate_stories_are_reviewed_again_after_every_change(client):
    call(client, "submit_entry", **story(status="pruefung", pruefgrund="Zahlen"))
    assert page(client)["eintraege"] == []
    assert call(client, "decide_review", story_id=1, revision=1, ergebnis="freigegeben").startswith("gesperrt:")
    assert call(client, "decide_review", who="checker", story_id=1, revision=1, ergebnis="freigegeben")["online_revision"] == 1
    changed = call(client, "update_entry", story_id=1, revision=1, text="Andere Zahl.", status="online")
    assert (changed["status"], changed["online_revision"]) == ("pruefung", 1) and changed["hinweise"]
    assert page(client)["eintraege"][0]["text"] == "Der See ist zurück."
    waiting = call(client, "get_reviews")["pruefungen"]
    assert [(item["revision"], item["stand"], item["pruefgrund"]) for item in waiting] == [(2, "offen", "Zahlen")]
    assert call(client, "ack_review", review_id=waiting[0]["review_id"]).startswith("gesperrt:")
    assert isinstance(call(client, "decide_review", who="checker", story_id=1, revision=2, ergebnis="rueckfrage"), str)
    call(client, "decide_review", who="checker", story_id=1, revision=2, ergebnis="rueckfrage", hinweis="Welche Quelle?")
    assert call(client, "get_reviews")["pruefungen"][0]["hinweis"] == "Welche Quelle?"
    assert call(client, "update_entry", story_id=1, revision=2, text="Belegte Zahl.")["status"] == "pruefung"
    assert [item["revision"] for item in call(client, "get_reviews")["pruefungen"]] == [3]
    call(client, "decide_review", who="checker", story_id=1, revision=3, ergebnis="freigegeben")
    assert page(client)["eintraege"][0]["text"] == "Belegte Zahl."
    approved = call(client, "get_reviews")["pruefungen"][0]
    assert approved["stand"] == "freigegeben" and call(client, "ack_review", review_id=approved["review_id"])["ergebnis"] == "erledigt"
    assert call(client, "get_reviews")["gesamt"] == 0


def test_looks_need_no_review(client):
    call(client, "submit_entry", **story(status="pruefung", pruefgrund="Zahlen"))
    call(client, "decide_review", who="checker", story_id=1, revision=1, ergebnis="freigegeben")
    assert call(client, "update_entry", story_id=1, revision=1, hervorheben=True)["status"] == "online"


def test_a_month_keeps_its_version(client, clock):
    call(client, "submit_entry", **story())
    clock.day = date(2026, 6, 3)
    assert page(client)["monat"] == "2026.05"  # June is still empty
    call(client, "add_event", story_id=1, revision=1, client_request_id="event-0003", **step("2026-06-02", text="Der See geht wieder"))
    assert page(client)["monat"] == "2026.06" and len(page(client)["eintraege"][0]["schritte"]) == 2
    assert len(page(client, monat="2026.05")["eintraege"][0]["schritte"]) == 1
    assert page(client, eintrag=1)["monat"] == "2026.06"
    call(client, "withdraw_entry", story_id=1, revision=2, grund="Irrtum")
    assert page(client, monat="2026.05")["eintraege"] == [] and call(client, "search_entries")["gesamt"] == 0
    assert call(client, "get_entry", story_id=1)["status"] == "zurueckgezogen"


def test_a_corrected_date_leaves_the_wrong_month(client, clock):
    clock.day = date(2026, 6, 3)
    call(client, "submit_entry", **story(schritte=[step("2026-06-01")]))
    call(client, "update_entry", story_id=1, revision=1, schritte=[step("2026-05-31", schritt_id=1)])
    assert page(client, monat="2026.06")["eintraege"] == [] and len(page(client, monat="2026.05")["eintraege"]) == 1


def test_planned_stories_stand_only_under_next_updates(client):
    call(client, "submit_entry", **story(schritte=[step("Herbst 2026", "geplant")]))
    shown = page(client)
    assert shown["eintraege"] == [] and shown["monate"] == [] and shown["naechste"][0]["datum"] == "Herbst 2026" and shown["naechste"][0]["monat"] is None


def test_due_moved_and_cancelled(client, clock):
    call(client, "submit_entry", **story(schritte=[step(), step("2026-05-25", "geplant", "Wahl"), step("Juni 2026", "geplant", "Bericht")]))
    assert call(client, "get_due_events")["gesamt"] == 0
    assert call(client, "get_due_events", tage_voraus=5)["schritte"][0]["grund"] == "termin_kommt"
    clock.day = date(2026, 6, 1)
    assert [(item["schritt_id"], item["grund"]) for item in call(client, "get_due_events")["schritte"]] == [(2, "termin_erreicht"), (3, "zeitraum_laeuft")]
    assert call(client, "get_entry", story_id=1)["schritte"][1]["stand"] == "geplant"
    call(client, "set_recheck", story_id=1, schritt_id=3, erneut_pruefen_am="2026-06-20")
    assert call(client, "get_due_events")["gesamt"] == 1 and call(client, "get_entry", story_id=1)["revision"] == 1
    news = step("2026-05-30", text="Wahl verschoben")
    assert isinstance(call(client, "add_event", story_id=1, revision=1, client_request_id="event-0004", schritt_id=2, bezug="verschoben", **news), str)
    call(client, "add_event", story_id=1, revision=1, client_request_id="event-0005", schritt_id=2, bezug="verschoben", neues_datum="2026-07-01", **news)
    moved = next(item for item in call(client, "get_entry", story_id=1)["schritte"] if item["schritt_id"] == 2)
    assert (moved["datum"], moved["stand"], moved["fruehere_termine"]) == ("2026-07-01", "geplant", ["2026-05-25"])
    call(client, "add_event", story_id=1, revision=2, client_request_id="event-0006", schritt_id=2, bezug="abgesagt", **step("2026-05-31", text="Wahl fällt aus"))
    clock.day = date(2026, 7, 5)
    assert [(item["schritt_id"], item["grund"]) for item in call(client, "get_due_events")["schritte"]] == [(3, "zeitraum_vorbei")]
    call(client, "add_event", story_id=1, revision=3, client_request_id="event-0007", schritt_id=3, bezug="eingetreten", **step("2026-07-02", text="Bericht da"))
    assert call(client, "get_due_events")["gesamt"] == 0 and page(client)["naechste"] == []


def test_similar_and_search(client):
    call(client, "submit_entries", eintraege=[story(), story(titel="Vulkan ruht", kurzname="Vulkan", text="Ruhe am Berg.", ort="Island", schritte=[step(quellen=[{**SOURCE, "url": "https://example.org/b?x=1"}])])])
    assert call(client, "find_similar", thema="Seen", quellen=["http://www.example.org/b"])["treffer"][0]["story_id"] == 2
    assert call(client, "find_similar", thema="Der Vulkan auf Island")["treffer"][0]["story_id"] == 2
    assert call(client, "find_similar", thema="Zinsen steigen")["gesamt"] == 0
    assert call(client, "search_entries", text="VULKÁN island")["gesamt"] == 1
    assert call(client, "search_entries", von="2026-05-05")["gesamt"] == 0 and call(client, "search_entries", kategorie="natur", status="online", limit=1)["gesamt"] == 2


def test_categories_are_free(client):
    assert call(client, "create_category", name="natur", farbton=1, symbol="blatt")["ergebnis"] == "schon vorhanden"
    assert isinstance(call(client, "create_category", name="Sport", farbton=360, symbol="ball"), str)
    call(client, "create_category", name="Sport", farbton=20, symbol="ball")
    call(client, "submit_entry", **story())
    assert [item["name"] for item in page(client)["kategorien"].values()] == ["Natur"]
    assert call(client, "update_category", name="Natur", neuer_name="sport").startswith("doppelt:")
    call(client, "update_category", name="Natur", neuer_name="Umwelt", farbton=100)
    assert call(client, "get_entry", story_id=1)["kategorie"] == "Umwelt"
    assert call(client, "update_category", name="Umwelt", rang=1)["rang"] == 1
    assert call(client, "update_category", name="Umwelt", farbton=90)["rang"] == 1 and [item["rang"] for item in page(client)["kategorien"].values()] == [1]
    assert call(client, "update_category", name="Umwelt", rang=None)["rang"] is None
    assert "rang" in call(client, "update_category", name="Umwelt", rang=0)
    assert call(client, "update_category", name="Umwelt", rang="7")["rang"] == 7 and "rang" in call(client, "update_category", name="Umwelt", rang="viel")


def test_places(client):
    assert places.find("Paris, USA")["lon"] < -80 and places.find("Paris")["lon"] > 0 and places.find("São Paulo") and places.find("Kiew")
    assert places.find("Gaza")["lon"] > 34 and "Hormus" in places.find("Hormus")["name"] and places.find("Kyjiw") and places.find("Kap Canaveral")
    call(client, "submit_entry", **story(ort="Weltweit"))
    call(client, "submit_entry", **story(titel="Sonde", ort="Jupiter", lage="all"))
    call(client, "submit_entry", **story(titel="Hütte", ort="Nirgendwoheim", lat=47.1, lon=11.2, zweiter_ort="Berlin"))
    shown = {item["titel"]: item for item in page(client)["eintraege"]}
    assert shown["Ein See taucht wieder auf"]["lage"] == "weltweit" and shown["Sonde"]["lat"] is None and shown["Hütte"]["lat"] == 47.1 and shown["Hütte"]["zweiter_lat"]
    moved = call(client, "update_entry", story_id=3, revision=1, ort="Wien", lat=None, lon=None)
    assert "Österreich" in moved["ort_gefunden"]


@pytest.mark.parametrize("value, first, last", [
    ("2026-05-04", "2026-05-04", "2026-05-04"), ("Mai 2027", "2027-05-01", "2027-05-31"), ("ende februar 2028", "2028-02-21", "2028-02-29"), ("Winter 2027", "2027-12-01", "2028-02-29"),
    ("1. Quartal 2027", "2027-01-01", "2027-03-31"), ("Anfang 2027", "2027-01-01", "2027-03-31"), ("Ende 2027", "2027-10-01", "2027-12-31"), ("2027", "2027-01-01", "2027-12-31")])
def test_dates(value, first, last):
    assert (parse(value)["von"], parse(value)["bis"]) == (first, last)


def test_patch_sentence(client):
    call(client, "submit_entry", **story())
    call(client, "update_patch", monat="2026.05", satz="Ein See ist zurück.")
    call(client, "update_patch", monat="2026-03", satz="Ruhig.")
    shown = page(client)
    assert shown["satz"] == "Ein See ist zurück." and [item["monat"] for item in shown["monate"]] == ["2026.05", "2026.03"]
    assert isinstance(call(client, "update_patch", monat="2026.06", satz="x"), str) and client.get("/api/patch?monat=x").status_code == 400


def test_seed_runs_once(tmp_path, clock):
    seed = tmp_path / "seed.json"
    entry = {key: value for key, value in story(geprueft=True).items() if key not in ("status", "client_request_id")}
    seed.write_text(json.dumps({"name": "a", "kategorien": [{"name": "Natur", "farbton": 1, "symbol": "blatt"}], "eintraege": [entry], "patches": [{"monat": "2026.04", "satz": "Ruhig."}]}))
    store = Store(tmp_path / "s.db", ZONE)
    assert store.seed(seed) == 1 and store.seed(seed) == 0
    assert store.update(1, 1, {"text": "Neu."})["status"] == "pruefung"


def test_page_and_health(client):
    shown = client.get("/")
    assert "<title>RealLife</title>" in shown.text and client.get("/health").json["status"] == "ok"


def test_a_batch_survives_strange_types(client):
    answer = call(client, "submit_entries", eintraege=[story(), story(titel="B", art=["neu"]), story(titel="C", schritte=[step(schritt_id=[1])]), story(titel="D")])["eintraege"]
    assert [item["ergebnis"] for item in answer] == ["angelegt", "fehler", "fehler", "angelegt"]


def test_a_new_date_ends_the_recheck(client, clock):
    call(client, "submit_entry", **story(schritte=[step(), step("2026-06-01", "geplant")]))
    call(client, "set_recheck", story_id=1, schritt_id=2, erneut_pruefen_am="2026-07-01")
    call(client, "update_entry", story_id=1, revision=1, schritte=[step(schritt_id=1), step("2026-05-25", "geplant", schritt_id=2)])
    clock.day = date(2026, 5, 27)
    assert call(client, "get_due_events")["gesamt"] == 1


def test_a_planned_story_stays_until_it_is_resolved(client, clock):
    call(client, "submit_entry", **story(schritte=[step("2026-05-25", "geplant")]))
    clock.day = date(2026, 5, 27)
    assert [item["id"] for item in page(client)["naechste"]] == [1]


def test_a_corrected_date_leaves_the_wrong_month(client):
    call(client, "submit_entry", **story(schritte=[step("2026-04-30")]))
    call(client, "update_entry", story_id=1, revision=1, schritte=[step("2026-05-01", schritt_id=1)])
    assert [item["monat"] for item in page(client)["monate"]] == ["2026.05"]


def test_own_coordinates_survive_the_same_place(client):
    call(client, "submit_entry", **story(ort="Nirgendort", lat=10, lon=20))
    call(client, "update_entry", story_id=1, revision=1, ort="Nirgendort", titel="Neuer Titel")
    entry = page(client)["eintraege"][0]
    assert (entry["titel"], entry["lat"], entry["lon"]) == ("Neuer Titel", 10, 20)


def test_page_arguments(client):
    assert client.get("/api/patch?eintrag=99999999999999999999").status_code == 400


def test_a_file_belongs_to_one_site(client, tmp_path):
    with pytest.raises(RuntimeError, match="another site"):
        create_app(SITE="personal", DATABASE_PATH=tmp_path / "r.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="")
    with pytest.raises(RuntimeError, match="another site"):
        create_app(SITE="team", DATABASE_PATH=tmp_path / "r.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="")


def test_the_bar_above_all_sites(tmp_path):
    links_ = links("team:Coop:https://a.example, reallife:Multiplayer:https://b.example:8443/x")
    for site in ("team", "reallife"):
        app = create_app(SITE=site, DATABASE_PATH=tmp_path / f"{site}.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", SITE_LINKS=links_)
        page = app.test_client().get("/").text
        assert page.count('id="theme"') == 1 and page.count("aria-current") == 1 and "https://b.example:8443/x" in page
    assert "Coop" not in create_app(SITE="team", DATABASE_PATH=tmp_path / "t.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="").test_client().get("/").text
    for wrong in ("team", "team:Coop:javascript:alert(1)", "other:X:https://a.example"):
        with pytest.raises(RuntimeError):
            links(wrong)
