// What the pages of this site share.
export const LEFT = 'M10 3L5 8l5 5', RIGHT = 'M6 3l5 5-5 5', DOWN = 'M3 6l5 5 5-5';
export const el = (tag, props = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name === 'on') node.addEventListener('click', value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(name, value);
  }
  node.append(...kids.flat().filter((kid) => kid || kid === 0));
  return node;
};
export const icon = (path, label, cls) => {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), shape = document.createElementNS(NS, 'path');
  const set = { width: 16, height: 16, viewBox: '0 0 16 16', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, ...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': 'true' }), ...(cls ? { class: cls } : {}) };
  for (const [name, value] of Object.entries(set)) svg.setAttribute(name, value);
  shape.setAttribute('d', path); svg.append(shape);
  return svg;
};

// A calendar day from the address, or nothing if it is not one.
export const dayFrom = (params, name) => { const day = params.get(name) ?? ''; return /^\d{4}-\d\d-\d\d$/.test(day) && !Number.isNaN(Date.parse(day)) && shift(day, 0) === day ? day : ''; };

// Calendar days are plain strings (YYYY-MM-DD); UTC only does the arithmetic.
export const asDate = (day) => new Date(day + 'T00:00:00Z');
export const shift = (day, by) => { const date = asDate(day); date.setUTCDate(date.getUTCDate() + by); return date.toISOString().slice(0, 10); };
export const fmt = (day, options) => new Intl.DateTimeFormat('de-DE', { timeZone: 'UTC', ...options }).format(asDate(day));
export const getJson = async (url) => {
  // A login proxy in front answers with a redirect to its login page once the session has ended.
  const response = await fetch(url, { redirect: 'manual' });
  if (response.type === 'opaqueredirect') throw new Error('Die Anmeldung ist abgelaufen. Bitte die Seite neu laden.');
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || response.statusText);
  return body;
};

// Amounts are list prices in US dollars.
export const money = (cost) => (cost > 0 && cost < 0.005 ? '<\u00a00,01\u00a0$' : `${cost.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}\u00a0$`);
const allTokens = (sums) => sums.input_tokens + sums.output_tokens + sums.cache_read_tokens + sums.cache_write_tokens;
export const tokens = (sums) => `${new Intl.NumberFormat('de-DE', { notation: 'compact', maximumFractionDigits: 1 }).format(allTokens(sums))} Tokens`;

document.getElementById('theme').addEventListener('click', () => {
  const light = document.documentElement.classList.toggle('light');
  try { localStorage.setItem('theme', light ? 'light' : 'dark'); } catch { /* stays for this visit */ }
});
