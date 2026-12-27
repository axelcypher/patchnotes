import { Component, html, render } from '/static/vendor/preact-htm.js';
import { SYMBOLS } from '/static/symbols.js';
import { Globe } from './globe.js';
import { KINDS, MONTHS, longDate, matches, monthName, prepare, track } from './view.js';

const FEW = 5, LONG = 8; // up to FEW entries stand open and without filters; more than LONG rows are shortened on phones
const STEP = 1500; // ms per entry while the month plays
const paths = { sun: 'M11 3a8 8 0 0 1 0 16z', play: 'M5 2.5v13l11-6.5z', pause: 'M5 3h3v12H5zM11 3h3v12h-3z' };
const Icon = ({ d, size = 16, width = 1.6, label }) => html`<svg width=${size} height=${size} viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width=${width} role=${label ? 'img' : null} aria-label=${label} aria-hidden=${label ? null : 'true'}><path d=${d}/></svg>`;
const Kind = ({ item, plain }) => html`<${Icon} d=${KINDS[item.art][1]} width=${2} label=${plain ? null : KINDS[item.art][0]}/>`;
const Change = ({ item }) => item.alt && html`<span class="df">${item.alt_neu_hinweis && html`<em>${item.alt_neu_hinweis}</em>`}<s>${item.alt}</s><svg width="20" height="12" viewBox="0 0 22 12" fill="none" stroke="currentColor" stroke-width="2" role="img" aria-label="wird zu"><path d="M0 6h20M15 1l5 5-5 5"/></svg><span>${item.neu}</span></span>`;
const Scale = ({ of }) => of && html`<span class="ba" aria-hidden="true"><span>0</span><span class=${of.less ? 'bt less' : 'bt'}><i style=${{ width: `${of.low}%` }}/><i style=${{ width: `${of.rest}%` }}/></span><span>${of.end}</span></span>`;
const Sources = ({ of }) => of.map((source, n) => html`${n ? ', ' : ' '}<a href=${source.url} target="_blank" rel="noopener noreferrer">${source.herausgeber}${source.published && `, ${source.published}`}</a>`);
const stepKey = (step) => `${step.id}-${step.von}-${step.text}`;
const color = (hue) => ({ '--h': hue });
const smooth = () => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');
const address = (query) => { const text = new URLSearchParams(query).toString(); return text ? `/?${text}` : '/'; };
const CLEAN = { topic: '', kind: '', q: '', open: {}, active: 0, playing: false, all: false, coming: '' };

class App extends Component {
  state = { ...CLEAN, patch: null, error: '', day: 1, light: document.documentElement.classList.contains('light'), width: 1000 };
  setBox = (node) => { this.box = node; };
  setCanvas = (node) => { this.canvas = node; };
  setTrack = (node) => {
    this.sizes?.disconnect();
    if (!node) return;
    this.sizes = new ResizeObserver(() => { const width = node.clientWidth; if (width && Math.abs(width - this.state.width) > 4) this.setState({ width }); });
    this.sizes.observe(node);
  };

  componentDidMount() {
    this.open(location.search);
    addEventListener('popstate', () => this.travel());
    document.querySelector('.pl button')?.addEventListener('click', this.theme);
    // a page left open for a long time gets the news when someone looks at it again
    document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - this.loaded > 6e5) this.load(new URLSearchParams(location.search), true); });
  }
  componentDidUpdate() {
    const { patch, light, active, day } = this.state;
    if (!patch || !this.canvas) return;
    if (this.canvas !== this.globe?.canvas) this.globe = new Globe(this.box, this.canvas, { pick: (id) => this.tap(id), clear: () => { this.stop(); this.setState({ active: 0 }); }, touched: () => this.stop() });
    const browsing = this.browsing(), hidden = new Set(patch.items.filter((item) => !matches(item, this.state) || (browsing && item.steps.every((step) => step.at > day))).map((item) => item.id));
    const first = !this.globe.items.length;
    this.globe.pins = new Map([...this.box.querySelectorAll('.pin')].map((pin) => [Number(pin.dataset.id), pin]));
    this.globe.show({ items: patch.items, hidden, active, light });
    if (first && active) this.globe.flyTo(this.item(active));
  }

  // --- loading a month

  open(search) { return this.load(new URLSearchParams(search)); }
  /** Back and forward. Within a month everything stays as it is, only the chosen entry changes; a jump to a heading changes nothing. */
  travel() {
    if (location.search === this.search) return;
    const query = new URLSearchParams(location.search), entry = Number(query.get('eintrag')) || 0, { patch, error } = this.state;
    if (this.busy || error || !patch || (query.get('patch') || patch.newest) !== patch.month || (entry && !this.item(entry))) { this.open(location.search); return; }
    this.search = location.search;
    if (entry) this.pick(entry); else this.back();
    if (entry) this.setState(({ open }) => ({ open: { ...open, [entry]: true } }));
  }
  async load(query, quiet) {
    if (!quiet) { this.search = location.search; this.busy = true; }
    const month = query.get('patch'), entry = Number(query.get('eintrag')) || 0, wanted = (this.wanted = {});
    try {
      const answer = await fetch(`/api/patch?${new URLSearchParams({ ...(month && { monat: month }), ...(entry && { eintrag: entry }) })}`);
      if (!answer.ok) throw new Error(answer.status < 500 ? 'Diesen Patch gibt es nicht.' : 'Der Server meldet einen Fehler.');
      const patch = prepare(await answer.json());
      if (wanted !== this.wanted) return;
      const found = patch.items.some((item) => item.id === entry), ahead = patch.coming.find((step) => step.id === entry);
      if (!quiet && !patch.known) throw new Error('Diesen Patch gibt es nicht.');
      if (!quiet && entry && !found && !ahead) throw new Error('Diesen Eintrag gibt es nicht.');
      this.loaded = Date.now();
      clearTimeout(this.timer);
      document.title = `${document.body.dataset.name} ${patch.month}`;
      this.setState({ ...(quiet ? {} : CLEAN), patch, error: '', day: patch.last, playing: false }, () => {
        if (quiet || !entry) return;
        if (found) this.goto(entry, false);
        else this.setState({ coming: stepKey(ahead) }, () => document.querySelector('.end')?.scrollIntoView({ block: 'start' }));
      });
    } catch (error) {
      if (wanted === this.wanted && !quiet) this.setState({ error: error instanceof TypeError ? 'Der Server ist nicht erreichbar.' : error.message });
    } finally {
      if (wanted === this.wanted) this.busy = false;
    }
  }
  visit = (event, query) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button) return;
    event.preventDefault();
    history.pushState(null, '', address(query));
    this.open(location.search);
    scrollTo({ top: 0, behavior: 'instant' });
  };

  // --- choosing entries and days

  link(id) { const { patch } = this.state; return address({ ...(patch.current ? {} : { patch: patch.month }), eintrag: id }).slice(1); }
  item(id) { return this.state.patch.items.find((item) => item.id === id); }
  browsing() { return this.state.playing || this.state.day !== this.state.patch.last; }
  stop() { clearTimeout(this.timer); if (this.state.playing) this.setState({ playing: false }); }
  pick(id) { clearTimeout(this.timer); this.globe?.flyTo(this.item(id)); this.setState({ active: id, playing: false, day: this.state.patch.last }); }
  /** Chosen on the globe: on small screens the text below it comes into view. */
  tap(id) { this.pick(id); this.reveal(); }
  reveal() { requestAnimationFrame(() => document.querySelector('.cap')?.scrollIntoView({ block: 'nearest', behavior: smooth() })); }
  goto = (id, remember = true) => {
    const { open } = this.state;
    this.pick(id);
    if (remember && this.search !== this.link(id)) { this.search = this.link(id); history.pushState(null, '', `/${this.search}`); }
    this.setState({ open: { ...open, [id]: true }, ...(matches(this.item(id), this.state) ? {} : { topic: '', kind: '', q: '' }) }, () => {
      const row = document.querySelector(`[data-entry="${id}"]`);
      row?.scrollIntoView({ block: innerHeight < 700 ? 'start' : 'center', behavior: smooth() });
      row?.focus({ preventScroll: true });
    });
  };
  toggle(item) {
    const opened = !this.isOpen(item);
    if (opened) { clearTimeout(this.timer); this.globe?.flyTo(item); }
    this.setState(({ open, patch }) => ({ open: { ...open, [item.id]: opened }, ...(opened ? { active: item.id, day: patch.last, playing: false } : {}) }));
  }
  isOpen(item) { return this.state.open[item.id] ?? this.state.patch.items.length <= FEW; }
  onDay(day) { return this.state.patch.items.filter((item) => matches(item, this.state) && item.steps.some((step) => step.at === day)).sort((a, b) => b.hervorheben - a.hervorheben); }
  toDay(day, playing = false, item = this.onDay(day)[0]) {
    this.globe?.flyTo(item);
    this.setState({ day, active: item?.id || 0, playing });
  }
  back = () => { this.stop(); this.globe?.spin(); this.setState({ active: 0, day: this.state.patch.last }); };
  play = () => {
    const { patch, playing, day } = this.state;
    if (playing) { this.stop(); return; }
    const days = [...new Set(patch.items.flatMap((item) => item.steps.map((step) => step.at)))].filter((at) => at > 0 && at <= patch.last).sort((a, b) => a - b);
    const rest = days.filter((at) => at > day), list = (rest.length && day !== patch.last ? rest : days).flatMap((at) => this.onDay(at).map((item) => [at, item]));
    const next = (n) => {
      this.toDay(list[n][0], true, list[n][1]);
      this.timer = n < list.length - 1 ? setTimeout(() => next(n + 1), STEP) : setTimeout(() => this.back(), 2600);
    };
    if (list.length) { next(0); this.reveal(); }
  };
  theme = () => {
    const light = !this.state.light;
    document.documentElement.classList.toggle('light', light);
    try { localStorage.setItem('theme', light ? 'light' : 'dark'); } catch { /* no storage */ }
    this.setState({ light });
  };
  filter(name, value) {
    return (event) => {
      const button = event.currentTarget, row = button.parentElement;
      row.scrollTo({ left: button.offsetLeft - row.offsetLeft - 20, behavior: smooth() });
      this.setState({ [name]: this.state[name] === value ? '' : value });
    };
  }
  reset = () => this.setState({ topic: '', kind: '', q: '' });

  // --- drawing

  render(_, { patch, error, light }) {
    if (error) return html`<div class="rl">${this.bar(light, [])}<main class="w"><section class="msg"><h1>Das hat nicht geklappt</h1><p>${error}</p><p><a class="lnk" href="/">Zum aktuellen Patch</a></p></section></main></div>`;
    if (!patch) return html`<div class="rl"><p class="w wait" role="status">Wird geladen …</p></div>`;
    const some = patch.items.length > 0, more = patch.coming.length > 0 || patch.months.length > 1;
    return html`<div class="rl">
      <header class="hero"><a class="skip" href="#eintraege">Zu den Einträgen</a>
        ${this.bar(light, [...(some ? [['#verlauf', 'Verlauf'], ['#eintraege', 'Einträge']] : []), ...(patch.months.length > 1 ? [['#archiv', 'Archiv']] : [])])}
        <div class="w hg">${this.intro(patch)}
          <div class="globe" ref=${this.setBox}><canvas ref=${this.setCanvas} tabindex="0" role="img" aria-label="Globus mit den Orten der Ereignisse, mit den Pfeiltasten drehbar"/>${patch.items.filter((item) => !item.world).map((item, n) => this.pin(item, n))}</div>
        </div></header>
      ${some && this.timeline(patch)}
      <main class="w" id="eintraege">${some ? this.entries(patch) : html`<section class="msg"><h2>Noch keine Einträge</h2><p>Für ${monthName(patch.month)} ist bisher nichts eingetragen.</p></section>`}
        ${more && html`<div class=${patch.coming.length && patch.months.length > 1 ? 'end' : 'end solo'}>${patch.coming.length > 0 && this.coming(patch)}${patch.months.length > 1 && this.archive(patch)}</div>`}</main>
      <footer class="foot"><div class="w"><span>Quellen stehen bei jedem Schritt.</span><span>Karte: Natural Earth. Orte: <a href="https://www.geonames.org/" target="_blank" rel="noopener noreferrer">GeoNames</a>, CC BY 4.0.</span></div></footer>
    </div>`;
  }
  bar(light, links) {
    return html`<div class="w bar"><a class="logo" href="/" onClick=${(event) => this.visit(event, {})}>${document.body.dataset.name}</a>${links.map(([to, name]) => html`<a href=${to}>${name}</a>`)}
      ${!document.querySelector('.pl') && html`<button class="ib" type="button" aria-label=${light ? 'Dunkles Design einschalten' : 'Helles Design einschalten'} onClick=${this.theme}><svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d=${paths.sun} fill="currentColor"/></svg></button>`}</div>`;
  }
  intro(patch) {
    const { day, playing } = this.state, browsing = this.browsing(), item = this.item(this.state.active);
    const text = day <= patch.length ? longDate(`${patch.month.replace('.', '-')}-${String(day).padStart(2, '0')}`) : '', label = !browsing && patch.current && patch.today === day ? `Heute, ${text}` : text;
    const stand = patch.updated && new Date(patch.updated), count = `${patch.items.length} ${patch.items.length === 1 ? 'Eintrag' : 'Einträge'}`;
    return html`<div class="txt"><h1>Patch ${patch.month}</h1>
      ${patch.lead && html`<p class="lead">${patch.lead}</p>`}
      <p class="meta">${stand ? `Stand ${stand.getDate()}. ${MONTHS[stand.getMonth()]} ${stand.getFullYear()}, ${count}.` : ''}${!patch.current && html` <a href=${address({})} onClick=${(event) => this.visit(event, {})}>Zum aktuellen Patch</a>`}</p>
      ${patch.items.length > 0 && html`<div class="play"><button class="pb" type="button" aria-label=${playing ? 'Anhalten' : `${patch.name} abspielen`} onClick=${this.play}><svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor" aria-hidden="true"><path d=${playing ? paths.pause : paths.play}/></svg></button><div><b>${label}</b><span>${playing ? 'Anhalten' : `${patch.name} abspielen`}</span></div>
        ${patch.last > 1 && html`<input type="range" style=${{ '--p': `${((day - 1) / (patch.last - 1)) * 100}%` }} min="1" max=${patch.last} value=${day} onInput=${(event) => { clearTimeout(this.timer); this.toDay(Number(event.target.value)); }} aria-label=${`Tag im ${patch.name}`} aria-valuetext=${label}/>`}</div>
      <div class=${patch.items.length <= FEW ? 'cap few' : 'cap'} aria-live=${playing ? 'off' : 'polite'}>${browsing ? this.dayList(day) : item ? this.one(item) : this.latest(patch)}</div>`}</div>`;
  }
  line(item, text, current) { return html`<button type="button" key=${item.id} class=${current ? 'ln h cur' : 'ln h'} style=${color(item.hue)} onClick=${() => this.goto(item.id)}><${Kind} item=${item}/><b>${item.kurzname}</b><span>${text}</span></button>`; }
  latest(patch) {
    const list = [...patch.items].sort((a, b) => b.last - a.last || b.hervorheben - a.hervorheben).slice(0, FEW);
    return html`<div class="lat"><p class="hint">Zuletzt dazugekommen</p>${list.map((item) => this.line(item, item.steps.filter((step) => step.stand === 'passiert').pop().text))}</div>`;
  }
  dayList(day) {
    const list = this.onDay(day), { topic, kind, q } = this.state;
    return html`<div class="day">${list.map((item) => this.line(item, item.steps.find((step) => step.at === day).text, item.id === this.state.active))}${!list.length && html`<p class="hint">${topic || kind || q.trim() ? 'An diesem Tag steht nichts zur Auswahl.' : 'An diesem Tag steht nichts im Patch.'}</p>`}<button type="button" class="lnk" onClick=${this.back}>${this.state.patch.current ? 'Zurück zu heute' : 'Zurück zum Monatsende'}</button></div>`;
  }
  one(item) {
    return html`<div class="one h" style=${color(item.hue)}><small><${Kind} item=${item} plain/><span>${KINDS[item.art][0]}, ${item.where}, ${item.date}</span></small><h2>${item.titel}</h2><${Change} item=${item}/><div><button type="button" class="lnk" onClick=${() => this.goto(item.id)}>Eintrag lesen</button><button type="button" class="lnk" onClick=${this.back}>Zur Übersicht</button></div></div>`;
  }
  pin(item, n) {
    const { active, day } = this.state, now = this.browsing() && item.steps.some((step) => step.at === day);
    return html`<button type="button" key=${item.id} data-id=${item.id} class=${`pin h${item.sky ? ' sky' : ''}${active === item.id ? ' act' : ''}${now ? ' new' : ''}`} style=${color(item.hue)} aria-label=${`${item.titel}, ${item.where}`}
      onClick=${(event) => this.tap(event.detail && event.target.tagName !== 'EM' ? this.globe.nearest(event)?.id ?? item.id : item.id)}><u style=${{ animationDelay: `${(n * 0.37) % 3.4}s` }}/><i/><em>${item.kurzname}</em></button>`;
  }

  timeline(patch) {
    const { width, day, all, active, topic, kind, q } = this.state, filtered = !!(topic || kind || q.trim()), at = (n) => ((n - 0.5) / patch.days) * 100, long = patch.items.length > LONG, today = patch.current && patch.today <= patch.days;
    const row = (item) => {
      const line = track(item, patch, width), browsing = this.browsing();
      const state = (step) => `m${step.plan ? ' plan' : ''}${step.off ? ' off' : ''}${step.early ? ' early' : step.late ? ' late' : ''}${browsing && step.at === day ? ' now' : browsing && step.at > day ? ' soon' : ''}`;
      const say = (step) => `${step.whenLong}: ${step.text}${step.off ? ', abgesagt' : ''}`;
      return html`<button type="button" key=${item.id} class=${`r${item.hervorheben ? ' top' : ''}${matches(item, this.state) ? '' : ' dim'}${active === item.id ? ' on' : ''}`} onClick=${() => this.goto(item.id)} aria-label=${`${item.titel}. ${item.steps.map(say).join('. ')}`}>
        <span class="nm"><span>${item.kurzname}</span><small>${item.until ? `${item.date} bis ${item.until}` : item.date}</small></span>
        <span class="tk"><i style=${{ left: `${line.first}%`, width: `${line.done - line.first}%` }}/><i class="pl" style=${{ left: `${line.done}%`, width: `${line.last - line.done}%` }}/>
          ${line.early && html`<span class="eg">${line.early}</span>`}${line.late && html`<span class="eg out">${line.late}</span>`}
          ${line.marks.map(({ step, x }) => html`<span class=${state(step)} style=${{ left: `${x}%` }} title=${say(step)}/>`)}<span class="lb" style=${{ left: `${line.x}%` }}>${item.kurzname}</span></span></button>`;
    };
    const ticks = Array.from({ length: patch.days }, (_, n) => { const number = n + 1, inMonth = number <= patch.length, shown = inMonth ? number : number - patch.length, week = new Date(Date.UTC(patch.year, Number(patch.month.slice(5)) - 1, number)).getUTCDay();
      return html`<span class=${`ax${today && number === patch.today ? ' td' : week % 6 === 0 ? ' we' : ''}${(today && number === patch.today) || ([1, 8, 15, 22].includes(shown) && patch.days - number > 1 && !(today && Math.abs(number - patch.today) < 3)) ? '' : ' min'}`} style=${{ left: `${at(number)}%` }}>${shown}</span>`; });
    return html`<section class="tl" id="verlauf"><div class="w"><div class="hd"><h2>Verlauf</h2><p class="key"><span><i/>passiert</span><span><i class="o"/>geplant</span></p></div>
      <div class=${filtered ? 'tr filtered' : long && !all ? 'tr short' : 'tr'} role="group" aria-label=${`Zeitleiste vom 1. ${patch.name} bis 10. ${patch.nextName}`}>
        <div class="ov" ref=${this.setTrack} style=${{ '--n': patch.days }}><div class="gr"/>${today && html`<div class="fu" style=${{ left: `${(patch.today / patch.days) * 100}%` }}/>`}${(today || this.browsing()) && html`<div class="cu" style=${{ left: `${at(day)}%` }}/>`}</div>
        ${patch.categories.map((category) => { const items = patch.items.filter((item) => item.kategorie === category.id); return html`<div key=${category.id} class=${`lane h${items.some((item) => matches(item, this.state)) ? '' : ' dim'}`} style=${color(category.farbton)}><b><${Icon} d=${SYMBOLS[category.symbol] || SYMBOLS.etikett}/><span>${category.name}</span></b><div>${items.map(row)}</div></div>`; })}
        <div class="axis" aria-hidden="true">${ticks}<b style=${{ left: '0%' }}>${patch.name}</b><b style=${{ left: `${(patch.length / patch.days) * 100}%` }}>${patch.nextName}</b></div>
      </div>${long && !filtered && html`<button type="button" class="lnk mo" aria-expanded=${all} onClick=${() => this.setState({ all: !all })}>${all ? 'Nur Wichtiges zeigen' : `Alle ${patch.items.length} zeigen`}</button>`}</div></section>`;
  }

  entries(patch) {
    const { items, categories } = patch, state = this.state, found = items.filter((item) => matches(item, state)), few = items.length <= FEW;
    const groups = categories.map((category) => ({ ...category, list: found.filter((item) => item.kategorie === category.id).sort((a, b) => b.last - a.last) })).filter((group) => group.list.length);
    const wider = items.filter((item) => matches(item, { q: state.q })).length;
    return html`${!few && this.filters(patch, found)}
      ${groups.map((group) => { const { list } = group, solo = few || list.length === 1, half = solo ? list.length : Math.ceil(list.length / 2);
        return html`<section key=${group.id} class="sec h" style=${color(group.farbton)}><div><h2><${Icon} d=${SYMBOLS[group.symbol] || SYMBOLS.etikett} size=${20}/><span>${group.name}</span></h2><p>${list.length === 1 ? '1 Eintrag' : `${list.length} Einträge`}</p></div>
          <div class=${solo ? 'cols solo' : 'cols'}>${[list.slice(0, half), list.slice(half)].filter((part) => part.length).map((part) => html`<div>${part.map((item) => this.entry(item))}</div>`)}</div></section>`; })}
      ${!found.length && html`<section class="msg"><h2>Nichts gefunden</h2><p>Zu dieser Auswahl steht nichts im Patch.</p>${wider > 0 && html`<button type="button" class="lnk" onClick=${() => this.setState({ topic: '', kind: '' })}>In allen Einträgen zeigen (${wider})</button>`}<button type="button" class="lnk" onClick=${this.reset}>Filter zurücksetzen</button></section>`}`;
  }
  filters({ items, categories }, found) {
    const { topic, kind, q, open } = this.state, count = (filter) => items.filter((item) => matches(item, { q, ...filter })).length, allOpen = found.length > 0 && found.every((item) => open[item.id]);
    const button = (name, value, label, icon, n, hue) => html`<button type="button" key=${value} class=${hue === undefined ? '' : 'h'} style=${color(hue)} disabled=${!n && this.state[name] !== value} aria-pressed=${this.state[name] === value} onClick=${this.filter(name, value)}>${icon}${label}<small>${n}</small></button>`;
    return html`<div class="flt"><div class="row" role="group" aria-label="Nach Thema filtern">${button('topic', '', 'Alle Themen', null, count({ kind }))}${categories.map((category) => button('topic', category.id, category.name, html`<${Icon} d=${SYMBOLS[category.symbol] || SYMBOLS.etikett}/>`, count({ kind, topic: category.id }), category.farbton))}</div>
      <div class="line"><div class="row" role="group" aria-label="Nach Art filtern">${button('kind', '', 'Alles', null, count({ topic }))}${Object.entries(KINDS).filter(([key]) => items.some((item) => item.art === key)).map(([key, [label, d]]) => button('kind', key, label, html`<${Icon} d=${d} width=${2}/>`, count({ topic, kind: key })))}</div>
        <label class="find"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="8" cy="8" r="5"/><path d="M12 12l4 4"/></svg><input type="search" placeholder="Suchen" aria-label="Einträge durchsuchen" maxlength="100" autocomplete="off" value=${q} onInput=${(event) => this.setState({ q: event.target.value })}/></label></div>
      <div class="now2"><span role="status">${found.length === items.length ? `${items.length} Einträge` : `${found.length} von ${items.length} Einträgen`}</span>${found.length > 0 && html`<button type="button" class="lnk" onClick=${() => this.setState({ open: allOpen ? {} : { ...open, ...Object.fromEntries(found.map((item) => [item.id, true])) } })}>${allOpen ? 'Alle zuklappen' : 'Alle aufklappen'}</button>`}${found.length !== items.length && html`<button type="button" class="lnk" onClick=${this.reset}>Filter zurücksetzen</button>`}</div></div>`;
  }
  entry(item) {
    const open = this.isOpen(item);
    return html`<article key=${item.id}><button type="button" class=${`e${item.hervorheben ? ' top' : ''}${this.state.active === item.id ? ' hl' : ''}`} data-entry=${item.id} aria-expanded=${open} onClick=${() => this.toggle(item)}><${Kind} item=${item}/><span><b>${item.titel}</b><${Change} item=${item}/><${Scale} of=${item.scale}/><small>${KINDS[item.art][0]}, ${item.where}, ${item.date}${item.since && `, seit ${item.since}`}</small></span><span class="cv"><${Icon} d="M3 6l5 5 5-5" size=${14} width=${2}/></span></button>
      ${open && html`<div class="dt">${item.text.split(/\n+/).map((part) => html`<p>${part}</p>`)}<ul class="sts">${item.steps.map((step) => html`<li class=${`st${step.plan ? ' plan' : ''}${step.off ? ' off' : ''}`}><b>${step.before.map((day) => html`<s>${day}</s> `)}${step.off ? html`<s>${step.when}</s>` : step.when}</b><span>${step.off ? html`<s>${step.text}</s> Abgesagt.` : step.text}<${Sources} of=${step.quellen}/></span></li>`)}</ul>
        <div class="so">${!item.world && html`<button type="button" class="lnk" onClick=${() => { this.pick(item.id); this.box.scrollIntoView({ block: 'center', behavior: smooth() }); }}>Auf dem Globus zeigen</button>`}<a class="lnk" href=${`/${this.link(item.id)}`}>Link zum Eintrag</a></div></div>`}</article>`;
  }
  coming({ coming }) {
    return html`<section><h2>Nächste Updates</h2><ul>${coming.map((step) => {
      const key = stepKey(step), open = this.state.coming === key;
      return html`<li key=${key} class="h" style=${color(step.hue)}><b>${step.when}</b><div><button type="button" aria-expanded=${step.here ? null : open} onClick=${() => (step.here ? this.goto(step.id) : this.setState({ coming: open ? '' : key }))}><b>${step.kurzname}</b> <span>${step.text}</span></button>
        ${open && html`<div class="mr"><p><strong>${step.titel}</strong></p><p>${step.story}</p><p><${Sources} of=${step.quellen}/></p>${step.monat && html`<a class="lnk" href=${address({ eintrag: step.id })} onClick=${(event) => this.visit(event, { eintrag: step.id })}>In Patch ${step.monat} lesen</a>`}</div>`}</div></li>`;
    })}</ul></section>`;
  }
  archive(patch) {
    return html`<section id="archiv"><h2>${patch.current ? 'Ältere Patches' : 'Alle Patches'}</h2><ul>${patch.months.filter((item) => item.monat !== patch.month).map((item) => html`<li key=${item.monat}><b>${item.monat}</b><span>${item.eintraege ? html`<a href=${address({ patch: item.monat })} onClick=${(event) => this.visit(event, { patch: item.monat })}>${item.satz || monthName(item.monat)}</a> <small>${item.eintraege === 1 ? '1 Eintrag' : `${item.eintraege} Einträge`}</small>` : item.satz}</span></li>`)}</ul></section>`;
  }
}

render(html`<${App}/>`, document.getElementById('app'));
