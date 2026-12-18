// CarPi cluster, Version F2: Version F look + Traffic highway view, built for a Pi 4.
// Static parts are drawn once into hidden layers; each frame only copies them and
// draws the moving parts (bars, numbers, road). No live blur, no per-frame shadows.
(() => {
'use strict';
const cv = document.getElementById('cv'), cx = cv.getContext('2d', {alpha: false});
const CXm = 580, BW = 64, DW = 1161, DH = 527;
const PL = [[356, 413], [246, 228], [326, 105]];
const PR = PL.map(q => [2 * CXm - q[0], q[1]]);
const HEXC = [[421, 105], [739, 105], [819, 228], [709, 413], [451, 413], [341, 228]];
const lerp = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
const along = (p, f) => { f = Math.max(0, Math.min(2, f)); return f <= 1 ? lerp(p[0], p[1], f) : lerp(p[1], p[2], f - 1); };
const spdF = s => s <= 80 ? s / 80 : s <= 120 ? 1 + (s - 80) / 40 * .67 : 1.67 + (Math.min(s, 160) - 120) / 40 * .33;
const rpmF = r => { r /= 1000; return r <= 4 ? r / 4 : 1 + (r - 4) / 3 * .86; };
const spTicks = []; for (let v = 0; v <= 120; v += 10) spTicks.push([spdF(v), v % 20 ? '' : String(v), v % 20 ? 1 : 0]); spTicks.push([spdF(140), '', 1], [spdF(160), '160', 0]);
const rpTicks = []; for (let v = 0; v <= 7000; v += 500) rpTicks.push([rpmF(v), v % 1000 ? '' : String(v / 1000), v % 1000 ? 1 : 0]);
const RED_FROM = rpmF(6500);
const F = (w, s) => `${w} ${s}px "Inter Tight",system-ui,sans-serif`;
const RPM_PER_MPH = [0, 133, 73.5, 47.5, 35];

// ------------------------------------------------------------------ state
const S = {
  // latest values from the car (sim or OBD), exactly as they arrive
  tgt: {rpm: 0, speed: 0, throttle: 0, load: 0, gear: 1, sport: true, cruise_view: false},
  rpm: 0, speed: 0, load: 0,      // smoothed for drawing
  sport: true, sweep: 1, hw: 0, road: 0,
  settings: {mode: 'sport', car: 'gt', volume: 70, sound: true, brightness: 100, speed_limit: 35, highway: true},
  lastData: 0, connected: false,
};

// ------------------------------------------------------------------ layout
let L = null;
function layout() {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const pw = Math.round(innerWidth * dpr), ph = Math.round(innerHeight * dpr);
  cv.width = pw; cv.height = ph;
  let s = ph / DH; if (DW * s > pw) s = pw / DW;
  const Wd = pw / s, Hd = ph / s;
  const extra = (Wd - DW) / 2;
  L = {pw, ph, s, Wd, Hd, OX: extra, OY: (Hd - DH) / 2, DX: Math.max(0, Math.min(extra * .7, 230))};
}
// g: -1 left group, 0 centre, +1 right group (wide screens spread the gauges apart)
function T(c, g = 0) { c.setTransform(L.s, 0, 0, L.s, (L.OX + g * L.DX) * L.s, L.OY * L.s); }
function rectPx(x0, y0, x1, y1, g) {
  const s = L.s, ox = (L.OX + g * L.DX) * s, oy = L.OY * s;
  const x = Math.floor(x0 * s + ox), y = Math.floor(y0 * s + oy);
  return [x, y, Math.ceil(x1 * s + ox) - x, Math.ceil(y1 * s + oy) - y];
}
function mk(w = L.pw, h = L.ph) { const c = document.createElement('canvas'); c.width = Math.max(1, w); c.height = Math.max(1, h); return c; }
function poly(c, pts) { c.beginPath(); pts.forEach((q, i) => c[i ? 'lineTo' : 'moveTo'](q[0], q[1])); }
function rr(c, x, y, w, h, r) { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); }

// ------------------------------------------------------------------ static layers
const LY = {};   // per mode ('s' sport / 'c' comfort): bg, fg, glow; plus scene parts
function buildAll() {
  layout();
  for (const sp of [true, false]) {
    const k = sp ? 's' : 'c';
    LY[k] = {bg: buildBg(sp), fg: buildFg(sp), glow: buildGlow(sp), road: buildRoad(sp)};
  }
  buildScene();
}

function buildBg(sp) {
  const c = mk(), g2 = c.getContext('2d');
  T(g2, 0);
  const x0 = -L.OX, y0 = -L.OY, W = L.Wd, H = L.Hd;
  const bg = g2.createLinearGradient(0, 0, 0, DH); bg.addColorStop(0, '#272b30'); bg.addColorStop(.5, '#1b1e22'); bg.addColorStop(1, '#121416');
  g2.fillStyle = bg; g2.fillRect(x0, y0, W, H);
  const glow = (x, y, r, col) => { const g = g2.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, col); g.addColorStop(1, 'rgba(0,0,0,0)'); g2.fillStyle = g; g2.fillRect(x - r, y - r, r * 2, r * 2); };
  glow(CXm, 470, 330 + L.DX * .6, sp ? 'rgba(170,25,25,.42)' : 'rgba(30,80,160,.3)');
  const v = g2.createRadialGradient(CXm, 260, 200, CXm, 260, 700 + L.DX); v.addColorStop(0, 'rgba(0,0,0,0)'); v.addColorStop(1, 'rgba(0,0,0,.6)');
  g2.fillStyle = v; g2.fillRect(x0, y0, W, H);
  // honeycomb behind the speed
  {
    const h = mk(), hc = h.getContext('2d'), r = 15, dx = r * Math.sqrt(3); T(hc, 0);
    hc.strokeStyle = 'rgba(200,215,230,.55)'; hc.lineWidth = .7;
    for (let y = 60, row = 0; y < 480; y += r * 1.5, row++) for (let x = 280 + (row % 2 ? dx / 2 : 0); x < 880; x += dx) {
      hc.beginPath(); for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k + Math.PI / 6; hc[k ? 'lineTo' : 'moveTo'](x + r * Math.cos(a), y + r * Math.sin(a)); } hc.closePath(); hc.stroke();
    }
    hc.globalCompositeOperation = 'destination-in';
    const m = hc.createRadialGradient(CXm, 250, 20, CXm, 250, 250); m.addColorStop(0, 'rgba(0,0,0,.24)'); m.addColorStop(.6, 'rgba(0,0,0,.08)'); m.addColorStop(1, 'rgba(0,0,0,0)');
    hc.fillStyle = m; hc.fillRect(0, 0, DW, DH);
    g2.setTransform(1, 0, 0, 1, 0, 0); g2.drawImage(h, 0, 0); T(g2, 0);
  }
  // gauge frames (static parts)
  for (const side of [-1, 1]) {
    T(g2, side);
    const P = side < 0 ? PL : PR, inw = -side, off = (q, d) => [q[0] + inw * d, q[1]];
    g2.strokeStyle = 'rgba(210,220,230,.16)'; g2.lineWidth = 1.2; poly(g2, [off(along(P, 0), 120), off(along(P, 1), 88), off(along(P, 2), 88)]); g2.stroke();
    const tl = [P[2][0] + inw * 120, P[2][1]];
    g2.strokeStyle = 'rgba(232,235,240,.92)'; g2.lineWidth = 4.5; g2.lineJoin = 'round'; poly(g2, [P[0], P[1], P[2], tl]); g2.stroke();
    [[0, '#3f7fe0'], [1, '#8aa6d8'], [2, '#e0263a']].forEach(([k, col]) => { g2.fillStyle = col; g2.fillRect(Math.min(tl[0], tl[0] - inw * 44) + k * 15, tl[1] - 1.5, 12, 3); });
    g2.font = F(300, 13); g2.fillStyle = 'rgba(220,225,232,.85)'; g2.textAlign = 'center'; g2.textBaseline = 'alphabetic';
    g2.fillText(side < 0 ? 'mph' : '1/min x1000', side < 0 ? 375 : 768, 97);
  }
  // bottom rails
  T(g2, -1); g2.strokeStyle = 'rgba(225,229,235,.75)'; g2.lineWidth = 3; poly(g2, [[150, 398], [238, 398], [262, 415], [340, 415]]); g2.stroke();
  T(g2, 1); poly(g2, [[1011, 398], [923, 398], [899, 415], [821, 415]]); g2.stroke();
  T(g2, 0);
  const og = g2.createLinearGradient(448, 0, 512, 0); og.addColorStop(0, sp ? '#c8141e' : '#1d5fd0'); og.addColorStop(1, sp ? '#ff8a2a' : '#7cc4ff'); g2.fillStyle = og; g2.fillRect(448, 412, 64, 3.5);
  const og2 = g2.createLinearGradient(712, 0, 648, 0); og2.addColorStop(0, sp ? '#c8141e' : '#1d5fd0'); og2.addColorStop(1, sp ? '#ff8a2a' : '#7cc4ff'); g2.fillStyle = og2; g2.fillRect(648, 412, 64, 3.5);
  // badge
  g2.save(); g2.translate(CXm - 5, 172); g2.transform(1, 0, -.35, 1, 0, 0);
  [['#e9edf2', -26], ['#b9c3cf', -15], [sp ? '#ff3b2f' : '#4d9bff', -4]].forEach(([col, x]) => { g2.fillStyle = col; g2.fillRect(x, -9, 8, 18); }); g2.restore();
  g2.font = F(600, 22); g2.fillStyle = '#f2f4f7'; g2.textAlign = 'left'; g2.textBaseline = 'middle'; g2.fillText('S', CXm + 10, 173);
  g2.textAlign = 'center'; g2.textBaseline = 'alphabetic';
  g2.font = F(400, 16); g2.fillStyle = sp ? '#ff3d52' : '#5aa2ff'; g2.fillText(sp ? 'SPORT' : 'COMFORT', CXm - 7, 452);
  // speed-limit sign + bottom-left info (moves with the left gauge)
  T(g2, -1);
  g2.fillStyle = '#f4f4f2'; g2.beginPath(); g2.roundRect ? g2.roundRect(405, 412, 40, 44, 3) : g2.rect(405, 412, 40, 44); g2.fill();
  g2.strokeStyle = '#111'; g2.lineWidth = 1.2; g2.strokeRect(407.5, 414.5, 35, 39);
  g2.fillStyle = '#111'; g2.font = F(500, 7.5); g2.fillText('SPEED', 425, 423); g2.fillText('LIMIT', 425, 431); g2.font = F(500, 16); g2.fillText(String(S.settings.speed_limit || 35), 425, 450);
  g2.textAlign = 'left'; g2.font = F(400, 13); g2.fillStyle = '#a8d93a'; g2.fillText('AUTO H', 45, 428);
  g2.font = F(300, 22); g2.fillStyle = '#eef0f3'; g2.fillText('409', 120, 440); g2.font = F(300, 15); g2.fillStyle = 'rgba(215,220,226,.8)'; g2.fillText('mi', 160, 440);
  g2.strokeStyle = 'rgba(215,220,226,.8)'; g2.lineWidth = 1.3; g2.strokeRect(47, 443, 9, 12); g2.beginPath(); g2.moveTo(56, 447); g2.lineTo(61, 449); g2.lineTo(61, 455); g2.stroke();
  g2.fillStyle = 'rgba(215,220,226,.8)'; g2.beginPath(); g2.moveTo(66, 450); g2.lineTo(71, 447); g2.lineTo(71, 453); g2.fill();
  g2.font = F(300, 12); g2.fillText('0', 85, 454); g2.fillText('1', 204, 454);
  for (let k = 0; k < 6; k++) { g2.fillStyle = k < 5 ? 'rgba(235,238,242,.9)' : 'rgba(235,238,242,.25)'; g2.save(); g2.translate(96 + k * 17.5, 450); g2.transform(1, 0, -.4, 1, 0, 0); g2.fillRect(0, -2, 15, 4); g2.restore(); }
  // bottom-right info
  T(g2, 1);
  g2.font = F(300, 20); g2.fillStyle = '#eef0f3'; g2.fillText('+ 52', 866, 457); g2.font = F(300, 15); g2.fillStyle = 'rgba(215,220,226,.75)'; g2.fillText('°F', 910, 457);
  [['#3f7fe0', 948], ['#3f7fe0', 962], ['#e8ecf2', 990], [sp ? '#e0263a' : '#3f7fe0', 1012], [sp ? '#e0263a' : '#3f7fe0', 1026]].forEach(([col, x]) => { g2.save(); g2.translate(x, 453); g2.transform(1, 0, -.4, 1, 0, 0); g2.fillStyle = col; g2.fillRect(0, -1.8, 12, 3.6); g2.restore(); });
  const x = 1076, y = 450; g2.strokeStyle = 'rgba(225,229,235,.8)'; g2.lineWidth = 1.4; g2.beginPath();
  g2.moveTo(x - 24, y + 4); g2.lineTo(x - 22, y - 2); g2.lineTo(x - 10, y - 4); g2.lineTo(x - 4, y - 10); g2.lineTo(x + 4, y - 4); g2.lineTo(x + 20, y - 3); g2.lineTo(x + 24, y + 4); g2.closePath(); g2.stroke();
  g2.beginPath(); g2.arc(x - 13, y + 5, 4, 0, 7); g2.moveTo(x + 18, y + 5); g2.arc(x + 14, y + 5, 4, 0, 7); g2.stroke();
  return c;
}

// ticks + red zone + speed-limit marker: drawn over the moving bars
const GBOX = {'-1': [180, 85, 462, 428], '1': [DW - 462, 85, DW - 180, 428]};
function buildFg(sp) {
  const c = mk(), g = c.getContext('2d');
  for (const side of [-1, 1]) {
    T(g, side);
    const P = side < 0 ? PL : PR, inw = -side, ticks = side < 0 ? spTicks : rpTicks, redFrom = side < 0 ? 0 : RED_FROM;
    g.textBaseline = 'middle';
    ticks.forEach(([t, lab, minor]) => {
      const a = along(P, t), red = redFrom && t >= redFrom, len = minor ? 10 : 24;
      g.strokeStyle = red ? '#ff2f3a' : 'rgba(235,238,242,.9)'; g.lineWidth = red ? 2 : 1.6;
      g.beginPath(); g.moveTo(a[0] + inw * 4, a[1]); g.lineTo(a[0] + inw * (4 + len), a[1]); g.stroke();
      if (lab) { g.font = F(300, 17); g.fillStyle = 'rgba(225,229,235,.88)'; g.textAlign = inw > 0 ? 'right' : 'left'; g.fillText(lab, a[0] - inw * 12, a[1]); }
    });
    if (redFrom) { g.strokeStyle = '#ff2f3a'; g.lineWidth = 1.5; for (let t = redFrom; t <= 1.98; t += .018) { const a = along(P, t); g.beginPath(); g.moveTo(a[0] + inw * 6, a[1]); g.lineTo(a[0] + inw * 20, a[1]); g.stroke(); } }
    if (side < 0) { const m = along(PL, spdF(S.settings.speed_limit || 35)); g.fillStyle = 'rgba(200,205,212,.8)'; g.beginPath(); g.moveTo(m[0] - 6, m[1]); g.lineTo(m[0] - 16, m[1] - 5); g.lineTo(m[0] - 16, m[1] + 5); g.fill(); }
  }
  return c;
}

// the soft glow around a full bar, drawn once; each frame shows only the lit part
function bandPts(P, inw, f, N = 24) {
  const o = [], i = [];
  for (let k = 0; k <= N; k++) { const q = along(P, f * k / N); o.push(q); i.push([q[0] + inw * BW, q[1]]); }
  return {o, i};
}
function buildGlow(sp) {
  const c = mk(), g = c.getContext('2d');
  for (const side of [-1, 1]) {
    T(g, side);
    const P = side < 0 ? PL : PR, inw = -side, {o, i} = bandPts(P, inw, 2, 40);
    g.save(); g.shadowColor = sp ? 'rgba(255,45,25,.8)' : 'rgba(50,140,255,.7)'; g.shadowBlur = 22 * L.s;
    g.fillStyle = '#000'; poly(g, o.concat(i.slice().reverse())); g.closePath(); g.fill(); g.restore();
    g.globalCompositeOperation = 'destination-out'; poly(g, o.concat(i.slice().reverse())); g.closePath(); g.fill(); g.globalCompositeOperation = 'source-over';
  }
  return c;
}

// ------------------------------------------------------------------ highway scene
const SC = {x: 330, y: 100, w: 500, h: 320};
const H0 = 250, KZ = 413 - H0, RW = 360, LW = RW * 2 / 3;
const Pz = (xw, z) => [CXm + xw / z, H0 + KZ / z];
const TR = [{l: -1, z: 9, v: -3}, {l: 1, z: 22, v: -2}, {l: -1, z: 34, v: -1.5}];
let scn, sx, maskC, carSprites = {}, trafficSprite;
function sceneT(c) { c.setTransform(L.s, 0, 0, L.s, -SC.x * L.s, -SC.y * L.s); }
function buildRoad(sp) {
  const w = Math.ceil(SC.w * L.s), h = Math.ceil(SC.h * L.s), c = mk(w, h), g = c.getContext('2d'), red = sp ? '255,50,35' : '60,140,255';
  sceneT(g);
  const sky = g.createRadialGradient(CXm, H0, 0, CXm, H0, 200); sky.addColorStop(0, `rgba(${red},.35)`); sky.addColorStop(1, `rgba(${red},0)`); g.fillStyle = sky; g.fillRect(380, H0 - 60, 400, 80);
  g.strokeStyle = `rgba(${red},.18)`; g.lineWidth = 1;
  for (let k = -4; k <= 4; k++) { const a = Pz(k * RW * .4, 1), b = Pz(k * RW * .4, 80); g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
  g.save(); g.shadowColor = `rgba(${red},.9)`; g.shadowBlur = 10 * L.s; g.strokeStyle = `rgb(${red})`; g.lineWidth = 3;
  for (const s of [-1, 1]) { const a = Pz(s * RW, 1), b = Pz(s * RW, 80); g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
  g.restore();
  return c;
}
function makeSprite(x0, y0, x1, y1, draw) {
  const k = L.s * 1.0, c = mk(Math.ceil((x1 - x0) * k), Math.ceil((y1 - y0) * k)), g = c.getContext('2d');
  g.setTransform(k, 0, 0, k, -x0 * k, -y0 * k); draw(g);
  return {c, x0, y0, w: x1 - x0, h: y1 - y0};
}
function drawSprite(c, sp, x, y, sc = 1) { c.drawImage(sp.c, x + sp.x0 * sc, y + sp.y0 * sc, sp.w * sc, sp.h * sc); }
function buildScene() {
  scn = mk(Math.ceil(SC.w * L.s), Math.ceil(SC.h * L.s)); sx = scn.getContext('2d');
  maskC = mk(scn.width, scn.height); const m = maskC.getContext('2d'); sceneT(m);
  const gr = m.createLinearGradient(0, 100, 0, 260); gr.addColorStop(.62, 'rgba(0,0,0,0)'); gr.addColorStop(.85, 'rgba(0,0,0,.9)'); gr.addColorStop(1, '#000');
  m.fillStyle = gr; m.fillRect(SC.x, SC.y, SC.w, SC.h);
  carSprites = {};
  for (const name of ['gt', 'roadster', 'track']) for (const sp of [true, false])
    carSprites[name + (sp ? 's' : 'c')] = makeSprite(-100, -106, 100, 14, g => CARS[name](g, 0, 0, .86, sp));
  // a car ahead (seen from behind, grey), drawn at scale 0.5 then shrunk with distance
  trafficSprite = makeSprite(-22, -34, 22, 4, g => {
    const s = .5; g.save(); g.scale(1, .55); carTop(g, 0, -40 * s, s, 1); g.restore();
    g.fillStyle = '#8b939c'; g.fillRect(-26 * s, -16 * s, 52 * s, 12 * s); g.fillStyle = '#c0262d'; g.fillRect(-24 * s, -14 * s, 10 * s, 3 * s); g.fillRect(14 * s, -14 * s, 10 * s, 3 * s);
  });
}
function carTop(c, x, y, s, grey) {
  c.save(); c.translate(x, y); c.scale(s, s);
  c.fillStyle = 'rgba(0,0,0,.5)'; rr(c, -33, -64, 66, 132, 26); c.fill();
  c.fillStyle = '#050505'; [[-31, -46], [25, -46], [-31, 30], [25, 30]].forEach(([a, b]) => c.fillRect(a, b, 6, 20));
  const g = c.createLinearGradient(-28, 0, 28, 0); g.addColorStop(0, '#6d747c'); g.addColorStop(.5, '#9aa2ab'); g.addColorStop(1, '#6d747c');
  c.fillStyle = g; rr(c, -28, -62, 56, 124, 22); c.fill();
  c.fillStyle = '#0b0d10'; c.beginPath(); c.ellipse(-31, -12, 5, 3, 0, 0, 7); c.ellipse(31, -12, 5, 3, 0, 0, 7); c.fill();
  c.fillStyle = '#5d646c'; rr(c, -22, -18, 44, 34, 6); c.fill(); c.restore();
}
// --- the user's black convertible, three sporty rear designs (from the highway preview)
function paint(c, y0, y1) { const g = c.createLinearGradient(0, y0, 0, y1); g.addColorStop(0, '#4a5059'); g.addColorStop(.12, '#1a1d21'); g.addColorStop(.6, '#0b0c0e'); g.addColorStop(1, '#040405'); return g; }
function base(c, x, y, s, hw, tw) {
  c.fillStyle = 'rgba(0,0,0,.6)'; c.beginPath(); c.ellipse(x, y + 2 * s, (hw + 10) * s, 9 * s, 0, 0, 7); c.fill();
  c.fillStyle = '#050505'; rr(c, x - hw * s, y - 24 * s, tw * s, 24 * s, 5 * s); c.fill(); rr(c, x + (hw - tw) * s, y - 24 * s, tw * s, 24 * s, 5 * s); c.fill();
  c.fillStyle = '#1b1c1e'; c.fillRect(x - hw * s + 3 * s, y - 22 * s, tw * s - 6 * s, 2 * s); c.fillRect(x + (hw - tw) * s + 3 * s, y - 22 * s, tw * s - 6 * s, 2 * s);
}
function shield(c, x, y, s, w, h, top) { c.fillStyle = 'rgba(140,160,185,.14)'; c.strokeStyle = '#4d545d'; c.lineWidth = 2 * s; c.beginPath(); c.moveTo(x - w * s, y - top * s); c.lineTo(x - (w - 10) * s, y - (top + h) * s); c.lineTo(x + (w - 10) * s, y - (top + h) * s); c.lineTo(x + w * s, y - top * s); c.closePath(); c.fill(); c.stroke(); }
function seats(c, x, y, s, d, top) { [-d, d].forEach(k => { c.fillStyle = '#121315'; rr(c, x + (k - 9) * s, y - (top + 16) * s, 18 * s, 16 * s, 6 * s); c.fill(); c.strokeStyle = '#3d4148'; c.lineWidth = 1.1 * s; c.stroke(); }); }
function glowFill(c, col, blur, fn) { c.save(); c.shadowColor = col; c.shadowBlur = blur * L.s; fn(); c.restore(); }
function pipes(c, list, s) { list.forEach(([px, py, r]) => { c.fillStyle = '#9aa1a9'; c.beginPath(); c.ellipse(px, py, r * s, r * .75 * s, 0, 0, 7); c.fill(); c.fillStyle = '#0a0a0a'; c.beginPath(); c.ellipse(px, py, (r - 1.6) * s, (r - 1.6) * .75 * s, 0, 0, 7); c.fill(); }); }
const PIPES = { // exhaust positions (scale .86 around the car's centre) for the flame flicker
  gt: [[-52, -16, 6], [-38, -16, 6], [38, -16, 6], [52, -16, 6]], roadster: [[-9, -17, 6.5], [9, -17, 6.5]], track: [[0, -16, 7]],
};
function carGT(c, x, y, s) {
  base(c, x, y, s, 80, 30); shield(c, x, y, s, 46, 24, 64); seats(c, x, y, s, 21, 66);
  c.fillStyle = paint(c, y - 68 * s, y - 8 * s); c.beginPath(); c.moveTo(x - 80 * s, y - 12 * s); c.lineTo(x - 82 * s, y - 38 * s); c.bezierCurveTo(x - 82 * s, y - 58 * s, x - 70 * s, y - 66 * s, x - 50 * s, y - 68 * s); c.lineTo(x + 50 * s, y - 68 * s); c.bezierCurveTo(x + 70 * s, y - 66 * s, x + 82 * s, y - 58 * s, x + 82 * s, y - 38 * s); c.lineTo(x + 80 * s, y - 12 * s); c.quadraticCurveTo(x, y - 6 * s, x - 80 * s, y - 12 * s); c.fill();
  c.fillStyle = '#08090a'; c.beginPath(); c.moveTo(x - 52 * s, y - 69 * s); c.lineTo(x + 52 * s, y - 69 * s); c.lineTo(x + 56 * s, y - 73 * s); c.lineTo(x - 56 * s, y - 73 * s); c.fill();
  c.strokeStyle = 'rgba(200,208,218,.6)'; c.lineWidth = 1.2 * s; c.beginPath(); c.moveTo(x - 55 * s, y - 73 * s); c.lineTo(x + 55 * s, y - 73 * s); c.stroke();
  glowFill(c, 'rgba(255,25,25,.95)', 14 * s, () => { c.fillStyle = '#d3141e'; c.fillRect(x - 76 * s, y - 52 * s, 152 * s, 3 * s); c.beginPath(); c.moveTo(x - 78 * s, y - 56 * s); c.lineTo(x - 56 * s, y - 56 * s); c.lineTo(x - 56 * s, y - 44 * s); c.lineTo(x - 76 * s, y - 42 * s); c.fill(); c.beginPath(); c.moveTo(x + 78 * s, y - 56 * s); c.lineTo(x + 56 * s, y - 56 * s); c.lineTo(x + 56 * s, y - 44 * s); c.lineTo(x + 76 * s, y - 42 * s); c.fill(); });
  c.fillStyle = '#ff7a6e'; c.fillRect(x - 74 * s, y - 54 * s, 16 * s, 1.4 * s); c.fillRect(x + 58 * s, y - 54 * s, 16 * s, 1.4 * s);
  c.fillStyle = 'rgba(215,218,222,.85)'; c.fillRect(x - 13 * s, y - 40 * s, 26 * s, 10 * s);
  c.fillStyle = '#050506'; c.beginPath(); c.moveTo(x - 66 * s, y - 24 * s); c.lineTo(x + 66 * s, y - 24 * s); c.lineTo(x + 60 * s, y - 10 * s); c.lineTo(x - 60 * s, y - 10 * s); c.fill();
  c.strokeStyle = '#2a2d31'; c.lineWidth = 1.4 * s; for (let k = -3; k <= 3; k++) { c.beginPath(); c.moveTo(x + k * 9 * s, y - 24 * s); c.lineTo(x + k * 9 * s, y - 11 * s); c.stroke(); }
  pipes(c, PIPES.gt.map(([a, b, r]) => [x + a * s, y + b * s, r]), s);
  c.fillStyle = '#0a0b0c'; c.beginPath(); c.ellipse(x - 86 * s, y - 60 * s, 6 * s, 4 * s, 0, 0, 7); c.ellipse(x + 86 * s, y - 60 * s, 6 * s, 4 * s, 0, 0, 7); c.fill();
}
function carRoadster(c, x, y, s) {
  base(c, x, y, s, 76, 28); shield(c, x, y, s, 40, 22, 66); seats(c, x, y, s, 19, 68);
  c.strokeStyle = '#b9c0c8'; c.lineWidth = 3 * s; [-19, 19].forEach(k => { c.beginPath(); c.arc(x + k * s, y - 82 * s, 10 * s, Math.PI, 0); c.stroke(); });
  c.fillStyle = paint(c, y - 74 * s, y - 8 * s); c.beginPath(); c.moveTo(x - 74 * s, y - 12 * s); c.bezierCurveTo(x - 86 * s, y - 30 * s, x - 84 * s, y - 58 * s, x - 62 * s, y - 64 * s); c.quadraticCurveTo(x - 40 * s, y - 66 * s, x - 34 * s, y - 72 * s); c.lineTo(x + 34 * s, y - 72 * s); c.quadraticCurveTo(x + 40 * s, y - 66 * s, x + 62 * s, y - 64 * s); c.bezierCurveTo(x + 84 * s, y - 58 * s, x + 86 * s, y - 30 * s, x + 74 * s, y - 12 * s); c.quadraticCurveTo(x, y - 5 * s, x - 74 * s, y - 12 * s); c.fill();
  c.strokeStyle = 'rgba(200,208,218,.6)'; c.lineWidth = 1.3 * s; c.beginPath(); c.moveTo(x - 34 * s, y - 72 * s); c.quadraticCurveTo(x, y - 78 * s, x + 34 * s, y - 72 * s); c.stroke();
  c.beginPath(); c.moveTo(x - 70 * s, y - 60 * s); c.quadraticCurveTo(x - 80 * s, y - 50 * s, x - 79 * s, y - 36 * s); c.moveTo(x + 70 * s, y - 60 * s); c.quadraticCurveTo(x + 80 * s, y - 50 * s, x + 79 * s, y - 36 * s); c.strokeStyle = 'rgba(160,168,178,.35)'; c.stroke();
  const L4 = [[-62, -48], [-46, -48], [46, -48], [62, -48]];
  glowFill(c, 'rgba(255,25,25,.95)', 12 * s, () => { c.fillStyle = '#d3141e'; L4.forEach(([a, b]) => { c.beginPath(); c.arc(x + a * s, y + b * s, 6.5 * s, 0, 7); c.fill(); }); });
  c.fillStyle = '#ff8a80'; L4.forEach(([a, b]) => { c.beginPath(); c.arc(x + a * s, y + b * s, 2.4 * s, 0, 7); c.fill(); });
  c.fillStyle = 'rgba(215,218,222,.85)'; c.fillRect(x - 12 * s, y - 40 * s, 24 * s, 10 * s);
  c.fillStyle = '#060607'; rr(c, x - 40 * s, y - 24 * s, 80 * s, 12 * s, 5 * s); c.fill();
  pipes(c, PIPES.roadster.map(([a, b, r]) => [x + a * s, y + b * s, r]), s);
  c.fillStyle = '#0a0b0c'; c.beginPath(); c.ellipse(x - 80 * s, y - 62 * s, 6 * s, 4 * s, 0, 0, 7); c.ellipse(x + 80 * s, y - 62 * s, 6 * s, 4 * s, 0, 0, 7); c.fill();
}
function carTrack(c, x, y, s, sp) {
  base(c, x, y, s, 82, 32); shield(c, x, y, s, 44, 22, 64); seats(c, x, y, s, 20, 66);
  c.fillStyle = paint(c, y - 68 * s, y - 8 * s); c.beginPath(); c.moveTo(x - 80 * s, y - 12 * s); c.lineTo(x - 84 * s, y - 44 * s); c.lineTo(x - 66 * s, y - 66 * s); c.lineTo(x + 66 * s, y - 66 * s); c.lineTo(x + 84 * s, y - 44 * s); c.lineTo(x + 80 * s, y - 12 * s); c.lineTo(x - 80 * s, y - 12 * s); c.fill();
  c.strokeStyle = 'rgba(200,208,218,.55)'; c.lineWidth = 1.2 * s; c.beginPath(); c.moveTo(x - 66 * s, y - 66 * s); c.lineTo(x + 66 * s, y - 66 * s); c.moveTo(x - 84 * s, y - 44 * s); c.lineTo(x - 60 * s, y - 40 * s); c.lineTo(x + 60 * s, y - 40 * s); c.lineTo(x + 84 * s, y - 44 * s); c.stroke();
  c.fillStyle = '#16181b'; c.fillRect(x - 40 * s, y - 86 * s, 4 * s, 20 * s); c.fillRect(x + 36 * s, y - 86 * s, 4 * s, 20 * s);
  c.fillStyle = paint(c, y - 96 * s, y - 84 * s); c.beginPath(); c.moveTo(x - 78 * s, y - 90 * s); c.lineTo(x + 78 * s, y - 90 * s); c.lineTo(x + 80 * s, y - 84 * s); c.lineTo(x - 80 * s, y - 84 * s); c.fill();
  c.fillStyle = '#0b0c0e'; c.fillRect(x - 80 * s, y - 98 * s, 4 * s, 16 * s); c.fillRect(x + 76 * s, y - 98 * s, 4 * s, 16 * s);
  c.strokeStyle = 'rgba(210,216,224,.7)'; c.beginPath(); c.moveTo(x - 78 * s, y - 90 * s); c.lineTo(x + 78 * s, y - 90 * s); c.stroke();
  glowFill(c, 'rgba(255,25,25,.95)', 13 * s, () => { c.fillStyle = '#d3141e'; for (const d of [-1, 1]) { c.beginPath(); c.moveTo(x + d * 80 * s, y - 58 * s); c.lineTo(x + d * 50 * s, y - 58 * s); c.lineTo(x + d * 58 * s, y - 50 * s); c.lineTo(x + d * 78 * s, y - 50 * s); c.lineTo(x + d * 82 * s, y - 44 * s); c.lineTo(x + d * 84 * s, y - 48 * s); c.fill(); } });
  c.fillStyle = 'rgba(215,218,222,.85)'; c.fillRect(x - 13 * s, y - 36 * s, 26 * s, 10 * s);
  c.fillStyle = '#050506'; c.beginPath(); c.moveTo(x - 74 * s, y - 24 * s); c.lineTo(x + 74 * s, y - 24 * s); c.lineTo(x + 64 * s, y - 8 * s); c.lineTo(x - 64 * s, y - 8 * s); c.fill();
  c.strokeStyle = '#2b2e32'; c.lineWidth = 1.6 * s; for (let k = -4; k <= 4; k++) { if (!k) continue; c.beginPath(); c.moveTo(x + k * 12 * s, y - 24 * s); c.lineTo(x + k * 13 * s, y - 9 * s); c.stroke(); }
  c.fillStyle = sp ? '#e0262f' : '#3d8bff'; c.fillRect(x - 74 * s, y - 25 * s, 148 * s, 1.6 * s);
  c.fillStyle = '#9aa1a9'; c.beginPath(); for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k; c[k ? 'lineTo' : 'moveTo'](x + 9 * s * Math.cos(a), y - 16 * s + 7 * s * Math.sin(a)); } c.fill();
  pipes(c, PIPES.track.map(([a, b, r]) => [x + a * s, y + b * s, r]), s);
  c.fillStyle = '#0a0b0c'; c.beginPath(); c.moveTo(x - 84 * s, y - 60 * s); c.lineTo(x - 94 * s, y - 64 * s); c.lineTo(x - 90 * s, y - 56 * s); c.fill(); c.beginPath(); c.moveTo(x + 84 * s, y - 60 * s); c.lineTo(x + 94 * s, y - 64 * s); c.lineTo(x + 90 * s, y - 56 * s); c.fill();
}
const CARS = {gt: carGT, roadster: carRoadster, track: carTrack};

function drawScene(dt, sp) {
  const c = sx, k = sp ? 's' : 'c';
  S.road = (S.road + S.speed * dt * .15) % 4;
  TR.forEach(t => { t.z += t.v * dt * (S.speed / 65); if (t.z < 1.2) { t.z = 40 + Math.random() * 10; t.l = Math.random() < .5 ? -1 : 1; } });
  c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'source-over';
  c.clearRect(0, 0, scn.width, scn.height);
  c.drawImage(LY[k].road, 0, 0);
  sceneT(c);
  const red = sp ? '255,50,35' : '60,140,255';
  c.strokeStyle = `rgba(${red},.18)`; c.lineWidth = 1; c.beginPath();
  for (let i = 0; i < 14; i++) { const z = 1 + ((i * 1.3 - S.road * .33) % 18 + 18) % 18; const a = Pz(-RW * 1.6, z), b = Pz(RW * 1.6, z); c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); }
  c.stroke();
  c.fillStyle = 'rgba(240,242,245,.92)'; c.beginPath();
  for (const xw of [-LW / 2, LW / 2]) for (let i = 0; i < 14; i++) {
    const z = 1 + i * 4 - S.road, z2 = z + 1.7; if (z2 < 1) continue; const za = Math.max(1, z);
    const a = Pz(xw - 3, za), b = Pz(xw + 3, za), d = Pz(xw + 3, z2), e = Pz(xw - 3, z2);
    c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); c.lineTo(d[0], d[1]); c.lineTo(e[0], e[1]); c.closePath();
  }
  c.fill();
  [...TR].sort((a, b) => b.z - a.z).forEach(t => { const q = Pz(t.l * LW, t.z + 2); drawSprite(c, trafficSprite, q[0], q[1], (1.6 / (t.z + 2)) / .5); });
  const car = CARS[S.settings.car] ? S.settings.car : 'gt';
  drawSprite(c, carSprites[car + k], CXm, 376);
  if (S.load > .5 && sp) {   // exhaust glow under load
    c.fillStyle = `rgba(255,${120 + Math.random() * 80 | 0},40,${Math.min(.6, (S.load - .5) * 1.2)})`;
    PIPES[car].forEach(([a, b, r]) => { c.beginPath(); c.ellipse(CXm + a * .86, 376 + b * .86, (r - 2) * .86, (r - 2) * .7 * .86, 0, 0, 7); c.fill(); });
  }
  c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'destination-in'; c.drawImage(maskC, 0, 0); c.globalCompositeOperation = 'source-over';
}

// ------------------------------------------------------------------ frame
let clockStr = '', ampm = '';
function tickClock() { const d = new Date(), h = d.getHours(); clockStr = ((h + 11) % 12 + 1) + ':' + String(d.getMinutes()).padStart(2, '0'); ampm = h < 12 ? 'am' : 'pm'; }
tickClock(); setInterval(tickClock, 5000);

function gauge(side, f, sp) {
  if (f <= .004) return;
  const P = side < 0 ? PL : PR, inw = -side, off = (q, d) => [q[0] + inw * d, q[1]];
  T(cx, side);
  // streak inside
  if (f > .02) {
    const a = along(P, 0), b = along(P, Math.min(f, 1)), g = cx.createLinearGradient(0, 413, 0, 200);
    g.addColorStop(0, sp ? 'rgba(255,60,30,0)' : 'rgba(40,120,255,0)'); g.addColorStop(.35, sp ? 'rgba(255,70,30,.45)' : 'rgba(60,140,255,.35)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    cx.fillStyle = g; poly(cx, [off(a, BW + 20), off(b, BW + 20), off(b, BW + 62), off(a, BW + 62)]); cx.closePath(); cx.fill();
  }
  // glow (pre-drawn), only the lit part
  const fe = Math.min(2, f + .05), N = 12, ptsO = [], ptsI = [];
  for (let k = 0; k <= N; k++) { const q = along(P, fe * k / N); ptsO.push(off(q, -30)); ptsI.push(off(q, BW + 30)); }
  cx.save(); poly(cx, ptsO.concat(ptsI.reverse())); cx.closePath(); cx.clip();
  const r = rectPx(...GBOX[side], side); cx.setTransform(1, 0, 0, 1, 0, 0);
  cx.drawImage(LY[sp ? 's' : 'c'].glow, r[0], r[1], r[2], r[3], r[0], r[1], r[2], r[3]); cx.restore();
  T(cx, side);
  // the bar
  const {o, i} = bandPts(P, inw, f), top = o[o.length - 1];
  const g = cx.createLinearGradient(0, 413, 0, Math.min(330, top[1] - 6));
  if (sp) { g.addColorStop(0, '#c50f1c'); g.addColorStop(.28, '#ff3b24'); g.addColorStop(.5, '#ff8a4a'); g.addColorStop(.75, '#ffc9a0'); g.addColorStop(1, '#fff0e6'); }
  else { g.addColorStop(0, '#0f4fd0'); g.addColorStop(.5, '#3d9bff'); g.addColorStop(1, '#d8f0ff'); }
  cx.fillStyle = g; poly(cx, o.concat(i.slice().reverse())); cx.closePath(); cx.fill();
  // hatching just above the bar's top
  cx.save(); const h0 = top[1], nx = along(P, Math.min(2, f + .12));
  poly(cx, [top, off(top, BW), off(nx, BW), nx]); cx.closePath(); cx.clip();
  cx.strokeStyle = 'rgba(235,240,250,.35)'; cx.lineWidth = 1; cx.beginPath();
  for (let x = top[0] - 80; x < top[0] + 120; x += 5) { cx.moveTo(x, h0 + 4); cx.lineTo(x + 24, h0 - 30); }
  cx.stroke(); cx.restore();
  cx.strokeStyle = '#fff'; cx.lineWidth = 2.5; cx.beginPath(); cx.moveTo(top[0], top[1]); const ti = off(top, BW); cx.lineTo(ti[0], ti[1]); cx.stroke();
}

function draw(dt) {
  const sp = S.sport, k = sp ? 's' : 'c';
  cx.setTransform(1, 0, 0, 1, 0, 0);
  cx.drawImage(LY[k].bg, 0, 0);
  const sw = S.sweep > 0 ? Math.sin(Math.PI * (1 - S.sweep)) * 2 : 0;
  gauge(-1, Math.max(spdF(S.speed), sw), sp);
  gauge(1, Math.max(rpmF(S.rpm), sw), sp);
  cx.setTransform(1, 0, 0, 1, 0, 0);
  for (const side of [-1, 1]) { const r = rectPx(...GBOX[side], side); cx.drawImage(LY[k].fg, r[0], r[1], r[2], r[3], r[0], r[1], r[2], r[3]); }
  // centre
  T(cx, 0);
  const h = S.hw, st = String(Math.round(S.speed));
  if (h > .01) {
    drawScene(dt, sp);
    cx.save(); cx.globalAlpha = h; poly(cx, HEXC); cx.closePath(); cx.clip();
    cx.drawImage(scn, SC.x, SC.y, SC.w, SC.h); cx.restore();
    cx.save(); cx.globalAlpha = h; cx.strokeStyle = 'rgba(210,220,230,.22)'; cx.lineWidth = 1.2; poly(cx, HEXC); cx.closePath(); cx.stroke();
    cx.textAlign = 'center'; cx.textBaseline = 'alphabetic'; cx.fillStyle = '#f4f6f8'; cx.font = F(300, 34); cx.fillText(st, CXm, 226);
    const w = cx.measureText(st).width; cx.font = F(300, 13); cx.fillStyle = 'rgba(225,229,235,.85)'; cx.textAlign = 'left'; cx.fillText('mph', CXm + w / 2 + 5, 226);
    cx.strokeStyle = '#8fd23a'; cx.lineWidth = 1.8; const x = CXm - w / 2 - 26, y = 216; cx.beginPath(); cx.arc(x, y, 8, Math.PI * .8, Math.PI * 2.2); cx.stroke(); cx.beginPath(); cx.moveTo(x, y); cx.lineTo(x + 5, y - 5); cx.stroke();
    cx.restore();
  }
  if (h < .99) {
    cx.save(); cx.globalAlpha = 1 - h; cx.textAlign = 'center'; cx.textBaseline = 'alphabetic'; cx.fillStyle = '#f4f6f8'; cx.font = F(200, 78); cx.fillText(st, CXm, 272);
    const sw2 = cx.measureText(st).width; cx.font = F(300, 19); cx.fillStyle = 'rgba(225,229,235,.85)'; cx.textAlign = 'left'; cx.fillText('31', CXm + sw2 / 2 + 10, 246);
    cx.textAlign = 'center'; cx.font = F(300, 15); cx.fillText('mph', CXm, 300); cx.restore();
  }
  const gearTxt = sp ? 'S' + (S.tgt.gear || 1) : 'D';
  cx.textAlign = 'center'; cx.textBaseline = 'alphabetic'; cx.fillStyle = '#f2f4f7';
  if (h < .99) { cx.globalAlpha = 1 - h; cx.font = F(300, 30); cx.fillText(gearTxt, CXm - 4, 399); }
  if (h > .01) { cx.globalAlpha = h; cx.font = F(300, 16); cx.fillText(gearTxt, CXm - 4, 254); }
  cx.globalAlpha = 1;
  T(cx, -1); cx.textAlign = 'left'; cx.font = F(300, 20); cx.fillStyle = '#eef0f3'; cx.fillText(clockStr, 233, 457);
  const cw = cx.measureText(clockStr).width; cx.font = F(300, 15); cx.fillStyle = 'rgba(215,220,226,.75)'; cx.fillText(ampm, 239 + cw, 457);
  if (!S.connected || performance.now() - S.lastData > 3000) { T(cx, 0); cx.textAlign = 'center'; cx.font = F(400, 12); cx.fillStyle = 'rgba(255,190,80,.85)'; cx.fillText(S.connected ? 'NO CAR DATA' : 'CONNECTING…', CXm, 482); }
  if (S.rpm > 6000) { cx.setTransform(1, 0, 0, 1, 0, 0); cx.fillStyle = 'rgba(255,40,30,.3)'; cx.fillRect(0, 0, L.pw, 6 * L.s); }
}

// ------------------------------------------------------------------ loop
let last = performance.now(), ticks = 0, frames = 0, fpsT = last, lastSig = '', idleFrames = 0;
function loop(now) {
  const dt = Math.min(.05, (now - last) / 1000); last = now; ticks++;
  // smooth the slow OBD samples so the bars glide (same in sim and real car)
  const t = S.tgt;
  S.rpm += (t.rpm - S.rpm) * (1 - Math.exp(-dt / .09));
  S.speed += (t.speed - S.speed) * (1 - Math.exp(-dt / .22));
  S.load += (t.load / 100 - S.load) * (1 - Math.exp(-dt / .2));
  const wasSport = S.sport; S.sport = !!t.sport; if (S.sport && !wasSport) S.sweep = 1;
  if (wasSport !== S.sport) lastSig = '';
  if (S.sweep > 0) S.sweep = Math.max(0, S.sweep - dt / 1.1);
  const hwT = t.cruise_view && S.settings.highway !== false ? 1 : 0;
  S.hw += (hwT - S.hw) * Math.min(1, dt * 3);
  // skip drawing when nothing on screen changes (saves the Pi's CPU)
  const sig = [Math.round(S.rpm / 4), Math.round(S.speed * 4), t.gear, S.sport, clockStr, S.connected, (performance.now() - S.lastData > 3000)].join();
  if (sig !== lastSig || S.sweep > 0 || S.hw > .01 || idleFrames > 30) { draw(dt); lastSig = sig; idleFrames = 0; frames++; if (!window._fd && S.connected) { window._fd = 1; send({t: 'mark', m: 'first cluster frame drawn'}); } } else idleFrames++;
  audioTick(dt);
  if (now - fpsT > 2000) { send({t: 'fps', fps: Math.round(ticks * 1000 / (now - fpsT)), drawn: Math.round(frames * 1000 / (now - fpsT)), w: L.pw, h: L.ph}); frames = 0; ticks = 0; fpsT = now; }
  requestAnimationFrame(loop);
}

// ------------------------------------------------------------------ engine sound (light)
// 7 tones at the V6's firing orders + one noise band, retuned 30x a second.
let ac = null, A = null, aT = 0;
const ORD = [1.5, 2.5, 3, 4.5, 6, 7.5, 9], DB = [-15, -12.7, -2.6, -14, 0, -15.6, -15.1];
function initAudio() {
  if (ac) return;
  try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return; }
  const master = ac.createGain(); master.gain.value = 0;
  const lp = ac.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 1400; lp.Q.value = .5;
  const eng = ac.createGain(); eng.gain.value = 0; eng.connect(lp); lp.connect(master); master.connect(ac.destination);
  const oscs = ORD.map((o, i) => { const s = ac.createOscillator(); s.type = i % 2 ? 'sine' : 'triangle'; const g = ac.createGain(); const b = 10 ** (DB[i] / 20) * .35; g.gain.value = b; s.connect(g); g.connect(eng); s.start(); return {s, g, o, b}; });
  const nb = ac.createBuffer(1, ac.sampleRate, ac.sampleRate), d = nb.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  const n = ac.createBufferSource(); n.buffer = nb; n.loop = true; n.start();
  const bp = ac.createBiquadFilter(); bp.type = 'bandpass'; bp.frequency.value = 220; bp.Q.value = .9;
  const am = ac.createGain(); am.gain.value = .5; const fire = ac.createOscillator(); fire.type = 'sawtooth'; const fa = ac.createGain(); fa.gain.value = .5; fire.connect(fa); fa.connect(am.gain); fire.start();
  const grit = ac.createGain(); grit.gain.value = 0; n.connect(bp); bp.connect(am); am.connect(grit); grit.connect(eng);
  A = {master, eng, lp, oscs, fire, bp, grit};
}
function audioTick(dt) {
  aT += dt; if (aT < 1 / 30) return; aT = 0;
  const on = S.settings.sound && S.connected && S.tgt.rpm > 300;
  if (!ac) { if (on) initAudio(); if (!ac) return; }
  if (ac.state !== 'running') ac.resume().catch(() => {});
  const now = ac.currentTime, r = S.rpm, crank = r / 60, Ld = S.load, sp = S.sport;
  A.master.gain.setTargetAtTime(on ? (S.settings.volume / 100) * .9 : 0, now, .08);
  A.eng.gain.setTargetAtTime((.25 + .75 * Ld) * (.5 + .5 * Math.min(1, r / 6500)) * (sp ? 1 : .6), now, .06);
  A.oscs.forEach(x => { x.s.frequency.setTargetAtTime(Math.max(1, crank * x.o), now, .035); const half = x.o % 1 !== 0; x.g.gain.setTargetAtTime(x.b * (half ? (sp ? .8 + .8 * Ld : .45) : 1), now, .05); });
  A.fire.frequency.setTargetAtTime(Math.max(1, crank * 3), now, .035);
  A.bp.frequency.setTargetAtTime(150 + crank * 4, now, .08);
  A.grit.gain.setTargetAtTime((sp ? .5 : .25) * (.3 + Ld), now, .08);
  A.lp.frequency.setTargetAtTime(sp ? 1400 : 800, now, .2);
}
addEventListener('pointerdown', () => { initAudio(); if (ac) ac.resume(); });

// ------------------------------------------------------------------ data feed
let ws = null;
function send(m) { try { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); } catch (e) {} }
function applySettings(m) {
  const relayout = m.speed_limit !== undefined && m.speed_limit !== S.settings.speed_limit;
  Object.assign(S.settings, m);
  document.getElementById('dim').style.opacity = String(Math.max(0, Math.min(.85, 1 - (S.settings.brightness || 100) / 100)));
  if (relayout && L) { buildAll(); lastSig = ''; }
}
function onData(m) {
  if (m.t === 'data') { Object.assign(S.tgt, m); S.lastData = performance.now(); }
  else if (m.t === 'settings') {
    delete m.t;
    if (m.build) { if (S.build && S.build !== m.build) { location.reload(); return; } S.build = m.build; }
    applySettings(m);
  }
}
window.CarPiFeed = window.CarPiFeed || function (handler) {
  function connect() {
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws?role=cluster');
    ws.onopen = () => { S.connected = true; if (!window._mk) { window._mk = 1; ws.send(JSON.stringify({t:'mark', m:'cluster page built (' + Math.round(performance.now()) + ' ms after page load)'})); } };
    ws.onmessage = e => { try { handler(JSON.parse(e.data)); } catch (err) {} };
    ws.onclose = () => { S.connected = false; setTimeout(connect, 1000); };
  }
  connect();
};

addEventListener('resize', () => { buildAll(); lastSig = ''; });
const start = () => { buildAll(); window.CarPiFeed(onData, S); requestAnimationFrame(loop); };
(document.fonts && document.fonts.load) ? Promise.all(['200', '300', '400', '500', '600'].map(w => document.fonts.load(`${w} 20px "Inter Tight"`))).then(start, start) : start();
window.CarPiCluster = {S, send: m => send(m)};
})();
