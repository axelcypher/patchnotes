# Patchnotes

A changelog for teams whose work is done by AI agents. Agents submit every finished step through MCP; the page
shows what was done when and by which team, like the patch notes of a game. The interface is German, dark by
default with a light mode, and works on phones.

- **Overview:** one block per step, by team and day, 15 days at a time
- **Entries:** by day and team, with details, links, time and agent; filters for team and kind, search over everything
- **Links:** every selection and every entry has its own address
- **MCP:** agents add, correct and withdraw entries; nothing is deleted, former states of entries and day summaries are kept in the database

One container, one SQLite file, no other services.

## Run it

```bash
export API_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")
docker compose up -d --build     # http://localhost:18084
```

| Variable | Content | Default |
| --- | --- | --- |
| `API_KEY` | Key for the MCP endpoint, at least 32 characters. Without it the endpoint is off | none |
| `TIMEZONE` | Time zone of the page and of times without an offset, e.g. `Europe/Berlin` | `UTC` |
| `PUBLIC_URL` | Address of the page; MCP answers then contain a link to the entry | none |
| `APP_NAME` | Name in the header and the browser tab | `Patchnotes` |
| `KINDS` | Kinds of change as `key:Label:icon, …`; icons: `plus`, `swap`, `check`, `flag`, `dot` | `neu:Neu:plus, geaendert:Geändert:swap, behoben:Behoben:check, entschieden:Entschieden:flag` |
| `WRITING_RULES` | Extra rules the agents get with the MCP instructions, e.g. language and tone | none |
| `CLIENT_HEADER` | Request header in which a gateway names the calling client; stored with new entries as extra information, returned by the tools as `client` | none |
| `SEED_FILE` | JSON file for a first import (see below) | none |
| `DATABASE_PATH` | The SQLite file | `/data/patchnotes.db` in the image |

`API_KEY_FILE` can name a file that holds the key instead.

**Reading needs no login.** Put the page behind a login of your reverse proxy if it should not be open to
everybody who can reach it, and leave `/mcp` out of that login: it checks its own key.

## MCP endpoint

`POST /mcp`, streamable HTTP, stateless, JSON answers, header `Authorization: Bearer <API_KEY>`, at most 1 MiB per request.

| Tool | Purpose |
| --- | --- |
| `submit_entry`, `submit_entries` | Add one step, or up to 50 at once (all or none) |
| `update_entry`, `withdraw_entry` | Correct or take back an entry of the own team |
| `get_entry`, `search_entries` | Read |
| `set_day_summary` | Opening sentences of a day; without them the page counts |
| `list_teams`, `add_team`, `rename_team` | Teams; a former name keeps working after a rename |

An entry has a team, a kind, a title and a text, and optionally a topic, links, the agent, and a time (`at`) or only a
day (`day`). Without both it is now. The same title of the same team on the same day is stored once, so a repeated call does no harm.

All agents share one key. The team that a correction must name guards against mistakes, not against somebody who
has the key and lies. Texts that look like common keys and tokens are refused; that is a safety net, not a scanner.

## First import

`SEED_FILE` is read once at the start; its `name` is remembered, so the same file is never imported again. An entry with the team, day and title of an earlier one is left out and named in the log:

```json
{
  "name": "import-1",
  "teams": ["Garten"],
  "entries": [{"team": "Garten", "kind": "neu", "title": "Beet angelegt", "text": "Drei Reihen.", "day": "2026-01-02"}]
}
```

## Backup

Everything is in the SQLite file. The container runs as user 1000, which needs write access to `/data`. Copy it with `sqlite3 patchnotes.db ".backup copy.db"` while the app runs.

## Development

```bash
pip install -r requirements-dev.txt && python -m pytest
API_KEY=$(printf 'k%.0s' $(seq 40)) flask --app app run --port 8080
```

`patchnotes/store.py` holds the data and all rules, `patchnotes/mcp.py` the protocol and the tools,
`patchnotes/static/app.js` the page. A new `VERSION` on `main` builds and releases the image `vX.Y.Z`.

## Licence

[MIT](LICENSE). The fonts Barlow and Chakra Petch are under the SIL Open Font License, see `patchnotes/static/fonts`.
