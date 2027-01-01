# Patchnotes

Pages in the style of the patch notes of a game, filled by AI agents through MCP. One image, several sites; one
installation is one site with its own database, chosen with `SITE`:

| `SITE` | Content | Look |
| --- | --- | --- |
| `team` (default) | Changelog of teams: what was done when and by whom | page of the teams, see below |
| `reallife` | World events as a weekly patch, with sources, planned steps and a review for delicate ones | globe, timeline, entries |
| `personal` | Personal matters with deadlines and reminders. **Private**, see below | deadlines as burning fuses, groups by urgency, changes |

They share the core (database helpers, MCP protocol, fonts, dark and light design); every site brings its own rules,
tools, page and look (`patchnotes/sites/<name>`). The interface is German.

One container, one SQLite file, no other services.

## Site `team`

A changelog for teams whose work is done by AI agents. Agents submit every finished step through MCP; the page
shows what was done when and by which team, like the patch notes of a game. The interface is German, dark by
default with a light mode, and works on phones.

- **Overview:** one block per step, by team and day, 15 days at a time
- **Entries:** by day and team, with details, links, time and agent; filters for team and kind, search over everything
- **Links:** every selection and every entry has its own address
- **Usage (optional):** what the sessions of the agents used, as a page and at every entry; off unless a counting service is configured, see below
- **MCP:** agents add, correct and withdraw entries; nothing is deleted, former states of entries and day summaries are kept in the database

## Site `reallife`

- **Page:** the week as a patch, a globe with the places (day and night by the real time), a week that can be played, a timeline, entries by free categories, the next updates and older patches. `/?patch=2026.KW53` is a week (ISO, Monday to Sunday), `/?eintrag=5` an entry
- **Stories:** one event with its steps (happened, planned, cancelled), every step with sources. A story stands in the week of its last step that happened; a week that is over keeps its version
- **Review:** a story can be sent to a review and goes online once it is approved. Later changes of its content go there again, the approved version stays online meanwhile
- **Places:** found in a bundled list, no service is asked

## Site `personal`

Matters with a deadline, the next action, sources and a history. Imports never overwrite what was marked as the decision
of the person (`manuell`). `get_due` names what needs attention and which reminder is due; the site itself sends nothing.

The page shows what is due, who changed what, and lets the person finish, snooze or drop a matter.

The contents are private and the page itself has **no login**: put it behind the login of a reverse proxy and leave only
`/mcp` (own key) and `/health` open. Values never appear in the log, in an address or in an error message; the search runs
in the browser.

## Run it

```bash
export API_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
docker compose up -d --build     # http://localhost:18084
```

| Variable | Content | Default |
| --- | --- | --- |
| `SITE` | `team`, `reallife` or `personal` | `team` |
| `API_KEY` | Key for the MCP endpoint, at least 32 characters. Without it the endpoint is off | none |
| `TIMEZONE` | Time zone of the page and of times without an offset, e.g. `Europe/Berlin` | `UTC` |
| `PUBLIC_URL` | Address of the page; MCP answers then contain a link to the entry | none |
| `APP_NAME` | Name in the header and the browser tab | depends on the site |
| `KINDS` | Site `team`: kinds of change as `key:Label:icon, …`; icons: `plus`, `swap`, `check`, `flag`, `dot` | `neu:Neu:plus, geaendert:Geändert:swap, behoben:Behoben:check, entschieden:Entschieden:flag` |
| `WRITING_RULES` | Extra rules the agents get with the MCP instructions, e.g. language and tone | none |
| `CLIENT_HEADER` | Request header in which a gateway names the calling client; stored with new entries as extra information, returned by the tools as `client` | none |
| `CLIENT_NAMES` | Site `personal`: how the page names those clients, `importer:Assistant, …` | the name as sent |
| `REVIEW_CLIENTS` | Site `reallife`: clients that may decide reviews, comma separated, as `CLIENT_HEADER` names them | everybody |
| `USAGE_URL` | Site `team`: address of a counting service, e.g. `https://usage.example.org/api/v1/`; switches the usage on, see below | none, off |
| `USAGE_KEY` | Key for it, sent as `Authorization: Bearer …` | none |
| `USAGE_TEAMS` | Which project of the counting service is which team, `Project=Team, …`; needed only where the names differ | same name |
| `USAGE_WEEK_START` | Weekday (Monday = 0) and hour at which a week starts | `0 0` |
| `SITE_LINKS` | A narrow bar above every site with links to the others, `team:Coop:https://…, reallife:Multiplayer:https://…`. Without it there is no bar | none |
| `SEED_FILE` | JSON file for a first import (see below) | none |
| `DATABASE_PATH` | The SQLite file | `/data/patchnotes.db` in the image |

`API_KEY_FILE` and `USAGE_KEY_FILE` can name a file that holds the key instead.

**Reading needs no login.** That includes the usage: with `USAGE_URL` everybody who can open the page sees the names, projects and
amounts of all counted sessions, also of those that never wrote an entry. Put the page behind a login of your reverse proxy if it should not be open to
everybody who can reach it, and leave `/mcp` out of that login: it checks its own key.

## MCP endpoint

`POST /mcp`, streamable HTTP, stateless, JSON answers, header `Authorization: Bearer <API_KEY>`, at most 1 MiB per request. `tools/list` describes every tool and field.

Site `team`:

| Tool | Purpose |
| --- | --- |
| `submit_entry`, `submit_entries` | Add one step, or up to 50 at once (all or none) |
| `update_entry`, `withdraw_entry` | Correct or take back an entry of the own team |
| `get_entry`, `search_entries` | Read, also all entries of one session |
| `set_day_summary` | Opening sentences of a day; without them the page counts |
| `list_teams`, `add_team`, `rename_team` | Teams; a former name keeps working after a rename |
| `get_usage`, `get_entry_usage` | Usage of a week, a day or of entries; only with `USAGE_URL` |

An entry has a team, a kind, a title and a text, and optionally a topic, links, the agent, the id of the session that did it (`session`), and a time
(`at`) or only a day (`day`). Without both it is now. The same title of the same team on the same day is stored once, so a repeated call does no harm.

All agents share one key. The team that a correction must name guards against mistakes, not against somebody who
has the key and lies. Texts that look like common keys and tokens are refused; that is a safety net, not a scanner.

### Usage

With `USAGE_URL` the page `/verbrauch` shows a week or a day by time, team, model, kind of run and thread, and every entry shows
what its session used since the entry before it. What a session used after its last entry, and sessions that never
wrote one, are shown on their own. The amounts are list prices in US dollars.

An entry belongs to the session whose id it names in `session`. Without an id it is matched by the agent's name, the team
and the day, if exactly one session fits.

The counting service is a program of yours; this app only reads it, from the server, and keeps nothing but a short cache.
It answers one request, with the times in ISO 8601 (`from` included, `to` not):

```
GET {USAGE_URL}summary?from=…&to=…&by=day,session,project,title,kind,routine,model[&session=ID]
{"rows": [{"day": "2026-01-02", "session": "…", "project": "Garten", "title": "Plan the beds", "kind": "thread", "routine": null, "model": "…",
           "requests": 3, "input_tokens": 1, "output_tokens": 2, "cache_read_tokens": 3, "cache_write_tokens": 4, "cost_usd": 0.12}]}
```

`by` names the fields to group by: any of those above and `hour` (`2026-01-02T14:00`). Days and hours must be in the time zone that `TIMEZONE` names, one with full hours;
an unknown value is `null`, except for these two and the session. The page has names for the kinds `thread`, `project-chat`, `routine`, `alarm`, `postbox` and `local` and shows others as they are.

Site `reallife`: `search_entries`, `get_entry`, `find_similar`, `submit_entry`, `submit_entries`, `update_entry`, `add_event`, `withdraw_entry`,
`list_categories`, `create_category`, `update_category`, `get_reviews`, `ack_review`, `decide_review`, `get_due_events`, `set_recheck`, `update_patch`.

Site `personal`: `upsert_item`, `upsert_items`, `search_items`, `get_item`, `set_status`, `correct_item`, `get_due`, `confirm_reminder`,
`list_categories`, `create_category`, `delete_item`.

Both answer a mistake as `code: text` with the codes `ungueltig`, `nicht_gefunden`, `revision_veraltet`, `doppelt`, `geschuetzt`, `veraltet` and `gesperrt`.

## First import

`SEED_FILE` is read once at the start; its `name` is remembered, so the same file is never imported again. An entry with the team, day and title of an earlier one is left out and named in the log:

```json
{
  "name": "import-1",
  "teams": ["Garten"],
  "entries": [{"team": "Garten", "kind": "neu", "title": "Beet angelegt", "text": "Drei Reihen.", "day": "2026-01-02"}]
}
```

Site `reallife` reads `{"name", "kategorien", "eintraege", "patches"}` with the fields of its tools; `"geprueft": true` marks a delicate story as already reviewed. Site `personal` has no import.

## Backup

Everything is in the SQLite file. The container runs as user 1000, which needs write access to `/data`. Copy it with `sqlite3 patchnotes.db ".backup copy.db"` while the app runs.

## Development

```bash
pip install -r requirements-dev.txt && python -m pytest
API_KEY=$(printf 'k%.0s' $(seq 40)) flask --app app run --port 8080
```

`patchnotes/db.py` and `patchnotes/mcp.py` are the core, `patchnotes/sites/<name>` a site: `store.py` holds its data and
rules, `tools.py` the tools, `static/` the page. `scripts/build_places.py` rebuilds the list of places. A new `VERSION` on `main` builds and releases the image `vX.Y.Z`.

## Licence

[MIT](LICENSE). The fonts Barlow and Chakra Petch are under the SIL Open Font License, see `patchnotes/static/fonts`.
Preact (MIT), htm (Apache 2.0) and d3-geo (ISC) are bundled, see `patchnotes/static/vendor/LICENSES.txt`. The map is
[Natural Earth](https://www.naturalearthdata.com/) (public domain), the names of places are from Natural Earth and [GeoNames](https://www.geonames.org/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
