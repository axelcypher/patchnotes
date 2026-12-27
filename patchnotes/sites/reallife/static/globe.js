// The globe: land, borders, day and night, and the pins that follow it. The page tells it what to show with `show`.
import D3 from '/static/vendor/d3-geo.js';
import { clamp } from './view.js';

const FLY = 900, SIZE = 0.435, EDGE = 1.4; // flight in ms, radius per side length, how far from the middle a pin is still shown
const GRID = D3.geoGraticule().step([15, 15])();
let world;

function line(numbers) {
  let x = 0, y = 0;
  const out = [];
  for (let i = 0; i < numbers.length; i += 2) { x += numbers[i]; y += numbers[i + 1]; out.push([x / 10, y / 10]); }
  return out;
}
async function load() {
  const geo = await (await fetch('/site/geo.json')).json(), cities = [];
  for (let i = 0; i < geo.c.length; i += 3) cities.push([geo.c[i] / 10, geo.c[i + 1] / 10, geo.c[i + 2]]);
  world = { land: { type: 'MultiPolygon', coordinates: geo.l.map((part) => part.map(line)) }, borders: { type: 'MultiLineString', coordinates: geo.b.map(line) }, cities };
}

/** Moves pins that lie on top of each other apart. Fixed for a size, so nothing jumps while the globe turns. */
function spread(items, radius) {
  const gap = 25, px = radius * Math.PI / 180, spots = items.map((item, n) => {
    const [lon, lat] = item.at, x = lon * Math.cos(lat * Math.PI / 180) * px, y = -lat * px;
    return { id: item.id, x0: x, y0: y, x: x + Math.cos(n * 2.4) * 0.01, y: y + Math.sin(n * 2.4) * 0.01 };
  });
  for (let round = 0; round < 160; round++) {
    for (let a = 0; a < spots.length; a++) for (let b = a + 1; b < spots.length; b++) {
      const p = spots[a], q = spots[b], dx = q.x - p.x, dy = q.y - p.y, far = Math.hypot(dx, dy);
      if (far >= gap) continue;
      const push = (gap - far) / 2 / (far || 1);
      p.x -= dx * push; p.y -= dy * push; q.x += dx * push; q.y += dy * push;
    }
    if (round < 120) for (const spot of spots) { spot.x += (spot.x0 - spot.x) * 0.04; spot.y += (spot.y0 - spot.y) * 0.04; }
  }
  return new Map(spots.map((spot) => { const dx = spot.x - spot.x0, dy = spot.y - spot.y0; return [spot.id, Math.hypot(dx, dy) < 3 ? [0, 0] : [dx, dy]]; }));
}

export class Globe {
  constructor(box, canvas, { pick, clear, touched }) {
    Object.assign(this, { box, canvas, pick, clear, touched, pins: new Map(), items: [], hidden: new Set(), rotation: [-6, -24], spinning: true, visible: true, spots: new Map() });
    this.motion = matchMedia('(prefers-reduced-motion: reduce)');
    this.watch = new IntersectionObserver((seen) => { this.visible = seen.at(-1).isIntersecting; if (this.visible) this.loop(); });
    this.watch.observe(box);
    for (const [type, run] of [['pointerdown', this.down], ['pointermove', this.move], ['pointerup', this.up], ['pointercancel', this.up]]) box.addEventListener(type, run.bind(this));
    canvas.addEventListener('keydown', this.keys.bind(this));
    load().then(() => { this.drawn = ''; this.loop(); }, () => {});
    document.fonts?.ready.then(() => { this.widths = null; this.drawn = ''; });
  }
  get still() { return this.motion.matches; }

  show({ items, hidden, active, light }) {
    if (items !== this.items) this.offsets = null;
    if (items !== this.items || light !== this.light) this.widths = null;
    const chosen = items.find((item) => item.id === active);
    Object.assign(this, { items, hidden, active: chosen, light, drawn: '' });
  }
  loop() {
    cancelAnimationFrame(this.request);
    const tick = (now) => { if (!this.visible) return; this.frame(now); this.request = requestAnimationFrame(tick); };
    this.request = requestAnimationFrame(tick);
  }

  frame(now) {
    const passed = Math.min(60, now - (this.last || now));
    if (!this.flight && !this.drag && !this.speed && this.last && now - this.last < 30) return;
    this.last = now;
    if (this.flight) {
      const { start, from, to } = this.flight, part = this.still ? 1 : clamp((now - start) / FLY, 0, 1), eased = part < 0.5 ? 4 * part ** 3 : 1 - (-2 * part + 2) ** 3 / 2;
      this.rotation = [from[0] + (to[0] - from[0]) * eased, from[1] + (to[1] - from[1]) * eased];
      if (part === 1) this.flight = null;
    } else if (this.speed && !this.drag && !this.still) {
      const slower = 0.996 ** passed;
      this.rotation = [this.rotation[0] + this.speed[0] * passed, clamp(this.rotation[1] + this.speed[1] * passed, -70, 70)];
      this.speed = Math.hypot(...this.speed) < 0.002 ? null : this.speed.map((value) => value * slower);
    } else if (this.spinning && !this.drag && !this.still) this.rotation = [this.rotation[0] + passed * 0.0022, this.rotation[1]];
    const size = this.box.clientWidth, ratio = Math.min(2, devicePixelRatio || 1), moving = !this.still && this.active && (this.active.arc || this.active.umlaufbahn || this.active.sky);
    const key = [this.rotation[0].toFixed(2), this.rotation[1].toFixed(2), size, ratio, Math.floor(Date.now() / 6e4)].join();
    if (!size || (key === this.drawn && !moving)) return;
    this.drawn = key;
    this.paint(now, size, ratio);
    this.place(size);
  }
  projection(size) { return D3.geoOrthographic().rotate(this.rotation).translate([size / 2, size / 2]).scale(size * SIZE).clipAngle(90).precision(0.5); }

  paint(now, size, ratio) {
    const { canvas, light, active } = this, g = canvas.getContext('2d'), R = size * SIZE, m = size / 2, P = this.projection(size), path = D3.geoPath(P, g);
    if (canvas.width !== Math.round(size * ratio)) canvas.width = canvas.height = Math.round(size * ratio);
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, size, size);
    const draw = (shape) => { g.beginPath(); path(shape); };
    const glow = (stops, x, y, inner, outer) => { const fill = g.createRadialGradient(x, y, inner, m, m, outer); for (const [at, color] of stops) fill.addColorStop(at, color); return fill; };
    const disc = () => { g.beginPath(); g.arc(m, m, R, 0, 7); };
    g.fillStyle = glow(light ? [[0, '#2b8c8840'], [0.35, '#2b8c8814'], [1, '#6fe0c800']] : [[0, '#6fe0c84d'], [0.35, '#6fe0c81a'], [1, '#6fe0c800']], m, m, R * 0.98, R * 1.13);
    g.fillRect(0, 0, size, size);
    this.tint = active ? `oklch(${light ? '.5 .15' : '.84 .12'} ${active.hue})` : '';
    if (active?.umlaufbahn) this.orbit(g, m, R, now, true);
    g.fillStyle = glow(light ? [[0, '#5fb9b5'], [0.6, '#37898c'], [1, '#1d6066']] : [[0, '#1f6f73'], [0.6, '#0f444a'], [1, '#072327']], m - R * 0.35, m - R * 0.45, R * 0.05, R);
    disc(); g.fill();
    draw(GRID); g.strokeStyle = '#b9f3ea1c'; g.lineWidth = 0.7; g.stroke();
    if (world) {
      draw(world.land); g.fillStyle = glow([[0, '#d9e8b8'], [0.55, '#8fbb8f'], [1, '#3f7566']], m - R * 0.35, m - R * 0.45, R * 0.05, R * 1.05); g.fill();
      g.strokeStyle = '#eafbe455'; g.lineWidth = 0.6; g.stroke();
      draw(world.borders); g.strokeStyle = '#0e414659'; g.stroke();
      this.night(g, P, size, m, R);
    }
    disc(); g.strokeStyle = light ? '#13484d88' : '#a9efe28c'; g.lineWidth = 1.2; g.stroke();
    if (active?.arc) this.arc(g, P, path, now);
    if (active?.umlaufbahn) this.orbit(g, m, R, now, false);
    if (active?.world) for (const more of [0, 5, 10]) { g.beginPath(); g.arc(m, m, R + 4 + more, 0, 7); g.globalAlpha = 0.85 - more * 0.06; g.strokeStyle = this.tint; g.lineWidth = 2; g.stroke(); g.globalAlpha = 1; }
    if (active?.sky) {
      const [x, y] = this.sky(active, size), angle = Math.atan2(y - m, x - m);
      this.dashes(g, now, 40, [3, 9]); g.beginPath(); g.moveTo(x, y); g.lineTo(m + R * Math.cos(angle), m + R * Math.sin(angle)); g.stroke(); g.setLineDash([]);
    }
  }
  /** Day and night by the real time. Drawn small and enlarged, which makes the border soft. */
  night(g, P, size, m, R) {
    const d = new Date(), day = (Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) - Date.UTC(d.getUTCFullYear(), 0, 1)) / 864e5;
    const dark = [-15 * (d.getUTCHours() + d.getUTCMinutes() / 60), 23.4 * Math.cos((2 * Math.PI * (day + 10)) / 365)];
    const small = (this.shade ||= document.createElement('canvas')), k = 1 / 6, side = Math.ceil(size * k), n = small.getContext('2d'), path = D3.geoPath(P, n);
    small.width = small.height = side;
    n.setTransform(k, 0, 0, k, 0, 0); n.fillStyle = '#0000000b';
    for (let r = 92; r > 72; r--) { n.beginPath(); path(D3.geoCircle().center(dark).radius(r)()); n.fill(); }
    n.globalCompositeOperation = 'source-in'; n.fillStyle = '#03141a'; n.fillRect(0, 0, size + 6, size + 6);
    g.save(); g.beginPath(); g.arc(m, m, R, 0, 7); g.clip(); g.globalAlpha = this.light ? 0.7 : 1; g.drawImage(small, 0, 0, side / k, side / k); g.restore();
    const eye = this.eye();
    for (const [x, y, big] of world.cities) {
      if (D3.geoDistance([x, y], dark) > 1.42 || D3.geoDistance([x, y], eye) > 1.5) continue;
      const at = P([x, y]);
      g.fillStyle = big === 2 ? '#ffe9b0' : '#ffdf9ab3'; g.beginPath(); g.arc(at[0], at[1], (big === 2 ? 1.5 : 0.9) * (size / 700), 0, 7); g.fill();
    }
  }
  dashes(g, now, pace, dash) { g.lineCap = 'round'; g.strokeStyle = this.tint; g.lineWidth = 2.2; g.setLineDash(dash); g.lineDashOffset = this.still ? 0 : -now / pace; }
  arc(g, P, path, now) {
    const { arc, at } = this.active, between = D3.geoInterpolate(arc, at);
    this.tint = `oklch(.88 .09 ${this.active.hue})`; // over the globe, which is dark in both designs
    this.dashes(g, now, 45, [2, 8]); g.beginPath(); path({ type: 'LineString', coordinates: Array.from({ length: 60 }, (_, i) => between(i / 59)) }); g.stroke(); g.setLineDash([]);
    if (D3.geoDistance(arc, this.eye()) < 1.5) { const end = P(arc); g.beginPath(); g.arc(end[0], end[1], 5, 0, 7); g.fillStyle = this.tint; g.fill(); }
  }
  orbit(g, m, R, now, back) {
    g.save(); g.translate(m, m); g.rotate(-0.42); g.strokeStyle = this.tint; g.lineWidth = back ? 1.2 : 2; g.globalAlpha = back ? 0.5 : 1;
    g.beginPath(); g.ellipse(0, 0, R * 1.09, R * 0.3, 0, back ? Math.PI : 0, back ? 2 * Math.PI : Math.PI); g.stroke();
    const w = this.still ? 0.9 : (now / 1400) % (2 * Math.PI);
    if (w > Math.PI === back) { g.globalAlpha = 1; g.fillStyle = this.light ? this.tint : '#fff'; g.beginPath(); g.arc(Math.cos(w) * R * 1.09, Math.sin(w) * R * 0.3, 4.5, 0, 7); g.fill(); }
    g.restore();
  }
  eye() { return [-this.rotation[0], -this.rotation[1]]; }
  /** Things in space stand in the four corners beside the globe, one below the other when there are more. */
  sky(item, size) {
    const n = this.items.filter((other) => other.sky).indexOf(item), row = Math.floor(n / 4), edge = (size < 480 ? 0.04 : 0.1) + row * 0.065;
    return [size * (n % 2 ? 0.94 : 0.06), size * (n % 4 < 2 ? edge : 1 - edge)];
  }

  /** Pins and names follow the globe. A name takes the first free place around its pin, and is left out if there is none. */
  place(size) {
    const P = this.projection(size), eye = this.eye(), g = this.canvas.getContext('2d'), taken = [], R = size * SIZE, m = size / 2;
    if (this.offsets?.size !== size) this.offsets = { size, map: spread(this.items.filter((item) => item.at), R) };
    const list = this.items.filter((item) => !item.world).sort((a, b) => (b === this.active) - (a === this.active) || b.hervorheben - a.hervorheben || b.last - a.last);
    this.spots = new Map();
    for (const item of list) {
      const real = item.at ? P(item.at) : this.sky(item, size), [dx, dy] = item.at ? this.offsets.map.get(item.id) : [0, 0], x = real[0] + dx, y = real[1] + dy;
      const on = !this.hidden.has(item.id) && (!item.at || D3.geoDistance(item.at, eye) < EDGE);
      this.spots.set(item.id, { x, y, on });
      if (!on) continue;
      taken.push([x - 7, y - 7, x + 7, y + 7, item.id]);
      if (dx || dy) { g.strokeStyle = '#ffffffb3'; g.lineWidth = 1; g.beginPath(); g.moveTo(...real); g.lineTo(x, y); g.stroke(); g.fillStyle = '#fff'; g.beginPath(); g.arc(real[0], real[1], 1.8, 0, 7); g.fill(); }
    }
    this.widths ||= new Map(list.map((item) => [item.id, this.pins.get(item.id)?.lastElementChild.offsetWidth || 80]));
    for (const item of list) {
      const pin = this.pins.get(item.id);
      if (!pin) continue;
      const { x, y, on } = this.spots.get(item.id), w = this.widths.get(item.id) || 80;
      pin.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
      pin.classList.toggle('far', !on);
      pin.tabIndex = on ? 0 : -1;
      let found = null;
      if (on) {
        const sides = { right: [13, -11], left: [-13 - w, -11], rightDown: [10, 3], leftDown: [-10 - w, 3], rightUp: [10, -25], leftUp: [-10 - w, -25], up: [-w / 2, -33], down: [-w / 2, 11] };
        // farther away with a line to the pin, where many stories share a small area
        for (const down of [30, -46, 46, -62, 62, -78, 78]) for (const [side, dx] of [['Left', -20 - w], ['Right', 20]]) sides[`far${side}${down}`] = [dx, down - 11];
        const order = [...new Set([pin.side, ...(x > m ? ['right', 'left'] : ['left', 'right']), ...Object.keys(sides)])].filter(Boolean);
        for (const side of order) {
          const [dx, dy] = sides[side], box = [x + dx, y + dy, x + dx + w, y + dy + 22, item.id];
          if (box[0] < -4 || box[2] > size + 4 || box[1] < -8) continue;
          // in the light design a name must not leave the globe, the ground outside is light like the name
          if (this.light && item.at && Math.max(Math.hypot(box[0] - m, y + dy + 11 - m), Math.hypot(box[2] - m, y + dy + 11 - m)) > R + 4) continue;
          if (taken.some((other) => other[4] !== item.id && box[0] - 3 < other[2] && box[2] + 3 > other[0] && box[1] + 3 < other[3] && box[3] - 3 > other[1])) continue;
          found = side; taken.push(box);
          if (side.startsWith('far')) { g.strokeStyle = '#ffffff80'; g.lineWidth = 1; g.beginPath(); g.moveTo(x, y); g.lineTo(x + (dx < 0 ? dx + w + 3 : dx - 3), y + dy + 11); g.stroke(); }
          pin.lastElementChild.style.transform = `translate(${dx.toFixed(1)}px,${dy}px)`;
          break;
        }
      }
      pin.side = found;
      pin.classList.toggle('mute', !found);
    }
  }

  /** The pin closest to the finger: in Europe they are close together. */
  nearest(event) {
    const box = this.box.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top;
    return [...this.spots].filter(([, spot]) => spot.on).map(([id, spot]) => ({ id, far: Math.hypot(spot.x - x, spot.y - y) })).sort((a, b) => a.far - b.far)[0];
  }
  flyTo(item) {
    if (!item?.at) return;
    const [lon, lat] = item.arc ? D3.geoInterpolate(item.arc, item.at)(0.5) : item.at, from = this.rotation, turn = ((((-lon - from[0]) % 360) + 540) % 360) - 180;
    Object.assign(this, { flight: { start: performance.now(), from, to: [from[0] + turn, clamp(-lat * 0.75, -58, 58)] }, spinning: false, speed: null });
  }
  spin() { this.spinning = true; }

  down(event) { this.drag = { x: event.clientX, y: event.clientY, from: this.rotation, pin: !!event.target.closest('button') }; }
  move(event) {
    const drag = this.drag;
    if (!drag) return;
    if (!drag.on) {
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 5) return;
      Object.assign(drag, { on: true, from: this.rotation, x: event.clientX, y: event.clientY });
      this.flight = null; this.spinning = false; this.touched();
      this.box.setPointerCapture?.(event.pointerId);
    }
    const k = 57 / (this.box.clientWidth * SIZE), before = this.rotation, time = Math.max(8, event.timeStamp - (drag.time || 0));
    drag.time = event.timeStamp;
    this.rotation = [drag.from[0] + (event.clientX - drag.x) * k, clamp(drag.from[1] - (event.clientY - drag.y) * k, -70, 70)];
    this.speed = [(this.rotation[0] - before[0]) / time, (this.rotation[1] - before[1]) / time];
  }
  up(event) {
    const drag = this.drag;
    this.drag = null;
    if (!drag) return;
    if (drag.on) { if (event.timeStamp - drag.time > 80) this.speed = null; return; }
    if (drag.pin || event.type === 'pointercancel') return;
    const near = this.nearest(event);
    if (near?.far < 26) this.pick(near.id); else { this.spin(); this.clear(); }
  }
  keys(event) {
    const turn = { ArrowLeft: [12, 0], ArrowRight: [-12, 0], ArrowUp: [0, 10], ArrowDown: [0, -10] }[event.key];
    if (!turn) return;
    event.preventDefault();
    this.touched();
    Object.assign(this, { spinning: false, flight: null, speed: null, rotation: [this.rotation[0] + turn[0], clamp(this.rotation[1] + turn[1], -70, 70)] });
  }
}
