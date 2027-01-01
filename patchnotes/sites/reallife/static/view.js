// Turns the answer of /api/patch into what the page draws. No DOM in here.
export const MONTHS = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
export const KINDS = { neu: ['Neu', 'M8 2v12M2 8h12'], geaendert: ['Geändert', 'M2 6h11l-3-3M14 10H3l3 3'], behoben: ['Behoben', 'M2 8.5l4 4 8-9'], offen: ['Offen', 'M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2M8 4.8v3.6l2.4 1.5'] };
export const AHEAD = 7; // days of the next week the timeline still shows
export const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

const norm = (text) => text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
// Only titles and places match in the middle of a word, else "offen" would also find "veröffentlicht".
const plain = (text) => ` ${norm(text).replace(/[^\p{L}\p{N}]+/gu, ' ')}`;
const utc = (day) => { const [y, m, d] = day.split('-').map(Number); return Date.UTC(y, m - 1, d); };
export const isDay = (text) => /^\d{4}-\d{2}-\d{2}$/.test(text);
export const longDate = (day, year) => { const [y, m, d] = day.split('-').map(Number); return `${d}. ${MONTHS[m - 1]}${year ? ` ${y}` : ''}`; };
export const shortDate = (day, year) => { const [y, m, d] = day.split('-').map(Number); return `${d}.${m}.${year ? y : ''}`; };
export const weekName = (week) => `KW ${Number(week.slice(-2))}`;
/** "28. Dezember bis 3. Januar" */
export const range = (from, to) => `${from.slice(0, 7) === to.slice(0, 7) ? `${Number(from.slice(8))}.` : longDate(from)} bis ${longDate(to)}`;

/** The last number in a text like "3,75–4,00 %", and what stands behind it. */
function amount(text) {
  const found = [...text.matchAll(/[-−]?\d[\d.]*(?:,\d+)?/g)].pop();
  return found ? { value: Number(found[0].replace('−', '-').replace(/\./g, '').replace(',', '.')), unit: text.slice(found.index + found[0].length).trim() } : null;
}
function scale(entry) {
  const from = entry.skala_ende && entry.alt && amount(entry.alt), to = from && amount(entry.neu);
  if (!to || Math.min(from.value, to.value) < 0 || Math.max(from.value, to.value) > entry.skala_ende) return null;
  const low = Math.min(from.value, to.value), high = Math.max(from.value, to.value);
  return { low: (low / entry.skala_ende) * 100, rest: ((high - low) / entry.skala_ende) * 100, less: to.value < from.value, end: `${entry.skala_ende.toLocaleString('de-DE')} ${to.unit}`.trim() };
}

export function prepare(data) {
  const year = Number(data.woche.slice(0, 4)), first = utc(data.von), length = 7, days = length + AHEAD;
  const index = (day) => Math.round((utc(day) - first) / 864e5) + 1;
  const dayAt = (number) => new Date(first + (number - 1) * 864e5).toISOString().slice(0, 10);
  const known = data.woche === data.aktuell || data.wochen.some((item) => item.woche === data.woche);
  const today = index(data.heute), current = data.woche === data.aktuell, last = clamp(today, 1, length);
  const show = (day, long) => { const other = Number(day.slice(0, 4)) !== year && (index(day) < 1 || index(day) > days); return long ? longDate(day, other) : shortDate(day, other); };
  const steps = (entry) => entry.schritte.map((step) => {
    const past = step.stand === 'passiert', from = index(step.von), to = past ? Math.min(index(step.bis), Math.max(last, from)) : index(step.bis), exact = isDay(step.datum);
    const at = exact ? from : to > days ? days + 1 : to < 1 ? 0 : Math.round((Math.max(1, from) + to) / 2);
    return { ...step, at, exact, early: at < 1, late: at > days, plan: step.stand === 'geplant', off: step.stand === 'abgesagt', when: exact ? show(step.datum) : step.datum, whenLong: exact ? show(step.datum, true) : step.datum,
      quellen: step.quellen.map((source) => ({ ...source, published: source.veroeffentlicht_am && show(source.veroeffentlicht_am) })),
      before: step.fruehere_termine.map((day) => (isDay(day) ? show(day) : day)) };
  });
  const items = data.eintraege.map((entry) => {
    const list = steps(entry), done = list.filter((step) => step.stand === 'passiert'), start = done[0];
    const category = data.kategorien[entry.kategorie];
    return { ...entry, steps: list, last: Math.max(...done.map((step) => step.at)), date: done.at(-1).when, since: start.early ? start.whenLong : '', until: list.find((step) => step.late && step.plan)?.when || '', scale: scale(entry), category, hue: category.farbton,
      at: entry.lage === 'ort' ? [entry.lon, entry.lat] : null, arc: entry.zweiter_lat == null ? null : [entry.zweiter_lon, entry.zweiter_lat], world: entry.lage === 'weltweit', sky: entry.lage === 'all',
      where: entry.zweiter_ort ? `${entry.ort} und ${entry.zweiter_ort}` : entry.ort,
      head: plain([entry.titel, entry.kurzname, entry.ort, entry.zweiter_ort, entry.suchworte].filter(Boolean).join(' ')),
      all: plain([entry.titel, entry.kurzname, entry.ort, entry.zweiter_ort, entry.suchworte, entry.text, entry.alt, entry.neu, category.name, KINDS[entry.art][0],
        ...list.flatMap((step) => [step.text, step.whenLong, ...step.quellen.map((source) => source.herausgeber)])].filter(Boolean).join(' ')) };
  });
  const newest = new Map();
  for (const item of items) newest.set(item.kategorie, Math.max(newest.get(item.kategorie) ?? -1, item.last));
  const categories = [...newest].sort((a, b) => (data.kategorien[a[0]].rang ?? 100) - (data.kategorien[b[0]].rang ?? 100) || b[1] - a[1]).map(([id]) => ({ id, ...data.kategorien[id] }));
  const coming = data.naechste.map((step) => ({ ...step, hue: data.kategorien[step.kategorie].farbton, when: isDay(step.datum) ? shortDate(step.datum, true) : step.datum, here: items.some((item) => item.id === step.id) }));
  return { known, week: data.woche, from: data.von, to: data.bis, name: weekName(data.woche), nextName: weekName(data.folgende), dayAt, length, days, today, last, current, newest: data.aktuell, updated: data.stand, items, categories, coming, weeks: data.wochen, months: data.monate, lead: data.satz || fallback(items) };
}
function fallback(items) {
  const names = [...items].sort((a, b) => b.hervorheben - a.hervorheben || b.last - a.last).slice(0, 4).map((item) => item.kurzname);
  return names.length > 1 ? `Unter anderem: ${names.join(', ')}.` : '';
}

export function matches(item, { topic, kind, q }) {
  const words = plain(q).trim().split(' ').filter(Boolean);
  return (!topic || item.kategorie === topic) && (!kind || item.art === kind) && words.every((word) => item.all.includes(` ${word}`) || (word.length > 3 && item.head.includes(word)));
}

/** Where the marks and the name of a row stand, in percent of `days`; `width` is the track in px. */
export function track(item, patch, width) {
  const at = (day) => clamp(((day - 0.5) / patch.days) * 100, 0.4, 99.6), px = 100 / width, marks = item.steps.map((step) => ({ step, x: at(step.at) }));
  const first = Math.min(...marks.map((mark) => mark.x)), last = Math.max(...marks.map((mark) => mark.x)), done = at(item.last);
  // the dates at both ends are left out where a mark needs the room; the arrow stays
  const room = (text) => (text.length * 7 + 22) * px, end = (key, near) => { const text = marks.find((mark) => mark.step[key])?.step.when; return text && marks.every((mark) => mark.step.early || mark.step.late || near(mark.x, room(text) + 7 * px)) ? text : ''; };
  const early = end('early', (x, size) => x > size), late = end('late', (x, size) => x < 100 - size);
  const name = item.kurzname.length * 7.4 * px, edge = 13 * px;
  // what is taken: marks, and the dates written at both ends
  const taken = [...marks.map((mark) => [mark.x - 9 * px, mark.x + 9 * px]), ...(early ? [[0, room(early)]] : []), ...(late ? [[100 - room(late), 100]] : [])];
  const now = at(patch.today), free = (x, line) => x >= 0 && x + name <= 100 && taken.every(([a, b]) => x + name < a || x > b) && !(line && patch.today <= patch.days && x < now && x + name > now);
  const spots = [last + edge, ...[...marks].reverse().map((mark) => mark.x + edge), first - edge - name];
  const x = spots.find((spot) => free(spot, true)) ?? spots.find((spot) => free(spot, false)) ?? Math.min(last + edge, 100 - name);
  return { marks, first, last, done, early, late, x: clamp(x, 0, 100) };
}
