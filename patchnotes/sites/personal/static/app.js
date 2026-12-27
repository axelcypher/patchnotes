import { Component, html, render } from '/static/vendor/preact-htm.js';
import { SYMBOLS } from '/static/symbols.js';
import { CHANGES, count, norm, prepare } from './view.js';

const PHONE = 4, FUSES = 14, PER_DAY = 8; // fuses first shown on a phone and elsewhere; changes shown per day
const TABS = { now: ['Aktuell', (item) => item.live], open: ['Zu tun', (item) => item.state === 'open'], wait: ['Wartet', (item) => item.state === 'wait'], snooze: ['Zurückgestellt', (item) => item.state === 'snooze'], done: ['Erledigt', (item) => item.state === 'done'], drop: ['Verworfen', (item) => item.state === 'drop'] };
const SAID = { erledigt: 'erledigt', verworfen: 'verworfen', offen: 'wieder zu tun' };
const CLEAN = { tab: 'now', topic: 0, q: '' };
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches, smooth = () => (calm() ? 'auto' : 'smooth');
const Icon = ({ d, size = 16, width = 2, label }) => html`<svg width=${size} height=${size} viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width=${width} stroke-linejoin="round" role=${label ? 'img' : null} aria-label=${label} aria-hidden=${label ? null : 'true'}><path d=${d}/></svg>`;
const Text = ({ on, children, ...more }) => html`<button type="button" class=${on || 'lnk'} ...${more}>${children}</button>`;
const Source = ({ of }) => (of.link ? html`<a href=${of.link} target="_blank" rel="noopener noreferrer">${of.name}</a>` : html`<span>${of.name}</span>`);
const Step = ({ of }) => html`${of.from && html`<s>${of.from}</s> <span class="ar" role="img" aria-label="wird zu">→</span> <strong>${of.to}</strong>`}`;

class App extends Component {
  state = { ...CLEAN, data: null, error: '', open: {}, put: 0, until: '', cut: 0, toast: null, all: false, older: false, days: {}, months: {} };

  componentDidMount() {
    this.load();
    document.querySelector('#theme')?.addEventListener('click', this.theme);
    const again = () => { if (!document.hidden && Date.now() - this.loaded > 6e4 && !this.state.cut) this.load(true); };
    document.addEventListener('visibilitychange', again);
    setInterval(again, 3e5);
  }

  // --- data

  async ask(path, body) {
    const answer = await fetch(path, { redirect: 'manual', ...(body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) });
    if (answer.type === 'opaqueredirect' || answer.status === 401) throw new Error('Die Anmeldung ist abgelaufen. Bitte die Seite neu laden.'); // the login in front of the page
    const stale = answer.status === 400 || answer.status === 404; // someone else was faster
    if (!answer.ok) throw Object.assign(new Error(stale ? 'Der Vorgang wurde inzwischen geändert. Bitte noch einmal versuchen.' : answer.status === 403 ? 'Der Server hat die Änderung abgelehnt.' : 'Der Server meldet einen Fehler.'), { stale });
    return answer.json();
  }
  async load(quiet) {
    const wanted = (this.wanted = {});
    try {
      const data = prepare(await this.ask('/api/matters'));
      if (wanted !== this.wanted) return;
      this.loaded = Date.now();
      document.title = `${document.body.dataset.name} ${data.title}`;
      this.setState({ data, error: '' });
      return true;
    } catch (error) {
      if (wanted === this.wanted && !quiet) this.setState({ error: error instanceof TypeError ? 'Der Server ist nicht erreichbar.' : error.message });
      return false;
    }
  }
  async set(item, status, until) {
    if (this.busy) return;
    this.busy = true;
    const keys = document.activeElement?.matches(':focus-visible');
    clearTimeout(this.timer);
    this.setState({ put: 0, toast: null, cut: status === 'erledigt' ? item.id : 0 });
    try {
      const wait = status === 'erledigt' && !calm() ? new Promise((done) => { setTimeout(done, 750); }) : null;
      const answer = await this.ask('/api/status', { id: item.id, revision: item.revision, status, ...(until && { zurueckgestellt_bis: `${until}T09:00` }) });
      await wait;
      const fresh = await this.load(true);
      this.setState(({ open }) => ({ open: { ...open, [item.id]: false } }));
      const past = until && item.due && !item.late && until > item.due.slice(0, 10) ? ', das ist nach der Frist' : '';
      this.say(`${item.titel}: ${until ? `zurückgestellt bis ${this.state.data.short(until)}${past}` : SAID[status]}${fresh ? '' : '. Gespeichert, aber die Liste ließ sich nicht neu laden.'}`, { item, revision: answer.revision }, keys);
    } catch (error) { await this.failed(error); }
    this.busy = false;
    this.setState({ cut: 0 });
  }
  undo = async () => {
    const { undo: { item, revision } } = this.state.toast;
    this.setState({ toast: null });
    try {
      await this.ask('/api/status', { id: item.id, revision, status: item.status, zuruecknehmen: !item.geschuetzt, ...(item.zurueckgestellt_bis && { zurueckgestellt_bis: item.zurueckgestellt_bis }) });
      await this.load(true);
      document.querySelector(`#v-${item.id} button`)?.focus({ preventScroll: true });
    } catch (error) { await this.failed(error); }
  };
  async failed(error) {
    const fresh = await this.load(true), lost = error instanceof TypeError; // no answer: it may have been stored all the same
    this.say(!lost && error.stale !== false ? error.message : `${lost ? 'Der Server hat nicht geantwortet.' : error.message} ${fresh ? 'Die Liste zeigt den gespeicherten Stand.' : 'Ob die Änderung gespeichert ist, zeigt sich nach dem Neuladen.'}`);
  }
  say(text, undo, focus) {
    this.setState({ toast: { text, undo } }, () => focus && document.querySelector('.ts button')?.focus({ preventScroll: true }));
    const hide = () => { if (document.querySelector('.ts button:focus-visible')) this.later(hide); else this.setState({ toast: null }); };
    this.later(hide);
  }
  later(task) {
    clearTimeout(this.timer);
    this.timer = setTimeout(task, 9000);
  }

  // --- moving around

  theme = () => {
    const light = document.documentElement.classList.toggle('light');
    try { localStorage.setItem('theme', light ? 'light' : 'dark'); } catch { /* no storage */ }
  };
  goto(id) {
    this.setState(({ open }) => ({ ...CLEAN, open: { ...open, [id]: true } }), () => {
      const row = document.getElementById(`v-${id}`);
      row?.scrollIntoView({ block: innerHeight < 700 ? 'start' : 'center', behavior: smooth() });
      row?.querySelector('button').focus({ preventScroll: true });
    });
  }
  show(item) {
    const past = !item.live && !this.state.data.listed.includes(item) && item.geschlossen.slice(0, 7).replace('-', '.');
    if (item.live) this.goto(item.id);
    else if (past) this.setState(({ months }) => ({ ...CLEAN, months: { ...months, [past]: true } }), () => document.getElementById('aelter')?.scrollIntoView({ block: 'start', behavior: smooth() }));
    else this.setState({ ...CLEAN, tab: item.state }, () => document.querySelector('.flt')?.scrollIntoView({ block: 'start', behavior: smooth() }));
  }
  changes = () => this.setState({ q: '' }, () => document.getElementById('aenderungen')?.scrollIntoView({ block: 'start', behavior: smooth() }));
  hit(item) { return norm(this.state.q).split(/\s+/).every((word) => item.text.includes(word)); }

  // --- drawing

  render(_, { data, error, toast }) {
    if (error && !data) return html`<main class="sp"><div class="w msg"><h1>Das hat nicht geklappt</h1><p>${error}</p><${Text} onClick=${() => location.reload()}>Neu laden</${Text}></div></main>`;
    if (!data) return html`<main class="sp"><p class="w msg" role="status">Wird geladen …</p></main>`;
    return html`<div class="sp"><header class="hero"><div class="w">${this.intro(data)}${data.fuses.length > 0 && this.fuses(data)}</div></header>
      ${data.items.length > 0 && html`<main class="w">${this.filters(data)}${this.groups(data)}${!this.state.q.trim() && data.days.length > 0 && this.log(data)}${this.old(data)}
        <div class="ft">Etwas erledigt oder verschoben? Sag es einem Agenten, oder klapp den Vorgang auf.</div></main>`}
      <div class="ts" role="status">${toast && html`<div><span>${toast.text}</span>${toast.undo && html`<button type="button" onClick=${this.undo}>Rückgängig</button>`}</div>`}</div></div>`;
  }
  intro({ title, lead, next, stand, fresh, figures, items }) {
    return html`<div class="intro"><h1>Patch ${title}</h1><div><p class="lead">${lead}</p>
        ${next && html`<button type="button" class="nx" onClick=${() => this.goto(next.id)}><span>Als Nächstes</span><b>${next.title}</b><em>${next.rel}</em></button>`}
        ${items.length > 0 && html`<p class="st">${stand}${fresh > 0 && html`<button type="button" class="nl2" onClick=${this.changes}>${count(fresh, 'Änderung', 'Änderungen')} seit gestern</button>`}</p>`}</div></div>
      ${!document.querySelector('.pl') && html`<${Text} on="lnk th" onClick=${this.theme}>Helles oder dunkles Design</${Text}>`}
      ${items.length > 0 && html`<div class=${figures.some((figure) => String(figure.n).length > 8) ? 'fig big' : 'fig'}>${figures.map((figure) => html`<div class=${figure.cls}><strong class="num">${figure.n}</strong><span class="lg">${figure.text}</span><span class="kz">${figure.brief}</span></div>`)}</div>`}`;
  }
  fuses({ fuses, ticks, reach, beyond, dateless, fresh }) {
    const { all, cut } = this.state, few = fuses.slice(0, PHONE), has = (test) => (test(few) ? '' : 'oph'), shown = all ? fuses : fuses.slice(0, FUSES);
    const rest = [beyond > 0 && `${count(beyond, 'Vorgang liegt', 'Vorgänge liegen')} mehr als vier Wochen voraus.`, dateless > 0 && `${count(dateless, 'Vorgang hat', 'Vorgänge haben')} kein Datum.`].filter(Boolean).join(' ').replace(/Eine Vorgang/g, 'Ein Vorgang');
    return html`<div class="fh"><h2>Zündschnüre</h2><div class="key" aria-hidden="true">
        <span><svg width="38" height="18" viewBox="0 0 38 18"><path d="M10 5.5h28v7H10z" fill="currentColor" opacity=".45"/><path d="M14 12.5l4-7h3l-4 7zM21 12.5l4-7h3l-4 7zM28 12.5l4-7h3l-4 7z" fill="currentColor"/><path d="M9 1v16M1 9h16M3.5 3.5l11 11M14.5 3.5l-11 11" stroke="currentColor" stroke-width="1.6"/></svg>läuft</span>
        <span><svg width="10" height="16"><rect x="1" width="8" height="16" rx="2" fill="currentColor"/></svg>Frist</span>
        ${fuses.some(({ item }) => item.late) && html`<span class="hot"><svg width="34" height="14" viewBox="0 0 34 14" fill="none" stroke="var(--hot)" stroke-width="3"><path d="M2 2l10 10M12 2L2 12M12 7h22"/></svg>überfällig</span>`}
        ${fuses.some((fuse) => fuse.event) && html`<span class=${has((list) => all || list.some((fuse) => fuse.event))}><svg width="14" height="14"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="2.5"/></svg>Termin</span>`}
        ${fuses.some((fuse) => fuse.pause) && html`<span class=${has((list) => all || list.some((fuse) => fuse.pause))}><svg width="10" height="14"><path d="M2 0v14M8 0v14" stroke="currentColor" stroke-width="3"/></svg>Pause bis</span>`}
        ${fuses.some(({ item }) => item.state === 'wait') && html`<span class=${`wait ${has((list) => all || list.some(({ item }) => item.state === 'wait'))}`}><span class="rope kr"/>wartet, dann nachfragen</span>`}</div></div>
      <div class=${all ? 'fz' : 'fz sh'} style=${{ '--q': String(reach) }}><div class="ax" aria-hidden="true">${ticks.map((tick) => html`<i class=${tick.cls} style=${{ left: tick.x }}/><span class=${tick.cls} style=${{ left: tick.x }}>${tick.text}</span>`)}</div>
        ${shown.map((fuse, n) => this.fuse(fuse, n, cut))}</div>
      <div class="mr">${(fuses.length > PHONE) && html`<${Text} on=${fuses.length > FUSES ? 'lnk mb wide' : 'lnk mb'} aria-expanded=${all} onClick=${() => this.setState({ all: !all })}>${all ? 'Weniger anzeigen' : `Alle ${fuses.length} anzeigen`}</${Text}>`}${fresh > 0 && html`<${Text} on="lnk mb" onClick=${this.changes}>${count(fresh, 'Änderung', 'Änderungen')} seit gestern</${Text}>`}</div>
      ${rest && html`<p class="nb">${rest}</p>`}`;
  }
  fuse(fuse, n, cut) {
    const { item } = fuse;
    return html`<button type="button" key=${item.id} class=${`fr ${item.tone}${!this.state.all && n >= PHONE ? ' mo' : ''}${item.state === 'open' ? '' : ' dim'}${cut === item.id ? ' cut' : ''}${this.hit(item) ? '' : ' off'}`} onClick=${() => this.goto(item.id)} aria-label=${fuse.label}><b>${item.titel}</b><span class="tr"><span class="nl" style=${{ left: fuse.now }}/>
      ${fuse.cross && html`<span class="over" style=${{ left: fuse.x, width: fuse.gone }}/><svg class="boom" style=${{ left: fuse.x }} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="4" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>`}
      ${fuse.edge && html`<span class="over" style=${{ left: '0%', width: fuse.now }}/><span class="edge"><svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="3.4" aria-hidden="true"><path d="M2 2l10 10M12 2L2 12"/></svg>${fuse.edge}<svg width="9" height="14" viewBox="0 0 9 14" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M1 12L4 2M5 12L8 2"/></svg></span>`}
      ${fuse.rest && html`<span class="rope" style=${{ left: fuse.now, width: fuse.left }}/><span class="cap" style=${{ left: fuse.cap }}/>`}
      ${fuse.pause && html`<span class="pz" style=${{ left: fuse.pause }}/>`}${fuse.event && html`<span class="ev" style=${{ left: fuse.event }}/>`}
      ${fuse.lit && html`<svg class="sprk" style=${{ left: fuse.now }} viewBox="0 0 34 34" aria-hidden="true"><circle class="g" cx="17" cy="17" r="10" fill="currentColor" opacity=".28"/><path class="r" d="M17 5v24M5 17h24M9 9l16 16M25 9L9 25" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="17" cy="17" r="4" fill="var(--core)"/><circle class="p" cx="12" cy="11" r="1.3" fill="currentColor"/><circle class="p p2" cx="15" cy="9" r="1" fill="currentColor"/></svg>`}</span><em>${fuse.rel}</em></button>`;
  }
  filters({ listed, categories }) {
    const { tab, topic, q } = this.state, found = listed.filter((item) => this.hit(item)), here = found.filter(TABS[tab][1]);
    const topics = categories.map((category) => ({ ...category, n: here.filter((item) => item.kategorie === category.id).length })).filter((category) => category.n || category.id === topic).sort((a, b) => a.id - b.id);
    return html`<div class="flt"><div class="row rt" role="group" aria-label="Nach Status filtern">${Object.entries(TABS).map(([key, [name, test]]) => html`<button type="button" aria-pressed=${tab === key} onClick=${() => this.setState({ tab: key })}>${name} <small>${found.filter(test).length}</small></button>`)}</div>
      <div class="se"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="7.5" cy="7.5" r="5.5"/><path d="M12 12l5 5"/></svg><input type="search" aria-label="Vorgänge durchsuchen" placeholder="Suchen" maxlength="100" autocomplete="off" value=${q} onInput=${(event) => this.setState({ q: event.target.value })}/>
        ${q && html`<button type="button" class="x" aria-label="Suche löschen" onClick=${(event) => { event.currentTarget.parentNode.querySelector('input').focus(); this.setState({ q: '' }); }}><${Icon} d="M3 3l10 10M13 3L3 13"/></button>`}
        <select class="cs" aria-label="Kategorie" value=${String(topic || '')} onChange=${(event) => this.setState({ topic: Number(event.target.value) })}><option value="">Alle Kategorien</option>${topics.map((category) => html`<option value=${String(category.id)}>${category.name}</option>`)}</select></div>
      ${topics.length > 1 || topic ? html`<div class="row k" role="group" aria-label="Nach Kategorie filtern">${topics.map((category) => html`<button type="button" aria-pressed=${topic === category.id} onClick=${() => this.setState({ topic: topic === category.id ? 0 : category.id })}><${Icon} d=${SYMBOLS[category.symbol] || SYMBOLS.etikett} width=${1.5}/>${category.name} <small>${category.n}</small></button>`)}</div>` : ''}</div>`;
  }
  groups({ listed, groups, old }) {
    const { tab, topic, q } = this.state, list = listed.filter((item) => TABS[tab][1](item) && this.hit(item) && (!topic || item.kategorie === topic));
    if (!list.length && q.trim() && old.some((entry) => entry.list.some((item) => this.hit(item) && (!topic || item.kategorie === topic)))) return html`<div class="no"><h2>Nur in älteren Patches gefunden</h2></div>`;
    if (!list.length) return html`<div class="no"><h2>${q.trim() ? `Nichts zu „${q.trim()}“` : 'Hier ist gerade nichts'}</h2>${(q || topic || tab !== 'now') && html`<${Text} onClick=${() => this.setState(q ? { q: '' } : CLEAN)}>${q ? 'Suche löschen' : 'Alles Aktuelle zeigen'}</${Text}>`}</div>`;
    return groups.map(([name, cls, sub, test]) => { const part = list.filter(test); return part.length > 0 && html`<section key=${name} class="grp"><div class=${cls}><h2>${name}</h2><p class="sub">${sub}</p></div><div>${part.map((item) => this.entry(item))}</div></section>`; });
  }
  entry(item) {
    const open = !!this.state.open[item.id];
    return html`<article key=${item.id} class="en" id=${`v-${item.id}`}><button type="button" class="eb" aria-expanded=${open} onClick=${() => this.setState({ open: { ...this.state.open, [item.id]: !open }, put: 0 })}><span class="tx"><b><span class="tt">${item.titel}</span></b>${item.live && item.naechste_aktion && html`<span class="ac">${item.naechste_aktion}</span>`}${item.humor && html`<span class="hu">${item.humor}</span>`}
        <span class="me"><span class="ct">${item.category.name}</span>${item.live && ['hoch', 'dringend'].includes(item.prioritaet) && !item.urgent && html`<span class="pr">${item.prioritaet}</span>`}<span class="ct">zuletzt ${item.who}</span></span></span>
      <span class="am">${item.amount}<small>${item.amountNote}</small></span><span class=${`dl ${item.tone}`}><span class="rel">${item.rel}</span>${item.date && html`<small>${item.date}</small>`}${item.extra && html`<small>${item.extra}</small>`}</span>
      <svg class=${open ? 'chev up' : 'chev'} width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M5 8l5 5 5-5"/></svg></button>${open && this.detail(item)}</article>`;
  }
  detail(item) {
    const { put, data, cut } = this.state, asking = put === item.id;
    return html`<div class="dt"><div class="dc"><div><h3>Fakten</h3>${item.fakten.split(/\n+/).map((part) => html`<p>${part}</p>`)}</div>
        <div><h3>Verlauf</h3><ul class="hi">${item.steps.map((step) => html`<li><span>${data.short(step.at)}</span><span>${step.text} <${Step} of=${step}/> <small>${step.by}</small></span></li>`)}</ul></div></div>
      <div class="dc"><div><h3>Daten</h3><dl>${item.data.map(([name, value]) => html`<dt>${name}</dt><dd>${value}</dd>`)}</dl></div><div><h3>Quellen</h3><div class="src">${item.sources.map((source) => html`<${Source} of=${source}/>`)}</div></div></div>
      ${cut === item.id ? html`<div class="snip" aria-hidden="true"><i class="rope"/><i class="rope"/></div>` : html`<div class="act">${item.live && html`<${Text} on="bt" onClick=${() => this.set(item, 'erledigt')}>Erledigt</${Text}><${Text} on="bt" aria-expanded=${asking} onClick=${() => this.setState({ put: asking ? 0 : item.id, until: '' }, () => document.querySelector('.sz')?.scrollIntoView({ block: 'nearest', behavior: smooth() }))}>${item.state === 'snooze' ? 'Pause ändern' : 'Zurückstellen'}</${Text}>`}
        ${item.state !== 'open' && html`<${Text} on="bt" onClick=${() => this.set(item, 'offen')}>${{ snooze: 'Jetzt zurückholen', wait: 'Wieder zu tun' }[item.state] || 'Wieder öffnen'}</${Text}>`}${item.live && html`<${Text} on="bt" onClick=${() => this.set(item, 'verworfen')}>Verwerfen</${Text}>`}</div>`}
      ${asking && html`<div class="sz"><p>${item.late ? 'Die Frist ist schon vorbei. Zurückstellen ändert daran nichts.' : `${item.due ? `Die Frist bleibt: ${data.full(item.due)}${item.due.includes('T') ? '.' : ''} ` : ''}Der Vorgang rückt so lange ans Ende der Liste und kommt um 09:00 zurück.`}</p>${data.options(item).map((option) => html`<${Text} onClick=${() => this.set(item, 'zurueckgestellt', option.day)}>${option.text}</${Text}>`)}
        <form onSubmit=${(event) => { event.preventDefault(); const day = event.currentTarget.elements.bis.value; if (day >= data.tomorrow) this.set(item, 'zurueckgestellt', day); }}><label>oder bis <input type="date" name="bis" required onInput=${(event) => this.setState({ until: event.target.value })} min=${data.tomorrow} max="2199-12-31"/></label><button type="submit" class="lnk">Zurückstellen</button></form>${item.due && !item.late && this.state.until > item.due.slice(0, 10) && html`<p class="hot">Das ist nach der Frist.</p>`}</div>`}</div>`;
  }
  log({ days }) {
    const { older, days: whole } = this.state, used = Object.entries(CHANGES).filter(([key]) => days.some((entry) => entry.steps.some((step) => step.kind === key)));
    return html`<section class="grp" id="aenderungen"><div><h2 class="t0">Änderungen</h2><p class="sub">Die letzten fünf Tage</p><ul class="lk">${used.map(([, [name, d, cls]]) => html`<li class=${cls}><${Icon} d=${d}/>${name}</li>`)}</ul>${days.some((entry) => entry.steps.some((step) => step.by.endsWith('für dich'))) && html`<p class="fd">„für dich“ heißt: Du hast es gesagt, ein Agent hat es eingetragen.</p>`}</div>
      <div class=${`cl${older ? '' : ' kz2'}${days.length === 1 ? ' one' : ''}`}>${days.map((entry) => { const shown = whole[entry.day] ? entry.steps : entry.steps.slice(0, PER_DAY);
        return html`<div key=${entry.day}><h3>${entry.name}</h3><ul>${shown.map((step) => html`<li class=${CHANGES[step.kind][2]}><${Icon} d=${CHANGES[step.kind][1]} label=${CHANGES[step.kind][0]}/><span><button type="button" class="tl" onClick=${() => this.show(step.item)}>${step.title}</button> <small>${step.by}</small>${step.from && html`<br/><${Step} of=${step}/>`}</span></li>`)}</ul>
          ${shown.length < entry.steps.length && html`<${Text} onClick=${() => this.setState({ days: { ...whole, [entry.day]: true } })}>${entry.steps.length - shown.length} weitere anzeigen</${Text}>`}</div>`; })}${!older && days.length > 2 && html`<${Text} on="lnk mb" onClick=${() => this.setState({ older: true })}>Ältere Änderungen anzeigen</${Text}>`}</div></section>`;
  }
  old({ old, short }) {
    const { months, q, topic } = this.state, found = old.map((entry) => ({ ...entry, list: entry.list.filter((item) => this.hit(item) && (!topic || item.kategorie === topic)) })).filter((entry) => entry.list.length);
    if (!found.length) return null;
    return html`<section class="grp" id="aelter"><div><h2 class="t0">Ältere Patches</h2></div><div>${found.map((entry) => { const open = !!q.trim() || !!months[entry.name];
      return html`<div class="old" key=${entry.name}><button type="button" aria-expanded=${open} onClick=${() => this.setState({ months: { ...months, [entry.name]: !open } })}><b>${entry.name}</b><span>${entry.text}</span></button>${open && html`<ul>${entry.list.map((item) => html`<li class=${item.tone}><${Icon} d=${CHANGES[item.state][1]} label=${CHANGES[item.state][0]}/><span>${item.titel} <small>${short(item.geschlossen)}${item.amount && `, ${item.amount}`}, ${item.steps[0].by}</small></span></li>`)}</ul>`}</div>`; })}</div></section>`;
  }
}

render(html`<${App}/>`, document.getElementById('app'));
