// Turns the answer of /api/matters into what the page draws. No DOM in here. All times are wall clock times of the server's zone.
export const MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
const DAYS = ['Sonntag', 'Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag'];
const NUMBERS = ['Keine', 'Eine', 'Zwei', 'Drei', 'Vier', 'Fünf', 'Sechs', 'Sieben', 'Acht', 'Neun', 'Zehn', 'Elf', 'Zwölf'];
export const CHANGES = { new: ['neu', 'M8 2v12M2 8h12', 'calm'], change: ['geändert', 'M2 5h11l-3-3M14 11H3l3 3', 'warm'], done: ['erledigt', 'M2 8.5l4 4 8-9', 'ok'], drop: ['verworfen', 'M3 3l10 10M13 3L3 13', 'calm'] };
export const STATES = { open: 'zu tun', wait: 'wartet', snooze: 'zurückgestellt', done: 'erledigt', drop: 'verworfen' };
const DAY = 864e5, AHEAD = 28; // days the fuses look ahead

const two = (n) => String(n).padStart(2, '0');
export const norm = (text) => text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
/** "2027-02-08" or "2027-02-08T12:00:00+01:00" as milliseconds of its wall clock; a whole day sits at noon. */
export const at = (text) => { const [y, m, d, h = 12, min = 0] = text.slice(0, 16).split(/[-T:]/).map(Number); return Date.UTC(y, m - 1, d, h, min); };
const midnight = (ms) => Math.floor(ms / DAY) * DAY;
export const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
export const count = (n, one, many) => `${n < NUMBERS.length ? NUMBERS[n] : n} ${n === 1 ? one : many}`;
export const month = (text) => text.slice(0, 7).replace('-', '.');

/** The history without what the person took back again right away on the page. */
export function kept(steps) {
  const out = [], snooze = ['status', 'zurueckgestellt_bis'];
  for (const step of steps) {
    const before = out[out.length - 1], same = before && [before, step].every((one) => one.client === 'seite' && !one.neu && one.felder.every((name) => snooze.includes(name)));
    if (same && Date.parse(step.am) - Date.parse(before.am) < 6e4 && before.felder.join() === step.felder.join() && step.felder.every((name) => before.werte[name][0] === step.werte[name][1])) out.pop();
    else out.push(step);
  }
  return out;
}

const money = (value, code) => Number(value).toLocaleString('de-DE', { style: 'currency', currency: code });
/** Everything that says a moment in words, seen from now. */
function calendar(now) {
  const today = midnight(now);
  const diff = (text) => Math.round((midnight(at(text)) - today) / DAY), time = (text) => (text.includes('T') ? `, ${text.slice(11, 16)}` : '');
  const short = (text) => { const d = new Date(at(text)); return `${two(d.getUTCDate())}.${two(d.getUTCMonth() + 1)}.${Math.abs(diff(text)) > 180 ? d.getUTCFullYear() : ''}`; };
  const full = (text) => `${DAYS[new Date(at(text)).getUTCDay()].slice(0, 2)}, ${short(text)}${time(text)}`;
  const rel = (text) => { const n = diff(text); return n < -1 ? `seit ${-n} Tagen` : n === -1 ? 'seit gestern' : n === 0 ? `heute${time(text)}` : n === 1 ? `morgen${time(text)}` : `in ${n} Tagen`; };
  const past = (text) => { const n = diff(text); return n === 0 ? 'heute' : n === -1 ? 'gestern' : short(text); };
  return { now, today, diff, time, short, full, rel, past };
}

/** The fuses with their places on the track, the marks below it and how far a phone looks ahead. */
function fusesOf(sorted, { now, today, diff, short, full, rel }) {
  // fuses: day 0 is seven days ago, the page shows a part of the track (--s is its first day, --r its length)
  const zero = today - 7 * DAY, place = (ms) => `max(0%, min(100%, (${Math.round(((ms - zero) / DAY) * 1000) / 1000} - var(--s)) / var(--r) * 100%))`, dated = sorted.filter((item) => item.due || (item.event && diff(item.event) >= 0));
  const near = dated.filter((item) => item.late || diff(item.due || item.event) <= AHEAD), nowAt = place(now);
  const fuses = near.map((item) => { const main = item.due || item.event, x = place(at(main)), older = item.late && at(item.due) < zero + 2 * DAY; return { item, rel: item.due ? rel(main) : `Termin ${rel(main)}`, label: `${item.titel}, ${item.due ? 'Frist' : 'Termin'} ${full(main)}, ${rel(main)}. Vorgang öffnen`,
    x, now: nowAt, cross: item.late && !older, edge: older ? short(item.due) : '', gone: `max(0px, ${nowAt} - ${x})`, rest: !!item.due && !item.late, left: `max(8px, ${x} - ${nowAt})`, cap: `max(${x}, ${nowAt} + 11px)`, lit: item.state === 'open' && !item.late && !!item.due,
    event: item.event && diff(item.event) >= 0 && diff(item.event) <= AHEAD ? place(at(item.event)) : '', pause: item.state === 'snooze' ? place(at(item.zurueckgestellt_bis)) : '' }; });
  // a phone first shows four fuses, and only as many days as these need
  const reach = Math.max(12.5, ...near.slice(0, 4).map((item) => Math.min(AHEAD, diff(item.event || item.due)) + 6)), step = Math.max(3, Math.floor((reach - 6) / 2.4));
  const mondays = Array.from({ length: AHEAD }, (_, n) => today + (n + 1) * DAY).filter((ms) => new Date(ms).getUTCDay() === 1), tick = (ms, cls) => ({ x: place(ms + DAY / 2), text: short(iso(ms)), cls });
  const ticks = [...mondays.filter((ms) => ms - today > 2 * DAY).map((ms) => tick(ms, 'l')), ...[1, 2].map((n) => tick(today + n * step * DAY, 'k')), { x: nowAt, text: 'heute', cls: 'now' }];
  return { fuses, ticks, reach, beyond: dated.length - near.length };
}

/** The changes of the last five days, newest first. */
function logOf(items, { diff }) {
  const log = new Map();
  for (const item of items) for (const step of item.steps) if (diff(step.at) > -5) { const day = step.at.slice(0, 10); log.set(day, [...(log.get(day) || []), { ...step, item, title: step.kind === 'new' || step.kind === 'done' || step.kind === 'drop' ? item.titel : `${item.titel}: ${step.text}` }]); }
  const dayName = (day) => { const n = diff(day), d = new Date(at(day)); return n === 0 ? 'Heute' : n === -1 ? 'Gestern' : `${DAYS[d.getUTCDay()]}, ${d.getUTCDate()}. ${MONTHS[d.getUTCMonth()]}`; };
  const days = [...log].sort((a, b) => (a[0] < b[0] ? 1 : -1)).map(([day, steps]) => ({ day, name: dayName(day), steps: steps.sort((a, b) => (a.at < b.at ? 1 : -1)) }));
  const fresh = days.filter((entry) => diff(entry.day) >= -1).reduce((total, entry) => total + entry.steps.length, 0);
  return { days, fresh };
}

/** What was closed in earlier months. */
function monthsOf(items, current) {
  const closed = (item) => item.geschlossen && month(item.geschlossen);
  const months = [...new Set(items.map(closed).filter((name) => name && name !== current))].sort().reverse();
  return months.map((name) => { const list = items.filter((item) => closed(item) === name).sort((a, b) => (a.geschlossen < b.geschlossen ? 1 : -1)), done = list.filter((item) => item.state === 'done').length, dropped = list.length - done;
    return { name, list, text: [done && count(done, 'Vorgang erledigt', 'Vorgänge erledigt').replace(/^Eine /, 'Ein '), dropped && (done ? `${count(dropped, '', '').trim().toLowerCase().replace(/^eine$/, 'einer')} verworfen` : count(dropped, 'Vorgang verworfen', 'Vorgänge verworfen').replace(/^Eine /, 'Ein '))].filter(Boolean).join(', ') + '.' }; });
}

export function prepare(data) {
  const now = at(data.jetzt), clock = calendar(now), { today, diff, time, short, full, rel, past } = clock;
  // From Friday on "this week" would be over before it helps, then the next one counts too.
  const weekday = new Date(now).getUTCDay(), late = weekday === 0 || weekday > 4, left = weekday ? 7 - weekday : 0, week = late ? left + 7 : left;
  const sunday = short(iso(today + week * DAY));

  const value = (field, text, code) => {
    if (text === null) return field === 'handlungsfrist' || field === 'ereignisdatum' ? 'unbekannt' : 'ohne';
    return field === 'betrag' ? money(text, code || 'EUR') : field === 'wiederholung' ? repeat(text) : field === 'prioritaet' ? text : short(text) + time(text);
  };
  const say = (step) => {
    if (step.neu) return [{ kind: 'new', text: 'Aufgenommen' }];
    const out = [], { felder, werte } = step;
    if (felder.includes('status') || felder.includes('zurueckgestellt_bis')) {
      const to = werte.status?.[1] ?? 'zurueckgestellt', until = werte.zurueckgestellt_bis?.[1];
      out.push({ kind: { erledigt: 'done', verworfen: 'drop' }[to] || 'change', text: { erledigt: 'Erledigt', verworfen: 'Verworfen', wartet: 'Wartet auf andere', offen: 'Wieder zu tun' }[to] || `Zurückgestellt${until ? ` bis ${short(until)}` : ''}` });
    }
    for (const [field, name] of [['handlungsfrist', 'Frist'], ['ereignisdatum', 'Termin'], ['betrag', 'Betrag'], ['wiederholung', 'Wiederholung'], ['prioritaet', 'Priorität']]) if (felder.includes(field)) out.push({ kind: 'change', text: name, from: value(field, werte[field][0], step.waehrung[0]), to: value(field, werte[field][1], step.waehrung[1]) });
    for (const [field, text] of [['titel', 'Neuer Titel'], ['fakten', 'Fakten geändert'], ['naechste_aktion', 'Nächster Schritt geändert'], ['quellen', 'Quellen geändert'], ['kategorie', 'Andere Kategorie'], ['humor', 'Bemerkung geändert'], ...(felder.includes('betrag') ? [] : [['waehrung', 'Andere Währung']])]) if (felder.includes(field)) out.push({ kind: 'change', text });
    return out.length ? out : [{ kind: 'change', text: 'Geändert' }];
  };
  const by = (step) => { const name = (Object.hasOwn(data.namen, step.client) && data.namen[step.client]) || step.client || 'Agent'; return step.von_hand && step.client !== 'seite' ? `${name} für dich` : name; };

  const items = data.vorgaenge.map((raw) => {
    const category = data.kategorien[raw.kategorie], state = { wartet: 'wait', erledigt: 'done', verworfen: 'drop' }[raw.status] || (raw.wartet_noch ? 'snooze' : 'open'), live = state !== 'done' && state !== 'drop';
    const due = raw.handlungsfrist, event = raw.ereignisdatum, soon = live && due && !raw.ueberfaellig && diff(due) <= week, urgent = state === 'open' && raw.prioritaet === 'dringend', back = raw.betrag < 0;
    const tone = state === 'drop' ? 'calm' : !live ? 'ok' : raw.ueberfaellig || urgent ? 'hot' : state === 'wait' ? 'wait' : soon && state === 'open' ? 'warm' : 'calm';
    const history = kept(raw.verlauf), steps = history.flatMap((step) => say(step).map((part) => ({ ...part, by: by(step), at: step.am }))), last = history[history.length - 1], names = { gmail: 'Mail', kalender: 'Kalender', sonstige: 'Quelle' };
    const same = (type) => raw.quellen.filter((source) => source.typ === type).length;
    return { ...raw, category, state, live, due, event, soon, urgent, tone, late: raw.ueberfaellig, order: due || event ? at(due || event) : Infinity, steps: steps.reverse(),
      who: `${by(last)}, ${past(last.am)}`,
      amount: raw.betrag === null ? '' : `${back ? '+ ' : ''}${money(Math.abs(raw.betrag), raw.waehrung)}`, amountNote: raw.betrag === null ? '' : [back ? 'zurück' : '', raw.wiederholung ? repeat(raw.wiederholung) : ''].filter(Boolean).join(', '),
      rel: !live ? past(raw.geschlossen || raw.angelegt) : state === 'snooze' ? `bis ${short(raw.zurueckgestellt_bis)}` : due ? rel(due) : event ? `Termin ${diff(event) < 0 ? `war ${short(event)}` : rel(event)}` : 'ohne Frist',
      date: !live ? STATES[state] : due ? `${state === 'wait' ? 'Nachfragen' : 'Frist'} ${full(due)}` : event ? full(event) : '',
      extra: !live ? '' : state === 'snooze' && due ? `Frist ${rel(due)}` : due && event ? `Termin ${short(event)}` : '',
      sources: raw.quellen.map((source, n) => ({ link: source.link, name: names[source.typ] + (same(source.typ) > 1 ? ` ${raw.quellen.slice(0, n + 1).filter((other) => other.typ === source.typ).length}` : '') })),
      data: [['Status', STATES[state] + (state === 'snooze' ? ` bis ${full(raw.zurueckgestellt_bis)}` : !live && raw.geschlossen ? `, ${past(raw.geschlossen)}` : '')], ['Priorität', raw.prioritaet], ['Kategorie', category.name], ...(live || due ? [['Frist', due ? full(due) : 'keine bekannt']] : []),
        ...(event ? [['Termin', `${full(event)}${event.includes('T') ? '' : ', ganztägig'}`]] : []), ...(raw.wiederholung ? [['Wiederholung', repeat(raw.wiederholung)]] : []), ['Geprüft', raw.zuletzt_geprueft ? `${past(raw.zuletzt_geprueft)}${time(raw.zuletzt_geprueft)}` : 'nie']],
      text: norm([raw.titel, raw.naechste_aktion, raw.humor, raw.fakten, category.name, raw.betrag === null ? '' : money(Math.abs(raw.betrag), raw.waehrung)].filter(Boolean).join(' ')) };
  });
  const live = items.filter((item) => item.live), open = live.filter((item) => item.state === 'open'), sorted = [...live].sort((a, b) => b.urgent - a.urgent || a.order - b.order);

  const lateOnes = live.filter((item) => item.late), todays = open.filter((item) => item.due && !item.late && diff(item.due) === 0), weekOnes = open.filter((item) => item.soon);
  const lead = !items.length ? 'Noch keine Vorgänge. Sobald ein Agent etwas einträgt, steht es hier.' : `${lateOnes.length ? count(lateOnes.length, 'Frist ist verstrichen', 'Fristen sind verstrichen') : 'Keine Frist ist verstrichen'}${todays.length ? `, ${todays.length === 1 ? 'eine endet' : `${count(todays.length, '', '').trim().toLowerCase()} enden`} heute.` : '.'}${open.length ? '' : ' Es ist nichts zu tun.'}`;
  const codes = live.filter((item) => item.betrag !== null).map((item) => item.waehrung), code = codes.includes('EUR') ? 'EUR' : codes[0], sum = (list) => money(Math.abs(list.reduce((total, item) => total + Number(item.betrag), 0)), code || 'EUR');
  const bills = live.filter((item) => item.betrag > 0 && item.waehrung === code && item.category.name === 'Rechnungen'), back = live.filter((item) => item.betrag < 0 && item.waehrung === code);
  const figures = [{ n: lateOnes.length, text: 'überfällig', brief: 'überfällig', cls: lateOnes.length ? 'hot' : '' }, { n: weekOnes.length, text: `bis ${late ? sunday : 'Sonntag'} fällig`, brief: `bis ${late ? sunday : 'So.'}`, cls: weekOnes.length ? 'warm' : '' },
    ...(bills.length ? [{ n: sum(bills), text: bills.length === 1 ? 'offene Rechnung' : 'offene Rechnungen', brief: 'Rechnungen', cls: '' }] : []), ...(back.length ? [{ n: sum(back), text: 'zurückzuholen', brief: 'zurückholen', cls: '' }] : [])];

  const current = month(data.jetzt), closed = (item) => item.geschlossen && month(item.geschlossen);
  const checked = items.map((item) => item.zuletzt_geprueft).filter(Boolean).sort().pop();
  const order = (a, b) => (a.live ? a.order - b.order : a.geschlossen < b.geschlossen ? 1 : -1), groups = [
    ['Dringend', 'hot', 'Zuerst erledigen', (item) => item.urgent], ['Überfällig', 'hot', 'Auch aus früheren Monaten', (item) => item.live && item.late && !item.urgent && item.state !== 'snooze'],
    [late ? 'Nächste Tage' : 'Diese Woche', 'warm', `${open.some((item) => item.urgent && item.soon) || lateOnes.length ? 'Außerdem fällig' : 'Fällig'} bis Sonntag, ${sunday}`, (item) => item.state === 'open' && item.soon && !item.urgent], ['Später', '', `Fällig nach dem ${sunday}`, (item) => item.state === 'open' && item.due && !item.late && !item.soon && !item.urgent],
    ['Ohne Frist', '', 'Keine Handlungsfrist bekannt', (item) => item.state === 'open' && !item.due && !item.urgent], ['Wartet', 'wait', 'Andere sind am Zug', (item) => item.state === 'wait' && !item.late], ['Zurückgestellt', '', 'Die Frist läuft weiter', (item) => item.state === 'snooze'],
    ['Erledigt', 'ok', 'In diesem Monat, Älteres unter „Ältere Patches“', (item) => item.state === 'done'], ['Verworfen', '', 'Kein Handlungsbedarf', (item) => item.state === 'drop']];
  const listed = items.filter((item) => item.live || closed(item) === current).sort(order);
  const options = (item) => { const ahead = (8 - (new Date(now).getUTCDay() || 7)) || 7, list = [['Morgen', 1], ['Übermorgen', 2], ['Montag', ahead], ['In einer Woche', 7]].filter(([, n], place_, all) => all.findIndex((other) => other[1] === n) === place_);
    return list.sort((a, b) => a[1] - b[1]).filter(([, n]) => !item.due || item.late || n < diff(item.due)).map(([name, n]) => ({ day: iso(today + n * DAY), text: `${name}, ${short(iso(today + n * DAY))}` })); };
  const { fuses, ticks, reach, beyond } = fusesOf(sorted, clock), { days, fresh } = logOf(items, clock), old = monthsOf(items, current);
  const next = [...open].sort((a, b) => at(a.due || '9999-12-31') - at(b.due || '9999-12-31') || b.urgent - a.urgent).find((item) => item.due && !item.late) || sorted.find((item) => item.state === 'open');
  return { items, listed, groups, fuses, ticks, reach, lead, figures, days, fresh, old, options, next: next && { id: next.id, title: next.titel, rel: next.due ? rel(next.due) : '' }, title: current, stand: `Stand ${short(data.jetzt)}, ${data.jetzt.slice(11, 16)}${checked ? `, zuletzt geprüft ${past(checked)}${time(checked)}` : ''}`,
    beyond, dateless: live.filter((item) => !item.due && !item.event).length, tomorrow: iso(today + DAY), full, short, categories: Object.entries(data.kategorien).map(([id, category]) => ({ id: Number(id), ...category })) };
}

function repeat(rule) {
  const part = (name) => new RegExp(`${name}=([^;]+)`).exec(rule)?.[1], every = parseInt(part('INTERVAL') || 1, 10), kind = part('FREQ');
  if (kind === 'MONTHLY' && every === 3) return 'vierteljährlich';
  if (kind === 'MONTHLY' && every === 6) return 'halbjährlich';
  const names = { DAILY: ['täglich', 'Tage'], WEEKLY: ['wöchentlich', 'Wochen'], MONTHLY: ['monatlich', 'Monate'], YEARLY: ['jährlich', 'Jahre'] }[kind];
  return !names || !(every > 0) ? 'regelmäßig' : every === 1 ? names[0] : `alle ${every} ${names[1]}`;
}
