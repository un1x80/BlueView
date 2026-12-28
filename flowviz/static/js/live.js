// BlueView: lingua, fuso orario, orologio, sessione e grafo Live (canvas).
  // lingua: window.I18N arriva nella pagina (lingua, locale, dizionario con chiave = testo italiano).
  // _('testo {n}', { n: 3 }) traduce un testo del codice; i testi fissi di index.html si traducono qui sotto, una volta.
  const I18N = window.I18N || { lang: 'it', locale: 'it-IT', langs: { it: 'Italiano' }, dict: {} };
  window.LANG = I18N.lang; window.LOC = I18N.locale || 'it-IT';
  window._ = (s, v) => { const r = I18N.dict[s] || s; return v ? r.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m) : r; };
  window.setLang = l => { document.cookie = 'bv_lang=' + l + '; path=/; max-age=31536000; samesite=lax' + (location.protocol === 'https:' ? '; secure' : ''); location.reload(); };
  if (LANG !== 'it') {
    const norm = s => s.trim().replace(/\s+/g, ' ');
    document.querySelectorAll('[data-i18n]').forEach(e => { const k = norm(e.innerHTML); if (I18N.dict[k]) e.innerHTML = I18N.dict[k]; });
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, { acceptNode: n => n.parentNode.closest('script,style,[data-i18n]') ? 2 : 1 });
    for (let n; (n = walk.nextNode());) { const k = norm(n.nodeValue); if (k && I18N.dict[k]) n.nodeValue = n.nodeValue.replace(/\S[\s\S]*\S|\S/, I18N.dict[k]); }
    for (const a of ['title', 'placeholder', 'aria-label', 'label'])
      document.querySelectorAll('[' + a + ']').forEach(e => { const k = norm(e.getAttribute(a)); if (I18N.dict[k]) e.setAttribute(a, I18N.dict[k]); });
  }
  // fuso orario dell'installazione (BLUEVIEW_TZ in .env, arriva da /api/me): tutte le date della pagina lo usano,
  // qualunque sia il fuso del PC. Finché non arriva (o se non è valido) vale quello del browser.
  window.BV_TZ = undefined;
  ['toLocaleString', 'toLocaleDateString', 'toLocaleTimeString'].forEach(m => { const o = Date.prototype[m];
    Date.prototype[m] = function (l, opt) { return o.call(this, l, window.BV_TZ && !(opt && opt.timeZone) ? { ...(opt || {}), timeZone: window.BV_TZ } : opt); }; });
  // parti di data/ora di un istante (secondi) nel fuso dell'installazione, e il contrario
  window.tzParts = t => { const p = {};
    for (const x of new Intl.DateTimeFormat('en-US', { timeZone: window.BV_TZ, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit' }).formatToParts(new Date(t * 1000))) if (x.type !== 'literal') p[x.type] = +x.value;
    return p; };
  const tzOff = t => { const p = tzParts(t); return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000 - Math.floor(t); };
  window.tzLocal = (y, mo, d, h = 0, mi = 0) => { const u = Date.UTC(y, mo - 1, d, h, mi) / 1000; return u - tzOff(u - tzOff(u)); };
  // orologio fisso nell'intestazione
  const clockTick = () => { const c = document.getElementById('clock'); if (!c) return; const d = new Date();
    c.innerHTML = '<span></span><span class="z"></span>';
    c.firstChild.textContent = d.toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    c.lastChild.textContent = (d.toLocaleTimeString(LOC, { timeZoneName: 'short' }).match(/\s(\S+)$/) || ['', ''])[1];
    c.title = _('Ora dell\'installazione') + ' · ' + (window.BV_TZ || Intl.DateTimeFormat().resolvedOptions().timeZone) + ' · ' + d.toLocaleDateString(LOC, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }); };
  setInterval(clockTick, 1000); document.addEventListener('DOMContentLoaded', clockTick);
  // cornice: proposta di blocco all'applicazione che contiene BlueView (se l'ha chiesta nel biglietto). BlueView non cambia
  // niente: manda un messaggio alla pagina ospite, solo verso la sua origine; regola e conferma sono dell'applicazione.
  window.canBlock = () => !!(window.ME && window.ME.origin && (window.ME.actions || []).includes('block') && window.parent !== window);
  window.bvBlock = info => { if (!window.canBlock()) return;
    window.parent.postMessage({ type: 'blueview:block', v: 1, fw: window.ME.fw, ...info }, window.ME.origin); };
  // sessione: se scade, le API rispondono 401 -> si torna al login
  (() => { const f0 = window.fetch;
    window.fetch = async (...a) => { const r = await f0(...a);
      if (r.status === 401) location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search + location.hash);
      return r; };
    f0('/api/me').then(r => r.ok ? r.json() : null).then(me => { if (!me) return;
      try { if (me.tz) { new Intl.DateTimeFormat(LOC, { timeZone: me.tz }); window.BV_TZ = me.tz; } } catch (e) { console.warn('fuso orario non valido:', me.tz); }
      clockTick();
      window.ME = me; document.body.classList.toggle('viewer', me.role !== 'admin');
      document.body.classList.toggle('embed', !!me.fw);       // dentro la cornice di un'altra applicazione: solo questo firewall
      const w = document.getElementById('who'); w.hidden = false;
      w.innerHTML = '<b></b><span class="role"></span><a href="/logout"></a><span class="langs"></span>';
      w.querySelector('b').textContent = me.name || me.user;
      w.querySelector('.role').textContent = me.role === 'admin' ? 'admin' : _('sola lettura');
      w.querySelector('a').textContent = _('Esci');
      w.querySelector('.langs').innerHTML = Object.keys(I18N.langs || {}).map(l => `<a href="#" data-lang="${l}" class="${l === LANG ? 'on' : ''}" title="${I18N.langs[l]}">${l.toUpperCase()}</a>`).join('');
      w.querySelector('.langs').addEventListener('click', e => { const a = e.target.closest('[data-lang]'); if (a) { e.preventDefault(); if (a.dataset.lang !== LANG) setLang(a.dataset.lang); } });
      w.title = me.user + (me.src === 'local' ? ' · ' + _('account locale') : ''); }).catch(() => {}); })();
(() => {
  const css = getComputedStyle(document.documentElement);
  const C = { down: css.getPropertyValue('--down').trim(), up: css.getPropertyValue('--up').trim(),
    crit: css.getPropertyValue('--critical').trim(), ink: '#efefef', ink2: '#9c9c9c', grid: '#303030',
    axis: '#474747', surface: '#191919' };
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $ = id => document.getElementById(id);
  const cv = $('cv'), ctx = cv.getContext('2d');
  let W = 0, H = 0, DPR = 1;

  // ---------- formattazione ----------
  const fmtBits = b => b == null ? '–' : b < 1e3 ? b.toFixed(0) + ' bps' : b < 1e6 ? (b/1e3).toFixed(1) + ' Kbps'
    : b < 1e9 ? (b/1e6).toFixed(1) + ' Mbps' : (b/1e9).toFixed(2) + ' Gbps';
  const fmtBytes = b => b < 1024 ? b + ' B' : b < 1048576 ? (b/1024).toFixed(1) + ' KB'
    : b < 1073741824 ? (b/1048576).toFixed(1) + ' MB' : (b/1073741824).toFixed(2) + ' GB';
  const cty = d => d.site ? _('sede {name}', { name: d.site }) : d.country;     // destinazione: un'altra sede del cliente o il paese
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const label = n => n.name ? (n.name.length > 30 ? '…' + n.name.slice(-29) : n.name) : (n.app || n.ip);

  // ---------- stato ----------
  let snap = null, demo = false, selected = null, hover = null;
  const nodes = new Map();      // key -> {kind, ip, x, y, ty, a, ta, data}
  const particles = [];
  const bursts = [];
  let lastSnapT = 0;

  function resize() {
    DPR = window.devicePixelRatio || 1;
    const r = cv.getBoundingClientRect(); W = r.width; H = r.height;
    cv.width = W * DPR; cv.height = H * DPR; ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    layout(true);
  }
  addEventListener('resize', () => window.liveResize ? window.liveResize() : resize());

  const colX = () => ({ h: Math.max(190, W * 0.19), f: W * 0.5, d: Math.min(W - 240, W * 0.79) });
  // firewall al centro: uno per firewall del gruppo, oppure uno per sede se "uniti per sede"
  let merge = false, boxes = [], boxOf = new Map();
  const hk = d => d.key || d.ip;
  function layoutBoxes() {
    const fws = (snap && snap.firewalls) || [{ id: '', name: (window.FWINFO || {}).name || 'Firewall', host: (window.FWINFO || {}).host || '', wan: snap ? snap.wan : {} }];
    const groups = new Map();
    for (const f of fws) { const k = merge ? 'site:' + (f.site || f.id) : f.id; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(f); }
    const n = groups.size, top = 60, bottom = H - 24, gap = 14;
    const bh = n === 1 ? 92 : Math.max(48, Math.min(92, (bottom - top - gap * (n - 1)) / n));
    const y0 = (top + bottom) / 2 - (n * bh + (n - 1) * gap) / 2;
    boxes = []; boxOf = new Map();
    [...groups.entries()].forEach(([k, list], i) => {
      const sum = key => list.some(f => f.wan && f.wan[key] != null) ? list.reduce((a, f) => a + ((f.wan && f.wan[key]) || 0), 0) : null;
      const b = { key: k, fws: list, x: W * 0.5, y: n === 1 ? H * 0.5 : y0 + i * (bh + gap) + bh / 2, w: n === 1 ? 150 : 176, h: bh,
        name: list.length > 1 ? _('Sede {name}', { name: list[0].site }) : list[0].name, sub: list.length > 1 ? list.length + ' firewall' : (list[0].demo ? _('demo · simulato') : list[0].host),
        win: sum('in_bps'), wout: sum('out_bps'), live: list.some(f => f.last_event && Date.now() / 1000 - f.last_event < 120) };
      boxes.push(b); for (const f of list) boxOf.set(f.id, b);
    });
  }
  const fw = fid => boxOf.get(fid) || boxes[0] || { x: W * 0.5, y: H * 0.5, w: 132, h: 92 };

  function layout(snapNow) {
    if (!snap) return;
    layoutBoxes();
    const X = colX();
    const place = (list, kind, x) => {
      const n = list.length, top = 70, bottom = H - 30;
      const step = n > 1 ? Math.min(62, (bottom - top) / (n - 1)) : 0;
      const y0 = Math.max(top, (top + bottom) / 2 - step * (n - 1) / 2);
      const seen = new Set();
      list.forEach((d, i) => {
        const id = kind === 'h' ? hk(d) : d.ip, key = kind + ':' + id; seen.add(key);
        let nd = nodes.get(key);
        const ty = y0 + i * step;
        if (!nd) { nd = { kind, ip: id, x, y: ty, a: 0.4 }; nodes.set(key, nd); }
        nd.ty = ty; nd.tx = x; nd.ta = 1; nd.data = d;
        if (snapNow) { nd.y = ty; nd.x = x; }
      });
      for (const [k, nd] of nodes) if (nd.kind === kind && !seen.has(k)) nd.ta = 0;
    };
    const bi = b => boxes.indexOf(b);
    const hl = snap.hosts.slice(0, snap.firewalls && snap.firewalls.length > 1 ? 22 : 14).map((h, i) => [h, i])
      .sort((a, b) => bi(fw(a[0].fw)) - bi(fw(b[0].fw)) || a[1] - b[1]).map(x => x[0]);
    place(hl, 'h', X.h);
    place(snap.dests, 'd', X.d);
  }

  // ---------- percorsi: host -> firewall -> destinazione (due curve di Bézier) ----------
  function bez(p0, p1, p2, p3, t) {
    const u = 1 - t;
    return [u*u*u*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t*t*t*p3[0],
            u*u*u*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t*t*t*p3[1]];
  }
  function segs(h, d, fid) {
    const F = fw(fid || (h.data && h.data.fw)); const L = [F.x - F.w/2, F.y + (h.y - F.y) * 0.25], R = [F.x + F.w/2, F.y + (d.y - F.y) * 0.25];
    const a = [h.x + 10, h.y], b = [d.x - 10, d.y];
    const mx1 = (a[0] + L[0]) / 2, mx2 = (R[0] + b[0]) / 2;
    return [[a, [mx1, a[1]], [mx1, L[1]], L], [R, [mx2, R[1]], [mx2, b[1]], b]];
  }
  function pointOn(s, t) { // t 0..1 su tutto il percorso; il tratto nel firewall è rettilineo
    if (t < 0.45) return bez(...s[0], t / 0.45);
    if (t < 0.55) { const k = (t - 0.45) / 0.1; return [s[0][3][0] + (s[1][0][0] - s[0][3][0]) * k, s[0][3][1] + (s[1][0][1] - s[0][3][1]) * k]; }
    return bez(...s[1], (t - 0.55) / 0.45);
  }

  // ---------- particelle ----------
  const sizeFor = bytes => Math.max(2, Math.min(6.5, 1.2 + Math.log10(bytes + 10) * 0.9));
  function spawn(hostIp, remoteIp, kind, bytes, fid) {
    if (reduceMotion || particles.length > 2500) return;
    const h = nodes.get('h:' + hostIp), d = nodes.get('d:' + remoteIp);
    const F = fw(fid || (h && h.data.fw));
    if (kind === 'deny') {
      // il traffico bloccato si ferma sul firewall; se l'estremo non è in vista entra dal bordo
      const fromRight = !h;
      const sx = fromRight ? (d ? d.x : W + 5) : h.x, sy = fromRight ? (d ? d.y : 40 + Math.random() * (H - 80)) : h.y;
      const ex = fromRight ? F.x + F.w/2 : F.x - F.w/2;
      particles.push({ deny: true, sx, sy, ex, ey: F.y + (Math.random() - .5) * F.h * .7, t: 0, sp: 0.9 + Math.random() * .4, r: 3 });
      return;
    }
    if (!h || !d) return;
    particles.push({ h, d, f: fid, t: 0, sp: 0.35 + Math.random() * 0.25, r: sizeFor(bytes), up: kind === 'up', jit: (Math.random() - .5) * 6 });
  }

  // ---------- input dati ----------
  function onSnapshot(s) {
    snap = s; lastSnapT = performance.now();
    layout(false);
    for (const e of s.events) {
      if (e.denied) { spawn(e.host, e.remote, 'deny', 0, e.fw); continue; }
      // apertura connessione (Start, 0 byte): un solo impulso; chiusura con byte: raffica proporzionale
      const nd = e.down ? Math.min(6, 1 + Math.floor(Math.log10(e.down + 1) / 1.5)) : (e.new ? 1 : 0);
      const nu = e.up ? Math.min(4, 1 + Math.floor(Math.log10(e.up + 1) / 1.8)) : 0;
      for (let i = 0; i < nd; i++) setTimeout(() => spawn(e.host, e.remote, 'down', e.down / nd, e.fw), Math.random() * 900);
      for (let i = 0; i < nu; i++) setTimeout(() => spawn(e.host, e.remote, 'up', e.up / nu, e.fw), Math.random() * 900);
    }
    renderHeader(); renderTable(); renderDetail(); paintNow();
    window.renderHogs && window.renderHogs($('hogsLive'), s.bw, false);
  }

  function renderHeader() {
    const s = snap;
    $('kWanDown').textContent = fmtBits(s.wan.in_bps);
    $('kWanUp').textContent = fmtBits(s.wan.out_bps);
    $('kHosts').textContent = s.totals.hosts;
    $('kConns').textContent = s.totals.conns;
    $('kDenied').textContent = s.totals.denied;
    $('winLbl').textContent = _('finestra {n}s', { n: s.window }); $('winLbl2').textContent = s.window;
    const last = s.status.last_event, age = last ? (s.now - last) : Infinity;
    $('feedDot').className = 'dot ' + (demo || age < 30 ? 'live' : 'wait');
    $('feedDot').title = demo ? 'demo' : last ? _('ultimo log {n}s fa', { n: Math.round(age) }) : _('nessun log ricevuto');
    const waiting = !demo && !last;
    $('overlay').style.display = waiting ? 'flex' : 'none';
    if (waiting) $('ovMsg').textContent = _('Il server è attivo ma non ha ancora ricevuto nessun log dal firewall.');
  }

  function renderTable() {
    const multi = snap.firewalls && snap.firewalls.length > 1, fwn = id => ((snap.firewalls || []).find(f => f.id === id) || {}).name || '';
    const rows = snap.hosts.map(h => `<tr data-ip="${esc(hk(h))}" class="${selected === hk(h) ? 'sel' : ''}">
      <td title="${esc(h.ip)}${h.vendor ? ' · ' + esc(h.vendor) : ''}">${esc(label(h))}${h.name ? `<div class="sub">${esc(h.ip)}</div>` : ''}${multi ? `<div class="sub">${_('via {list}', { list: esc((h.fws || [h.fw]).map(fwn).join(' + ')) })}${h.remote_site ? ' · ' + _('da sede {name}', { name: esc(h.remote_site) }) : ''}</div>` : ''}${h.users.length ? `<div class="sub">${esc(h.users.join(', '))}</div>` : ''}</td>
      <td>${fmtBytes(h.down)}</td><td>${fmtBytes(h.up)}</td><td>${h.conns}</td>
      <td>${h.denied ? `<span style="color:var(--critical)">${h.denied}</span>` : '0'}</td></tr>`).join('');
    $('tbl').innerHTML = rows || `<tr><td colspan="5" class="sub" style="text-align:center;padding:20px">${_('Nessun host nella finestra')}</td></tr>`;
  }
  $('tbl').addEventListener('click', e => { const tr = e.target.closest('tr[data-ip]'); if (tr) select(tr.dataset.ip); });

  function select(ip) { selected = selected === ip ? null : ip; renderTable(); renderDetail(); }

  function renderDetail() {
    const el = $('detail');
    const h = selected && snap.hosts.find(x => hk(x) === selected);
    if (!h) { el.innerHTML = ''; return; }
    const ed = snap.edges.filter(e => e.host === hk(h)).sort((a, b) => (b.up + b.down) - (a.up + a.down)).slice(0, 8);
    const dn = ip => { const d = snap.dests.find(x => x.ip === ip); return d ? label(d) + (cty(d) ? ` · ${cty(d)}` : '') : ip; };
    const blk = window.canBlock && window.canBlock(), app = esc((window.ME && window.ME.app) || '');
    el.innerHTML = `<b>${esc(label(h))}</b> <span class="sub">${esc(h.ip)}</span>
      ${h.mac ? `<div><button class="mini" style="margin-top:6px" onclick="window.showDevice && window.showDevice('${esc(h.mac)}', true)">${_('apri scheda dispositivo')} ↓</button></div>` : ''}
      ${blk ? `<div><button class="mini bad" style="margin-top:6px" data-blk-host>${_('Isola dispositivo da internet in {app}…', { app })}</button></div>` : ''}
      <div class="kv"><div>Download</div><div>${fmtBytes(h.down)}</div><div>Upload</div><div>${fmtBytes(h.up)}</div>
      <div>${_('Connessioni')}</div><div>${h.conns}</div><div>${_('Bloccate')}</div><div>${h.denied}</div>
      <div>${_('Utenti')}</div><div>${esc(h.users.join(', ') || '–')}</div><div>App</div><div>${esc(h.apps.join(', ') || '–')}</div></div>
      ${ed.length ? `<div class="sub" style="margin-top:10px">${_('Destinazioni principali')}</div>` +
        ed.map((e, i) => `<div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><span style="overflow:hidden;text-overflow:ellipsis">${esc(dn(e.remote))}</span><span class="sub">${fmtBytes(e.up + e.down)}${blk ? ` <button class="mini bad" data-blk="${i}" title="${esc(_('Blocca in {app}…', { app: (window.ME && window.ME.app) || '' }))}">⛔</button>` : ''}</span></div>`).join('') : ''}`;
    if (!blk) return;
    const dest = ip => snap.dests.find(x => x.ip === ip) || {};
    el.querySelectorAll('[data-blk]').forEach(b => b.onclick = () => { const e = ed[+b.dataset.blk], d = dest(e.remote);
      window.bvBlock({ what: 'connection', host: h.ip, host_name: label(h), remote: e.remote, remote_name: d.name || '', country: d.country || '',
                       port: e.port || '', proto: (e.proto || '').toLowerCase(), chain: e.chain || '', dir: e.dir || '' }); });
    const hb = el.querySelector('[data-blk-host]');
    if (hb) hb.onclick = () => { const e = ed.find(x => x.chain) || {};
      window.bvBlock({ what: 'host', host: h.ip, host_name: label(h), chain: e.chain || '', dir: e.dir || '' }); };
  }

  // ---------- disegno ----------
  function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); }

  function drawNode(n) {
    const sel = selected && n.kind === 'h' && n.ip === selected;
    const dim = selected && !(n.kind === 'h' ? sel : snap.edges.some(e => e.host === selected && e.remote === n.ip));
    ctx.globalAlpha = n.a * (dim ? 0.3 : 1);
    const d = n.data, tot = d.up + d.down;
    const r = 4 + Math.min(7, Math.log10(tot + 1) * 0.9);
    if (n.kind === 'h' && d.alert) {
      ctx.strokeStyle = d.alert >= 3 ? C.crit : d.alert === 2 ? '#f18a59' : '#fbb315'; ctx.lineWidth = 2.5;
      ctx.beginPath(); ctx.arc(n.x, n.y, r + 7 + Math.sin(performance.now() / 300) * 1.5, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = ctx.strokeStyle; ctx.font = '600 13px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText('⚠', n.x + r + 12, n.y);
    }
    ctx.fillStyle = C.surface; ctx.strokeStyle = sel || hover === n ? C.ink : C.axis; ctx.lineWidth = sel ? 2 : 1.5;
    ctx.beginPath(); ctx.arc(n.x, n.y, r + 2, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = d.denied && !tot ? C.crit : n.kind === 'h' ? C.down : C.ink2;
    ctx.beginPath(); ctx.arc(n.x, n.y, r - 1, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = C.ink; ctx.font = '600 12px system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    const name = label(d).slice(0, 30), sub = n.kind === 'h'
      ? d.remote_site ? `${d.remote_site} · ${d.ip} · ${fmtBytes(tot)}` : (d.name ? d.ip + ' · ' : '') + `${fmtBytes(tot)} · ${d.conns} conn` + (d.users && d.users.length ? ' · ' + d.users[0] : '')
      : [d.name || !d.app ? d.app : d.ip, cty(d), fmtBytes(tot)].filter(Boolean).join(' · ');
    if (n.kind === 'h') { ctx.textAlign = 'right'; ctx.fillText(name, n.x - r - 10, n.y - 7);
      ctx.fillStyle = C.ink2; ctx.font = '11px system-ui, sans-serif'; ctx.fillText(sub, n.x - r - 10, n.y + 8); }
    else { ctx.textAlign = 'left'; ctx.fillText(name, n.x + r + 10, n.y - 7);
      ctx.fillStyle = C.ink2; ctx.font = '11px system-ui, sans-serif'; ctx.fillText(sub, n.x + r + 10, n.y + 8); }
    ctx.globalAlpha = 1;
  }

  function drawFirewall() {
    if (!boxes.length) layoutBoxes();
    for (const F of boxes) {
      ctx.fillStyle = '#202020'; ctx.strokeStyle = F.fws.length > 1 ? '#338ced' : C.axis; ctx.lineWidth = 1.5;
      roundRect(F.x - F.w/2, F.y - F.h/2, F.w, F.h, 12); ctx.fill(); ctx.stroke();
      if (F.fws.length > 1) {   // sede con più firewall unita: righe interne con i singoli firewall
        ctx.globalAlpha = .5; ctx.strokeStyle = '#338ced'; ctx.setLineDash([3, 4]);
        roundRect(F.x - F.w/2 + 4, F.y - F.h/2 + 4, F.w - 8, F.h - 8, 9); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
      }
      ctx.fillStyle = C.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      const big = F.h >= 80, ln = big ? [-22, -6, 14, 30] : [-11, 5, 0, 0];
      ctx.font = '600 13px system-ui, sans-serif'; let nm = F.name; while (nm.length > 4 && ctx.measureText(nm).width > F.w - 16) nm = nm.slice(0, -1);
      ctx.fillText(nm === F.name ? nm : nm.slice(0, -1) + '…', F.x, F.y + ln[0]);
      ctx.font = '11px system-ui, sans-serif'; ctx.fillStyle = F.live || !snap ? C.ink2 : '#fbb315';
      const wan = F.win != null || F.wout != null;
      if (big) {
        ctx.fillText(F.sub, F.x, F.y + ln[1]);
        ctx.fillStyle = C.ink; ctx.font = '12px system-ui, sans-serif';
        if (wan) { ctx.fillText('↓ ' + fmtBits(F.win), F.x, F.y + ln[2]); ctx.fillText('↑ ' + fmtBits(F.wout), F.x, F.y + ln[3]); }
        else ctx.fillText(_('interno · senza WAN'), F.x, F.y + ln[2] + 8);
      } else ctx.fillText(wan ? `↓ ${fmtBits(F.win)}  ↑ ${fmtBits(F.wout)}` : F.sub + ' · ' + _('interno'), F.x, F.y + ln[1]);
    }
    ctx.fillStyle = C.ink2; ctx.font = '11px system-ui, sans-serif';
    const X = colX();
    ctx.textAlign = 'center';
    ctx.fillText(_('RETE INTERNA'), X.h - 60, 24); ctx.fillText(_('INTERNET / DESTINAZIONI'), X.d + 60, 24);
  }

  function drawEdges() {
    if (!snap) return;
    for (const e of snap.edges) {
      const h = nodes.get('h:' + e.host), d = nodes.get('d:' + e.remote);
      if (!h || !d) continue;
      const on = !selected || e.host === selected;
      const s = segs(h, d, e.fw), tot = e.up + e.down;
      ctx.strokeStyle = e.denied && !tot ? C.crit : '#5a6b80';
      ctx.globalAlpha = Math.min(h.a, d.a) * (on ? 0.32 : 0.06);
      ctx.lineWidth = Math.max(1, Math.min(6, Math.log10(tot + 1) * 0.8));
      ctx.beginPath(); ctx.moveTo(...s[0][0]); ctx.bezierCurveTo(...s[0][1], ...s[0][2], ...s[0][3]);
      ctx.moveTo(...s[1][0]); ctx.bezierCurveTo(...s[1][1], ...s[1][2], ...s[1][3]); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // flusso continuo: per ogni arco genera particelle in proporzione al traffico della finestra
  let acc = new Map();
  function ambient(dt) {
    if (!snap || reduceMotion) return;
    for (const e of snap.edges) {
      const key = e.host + '>' + e.remote + '>' + (e.fw || '');
      const bpsD = e.down * 8 / snap.window, bpsU = e.up * 8 / snap.window;
      const rD = Math.min(8, Math.log10(bpsD + 1) * 0.5), rU = Math.min(5, Math.log10(bpsU + 1) * 0.35);
      const a = acc.get(key) || { d: 0, u: 0 };
      a.d += rD * dt; a.u += rU * dt;
      while (a.d >= 1) { a.d--; spawn(e.host, e.remote, 'down', e.down / 20, e.fw); }
      while (a.u >= 1) { a.u--; spawn(e.host, e.remote, 'up', e.up / 20, e.fw); }
      acc.set(key, a);
    }
  }

  function drawParticles(dt) {
    for (let i = particles.length - 1; i >= 0; i--) {
      const p = particles[i];
      p.t += p.sp * dt * (p.deny ? 1 : 0.55);
      if (p.deny) {
        if (p.t >= 1) { bursts.push({ x: p.ex, y: p.ey, t: 0 }); particles.splice(i, 1); continue; }
        const k = p.t * p.t;
        const x = p.sx + (p.ex - p.sx) * k, y = p.sy + (p.ey - p.sy) * k;
        ctx.fillStyle = C.crit; ctx.globalAlpha = 0.9;
        ctx.beginPath(); ctx.arc(x, y, p.r, 0, Math.PI * 2); ctx.fill();
        continue;
      }
      if (p.t >= 1 || p.h.a < 0.05 || p.d.a < 0.05) { particles.splice(i, 1); continue; }
      const on = !selected || p.h.ip === selected;
      const s = segs(p.h, p.d, p.f);
      const [x, y] = pointOn(s, p.up ? p.t : 1 - p.t);
      ctx.globalAlpha = (on ? 0.95 : 0.08) * Math.min(1, p.t * 6, (1 - p.t) * 6);
      ctx.fillStyle = p.up ? C.up : C.down;
      ctx.beginPath(); ctx.arc(x, y + p.jit * Math.sin(p.t * Math.PI), p.r, 0, Math.PI * 2); ctx.fill();
    }
    ctx.globalAlpha = 1;
    for (let i = bursts.length - 1; i >= 0; i--) {
      const b = bursts[i]; b.t += dt * 1.6;
      if (b.t >= 1) { bursts.splice(i, 1); continue; }
      const s = 4 + b.t * 7;
      ctx.globalAlpha = 1 - b.t; ctx.strokeStyle = C.crit; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(b.x - s, b.y - s); ctx.lineTo(b.x + s, b.y + s);
      ctx.moveTo(b.x + s, b.y - s); ctx.lineTo(b.x - s, b.y + s); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  let prev = performance.now();
  let lastFrame = 0;
  function frame(now) { draw(now); requestAnimationFrame(frame); }
  function draw(now) {
    lastFrame = performance.now();
    const dt = Math.min(0.1, (now - prev) / 1000); prev = now;
    ctx.clearRect(0, 0, W, H);
    for (const [k, n] of nodes) {
      n.y += (n.ty - n.y) * Math.min(1, dt * 4); n.x += ((n.tx ?? n.x) - n.x) * Math.min(1, dt * 4);
      n.a += (n.ta - n.a) * Math.min(1, dt * 3);
      if (n.ta === 0 && n.a < 0.02) nodes.delete(k);
    }
    drawEdges();
    ambient(dt);
    drawFirewall();
    drawParticles(dt);
    if (snap) for (const n of nodes.values()) drawNode(n);
  }
  // se il browser sospende l'animazione (scheda in background, stampa, screenshot) disegna comunque lo stato attuale
  function paintNow() {
    if (performance.now() - lastFrame < 1000) return;
    for (const n of nodes.values()) { n.y = n.ty ?? n.y; n.x = n.tx ?? n.x; n.a = n.ta; }
    draw(performance.now());
  }

  // ---------- hover e click ----------
  function nodeAt(x, y) {
    for (const n of nodes.values()) if (n.a > 0.5 && Math.hypot(n.x - x, n.y - y) < 16) return n;
    return null;
  }
  cv.addEventListener('mousemove', ev => {
    const r = cv.getBoundingClientRect(), n = nodeAt(ev.clientX - r.left, ev.clientY - r.top);
    hover = n; cv.style.cursor = n ? 'pointer' : 'default';
    const tip = $('tip');
    if (!n) { tip.style.display = 'none'; return; }
    const d = n.data;
    tip.innerHTML = `<b>${esc(label(d))}</b><br><span class="sub">${esc(d.ip)}${cty(d) ? ' · ' + esc(cty(d)) : ''}</span><br>
      ↓ ${fmtBytes(d.down)} &nbsp; ↑ ${fmtBytes(d.up)}<br>${_(d.conns === 1 ? '1 connessione' : '{n} connessioni', { n: d.conns })}${d.denied ? ` · <span style="color:var(--critical)">${_('{n} bloccate', { n: d.denied })}</span>` : ''}
      ${d.app ? '<br>App: ' + esc(d.app) : ''}${d.apps && d.apps.length ? '<br>App: ' + esc(d.apps.join(', ')) : ''}
      ${d.nhosts ? `<br>${_(d.nhosts === 1 ? '1 host interno' : '{n} host interni', { n: d.nhosts })}` : ''}`;
    tip.style.display = 'block';
    tip.style.left = Math.min(innerWidth - 330, ev.clientX + 14) + 'px'; tip.style.top = (ev.clientY + 14) + 'px';
  });
  cv.addEventListener('mouseleave', () => { hover = null; $('tip').style.display = 'none'; });
  cv.addEventListener('click', ev => {
    const r = cv.getBoundingClientRect(), n = nodeAt(ev.clientX - r.left, ev.clientY - r.top);
    if (n && n.kind === 'h') select(n.ip); else if (!n && selected) select(selected);
    else if (!n && boxes.length > 1) { const b = boxes.find(b => Math.abs(ev.clientX - r.left - b.x) < b.w / 2 && Math.abs(ev.clientY - r.top - b.y) < b.h / 2);
      if (b && b.fws.length === 1 && window.openFw) window.openFw(b.fws[0].id); }
  });

  // ---------- WebSocket ----------
  let ws, wsFw = null, wsFlt = '', wsErr = false;
  // replay: stessa connessione, ma verso /ws/replay con ora di partenza e velocità (window.RP è gestito dalla barra del replay)
  function connect() {
    if (!wsFw) return;
    const RP = window.RP || {};
    const qs = (wsFw.includes(',') ? 'fws=' + encodeURIComponent(wsFw) : 'fw=' + encodeURIComponent(wsFw)) + wsFlt +
               (RP.on ? `&from=${RP.vt}&speed=${RP.speed}` : '');
    const mine = ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + (RP.on ? '/ws/replay?' : '/ws?') + qs);
    if (RP.on) ws.onopen = () => { if (RP.paused) ws.send(JSON.stringify({ cmd: 'pause' })); };
    wsErr = false;
    ws.onmessage = m => { if (ws !== mine) return; const d = JSON.parse(m.data);
      if (d.error) { wsErr = true; window.pfBad && window.pfBad(d.error); return; }
      if (d.replay) { window.rpUpdate && window.rpUpdate(d.replay); window.globeFeed && window.globeFeed(d); }
      if (!demo) onSnapshot(d); };
    ws.onclose = () => { if (ws !== mine || wsErr) return; $('feedDot').className = 'dot'; $('ovMsg').textContent = _('Connessione al server persa, riprovo…'); setTimeout(() => { if (ws === mine) connect(); }, 2000); };
  }
  // chiamate dalla navigazione: cambio firewall e pagina live mostrata
  window.liveSetFw = fw => {
    fw = Array.isArray(fw) ? fw.join(',') : fw;
    if (fw === wsFw) return;
    wsFw = fw; snap = null; boxes = []; boxOf = new Map(); selected = null; nodes.clear(); particles.length = 0; bursts.length = 0;
    $('tbl').innerHTML = ''; $('detail').innerHTML = '';
    const old = ws; ws = null; if (old) { old.onclose = null; old.close(); }
    connect();
  };
  window.liveReconnect = () => {
    snap = null; boxes = []; boxOf = new Map(); selected = null; nodes.clear(); particles.length = 0; bursts.length = 0;
    $('tbl').innerHTML = ''; $('detail').innerHTML = '';
    const old = ws; ws = null; if (old) { old.onclose = null; old.close(); }
    connect();
  };
  window.liveSend = cmd => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(cmd)); };
  // filtro porta/protocollo: il server manda solo il traffico che lo rispetta
  window.liveSetFilter = f => {
    if (f === wsFlt) return;
    wsFlt = f; particles.length = 0; bursts.length = 0;
    if (!wsFw) return;
    const old = ws; ws = null; if (old) { old.onclose = null; old.close(); }
    connect();
  };
  window.liveResize = () => {
    const bar = document.querySelector('.page[data-page="live"] .bar');
    document.documentElement.style.setProperty('--hdr', (document.querySelector('header').offsetHeight + (bar ? bar.offsetHeight : 45) + 6) + 'px');
    resize(); lastFrame = 0; paintNow(); };

  // ---------- demo (dati simulati, chiaramente segnalati) ----------
  let demoTimer = null, demoFlows = [];
  const demoHosts = Array.from({ length: 11 }, (x, i) => ({ ip: '192.168.1.' + (10 + i * 7), name: ['pc-amministrazione', 'nb-marco', 'nb-giulia', 'srv-files', 'stampante-1', 'pc-magazzino', 'tv-sala', 'nb-luca', 'telefono-anna', 'nas', 'pc-reception'][i] + '.demo', w: Math.random() ** 2 }));
  const demoDests = [['YouTube', 'USA'], ['Microsoft 365', 'IRL'], ['Google', 'USA'], ['WhatsApp', 'DEU'], ['Netflix', 'NLD'], ['Dropbox', 'USA'], ['Zoom', 'USA'], ['Apple iCloud', 'USA'], ['Cloudflare DNS', 'USA'], ['Aruba PEC', 'ITA'], ['Windows Update', 'IRL'], ['Spotify', 'SWE']]
    .map(([app, c], i) => ({ ip: '203.0.113.' + (20 + i * 9), name: '', app, country: c, w: Math.random() }));
  function demoTick() {
    const now = Date.now() / 1000, ev = [];
    const n = 4 + Math.floor(Math.random() * 10);
    for (let i = 0; i < n; i++) {
      const h = demoHosts[Math.floor(Math.random() ** 1.6 * demoHosts.length)], d = demoDests[Math.floor(Math.random() ** 1.4 * demoDests.length)];
      const big = d.app === 'YouTube' || d.app === 'Netflix' || d.app === 'Windows Update';
      const down = Math.floor((big ? 2e6 : 4e4) * Math.random() * (0.3 + h.w)), up = Math.floor(down * (0.05 + Math.random() * 0.2));
      const f = { t: now, host: h.ip, remote: d.ip, up, down, denied: false };
      demoFlows.push(f); ev.push(f);
    }
    if (Math.random() < 0.6) { const f = { t: now, host: '192.168.1.1', remote: '198.51.100.' + Math.floor(Math.random() * 250), up: 0, down: 0, denied: true, dir: 'in' }; demoFlows.push(f); ev.push(f); }
    demoFlows = demoFlows.filter(f => f.t > now - 60);
    const agg = (key, list) => { const m = new Map(); for (const f of demoFlows) { const k = f[key]; const o = m.get(k) || { ip: k, up: 0, down: 0, conns: 0, denied: 0 }; o.up += f.up; o.down += f.down; o.conns++; o.denied += f.denied ? 1 : 0; m.set(k, o); } return [...m.values()].map(o => ({ ...list.find(x => x.ip === o.ip), ...o })).filter(o => o.name !== undefined || o.app).sort((a, b) => (b.up + b.down) - (a.up + a.down)); };
    const hosts = agg('host', demoHosts).map(h => ({ ...h, users: [], apps: [] }));
    const dests = agg('remote', demoDests).slice(0, 14).map(d => ({ ...d, nhosts: new Set(demoFlows.filter(f => f.remote === d.ip).map(f => f.host)).size }));
    const em = new Map(); for (const f of demoFlows) { if (f.denied) continue; const k = f.host + '|' + f.remote; const o = em.get(k) || { host: f.host, remote: f.remote, up: 0, down: 0, denied: 0 }; o.up += f.up; o.down += f.down; em.set(k, o); }
    const tu = hosts.reduce((s, h) => s + h.up, 0), td = hosts.reduce((s, h) => s + h.down, 0);
    onSnapshot({ now, window: 60, wan: { in_bps: td * 8 / 60, out_bps: tu * 8 / 60 },
      totals: { hosts: hosts.length, conns: demoFlows.length, denied: demoFlows.filter(f => f.denied).length },
      hosts, dests, edges: [...em.values()], events: ev, status: { last_event: now } });
  }
  function setDemo(on) {
    demo = on; $('demoBanner').style.display = on ? 'block' : 'none';
    nodes.clear(); particles.length = 0; selected = null; demoFlows = [];
    clearInterval(demoTimer); if (on) { demoTimer = setInterval(demoTick, 1000); demoTick(); for (const n of nodes.values()) n.a = 1; }
  }
  $('demoOn').onclick = () => setDemo(true);
  $('demoOff').onclick = () => setDemo(false);
  if (new URLSearchParams(location.search).has('demo')) setDemo(true);

  // separati / uniti per sede: compare solo se nel gruppo c'è una sede con più firewall
  window.liveMergeAvail = on => { $('mergeSel').hidden = !on; $('liveHint').hidden = on; if (!on && merge) setMerge(false); };
  function setMerge(m) { merge = m; for (const b of $('mergeSel').children) b.classList.toggle('on', (b.dataset.m === '1') === m);
    particles.length = 0; layout(true); lastFrame = 0; paintNow(); }
  $('mergeSel').addEventListener('click', e => { const b = e.target.closest('button[data-m]'); if (b) setMerge(b.dataset.m === '1'); });
  window.liveMerge = setMerge;

  resize(); requestAnimationFrame(frame);
})();
