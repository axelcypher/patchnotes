// The page: one window of 15 days from /api/window, filtered in the browser; the search asks the server.
// Nothing is inserted as HTML, all texts go in as text nodes.
import { DOWN, LEFT, RIGHT, dayFrom, el, fmt, getJson, icon, money, shift, tokens } from './lib.js';

const SPAN = 15, FIRST = 40, PAGE = 60;
const ICONS = { plus: 'M8 2v12M2 8h12', swap: 'M2 6h11l-3-3M14 10H3l3 3', check: 'M2 8.500l4 4 8-9', flag: 'M4 15V2h9l-2.500 3.500L13 9H4', dot: 'M8 5a3 3 0 1 0 .01 0' };
const $ = (id) => document.getElementById(id);

const year = (day) => (day.slice(0, 4) === data.today.slice(0, 4) ? {} : { year: 'numeric' });
const long = (day) => fmt(day, { day: 'numeric', month: 'long', ...year(day) });
const short = (day) => fmt(day, { day: 'numeric', month: 'numeric', ...year(day) });
const steps = (count) => (count === 1 ? '1 Schritt' : `${count.toLocaleString('de-DE')} Schritte`);
const join = (list) => (list.length > 1 ? `${list.slice(0, -1).join(', ')} und ${list.at(-1)}` : list.join(''));

let data = null, found = null, loadedFor = null, request = 0;
const state = { team: 0, kind: '', day: '', end: '', q: '', thread: '', entry: 0 }; // thread: the id of a session
const openRows = new Map(), openDays = new Set();
let showAll = false, mark = 0, loading = 0; // loading: what somebody asked for; a refresh must not get ahead of it

const readUrl = () => {
  const params = new URLSearchParams(location.search), day = (name) => dayFrom(params, name);
  Object.assign(state, { team: Number(params.get('team')) || 0, kind: params.get('art') ?? '', day: day('tag'), end: day('bis'), q: params.get('suche') ?? '', thread: params.get('thread') ?? '', entry: Number(params.get('eintrag')) || 0 });
};
const writeUrl = (replace) => {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries({ team: state.team, art: state.kind, tag: state.day, bis: state.end, suche: state.q, thread: state.thread, eintrag: state.entry })) if (value) params.set(name, value);
  const url = params.size ? `?${params}` : location.pathname;
  if (replace) history.replaceState(null, '', url); else history.pushState(null, '', url);
};
// The usage comes after the entries, only for those on show, and stays away quietly if it cannot be read.
const counted = 'usage' in document.documentElement.dataset, usage = new Map();
const together = (used) => (used.together > 1 ? ` für ${used.together} Schritte` : '');
async function loadUsage() {
  const wanted = [...document.querySelectorAll('[data-entry]')].map((node) => node.dataset.entry).filter((id) => !usage.has(id));
  wanted.forEach((id) => usage.set(id, undefined));
  for (let at = 0; at < wanted.length; at += 50) {
    const ids = wanted.slice(at, at + 50);
    try {
      for (const [id, used] of Object.entries(await getJson(`/api/usage/entries?ids=${ids}`))) usage.set(id, used);
    } catch {
      wanted.slice(at).forEach((id) => usage.delete(id));
      return;
    }
    for (const node of document.querySelectorAll('[data-entry]')) if (ids.includes(node.dataset.entry)) showUsage(node);
  }
}
function showUsage(node) {
  const used = usage.get(node.dataset.entry);
  const label = node.querySelector('.use'), detail = node.querySelector('.used');
  if (!used) {
    if (detail && used === null && 'session' in node.dataset) detail.textContent = 'Seit dem vorigen Eintrag kein Verbrauch gezählt';
    return;
  }
  label.textContent = `${label.dataset.gap}${money(used.cost_usd)}${together(used)}`;
  if (detail) detail.textContent = `Verbrauch ${money(used.cost_usd)}${together(used)} zum Listenpreis, ${tokens(used)}, ${used.since ? 'seit dem vorigen Eintrag des Threads' : 'seit Beginn des Threads'}`;
}

const kindOf = (key) => data.kinds[key] ?? { label: key, icon: 'dot' };
const color = (id) => `c${Math.max(0, data.teams.findIndex((team) => team.id === id)) % 10}`;
const okTeam = (entry) => !state.team || entry.team_id === state.team;
const okKind = (entry) => !state.kind || entry.kind === state.kind;
const okDay = (entry) => !state.day || entry.day === state.day;

async function change(next, { replace = false } = {}) {
  Object.assign(state, { entry: 0 }, 'day' in next || 'end' in next ? { thread: '' } : {}, next);
  if ('team' in next || 'kind' in next || 'end' in next || 'day' in next) showAll = false;
  writeUrl(replace);
  await load();
}
const pickDay = (day) => {
  if (day) openDays.add(day);
  const outside = day && (day < data.first || day > data.last);
  return change({ day, q: '', ...(outside ? { end: day < data.first ? day : endFor(shift(day, SPAN - 1)) } : {}) });
};
const endFor = (day) => (day >= data.today ? '' : day);

const searching = () => state.q || state.thread;

async function load({ quiet = false } = {}) {
  if (!quiet) loading += 1;
  const mine = ++request;
  try {
    let linked = null;
    if (state.entry) {
      linked = await getJson(`/api/entries/${state.entry}`).catch(() => null);
      if (linked) {
        state.day = linked.day;
        if (!quiet) { openRows.set(linked.id, true); mark = linked.id; }
      }
    }
    // A chosen day is always inside the window, also after the back button or with a link.
    if (state.day && !searching() && (state.end ? state.day > state.end || state.day <= shift(state.end, -SPAN) : !data || state.day <= shift(data.today, -SPAN))) state.end = shift(state.day, 3);
    const url = `/api/window?days=${SPAN}${state.end ? `&end=${state.end}` : ''}`;
    let next = data;
    if (quiet || loadedFor !== url) next = await getJson(url);
    let hits = null;
    if (searching()) {
      const params = new URLSearchParams({ q: state.q, ...(state.thread ? { thread: state.thread } : {}), limit: quiet && found ? Math.min(200, Math.max(PAGE, found.entries.length)) : PAGE });
      const team = next.teams.find(({ id }) => id === state.team);
      if (team) params.set('team', team.name);
      if (state.kind && next.kinds[state.kind]) params.set('kind', state.kind);
      hits = await getJson(`/api/search?${params}`);
    }
    if (mine !== request) return;
    const same = quiet && JSON.stringify([next, hits]) === JSON.stringify([data, found]);
    if (state.day > next.today) state.day = '';
    data = next; found = hits; loadedFor = url;
    if (state.team && !data.teams.some(({ id }) => id === state.team)) state.team = 0;
    if (!same) render();
    if (state.entry && !linked && !quiet) message('Diesen Eintrag gibt es nicht mehr', 'Er wurde zurückgezogen, oder der Link ist falsch.', true);
    if (linked && !quiet) document.querySelector('.hl')?.scrollIntoView({ block: 'center' });
  } catch (error) {
    if (mine === request && !quiet) message('Das hat nicht geklappt', `Die Einträge konnten nicht geladen werden (${error.message}).`, false, true);
  } finally {
    if (!quiet) loading -= 1;
  }
}
function message(title, text, keep, retry) {
  const box = el('section', { class: 'msg', role: 'alert' }, el('h2', {}, title), el('p', {}, text), retry && el('button', { class: 'lnk', type: 'button', on: () => load() }, 'Noch einmal versuchen'));
  if (keep) $('list').prepend(box); else $('list').replaceChildren(box);
}

function render() {
  const focus = document.activeElement?.dataset?.k;
  range(); intro(); matrix(); filters(); now(); list();
  if (counted) loadUsage();
  if (focus) (document.querySelector(`[data-k="${CSS.escape(focus)}"]`) ?? $('list')).focus({ preventScroll: true });
}

function range() {
  const sameMonth = data.first.slice(0, 7) === data.last.slice(0, 7);
  const text = `${fmt(data.first, sameMonth ? { day: 'numeric' } : { day: 'numeric', month: 'short' })}${sameMonth ? '.' : ''} – ${fmt(data.last, { day: 'numeric', month: 'short', ...year(data.last) })}`;
  const step = (by, label, path, off) => el('button', { class: 'ib', type: 'button', 'aria-label': label, title: label, 'data-k': `range${by}`, disabled: off || found ? '' : null, on: () => change({ end: endFor(shift(data.last, by)), day: '' }) }, icon(path));
  $('range').replaceChildren(step(-SPAN, `Frühere ${SPAN} Tage`, LEFT, !data.older.count), el('span', {}, text), step(SPAN, `Spätere ${SPAN} Tage`, RIGHT, data.last === data.today));
}

function intro() {
  if (found && state.thread) {
    $('intro').replaceChildren(el('h1', {}, found.entries[0]?.agent || 'Thread'), el('p', {}, `${steps(found.total)} aus diesem Thread${state.q ? `, in denen „${state.q}“ steht` : ''}, die neuesten zuerst.`));
    return;
  }
  if (found) { $('intro').replaceChildren(el('h1', {}, 'Suche'), el('p', {}, `„${state.q}“ steht in ${found.total === 1 ? 'einem Schritt' : `${found.total.toLocaleString('de-DE')} Schritten`}, gesucht über alle Tage, die neuesten zuerst.`)); return; }
  const team = data.teams.find(({ id }) => id === state.team);
  const latest = data.entries.filter(okTeam)[0]?.day, shown = state.day || latest || data.last;
  const mine = data.entries.filter((entry) => okTeam(entry) && (team && !state.day ? true : entry.day === shown));
  const kinds = join(Object.keys(data.kinds).map((key) => [mine.filter((entry) => entry.kind === key).length, kindOf(key).label.toLowerCase()]).filter(([count]) => count).map((pair) => pair.join(' ')));
  let text;
  if (!team && data.summaries[shown]) text = data.summaries[shown];
  else if (!mine.length) text = team && !state.day && team.last_day ? `In diesen ${SPAN} Tagen nichts eingetragen, zuletzt am ${long(team.last_day)}.` : 'Nichts eingetragen.';
  else if (team) text = `${steps(mine.length)} ${state.day ? `am ${long(state.day)}` : `in diesen ${SPAN} Tagen, zuletzt am ${long(latest)}`}: ${kinds}.`;
  else text = `${steps(mine.length)} von ${join([...new Set(mine.map((entry) => entry.team))])}: ${kinds}.`;
  $('intro').replaceChildren(el('h1', {}, team && !state.day ? team.name : `Patch ${short(shown)}`), el('p', {}, text));
}

function matrix() {
  const days = Array.from({ length: SPAN }, (_, index) => shift(data.first, index)), box = $('matrix');
  const active = data.teams.filter((team) => team.id === state.team || data.entries.some((entry) => entry.team_id === team.id));
  const most = Math.max(1, ...active.flatMap((team) => days.map((day) => data.entries.filter((entry) => entry.day === day && entry.team_id === team.id).length)));
  box.style.setProperty('--rows', Math.ceil(most / 3));
  box.replaceChildren(...active.map((team) => {
    const last = team.last_day === data.today ? 'heute aktiv' : team.last_day ? `zuletzt am ${short(team.last_day)}` : 'noch nichts eingetragen';
    return el('div', { class: `lane ${color(team.id)}` },
      el('button', { class: 'nm', type: 'button', 'aria-pressed': String(state.team === team.id), 'data-k': `lane${team.id}`, on: () => change({ team: state.team === team.id ? 0 : team.id }) }, el('b', {}, team.name), el('span', {}, last)),
      el('div', { class: 'days', 'aria-hidden': 'true' }, days.map((day) => el('div', { class: 'cell' }, data.entries.filter((entry) => entry.day === day && entry.team_id === team.id)
        .map((entry) => el('span', { class: !found && okTeam(entry) && okKind(entry) && okDay(entry) ? 'px' : 'px off' }))))));
  }), el('div', { class: 'axis' }), el('div', { class: 'hit', role: 'group', 'aria-label': 'Tag auswählen' }, days.map((day) => el('button', {
    type: 'button', 'aria-pressed': String(state.day === day), 'data-k': `day${day}`, 'aria-label': `${fmt(day, { weekday: 'long', day: 'numeric', month: 'long' })}, ${steps(data.entries.filter((entry) => entry.day === day).length)}`,
    on: () => pickDay(state.day === day ? '' : day) }, `${Number(day.slice(8))}.`))));
  const idle = data.teams.filter((team) => !active.includes(team));
  $('idle').textContent = idle.length ? `In diesen Tagen nichts von ${join(idle.map((team) => team.name + (team.last_day ? ` (zuletzt am ${short(team.last_day)})` : ' (noch nie)')))}.` : '';
}

function filters() {
  const rows = found ? null : data.entries;
  const count = (test) => (rows ? el('small', {}, rows.filter((entry) => okDay(entry) && test(entry)).length) : null);
  const button = (key, on, pick, cls, ...inner) => el('button', { type: 'button', class: cls, 'aria-pressed': String(on), 'data-k': key, on: pick }, ...inner);
  $('teams').replaceChildren(button('team0', !state.team, () => change({ team: 0 }), null, 'Alle Teams', count(okKind)),
    ...data.teams.filter((team) => team.entries || team.id === state.team).map((team) => button(`team${team.id}`, state.team === team.id, () => change({ team: state.team === team.id ? 0 : team.id }), color(team.id), el('i'), team.name, count((entry) => okKind(entry) && entry.team_id === team.id))));
  $('kinds').replaceChildren(button('kind', !state.kind, () => change({ kind: '' }), null, 'Alles', count(okTeam)),
    ...Object.entries(data.kinds).map(([key, kind]) => button(`kind${key}`, state.kind === key, () => change({ kind: state.kind === key ? '' : key }), null, icon(ICONS[kind.icon]), kind.label, count((entry) => okTeam(entry) && entry.kind === key))));
  if (document.activeElement !== $('search')) $('search').value = state.q;
}

const hits = () => (found ? found.entries : data.entries.filter((entry) => okTeam(entry) && okKind(entry) && okDay(entry)));

function now() {
  const team = data.teams.find(({ id }) => id === state.team);
  const parts = [!found && state.day && short(state.day), team?.name, state.kind && kindOf(state.kind).label].filter(Boolean);
  if (!parts.length && !found) { $('now').replaceChildren(); return; }
  const count = found ? found.total : hits().length;
  const step = (by, label, path, off) => el('button', { class: 'ib', type: 'button', 'aria-label': label, 'data-k': `step${by}`, disabled: off ? '' : null, on: () => pickDay(shift(state.day, by)) }, icon(path));
  $('now').replaceChildren(el('div', { class: 'now' }, el('span', {}, found ? [`${count.toLocaleString('de-DE')} Treffer`, ...parts].join(', ') : `${parts.join(', ')}: ${steps(count)}`),
    state.day && !found && el('div', {}, step(-1, 'Einen Tag zurück', LEFT), step(1, 'Einen Tag weiter', RIGHT, state.day >= data.today)),
    el('button', { class: 'lnk', type: 'button', 'data-k': 'reset', on: () => { $('search').value = ''; change({ team: 0, kind: '', day: '', q: '', thread: '' }); } }, 'Aufheben')));
}

function list() {
  const entries = hits(), days = [...new Set(entries.map((entry) => entry.day))], box = $('list');
  if (!entries.length) {
    const nothing = !data.teams.some((team) => team.entries);
    message(nothing ? 'Noch keine Einträge' : 'Nichts dabei', nothing ? 'Sobald ein Team seinen ersten Schritt meldet, steht er hier.' : 'Für diese Auswahl gibt es keinen Eintrag.');
    if (!nothing) box.firstChild.append(...[state.kind && ['Alle Arten zeigen', { kind: '' }], state.team && ['Alle Teams zeigen', { team: 0 }]].filter(Boolean).map(([text, next]) => el('button', { class: 'lnk', type: 'button', on: () => change(next) }, text)));
    if (!nothing && !found) box.append(olderButton());
    return;
  }
  let shown = days;
  if (!showAll && !found && !state.day) {
    let sum = 0;
    shown = days.filter((day) => { const fits = sum < FIRST; sum += entries.filter((entry) => entry.day === day).length; return fits; });
  }
  box.replaceChildren(...shown.map((day) => section(day, entries.filter((entry) => entry.day === day))));
  const rest = days.slice(shown.length);
  if (rest.length) box.append(el('div', { class: 'more' }, el('button', { class: 'lnk', type: 'button', on: () => { showAll = true; render(); } }, `${rest.length > 1 ? `${long(rest.at(-1))} bis ${long(rest[0])}` : long(rest[0])} zeigen, ${steps(entries.filter((entry) => rest.includes(entry.day)).length)}`)));
  else if (found) { if (found.entries.length < found.total) box.append(el('div', { class: 'more' }, el('button', { class: 'lnk', type: 'button', on: moreHits }, `Weitere Treffer zeigen, noch ${found.total - found.entries.length}`))); }
  else if (!state.day) box.append(olderButton());
}
const olderButton = () => el('div', { class: 'more' }, data.older.count ? el('button', { class: 'lnk', type: 'button', on: async () => { await change({ end: shift(data.first, -1), day: '' }); scrollTo(0, 0); } }, `Frühere ${SPAN} Tage zeigen, davor liegen ${steps(data.older.count)}`) : el('p', { class: 'sub' }, 'Davor liegt nichts mehr.'));

async function moreHits() {
  const before = found, params = new URLSearchParams({ q: state.q, ...(state.thread ? { thread: state.thread } : {}), limit: PAGE, offset: found.entries.length });
  const team = data.teams.find(({ id }) => id === state.team);
  if (team) params.set('team', team.name);
  if (state.kind) params.set('kind', state.kind);
  const next = await getJson(`/api/search?${params}`).catch(() => null);
  if (!next || found !== before) return;
  const known = new Set(found.entries.map(({ id }) => id));
  found = { total: next.total, entries: [...found.entries, ...next.entries.filter(({ id }) => !known.has(id))] };
  render();
}

function section(day, entries) {
  const isOpen = (entry) => openRows.get(entry.id) ?? openDays.has(day), all = entries.every(isOpen);
  const toggle = () => { entries.forEach((entry) => openRows.delete(entry.id)); if (all) openDays.delete(day); else openDays.add(day); render(); };
  const groups = data.teams.map((team) => [team, entries.filter((entry) => entry.team_id === team.id)]).filter(([, items]) => items.length);
  return el('section', { class: 'day' },
    el('div', { class: 'dh' }, el('h2', {}, long(day)), el('p', { class: 'sub' }, el('span', {}, `${day === data.today ? 'Heute, ' : ''}${fmt(day, { weekday: 'long' })}`), el('span', {}, steps(entries.length))), el('button', { class: 'lnk', type: 'button', 'data-k': `all${day}`, on: toggle }, all ? 'Details ausblenden' : 'Details zeigen')),
    el('div', { class: 'tms' }, groups.map(([team, items]) => el('div', { class: color(team.id) }, el('h3', {}, team.name, el('span', {}, steps(items.length))), el('div', { class: 'its' }, [items.slice(0, Math.ceil(items.length / 2)), items.slice(Math.ceil(items.length / 2))].map((half) => el('div', {}, half.map((entry) => row(entry, isOpen(entry))))))))));
}

function row(entry, open) {
  const kind = kindOf(entry.kind);
  const toggle = () => { openRows.set(entry.id, !open); render(); };
  const used = counted && entry.at;
  const note = [entry.time && `${entry.time} Uhr`, entry.topic, entry.agent].filter(Boolean).join(' · ');
  const node = el('div', { class: `it${mark === entry.id ? ' hl' : ''}`, 'data-entry': used && entry.id, 'data-session': used && entry.session ? 'yes' : null },
    el('button', { class: 'e', type: 'button', 'aria-expanded': String(open), 'data-k': `row${entry.id}`, on: toggle }, icon(ICONS[kind.icon], kind.label), el('span', {}, el('b', {}, entry.title), (note || used) && el('small', {}, note, used && el('span', { class: 'use', 'data-gap': note ? ' · ' : '' }))), icon(DOWN, '', 'cv')),
    open && el('div', { class: 'dt' }, entry.text && el('p', {}, entry.text),
      entry.links.length > 0 && el('div', {}, entry.links.map((link) => el('a', { href: link.url, target: '_blank', rel: 'noopener noreferrer' }, link.label))),
      used && el('div', {}, el('span', { class: 'used' })),
      el('div', {}, el('span', {}, kind.label), entry.corrected && el('span', {}, 'nachträglich berichtigt'), el('a', { href: `?eintrag=${entry.id}` }, 'Link zum Eintrag'))));
  if (used) showUsage(node);
  return node;
}

let typing;
$('search').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(() => {
  const q = $('search').value.trim().split(/\s+/).slice(0, 12).join(' ');
  if (q !== state.q) change({ q, day: '' }, { replace: Boolean(state.q && q) }); // the first letter is a step of its own for the back button
}, 250); });
addEventListener('popstate', () => { readUrl(); $('search').value = state.q; load(); });
const refresh = () => {
  if (document.hidden || !data || loading) return;
  const fresh = new Date(Date.now() - 15 * 60 * 1000).toISOString();
  for (const [id, used] of usage) if (!used || used.until > fresh) usage.delete(id); // the count comes in a little later than the entry
  load({ quiet: true }).then(() => counted && loadUsage());
};
document.addEventListener('visibilitychange', refresh);
setInterval(refresh, 5 * 60 * 1000);
readUrl();
load();
