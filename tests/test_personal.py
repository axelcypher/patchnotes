"""The personal site. All data is invented."""
import json
import logging
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from patchnotes import create_app
from patchnotes.sites import personal
from patchnotes.sites.personal.store import Store

KEY, ZONE = "k" * 40, ZoneInfo("Europe/Berlin")


class Clock:
    def set(self, text):
        self.now = datetime.fromisoformat(text).replace(tzinfo=ZONE)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    clock.set("2027-02-02T09:00")
    monkeypatch.setattr(Store, "now", lambda self: clock.now)
    return clock


@pytest.fixture
def client(tmp_path, clock):
    return create_app(SITE="personal", DATABASE_PATH=tmp_path / "p.db", TZ=ZONE, API_KEY=KEY, SEED_FILE="", CLIENT_HEADER="X-Client").test_client()


def call(client, name, /, who="importer", **args):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    result = client.post("/mcp", json=body, headers={"Authorization": f"Bearer {KEY}", "X-Client": who}).json["result"]
    return result["content"][0]["text"] if result["isError"] else result["structuredContent"]


def mail(number, **more):
    return {"typ": "gmail", "quellen_id": f"demo-m{number}", **more}


def matter(number=1, **more):
    return {"externer_schluessel": f"demo:{number}", "titel": f"Vorgang {number}", "fakten": "Die Werkstatt Rostmond fordert Geld.", "kategorie": "Rechnungen", "quellen": [mail(number)], **more}


def get(client, number=1):
    return call(client, "get_item", id=number)


def test_create_change_and_history(client):
    assert call(client, "upsert_item", **matter(betrag="48,9", waehrung="EUR", handlungsfrist="2027-01-31")) == {"ergebnis": "angelegt", "id": 1, "revision": 1, "geschuetzt": []}
    item = get(client)
    assert (item["betrag"], item["status"], item["prioritaet"], item["ueberfaellig"], item["zeitzone"]) == ("48.90", "offen", "normal", True, "Europe/Berlin")
    assert call(client, "upsert_item", **matter(betrag="48.90", waehrung="EUR", handlungsfrist="2027-01-31"))["ergebnis"] == "unveraendert"  # repeated after a timeout
    assert "revision is missing" in call(client, "upsert_item", externer_schluessel="demo:1", titel="Neu")
    assert call(client, "upsert_item", externer_schluessel="demo:1", titel="Neu", revision=7).startswith("revision_veraltet: the item is at revision 1")
    assert call(client, "upsert_item", who="agent", externer_schluessel="demo:1", titel="Neu", handlungsfrist=None, revision=1)["revision"] == 2
    item = get(client)
    assert item["titel"] == "Neu" and item["handlungsfrist"] is None and item["fakten"].startswith("Die Werkstatt") and item["verlauf"][1]["client"] == "agent"
    assert {"feld": "titel", "alt": "Vorgang 1", "neu": "Neu"} in item["verlauf"][1]["geaendert"]
    assert call(client, "upsert_item", externer_schluessel="demo:9", titel="x").startswith("ungueltig: missing: fakten")


def test_the_decision_of_the_person_wins(client):
    call(client, "upsert_item", **matter())
    assert call(client, "set_status", who="assistant", id=1, revision=1, status="erledigt", manuell=True)["manuell_gesetzt"] == ["status", "zurueckgestellt_bis"]
    again = call(client, "upsert_item", **matter(status="offen", titel="Besserer Titel"), revision=2)
    assert again["ergebnis"] == "geaendert" and again["geschuetzt"] == ["status"] and get(client)["status"] == "erledigt" and get(client)["titel"] == "Besserer Titel"
    assert call(client, "set_status", id=1, revision=3, status="offen").startswith("geschuetzt: ")
    assert call(client, "correct_item", id=1, revision=3, status="offen").startswith("geschuetzt: ")
    assert call(client, "set_status", id=1, revision=3, status="offen", schutz_aufheben=True)["manuell_gesetzt"] == []
    call(client, "correct_item", id=1, revision=4, betrag=5, waehrung="EUR", manuell=True)
    assert call(client, "upsert_item", externer_schluessel="demo:1", betrag=6, revision=5)["geschuetzt"] == ["betrag"]
    assert call(client, "correct_item", id=1, revision=5, schutz_aufheben=["betrag"])["manuell_gesetzt"] == []
    assert get(client)["verlauf"][1]["client"] == "assistant"


def test_putting_off(client, clock):
    call(client, "upsert_item", **matter(handlungsfrist="2027-02-08T12:00"))
    assert "zurueckgestellt_bis is missing" in call(client, "set_status", id=1, revision=1, status="zurueckgestellt")
    assert "belongs to status" in call(client, "set_status", id=1, revision=1, status="offen", zurueckgestellt_bis="2027-02-05")
    call(client, "set_status", id=1, revision=1, status="zurueckgestellt", zurueckgestellt_bis="2027-02-09T09:00", manuell=True)
    assert get(client)["zurueckgestellt_bis"] == "2027-02-09T09:00:00+01:00" and get(client)["handlungsfrist"] == "2027-02-08T12:00:00+01:00"
    due = call(client, "get_due")["vorgaenge"][0]
    assert due["gruppe"] == "faellig" and due["erinnerung"]["stufe"] == "7_tage" and due["erinnerung"]["senden"] is False
    clock.set("2027-02-08T12:00")
    due = call(client, "get_due")["vorgaenge"][0]
    assert due["gruppe"] == "ueberfaellig" and due["ueberfaellig"] and due["erinnerung"]["senden"] is False
    clock.set("2027-02-09T09:00")
    assert call(client, "get_due")["vorgaenge"][0]["erinnerung"]["senden"] is True
    call(client, "set_status", id=1, revision=2, status="offen", manuell=True)
    assert get(client)["zurueckgestellt_bis"] is None


def test_coming_back_without_a_deadline(client, clock):
    call(client, "upsert_item", **matter(status="zurueckgestellt", zurueckgestellt_bis="2027-02-05"))
    assert call(client, "get_due")["vorgaenge"] == []
    clock.set("2027-02-05T00:00")
    assert call(client, "get_due")["vorgaenge"][0]["gruppe"] == "wiedervorlage" and call(client, "get_due")["vorgaenge"][0]["erinnerung"] is None


def test_sources_and_doubles(client):
    call(client, "upsert_item", **matter())
    other = matter(2, quellen=[mail(1)], trotzdem_anlegen=True)
    assert call(client, "upsert_item", **other) == {"ergebnis": "moeglich_doppelt", "grund": "quelle", "id": 1, "revision": 1, "externer_schluessel": "demo:1"}
    parts = matter(2, quellen=[mail(1, teil_id="b")])
    assert call(client, "upsert_item", **parts)["grund"] == "quelle"  # the first one does not say which part it is
    assert call(client, "upsert_item", externer_schluessel="demo:1", quellen=[mail(1, teil_id="a"), mail(3)], revision=1)["revision"] == 2
    assert [source["teil_id"] for source in get(client)["quellen"]] == ["a", None]
    assert call(client, "upsert_item", **parts)["ergebnis"] == "angelegt"
    assert call(client, "upsert_item", externer_schluessel="demo:1", quellen=[mail(1, teil_id="b")], revision=2)["grund"] == "quelle"
    assert call(client, "upsert_item", externer_schluessel="demo:1", quellen=[mail(1)], revision=2)["ergebnis"] == "unveraendert"  # known, just less precise
    assert call(client, "correct_item", id=1, revision=2, quellen=[mail(2, teil_id="x")])["revision"] == 3 and len(get(client)["quellen"]) == 1
    assert "occurs twice" in call(client, "upsert_item", **matter(5, quellen=[mail(5), mail(5, teil_id="a")]))
    call(client, "upsert_item", **matter(6, betrag="12", waehrung="EUR", handlungsfrist="2027-03-01"))
    same = matter(7, betrag="12.00", waehrung="EUR", handlungsfrist="2027-03-01")
    assert call(client, "upsert_item", **same)["grund"] == "aehnlich" and call(client, "upsert_item", **same, trotzdem_anlegen=True)["ergebnis"] == "angelegt"
    assert call(client, "correct_item", id=1, revision=3, externer_schluessel="demo:2").startswith("doppelt: ")


@pytest.mark.parametrize("deadline, now, stage", [
    ("2027-02-17", "2027-02-02T09:00", None), ("2027-02-16", "2027-02-02T09:00", "14_tage"), ("2027-02-10", "2027-02-02T23:59", "14_tage"), ("2027-02-09", "2027-02-02T00:00", "7_tage"),
    ("2027-02-03", "2027-02-02T23:59", "7_tage"), ("2027-02-03", "2027-02-03T00:00", "24_stunden"), ("2027-02-03", "2027-02-03T23:59", "24_stunden"), ("2027-02-03", "2027-02-04T00:00", "ueberfaellig"),
    ("2027-02-03T12:00", "2027-02-02T11:59", "7_tage"), ("2027-02-03T12:00", "2027-02-02T12:00", "24_stunden"), ("2027-02-03T12:00", "2027-02-03T12:00", "ueberfaellig")])
def test_reminder_stages(client, clock, deadline, now, stage):
    clock.set(now)
    call(client, "upsert_item", **matter(handlungsfrist=deadline))
    found = call(client, "get_due", tage=400)["vorgaenge"][0]["erinnerung"]
    assert (found and found["stufe"]) == stage


def test_confirming(client, clock):
    call(client, "upsert_item", **matter(handlungsfrist="2027-02-08"))
    first = call(client, "get_due")["vorgaenge"][0]["erinnerung"]
    assert first == {"erinnerungs_id": "1:1:7_tage", "stufe": "7_tage", "bestaetigt": False, "senden": True}
    assert "not due yet" in call(client, "confirm_reminder", erinnerungs_id="1:1:ueberfaellig")
    assert [call(client, "confirm_reminder", erinnerungs_id="1:1:7_tage")["ergebnis"] for _ in range(2)] == ["bestaetigt", "unveraendert"]
    assert call(client, "get_due")["vorgaenge"][0]["erinnerung"]["senden"] is False
    call(client, "upsert_item", externer_schluessel="demo:1", handlungsfrist="2027-02-09", revision=1)
    assert call(client, "confirm_reminder", erinnerungs_id="1:1:7_tage").startswith("veraltet: ")
    assert call(client, "get_due")["vorgaenge"][0]["erinnerung"] == {"erinnerungs_id": "1:2:7_tage", "stufe": "7_tage", "bestaetigt": False, "senden": True}
    call(client, "set_status", id=1, revision=2, status="erledigt")
    assert call(client, "get_due")["vorgaenge"] == [] and call(client, "confirm_reminder", erinnerungs_id="1:2:7_tage").startswith("veraltet: ")
    assert get(client)["status"] == "erledigt"


def test_search(client):
    call(client, "upsert_items", vorgaenge=[matter(1, handlungsfrist="2027-01-31"), matter(2, ereignisdatum="2027-02-12T16:00", kategorie="termine", quellen=[mail(2, typ="kalender")]), matter(3, status="erledigt")])

    def ids(**args):
        return [item["id"] for item in call(client, "search_items", **args)["vorgaenge"]]
    assert ids() == [1, 3, 2] and ids(status=["offen", "wartet"]) == [1, 2] and ids(nur_ueberfaellig=True) == [1] and ids(bis="2027-02-28") == [1]
    assert ids(datumsfeld="ereignisdatum", von="2027-02-12", bis="2027-02-12") == [2] and ids(kategorie="Termine") == [2] and ids(quelle_typ="kalender") == [2]
    assert ids(quellen_id="demo-m3") == [3] and ids(externer_schluessel="demo:1") == [1] and ids(text="rostmond vorgang 3") == [3]
    answer = call(client, "search_items", limit=1, offset=1)
    assert answer["gesamt"] == 3 and len(answer["vorgaenge"]) == 1


def test_batch_reports_each(client):
    answer = call(client, "upsert_items", vorgaenge=[matter(1), matter(2, betrag="viel"), matter(3)])["vorgaenge"]
    assert [item["ergebnis"] for item in answer] == ["angelegt", "fehler", "angelegt"] and answer[1]["fehler"]["code"] == "ungueltig"


def test_a_batch_survives_strange_types(client):
    answer = call(client, "upsert_items", vorgaenge=[matter(1), matter(2, status=["offen"]), matter(3, kategorie={"a": 1}), matter(4)])["vorgaenge"]
    assert [item["ergebnis"] for item in answer] == ["angelegt", "fehler", "fehler", "angelegt"]


def test_dates_without_an_end(client):
    assert "leave out" in call(client, "upsert_item", **matter(handlungsfrist="9999-12-31")) and "leave out" in call(client, "upsert_item", **matter(ereignisdatum="9999-12-31T10:00"))
    assert call(client, "get_due")["gesamt"] == 0


def test_the_page_shows_who_changed_what(client, clock):
    client.application.config["CLIENT_NAMES"] = {"importer": "Assistant"}
    call(client, "upsert_item", **matter(betrag="34", waehrung="EUR", handlungsfrist="2027-02-08"))
    call(client, "correct_item", id=1, revision=1, betrag="38", waehrung="EUR")
    call(client, "set_status", id=1, revision=2, status="erledigt", manuell=True)
    data = client.get("/api/matters").json
    item = data["vorgaenge"][0]
    assert data["namen"] == {"importer": "Assistant", "seite": "du"} and data["kategorien"]["1"]["name"] == "Rechnungen"
    assert [(step["neu"], step["von_hand"], step["felder"]) for step in item["verlauf"]] == [(True, False, []), (False, False, ["betrag"]), (False, True, ["status"])]
    assert item["verlauf"][1]["werte"] == {"betrag": ["34.00", "38.00"]} and item["geschlossen"] and "externer_schluessel" not in item
    assert "demo-m1" not in client.get("/api/matters").text


def test_the_person_decides_on_the_page(client):
    call(client, "upsert_item", **matter())
    send = lambda **data: client.post("/api/status", json={"id": 1, **data})  # noqa: E731
    assert send(revision=1, status="zurueckgestellt", zurueckgestellt_bis="2027-02-05T09:00").json["revision"] == 2
    item = get(client)
    assert item["manuell_gesetzt"] == ["status", "zurueckgestellt_bis"] and item["verlauf"][1]["client"] == "seite"
    assert send(revision=1, status="erledigt").status_code == 400
    assert send(revision=2, status="offen", zuruecknehmen=True).json["manuell_gesetzt"] == []
    assert client.post("/api/status", data="id=1", content_type="application/x-www-form-urlencoded").status_code == 403
    assert client.post("/api/status", json={"id": 1}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    for wrong in ([], {"id": "x"}, {"id": 1, "revision": 3}, {"id": 1, "revision": 3, "status": False}, {"id": 1, "revision": 3, "status": ["offen"]},
                  {"id": 1, "revision": 3, "status": "offen", "zuruecknehmen": "true"}):
        assert client.post("/api/status", json=wrong).status_code == 400
    assert client.post("/api/status", data="[" * 200000, content_type="application/json").status_code == 400
    assert get(client)["revision"] == 3
    assert client.get("/").status_code == 200 and "app.js" in client.get("/").text


def test_an_undo_keeps_the_protection_that_was_there(client):
    call(client, "upsert_item", **matter())
    call(client, "set_status", id=1, revision=1, status="wartet", manuell=True)
    send = lambda **data: client.post("/api/status", json={"id": 1, **data})  # noqa: E731
    send(revision=2, status="erledigt")
    assert client.get("/api/matters").json["vorgaenge"][0]["geschuetzt"]
    assert send(revision=3, status="wartet", zuruecknehmen=False).json["manuell_gesetzt"] == ["status", "zurueckgestellt_bis"]


def test_the_page_reads_one_moment(client):
    store, stop, failed = client.application.extensions["store"], threading.Event(), []

    def write():
        for n in range(150):
            store.upsert(matter(n))
        stop.set()

    writer = threading.Thread(target=write)
    writer.start()
    while not stop.is_set():
        try:
            store.matters()
        except KeyError as error:
            failed.append(error)
    writer.join()
    assert not failed


def test_no_client_can_pass_as_the_person(client):
    for number, name in enumerate(("seite", "du", " Du"), 1):
        call(client, "upsert_item", who=name, **matter(number))
    assert [item["verlauf"][0]["client"] for item in client.get("/api/matters").json["vorgaenge"]] == ["", "", ""]


def test_client_names(monkeypatch):
    monkeypatch.setenv("CLIENT_NAMES", "importer: Assistant, other:Helper")
    assert personal.settings() == {"CLIENT_NAMES": {"importer": "Assistant", "other": "Helper"}}
    for wrong in ("importer", "importer:du"):
        monkeypatch.setenv("CLIENT_NAMES", wrong)
        with pytest.raises(RuntimeError):
            personal.settings()


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_what_the_page_draws(client, clock, tmp_path):
    client.application.config["CLIENT_NAMES"] = {"importer": "Assistant"}
    call(client, "upsert_item", **matter(betrag="34", waehrung="USD", handlungsfrist="2027-02-08", wiederholung="FREQ=MONTHLY;INTERVAL=ABC"))
    call(client, "correct_item", id=1, revision=1, betrag="38", waehrung="EUR")
    client.post("/api/status", json={"id": 1, "revision": 2, "status": "erledigt"})
    client.post("/api/status", json={"id": 1, "revision": 3, "status": "offen", "zuruecknehmen": True})
    data = client.get("/api/matters").json
    data["vorgaenge"][0]["verlauf"][0]["client"] = "constructor"  # a name every object knows
    source = Path(personal.__file__).parent / "static" / "view.js"
    (tmp_path / "view.mjs").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "run.mjs").write_text("""import { readFileSync } from 'node:fs'; import { prepare } from './view.mjs';
        const { items: [item], figures, fuses } = prepare(JSON.parse(readFileSync(0, 'utf8')));
        console.log(JSON.stringify({ steps: item.steps, state: item.state, note: item.amountNote, who: item.who, fuses: fuses.length, figures }));""")
    shown = json.loads(subprocess.run(["node", tmp_path / "run.mjs"], input=json.dumps(data), capture_output=True, text=True, check=True).stdout)
    assert [step["text"] for step in shown["steps"]] == ["Betrag", "Aufgenommen"]  # done and taken back again leaves no trace on the page
    assert "$" in shown["steps"][0]["from"] and "€" in shown["steps"][0]["to"] and shown["steps"][1]["by"] == "constructor"
    assert shown["state"] == "open" and shown["note"] == "regelmäßig"


def test_categories(client):
    assert call(client, "list_categories")["gesamt"] == 8
    assert call(client, "create_category", name="Verträge & abos", farbton=1, symbol="buch")["ergebnis"] == "schon vorhanden"
    assert call(client, "create_category", name="Garten", farbton=1, symbol="blatt")["ergebnis"] == "angelegt"


def test_deleting_leaves_nothing(client, tmp_path):
    call(client, "upsert_item", **matter(fakten="Zimtstern Quittung"))
    assert call(client, "delete_item", id=1, revision=1)["ergebnis"] == "geloescht" and call(client, "get_item", id=1).startswith("nicht_gefunden")
    assert not any("Zimtstern".encode() in file.read_bytes() for file in tmp_path.iterdir())


def test_nothing_private_in_log_errors_or_page(client, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    word = "Geheimwort"
    wrong = [matter(handlungsfrist=word), matter(betrag=word), matter(waehrung=word), matter(kategorie=word), matter(status=word), matter(prioritaet=word), matter(wiederholung=word),
             matter(quellen=[{"typ": word, "quellen_id": word}]), matter(quellen=[mail(1, privater_link=word)]), matter(ereignisdatum=f"2027-02-30T{word}"), matter(titel=word * 40)]
    answers = [call(client, "upsert_item", **item) for item in wrong] + [call(client, "confirm_reminder", erinnerungs_id=word), call(client, "search_items", datumsfeld=word)]
    assert all(isinstance(answer, str) and word not in answer for answer in answers)
    call(client, "upsert_item", **matter(titel=word))
    call(client, "search_items", text=word)

    def fail(*_, **__):
        raise RuntimeError(word)
    monkeypatch.setattr(Store, "search", fail)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_items", "arguments": {"text": word}}}
    assert word not in client.post("/mcp", json=body, headers={"Authorization": f"Bearer {KEY}"}).text
    assert word not in caplog.text and word not in client.get("/").text and client.get("/api/patch").status_code == 404


def test_the_access_log_leaves_out_the_query():
    start = (Path(__file__).parent.parent / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "--access-logformat" in start and not any(part in start for part in ("%(r)s", "%(q)s", "%(f)s", "{referer}i"))
