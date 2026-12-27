// The usage of a week or a day from /api/usage: over time, by team, model and kind, and by thread.
import { LEFT, RIGHT, dayFrom, el, fmt, getJson, icon, money, shift, tokens } from './lib.js';

const FIRST = 15;
const KINDS = { thread: 'Threads', 'project-chat': 'Projektchats', routine: 'Geplante Aufgaben', alarm: 'Alarme', postbox: 'Postfächer', local: 'Lokale Sitzungen' };
const FILTERS = { team: 'team', kind: 'art', model: 'modell' };
const $ = (id) => document.getElementById(id);

let data = null, request = 0, loading = 0; // loading: what somebody asked for; a refresh must not get ahead of it
const state = { day: '', week: '', team: '', kind: '', model: '' }, all = new Set();

const readUrl = () => {
  const params = new URLSearchParams(location.search), day = dayFrom(params, 'tag');
  Object.assign(state, { day, week: day ? '' : dayFrom(params, 'woche') });
  for (const [name, short] of Object.entries(FILTERS)) state[name] = params.get(short) ?? '';
};
const change = (next) => {
  Object.assign(state, next);
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries({ tag: state.day, woche: state.week, team: state.team, art: state.kind, modell: state.model })) if (value) params.set(name, value);
  history.pushState(null, '', params.size ? `?${params}` : location.pathname);
  all.clear();
  return load();
};
const kindName = (kind) => KINDS[kind] ?? kind ?? 'Unbekannt';
const color = (id) => (id === null ? 'cx' : `c${Math.max(0, data.team_order.indexOf(id)) % 10}`);
const percent = (share) => (share > 0 && share < 0.005 ? '<\u00a01\u00a0%' : `${Math.round(share * 100)}\u00a0%`);
const count = (number, one, many) => (number === 1 ? `1 ${one}` : `${number.toLocaleString('de-DE')} ${many}`);
const year = (day) => (day.slice(0, 4) === data.today.slice(0, 4) ? {} : { year: 'numeric' });
const date = (day, more) => fmt(day, { day: 'numeric', month: 'long', ...year(day), ...more });
const startHour = () => Number(data.from.slice(11, 13));

async function load({ quiet = false } = {}) {
  const mine = ++request, params = new URLSearchParams();
  for (const [name, value] of Object.entries(state)) if (value) params.set(name, value);
  if (!quiet) loading += 1;
  try {
    const next = await getJson(`/api/usage?${params}`);
    if (mine !== request || (quiet && JSON.stringify(next) === JSON.stringify(data))) return;
    data = next;
    render();
  } catch (error) {
    if (mine !== request || quiet) return;
    data = null; // the numbers on show belong to another selection
    $('intro').replaceChildren(el('h1', {}, 'Verbrauch'));
    for (const id of ['range', 'chart', 'now']) $(id).replaceChildren();
    $('parts').replaceChildren(el('section', { class: 'msg', role: 'alert' }, el('h2', {}, 'Der Verbrauch ist gerade nicht abrufbar'),
      el('p', {}, error.message.startsWith('Die Anmeldung') ? error.message : 'Der Zähldienst antwortet nicht. Die Einträge sind davon nicht betroffen.'),
      el('button', { class: 'lnk', type: 'button', on: () => load() }, 'Noch einmal versuchen')));
  } finally {
    if (!quiet) loading -= 1;
  }
}

function render() {
  const focus = document.activeElement?.dataset?.k;
  range(); intro(); chart(); now(); parts();
  if (focus) (document.querySelector(`[data-k="${CSS.escape(focus)}"]`) ?? $('main')).focus({ preventScroll: true });
}

const isDay = () => data.unit === 'hour';
const move = (by) => { const to = shift(data.first, by); return change(isDay() ? { day: to } : { week: to }); };

function range() {
  const by = isDay() ? 1 : 7, name = isDay() ? 'Tag' : 'Woche', end = shift(data.first, startHour() ? 7 : 6), sameMonth = data.first.slice(0, 7) === end.slice(0, 7);
  const text = isDay() ? fmt(data.first, { weekday: 'short', day: 'numeric', month: 'short', ...year(data.first) })
    : `${fmt(data.first, sameMonth ? { day: 'numeric' } : { day: 'numeric', month: 'short' })}${sameMonth ? '.' : ''} – ${fmt(end, { day: 'numeric', month: 'short', ...year(end) })}`;
  const step = (sign, label, path, off) => el('button', { class: 'ib', type: 'button', 'aria-label': label, title: label, 'data-k': `range${sign}`, disabled: off ? '' : null, on: () => move(sign * by) }, icon(path));
  $('range').replaceChildren(step(-1, `${name} davor`, LEFT), el('span', {}, text), step(1, `${name} danach`, RIGHT, data.current));
}

function intro() {
  const { total } = data;
  const when = isDay() ? `${data.first === data.today ? 'Heute' : date(data.first, { weekday: 'long' })}`
    : `Woche ab ${date(data.first, { weekday: 'long' })}${startHour() ? `, ${startHour()} Uhr` : ''}${data.current ? ', läuft noch' : ''}`;
  const tab = (text, on, next) => el('button', { type: 'button', 'aria-pressed': String(on), 'data-k': text, on: () => (on ? null : change(next)) }, text);
  $('intro').replaceChildren(el('h1', {}, money(total.cost_usd)),
    el('div', {}, el('p', {}, `${when}. ${total.requests ? `${count(total.requests, 'Anfrage', 'Anfragen')}, ${tokens(total)}.` : 'Nichts gezählt.'}`), el('p', { class: 'sub' }, 'Listenpreis der Modelle, nicht der bezahlte Betrag.')),
    el('div', { class: 'row span', role: 'group', 'aria-label': 'Zeitraum' }, tab('Woche', !isDay(), { day: '', week: data.first === data.today ? '' : data.first }), tab('Tag', isDay(), { day: data.current ? data.today : data.first, week: '' })));
}

function chart() {
  const most = Math.max(...data.slots.map((slot) => slot.cost_usd)), order = (part) => data.team_order.indexOf(part.team_id);
  const later = (slot) => data.current && slot.slice(0, 10) > data.today;
  $('chart').className = isDay() ? 'chart hours' : 'chart';
  $('chart').style.setProperty('--slots', data.slots.length);
  const top = data.slots.find((slot) => slot.cost_usd === most), readout = el('p', { class: 'read' });
  const read = (slot, cost, lead = '') => { readout.textContent = `${lead}${Number(slot.slice(11, 13))} Uhr: ${money(cost)}`; };
  if (isDay() && most) read(top.slot, most, 'Am meisten um ');
  $('chart').replaceChildren(...(isDay() ? [readout] : []), ...data.slots.map(({ slot, cost_usd: cost, teams }, index) => {
    const bar = el('span', { class: 'col', 'aria-hidden': 'true' }, [...teams].sort((a, b) => order(a) - order(b)).map((part) => {
      const piece = el('i', { class: color(part.team_id) });
      piece.style.setProperty('--h', most ? part.cost_usd / most : 0);
      return piece;
    }));
    if (isDay()) {
      const hour = Number(slot.slice(11, 13)), node = el('button', { type: 'button', 'data-k': `slot${slot}`, 'aria-label': `${hour} Uhr, ${money(cost)}`, on: () => read(slot, cost) }, bar, el('span', { class: 'when' }, hour % 3 ? '' : String(hour)));
      for (const event of ['focus', 'pointerenter']) node.addEventListener(event, () => read(slot, cost));
      return node;
    }
    // A week that starts in the course of a day has only parts of its first and last day.
    const edge = startHour() && (index === 0 ? `ab ${startHour()} Uhr` : index === data.slots.length - 1 && `bis ${startHour()} Uhr`);
    return el('button', { type: 'button', 'data-k': `slot${slot}`, disabled: later(slot) ? '' : null, 'aria-label': `${date(slot, { weekday: 'long' })}${edge ? ` ${edge}` : ''}, ${money(cost)}`, on: () => change({ day: slot, week: '' }) },
      el('span', { class: 'sum' }, cost ? money(cost) : ''), el('span', { class: 'sum round' }, cost ? `${Math.round(cost).toLocaleString('de-DE')}\u00a0$` : ''), bar, el('span', { class: 'when' }, fmt(slot, { weekday: 'short' }), ` ${Number(slot.slice(8))}.`, edge && el('small', {}, ` ${edge}`)));
  }));
}

function now() {
  const names = { team: state.team === '-' ? 'Ohne Zuordnung' : state.team, kind: kindName(state.kind === '-' ? null : state.kind), model: state.model === '-' ? 'Unbekanntes Modell' : state.model };
  const chosen = Object.keys(FILTERS).filter((name) => state[name]);
  $('now').replaceChildren(...(chosen.length ? [el('div', { class: 'now' }, el('span', {}, `${money(data.total.cost_usd)} für`),
    chosen.map((name) => el('button', { class: 'lnk', type: 'button', 'data-k': `off${name}`, 'aria-label': `Filter ${names[name]} aufheben`, on: () => change({ [name]: '' }) }, `${names[name]} ×`)))] : []));
}

// One line: a name, what it is, its share as a bar and a number, and the amount.
function line({ name, note, share, cost, cls, press, href, key }) {
  const track = el('span', { class: 'track', 'aria-hidden': 'true' }, share > 0 && el('i'));
  track.firstChild?.style.setProperty('--share', share);
  const inner = [el('span', { class: 'what' }, el('b', {}, name), note && el('small', {}, note)), track, el('span', { class: 'share' }, percent(share)), el('span', { class: 'cost' }, money(cost))];
  if (press) return el('button', { class: `ln ${cls ?? ''}`, type: 'button', 'aria-pressed': String(press.on), 'data-k': key, on: press.run }, inner);
  return href ? el('a', { class: `ln ${cls ?? ''}`, href, 'data-k': key }, inner) : el('div', { class: `ln ${cls ?? ''}` }, inner);
}
const facet = (title, by, items, label, cls) => el('section', {}, el('h2', {}, title), items.map((item) => {
  const value = item[by] ?? '-', on = state[by] !== '' && state[by].toLowerCase() === value.toLowerCase();
  return line({ name: label(item[by]), share: item.share, cost: item.cost_usd, cls: cls?.(item), key: `${by}${value}`, press: { on, run: () => change({ [by]: on ? '' : value }) } });
}));

function list(title, about, items, shape) {
  if (!items.length) return null;
  const shown = all.has(title) ? items : items.slice(0, FIRST), rest = items.slice(shown.length);
  return el('section', { class: 'part' }, el('div', {}, el('h2', {}, title), el('p', { class: 'sub' }, about)),
    el('div', {}, shown.map((item) => line(shape(item))), rest.length > 0 && el('button', { class: 'lnk', type: 'button', 'data-k': title, on: () => { all.add(title); render(); } },
      `${count(rest.length, 'weitere Zeile', 'weitere Zeilen')} zeigen, zusammen ${money(rest.reduce((sum, item) => sum + item.cost_usd, 0))}`)));
}

function parts() {
  if (!data.total.requests) {
    $('parts').replaceChildren(el('section', { class: 'msg' }, el('h2', {}, 'Nichts gezählt'), el('p', {}, 'Für diese Auswahl liegt kein Verbrauch vor.')));
    return;
  }
  const { entries, after_last_entry: after, without_entry: without } = data.parts;
  const entriesOf = (item) => `/?${new URLSearchParams(item.matched_by === 'session' ? { thread: item.session } : { suche: item.name.split(/\s+/).slice(0, 12).join(' ') })}`;
  $('parts').replaceChildren(
    el('div', { class: 'facets' },
      facet('Teams', 'team', data.teams, (name) => name ?? 'Ohne Zuordnung', (item) => color(item.team_id)),
      facet('Modelle', 'model', data.models, (name) => name ?? 'Unbekannt'),
      facet('Arten', 'kind', data.kinds, kindName),
      el('section', {}, el('h2', {}, 'Einträge'), [['An Einträgen', entries], ['Nach dem letzten Eintrag', after], ['Ohne Eintrag', without]].map(([name, part]) => line({ name, share: part.share, cost: part.cost_usd })))),
    ...[list('Threads', 'Mit mindestens einem Eintrag. Ein Tipp zeigt ihre Einträge.', data.threads, (item) => ({
      name: item.name ?? kindName(item.kind), share: item.share, cost: item.cost_usd, cls: color(item.team_id), href: entriesOf(item),
      note: [item.team, item.entries_in_period < item.entries ? `${item.entries_in_period} von ${count(item.entries, 'Eintrag', 'Einträgen')}` : count(item.entries, 'Eintrag', 'Einträge'), item.after_last_entry_usd >= 0.005 && `${money(item.after_last_entry_usd)} nach dem letzten`].filter(Boolean).join(' · ') })),
    list('Ohne Eintrag', 'Läufe ohne zugeordneten Eintrag, gleiche zusammengefasst.', data.without_entry, (item) => ({
      name: item.name ?? (item.kind ? kindName(item.kind) : 'Ohne Namen'), share: item.share, cost: item.cost_usd, cls: color(item.team_id),
      note: [item.team ?? 'Ohne Zuordnung', item.name && kindName(item.kind), count(item.runs, 'Sitzung', 'Sitzungen')].filter(Boolean).join(' · ') }))].filter(Boolean));
}

addEventListener('popstate', () => { readUrl(); load(); });
const refresh = () => { if (!document.hidden && data && !loading) load({ quiet: true }); };
document.addEventListener('visibilitychange', refresh);
setInterval(refresh, 5 * 60 * 1000);
readUrl();
load();
