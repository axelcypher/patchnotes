"""What the sessions of the agents used, read from a counting service and matched to the entries. Off without USAGE_URL.

The service answers GET {USAGE_URL}summary?from&to&by=…&session=… with {"rows": [{…, "requests", the four token sums,
"cost_usd"}]}; see README. Costs are list prices. Nothing is stored here, only cached for a while.

An entry stands for what its session used since the entry before it. What came after the last entry, and sessions
without any entry, are shown on their own, so that the parts always add up to the total.
"""
import http.client
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from urllib.parse import urlencode

from ...db import Invalid, fold, number, parse_day, stamp, utc

TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
SUMS = ("requests", *TOKENS, "cost_usd")
START = "1970-01-01T00:00:00Z"
MAX_IDS = 50
MAX_ANSWER = 4 * 1024 * 1024
MAX_RUNNING = 2  # evaluations at the same time in one process, so that reading the usage never holds up the rest
LOOK_BACK = 7  # days before an entry in which the one before it is looked for if that has no session id
SETTLED = 600  # seconds after which a period does not change any more: reports come in with a short delay
log = logging.getLogger(__name__)


class Unavailable(Invalid):
    """The counting service does not answer."""
    code = "nicht_erreichbar"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # the key must not travel to another address
        return None


class Source:
    """The counting service, with a cache of at most `size` rows. After a failure it is left alone for a moment instead
    of holding up every reader."""

    def __init__(self, url, key, timeout=6, pause=20, size=30000):
        self.url, self.key, self.timeout, self.pause, self.size = url, key, timeout, pause, size
        self.cache, self.lock, self.down_until = {}, threading.Lock(), 0
        self.opener = urllib.request.build_opener(_NoRedirect)

    def _rest(self):
        with self.lock:
            self.down_until = time.time() + self.pause

    @staticmethod
    def _read(answer, deadline):
        """The whole answer, or an error once it is too large or takes too long in total."""
        body = bytearray()
        while part := answer.read1(65536):
            body += part
            if len(body) > MAX_ANSWER or time.monotonic() > deadline:
                raise ValueError("answer too large or too slow")
        return body

    def summary(self, first, last, by, session=None):
        query = {"from": first, "to": last, "by": ",".join(by), **({"session": session} if session else {})}
        address = f"{self.url}summary?{urlencode(query)}"
        now = time.time()
        with self.lock:
            kept = self.cache.get(address)
            if kept and kept[0] > now:
                return kept[1]
            if self.down_until > now:
                raise Unavailable("the usage cannot be read at the moment")
        try:
            request = urllib.request.Request(address, headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json"})
            with self.opener.open(request, timeout=self.timeout) as answer:
                body = self._read(answer, time.monotonic() + self.timeout)
            rows = json.loads(body)["rows"]
            if not all(math.isfinite(row[name]) for row in rows for name in SUMS) or any(name not in row or row[name] is None and name in ("session", "day", "hour") for row in rows for name in by):
                raise ValueError("unusable row")
        except urllib.error.HTTPError as error:
            log.warning("usage: the source refused: %s", error.code)
            if error.code != 400:  # that is only this question
                self._rest()
            raise Unavailable("the usage cannot be read at the moment") from None
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as error:
            log.warning("usage: the source failed: %s", type(error).__name__)
            self._rest()
            raise Unavailable("the usage cannot be read at the moment") from None
        settled = datetime.fromisoformat(last).timestamp() < now - SETTLED
        with self.lock:
            self.cache[address] = (now + (600 if settled else 45), rows)
            weight = sum(len(kept) + 1 for _, kept in self.cache.values())
            while weight > self.size and len(self.cache) > 1:
                oldest = min((name for name in self.cache if name != address), key=lambda name: self.cache[name][0])
                weight -= len(self.cache.pop(oldest)[1]) + 1
        return rows


def just_after(at):
    """The second after an entry: what ended in the second of the entry, usually the request that wrote it, still belongs to it."""
    return stamp(datetime.fromisoformat(at) + timedelta(seconds=1))


def total(rows):
    return {name: round(sum(row[name] for row in rows), 4 if name == "cost_usd" else None) for name in SUMS}


def grouped(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return groups


class Usage:
    def __init__(self, store, url, key, teams, week_start):
        self.store, self.source, self.projects, self.week_start = store, Source(url, key), teams, week_start
        self.pool, self.running = ThreadPoolExecutor(6), threading.BoundedSemaphore(MAX_RUNNING)

    def _many(self, run, items):
        return list(self.pool.map(run, items))

    @contextmanager
    def _turn(self):
        if not self.running.acquire(timeout=1):
            raise Unavailable("too many requests for the usage at the moment")
        try:
            yield
        finally:
            self.running.release()

    # --- periods

    def _local(self, day, hour=0):
        return datetime(day.year, day.month, day.day, hour, tzinfo=self.store.tz)

    def period(self, day=None, week=None):
        """(first moment, end, unit of the bars). `week` is any day of a week; without both it is the current week."""
        if day and week:
            raise Invalid("give day or week, not both")
        today = self.store.today()
        if day:
            day = min(parse_day(day), today)
            return self._local(day), self._local(day + timedelta(days=1)), "hour"
        weekday, hour = self.week_start
        current = (utc().astimezone(self.store.tz).replace(tzinfo=None) - timedelta(hours=hour)).date()
        first = min(parse_day(week, "week"), current) if week else current
        first -= timedelta(days=(first.weekday() - weekday) % 7)
        return self._local(first, hour), self._local(first + timedelta(days=7), hour), "day"

    def _slots(self, first, end, unit):
        if unit == "day":
            last = (end - timedelta(seconds=1)).date()
            return [(first.date() + timedelta(days=n)).isoformat() for n in range((last - first.date()).days + 1)]
        hours = int((end.timestamp() - first.timestamp()) // 3600)
        moments = (datetime.fromtimestamp(first.timestamp() + 3600 * n, self.store.tz) for n in range(hours))
        return list(dict.fromkeys(moment.strftime("%Y-%m-%dT%H:00") for moment in moments))

    # --- which session belongs to which entry

    def _named(self, rows):
        """Adds team and name to the rows. A project is the team of its name unless USAGE_TEAMS says otherwise."""
        teams = self.store.team_keys()
        for row in rows:
            project = row.get("project") or ""
            wanted = self.projects.get(fold(project), project)
            team = teams.get(fold(wanted))
            yield {**row, "team_id": team[0] if team else None, "team": team[1] if team else wanted or None,
                   "name": row.get("title") or row.get("routine") or None}

    def _assign(self, entries):
        """{entry id: session}. An entry without a session id belongs to the one session that has its team and name and
        was active on its day; if none or several fit, it belongs to none."""
        named = [entry for entry in entries if not entry["session"] and entry["agent"]]

        def active(day):
            first = parse_day(day)
            return self.source.summary(stamp(self._local(first)), stamp(self._local(first + timedelta(days=1))), ("session", "project", "title", "routine"))
        days = sorted({entry["day"] for entry in named})
        there = {day: grouped(self._named(rows), lambda row: (row["team_id"], fold(row["name"]))) for day, rows in zip(days, self._many(active, days))}
        found = {entry["id"]: entry["session"] for entry in entries if entry["session"]}
        for entry in named:
            fits = {row["session"] for row in there[entry["day"]].get((entry["team_id"], fold(entry["agent"])), ())}
            if len(fits) == 1:
                found[entry["id"]] = fits.pop()
        return found

    # --- one entry

    def of_entries(self, ids):
        """{entry id: sums since the previous entry of the same session}; None where nothing was counted."""
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS:
            raise Invalid(f"ids must be a list of 1 to {MAX_IDS} numbers")
        ids = [number("ids", entry_id, 1) for entry_id in ids]
        with self._turn():
            return self._of_entries(ids)

    def _of_entries(self, ids):
        wanted = [entry for entry in self.store.entry_keys(ids=ids) if entry["at"]]
        names = defaultdict(set)
        for entry in wanted:
            names[entry["team_id"], fold(entry["agent"])].add(parse_day(entry["day"]))
        others = []
        if wanted:
            first = parse_day(min(entry["day"] for entry in wanted)) - timedelta(days=LOOK_BACK)
            others = self.store.entry_keys(sessions={entry["session"] for entry in wanted}, first=first.isoformat(), last=max(entry["day"] for entry in wanted))

        def near(entry):
            """Could be the one before a wanted entry."""
            day = parse_day(entry["day"])
            return any(0 <= (other - day).days <= LOOK_BACK for other in names.get((entry["team_id"], fold(entry["agent"])), ()))
        known = {entry["id"]: entry for entry in [*wanted, *(entry for entry in others if entry["at"] and (entry["session"] or near(entry)))]}
        sessions, times = self._assign(known.values()), defaultdict(list)
        missing = {sessions[entry["id"]] for entry in wanted if not entry["session"] and entry["id"] in sessions}
        known.update((entry["id"], entry) for entry in self.store.entry_keys(sessions=missing) if entry["at"])
        for entry in known.values():
            session = entry["session"] or sessions.get(entry["id"])
            if session:
                times[session].append(entry["at"])

        def used(entry):
            session = sessions[entry["id"]]
            before = max((at for at in times[session] if at < entry["at"]), default=None)
            sums = total(self.source.summary(just_after(before) if before else START, just_after(entry["at"]), ("session", "model"), session))
            return entry["id"], {**sums, "since": before, "until": entry["at"], "together": times[session].count(entry["at"])} if sums["requests"] else None
        counted = dict(self._many(used, [entry for entry in wanted if entry["id"] in sessions]))
        return {entry_id: counted.get(entry_id) for entry_id in ids}

    # --- a period

    def overview(self, day=None, week=None, team=None, kind=None, model=None):
        """The sums of a period by time, team, model and kind, and its sessions with and without entries.

        With a filter, every list is filtered by the other filters only, so the alternatives stay visible."""
        first, end, unit = self.period(day, week)
        with self._turn():
            return self._overview(first, end, unit, {"team": fold(team) if team else None, "kind": kind or None, "model": model or None})

    def _overview(self, first, end, unit, filters):
        start, stop = stamp(first), stamp(end)
        rows = list(self._named(self.source.summary(start, stop, (unit, "session", "project", "title", "kind", "routine", "model"))))
        if filters["team"]:  # also a former name
            known = self.store.team_keys().get(filters["team"])
            filters["team"] = fold(known[1]) if known else filters["team"]

        def fits(row, but=None):
            return all(wanted is None or name == but or (fold(row["team"]) if name == "team" else row.get(name) or "") == ("" if wanted == "-" else wanted)
                       for name, wanted in filters.items())

        def shares(by):
            groups = grouped([row for row in rows if fits(row, by)], lambda row: fold(row[by]))
            whole = sum(row["cost_usd"] for group in groups.values() for row in group)
            out = [{by: group[0][by], **({"team_id": group[0]["team_id"]} if by == "team" else {}), **total(group)} for group in groups.values()]
            return sorted(({**item, "share": self._share(item["cost_usd"], whole)} for item in out), key=lambda item: -item["cost_usd"])
        chosen = [row for row in rows if fits(row)]
        sums = total(chosen)
        marks = self._slots(first, end, unit)
        # A name the period does not have (other time zone, half hours) goes to the bar before it: the bars add up in any case.
        slots = grouped(chosen, lambda row: marks[max(0, bisect_right(marks, row[unit]) - 1)])
        threads, silent, parts = self._sessions(chosen, {mark[:10] for mark in marks}, start, stop, sums["cost_usd"])
        return {
            "unit": unit, "first": first.date().isoformat(), "from": first.isoformat(), "to": end.isoformat(), "current": end > utc(),
            "today": self.store.today().isoformat(), "total": sums, "parts": parts,
            "slots": [{"slot": slot, "cost_usd": total(slots.get(slot, ()))["cost_usd"],
                       "teams": [{"team": name, "team_id": group[0]["team_id"], "cost_usd": total(group)["cost_usd"]}
                                 for name, group in grouped(slots.get(slot, ()), lambda row: row["team"]).items()]}
                      for slot in marks],
            "teams": shares("team"), "models": shares("model"), "kinds": shares("kind"), "threads": threads, "without_entry": silent}

    @staticmethod
    def _share(part, whole):
        return round(part / whole, 4) if whole else 0

    def _sessions(self, chosen, days, start, stop, whole):
        """(sessions with entries, the others as groups, how the total splits up)."""
        entries = {entry["id"]: entry for entry in self.store.entry_keys(sessions={row["session"] for row in chosen}, first=min(days), last=max(days))}
        own = defaultdict(list)
        for entry_id, session in self._assign(entries.values()).items():
            own[session].append(entries[entry_id])
        groups = grouped(chosen, lambda row: row["session"])

        def rest(session):
            """What the session used after its last entry."""
            last, group = max((entry["at"] or "" for entry in own[session])), groups[session]
            if not last or just_after(last) >= stop:  # without a time nobody knows what came after
                return 0
            if last <= start:
                return total(group)["cost_usd"]
            models = {row["model"] for row in group}
            return total([row for row in self.source.summary(just_after(last), stop, ("session", "model"), session) if row.get("model") in models])["cost_usd"]
        named = [session for session in groups if session in own]
        after = dict(zip(named, self._many(rest, named)))
        threads = []
        for session in named:
            group, sums = groups[session], total(groups[session])
            threads.append({"session": session, "name": group[0]["name"], "team": group[0]["team"], "team_id": group[0]["team_id"], "kind": group[0].get("kind"),
                            "entries": len(own[session]), "matched_by": "session" if any(entry["session"] for entry in own[session]) else "name",
                            "entries_in_period": sum(start <= entry["at"] < stop if entry["at"] else entry["day"] in days for entry in own[session]),
                            "after_last_entry_usd": min(after[session], sums["cost_usd"]), **sums, "share": self._share(sums["cost_usd"], whole)})
        silent = []
        without = [row for session, group in groups.items() if session not in own for row in group]
        for (team, kind, name), group in grouped(without, lambda row: (row["team"], row.get("kind"), row["name"])).items():
            sums = total(group)
            silent.append({"name": name, "team": team, "team_id": group[0]["team_id"], "kind": kind, "runs": len({row["session"] for row in group}),
                           **sums, "share": self._share(sums["cost_usd"], whole)})
        costs = {"after_last_entry": sum(item["after_last_entry_usd"] for item in threads), "without_entry": sum(item["cost_usd"] for item in silent)}
        costs = {"entries": max(0, whole - sum(costs.values())), **costs}
        parts = {name: {"cost_usd": round(cost, 4), "share": self._share(cost, whole)} for name, cost in costs.items()}
        return sorted(threads, key=lambda item: -item["cost_usd"]), sorted(silent, key=lambda item: -item["cost_usd"]), parts
