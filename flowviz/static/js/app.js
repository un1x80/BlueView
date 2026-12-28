// BlueView: tutte le altre pagine (panoramica, stato, dispositivi, globo, allarmi, zone, TV, replay...).
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const css = getComputedStyle(document.documentElement);
  const COL = { down: css.getPropertyValue('--down').trim(), up: css.getPropertyValue('--up').trim() };
  const CAT = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
  const fmtBits = b => b == null ? '–' : b < 1e3 ? b.toFixed(0) + ' bps' : b < 1e6 ? (b/1e3).toFixed(1) + ' Kbps'
    : b < 1e9 ? (b/1e6).toFixed(1) + ' Mbps' : (b/1e9).toFixed(2) + ' Gbps';
  const fmtBytes = b => b < 1024 ? Math.round(b) + ' B' : b < 1048576 ? (b/1024).toFixed(1) + ' KB'
    : b < 1073741824 ? (b/1048576).toFixed(1) + ' MB' : (b/1073741824).toFixed(2) + ' GB';
  const fmtN = n => n >= 1e6 ? (n/1e6).toFixed(1) + 'M' : n >= 1e4 ? (n/1e3).toFixed(1) + 'k' : String(Math.round(n));
  const fmtPct = v => v == null ? '–' : Math.round(v) + '%';
  const fmtUp = s => { if (s == null) return '–'; const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    return d ? _('{d}g {h}h', { d, h }) : h ? `${h}h ${m}m` : `${m}m`; };
  let range = '24h', FW = null, page = 'overview', fleet = [], SCOPE = 'fw', TENANT = null, SITE = null;
  // gruppo mostrato: tutto il cliente (SITE null) oppure una sede
  const groupIds = () => fleet.filter(f => (f.tenant || '') === TENANT && (SITE == null || f.site === SITE)).map(f => f.id);
  const q = (path, extra = '') => path + (path.includes('?') ? '&' : '?') + (SCOPE === 'tenant' ? 'fws=' + encodeURIComponent(groupIds().join(',')) : 'fw=' + encodeURIComponent(FW)) + (extra ? '&' + extra : '');
  window.openFw = id => { location.hash = '#/' + id + '/live'; };
  const fwName = id => (fleet.find(f => f.id === id) || {}).name || id || '';
  const tip = $('tip');
  const showTip = (ev, html) => { tip.innerHTML = html; tip.style.display = 'block';
    tip.style.left = Math.min(innerWidth - 330, ev.clientX + 14) + 'px'; tip.style.top = (ev.clientY + 14) + 'px'; };
  const hideTip = () => { tip.style.display = 'none'; };

  // ---------- grafico a linee / colonne in SVG, con mirino e tooltip ----------
  const RANGES = { '1h': 3600, '6h': 21600, '24h': 86400, '7d': 604800 };
  function chart(el, series, { fmt = v => v, yMax = null, bars = false, step = 0 } = {}) {
    const W = el.clientWidth, H = el.clientHeight, L = 58, Rm = 8, T = 6, B = 22;
    const pts = series.flatMap(s => s.points);
    if (!pts.length) { el.innerHTML = '<div class="empty">' + _('Nessun dato nel periodo') + '</div>'; return; }
    const ts = [...new Set(pts.map(p => p[0]))].sort((a, b) => a - b);
    // l'asse copre sempre tutto il periodo scelto, anche dove i dati non ci sono ancora
    const t1 = Date.now() / 1000, t0 = t1 - RANGES[range];
    let max = yMax;
    if (max == null) {
      if (bars) { const tot = new Map(); for (const s of series) for (const [t, v] of s.points) tot.set(t, (tot.get(t) || 0) + v); max = Math.max(1, ...tot.values()); }
      else max = Math.max(1e-9, ...pts.map(p => p[1]));
      const mag = Math.pow(10, Math.floor(Math.log10(max))), n = max / mag;
      max = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag;
    }
    const lead = Math.round(max / Math.pow(10, Math.floor(Math.log10(max))));
    const NT = lead === 5 ? 5 : 4;
    const bw = bars ? Math.max(2, step / (t1 - t0) * (W - L - Rm) - 2) : 0;
    const x = t => L + (t - t0) / (t1 - t0) * (W - L - Rm), y = v => T + (1 - v / max) * (H - T - B);
    let g = '';
    for (let i = 0; i <= NT; i++) { const v = max * i / NT, yy = y(v);
      g += `<line x1="${L}" x2="${W - Rm}" y1="${yy}" y2="${yy}" stroke="${i ? '#303030' : '#474747'}" stroke-width="1"/>`;
      g += `<text x="${L - 8}" y="${yy + 4}" fill="#9c9c9c" font-size="11" text-anchor="end">${esc(fmt(v))}</text>`; }
    const span = t1 - t0, fmtT = t => { const d = new Date(t * 1000);
      return span > 2 * 86400 ? d.toLocaleDateString(LOC, { day: '2-digit', month: '2-digit' }) + ' ' + d.toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' })
        : d.toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' }); };
    for (let i = 0; i < 5; i++) { const t = t0 + span * i / 4;
      g += `<text x="${x(t)}" y="${H - 5}" fill="#9c9c9c" font-size="11" text-anchor="${i === 0 ? 'start' : i === 4 ? 'end' : 'middle'}">${fmtT(t)}</text>`; }
    let marks = '';
    if (bars) {
      const acc = new Map();
      series.forEach(s => { for (const [t, v] of s.points) { if (!v) continue; const base = acc.get(t) || 0;
        const y1 = y(base + v), y0 = y(base);
        marks += `<rect x="${x(t) - bw - 1}" y="${y1}" width="${bw}" height="${Math.max(1, y0 - y1 - (base ? 2 : 0))}" rx="${Math.min(4, bw / 2)}" fill="${s.color}"/>`;
        acc.set(t, base + v); } });
    } else {
      for (const s of series) { if (!s.points.length) continue;
        const d = s.points.map((p, i) => (i ? 'L' : 'M') + x(p[0]).toFixed(1) + ',' + y(Math.min(p[1], max)).toFixed(1)).join('');
        marks += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`; }
    }
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${g}${marks}
      <line class="xh" x1="0" x2="0" y1="${T}" y2="${H - B}" stroke="#9c9c9c" stroke-width="1" visibility="hidden"/>
      <g class="dots"></g><rect x="${L}" y="0" width="${W - L - Rm}" height="${H}" fill="transparent"/></svg>`;
    const svg = el.querySelector('svg'), xh = svg.querySelector('.xh'), dots = svg.querySelector('.dots');
    svg.addEventListener('mousemove', ev => {
      const r = svg.getBoundingClientRect(), mx = ev.clientX - r.left;
      const cx = t => bars ? x(t) - bw / 2 - 1 : x(t);
      let best = ts[0]; for (const t of ts) if (Math.abs(cx(t) - mx) < Math.abs(cx(best) - mx)) best = t;
      if (bars && Math.abs(cx(best) - mx) > bw / 2 + 4) { xh.setAttribute('visibility', 'hidden'); hideTip(); return; }
      xh.setAttribute('x1', cx(best)); xh.setAttribute('x2', cx(best)); xh.setAttribute('visibility', 'visible');
      const rows = series.map(s => { const p = s.points.find(p => p[0] === best); return { s, v: p ? p[1] : null }; });
      dots.innerHTML = bars ? '' : rows.filter(r => r.v != null).map(r => `<circle cx="${x(best)}" cy="${y(Math.min(r.v, max))}" r="4" fill="${r.s.color}" stroke="#191919" stroke-width="2"/>`).join('');
      showTip(ev, `<b>${new Date(best * 1000).toLocaleString(LOC, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</b><br>` +
        rows.filter(r => !bars || r.v).map(r => `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${r.s.color};margin-right:6px"></span>${esc(r.s.name)}: <b>${r.v == null ? '–' : esc(fmt(r.v))}</b>`).join('<br>') +
        (bars && !rows.some(r => r.v) ? _('nessun evento') : ''));
    });
    svg.addEventListener('mouseleave', () => { xh.setAttribute('visibility', 'hidden'); dots.innerHTML = ''; hideTip(); });
  }

  function blist(el, items, fmt, names = {}) {
    if (!items || !items.length) { el.innerHTML = '<div class="empty">' + _('Nessun dato nel periodo') + '</div>'; return; }
    const max = Math.max(...items.map(i => i.v), 1);
    el.innerHTML = items.map(i => { const nm = names[i.k] ? `${names[i.k]}` : i.k, ipx = names[i.k] ? i.k : (i.ip || '');
      return `<div class="brow" title="${esc(nm)}${ipx ? ' – ' + esc(ipx) : ''}: ${esc(fmt(i.v))}"><span class="n">${esc(nm)}${ipx ? ` <span class="sub">${esc(ipx)}</span>` : ''}</span>
        <span class="val">${esc(fmt(i.v))}</span><div class="track"><div class="fill" style="width:${Math.max(1, i.v / max * 100)}%"></div></div></div>`; }).join('');
  }

  // ---------- stato ----------
  const SVC = { 0: ['st-off', '○', _('non usato')], 1: ['st-bad', '■', _('fermo')], 2: ['st-warn', '◐', _('in avvio')], 3: ['st-ok', '●', _('attivo')],
    4: ['st-bad', '■', _('in uscita')], 5: ['st-bad', '✕', _('morto')], 6: ['st-bad', '✕', _('bloccato')], 7: ['st-off', '○', _('non registrato')] };
  const SVCN = { pop3: 'POP3', imap4: 'IMAP4', smtp: 'SMTP', ftp: 'FTP', http: _('Proxy web'), antivirus: 'Antivirus', antispam: 'Antispam', dns: 'DNS',
    ha: 'HA', ips: 'IPS', apache: 'Apache', ntp: 'NTP', tomcat: 'Tomcat', sslvpn: 'SSL VPN', ipsecvpn: 'IPsec VPN', database: 'Database',
    network: _('Rete'), garner: 'Logging', drouting: _('Routing dinamico'), sshd: 'SSH', dgd: 'Gateway monitor' };
  const LIC = { 0: ['st-off', _('nessuna')], 1: ['st-warn', _('in prova')], 2: ['st-off', _('non sottoscritta')], 3: ['st-ok', _('attiva')], 4: ['st-bad', _('scaduta')], 5: ['st-bad', _('disattivata')] };
  const LICN = { base_firewall: 'Base firewall', network_protection: 'Network protection', web_protection: 'Web protection', mail_protection: 'Email protection',
    webserver_protection: 'Web server prot.', sandstorm: 'Zero-day (Sandstorm)', enhanced_support: _('Supporto'), enhanced_plus_support: _('Supporto plus'), central_orchestration: 'Central orch.' };

  async function loadStatus() {
    let s; try { s = await (await fetch(q('/api/status'))).json(); } catch { return; }
    $('kCpu').textContent = fmtPct(s.cpu); $('kMem').textContent = fmtPct(s.mem); $('kDisk').textContent = fmtPct(s.disk); $('kUptime').textContent = fmtUp(s.uptime);
    $('wanIfLbl').textContent = _((s.wan_ifs || []).length > 1 ? 'interfacce {name}' : 'interfaccia {name}', { name: s.wan_if }) + ' · ' + (s.source || 'SNMP');
    renderHogs($('hogsStatus'), s.bw, true);
    const ifRe = new RegExp(s.if_re || '^Port\\d'), wans = s.wan_ifs || [s.wan_if];
    $('ifTbl').innerHTML = s.interfaces.filter(i => ifRe.test(i.name)).map(i => {
      const up = i.oper === 1; return `<tr><td>${esc(i.name)}${wans.includes(i.name) ? ' <span class="sub">WAN</span>' : ''}</td>
      <td class="${up ? 'st-ok' : 'st-off'}">${up ? '● ' + _('attiva') : '○ ' + _('giù')}</td><td class="r">${fmtBits(i.in)}</td><td class="r">${fmtBits(i.out)}</td></tr>`; }).join('');
    const order = st => st === 3 ? 1 : (st === 0 || st === 7) ? 2 : 0;
    $('svc').innerHTML = [...s.services].sort((a, b) => order(a.state) - order(b.state) || a.name.localeCompare(b.name)).map(v => {
      const [c, ic, lb] = SVC[v.state] || ['st-off', '?', _('sconosciuto')];
      return `<span class="chip" title="${esc(lb)}"><span class="${c}">${ic}</span>${esc(SVCN[v.name] || v.name)}</span>`; }).join('');
    const inf = s.info || {};
    $('sysInfo').innerHTML = `<div>Firmware</div><div>${esc(inf.firmware || '–')}</div><div>${_('Modello')}</div><div>${esc(inf.device_type || '–')}</div>
      ${inf.ips_version || s.source === 'SNMP' ? `<div>${_('Firme IPS')}</div><div>${esc(inf.ips_version || '–')}</div>` : ''}${inf.kernel ? `<div>Kernel</div><div>${esc(inf.kernel)}</div>` : ''}<div>RAM</div><div>${s.mem_mb ? (s.mem_mb / 1024).toFixed(1) + ' GB · ' + fmtPct(s.mem) : '–'}</div>
      <div>${_('Disco')}</div><div>${s.disk_mb ? (s.disk_mb / 1024).toFixed(0) + ' GB · ' + fmtPct(s.disk) : '–'}</div>
      <div>${esc(s.source || 'SNMP')}</div><div class="${s.up ? 'st-ok' : 'st-bad'}">${s.up ? '● ' + _('raggiungibile') : '✕ ' + _('non risponde')}</div>` +
      s.licenses.map(l => { const [c, lb] = LIC[l.state] || ['st-off', '?'];
        const exp = /\d{4}/.test(l.expiry) && !/2999/.test(l.expiry) ? ' · ' + l.expiry : '';
        return `<div>${esc(LICN[l.name] || l.name)}</div><div class="${c}">${esc(lb + exp)}</div>`; }).join('');
  }

  async function loadHistory() {
    let h; try { h = await (await fetch(q('/api/history?range=' + range))).json(); } catch { return; }
    const pick = a => (a[0] && a[0].points) || [];
    chart($('chWan'), [{ name: 'Download', color: COL.down, points: pick(h.wan_in) }, { name: 'Upload', color: COL.up, points: pick(h.wan_out) }], { fmt: fmtBits });
    chart($('chSys'), [{ name: 'CPU', color: COL.down, points: pick(h.cpu) }, { name: 'RAM', color: COL.up, points: pick(h.mem) }], { fmt: v => Math.round(v) + '%', yMax: 100 });
    const first = pick(h.wan_in)[0];
    $('histNote').textContent = first ? _('dati disponibili dal {when}', { when: new Date(first[0] * 1000).toLocaleString(LOC, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) }) : '';
  }

  const SUB = { Denied: _('Bloccato'), Allowed: _('Consentito'), System: _('Sistema'), Drop: _('Scartato'), Alert: _('Allarme'), Detect: _('Rilevato') };
  async function loadSecurity() {
    const d = await pfFetch(q('/api/security?range=' + range + pfQs())); if (!d) return;
    const comps = d.denied_series.map(s => s.label).sort();
    const ser = d.denied_series.sort((a, b) => comps.indexOf(a.label) - comps.indexOf(b.label)).map((s, i) => ({ name: s.label || _('altro'), color: CAT[i % CAT.length], points: s.points }));
    $('denLeg').innerHTML = ser.map(s => `<span><i style="background:${s.color};height:8px;width:8px;border-radius:2px"></i>${esc(s.name)}</span>`).join('');
    chart($('chDen'), ser, { fmt: v => fmtN(v), bars: true, step: d.step });
    $('denTot').textContent = _('{n} bloccate su {tot} log · colonne da {m} min', { n: fmtN(d.denied_total), tot: fmtN(d.events_total), m: Math.round(d.step / 60) });
    const N = d.names || {};
    blist($('bDenSrc'), d.top_denied_src, fmtN, N); blist($('bDenPort'), d.top_denied_port, fmtN);
    blist($('bHosts'), d.top_hosts, fmtBytes, N); blist($('bApps'), d.top_apps, fmtBytes);
    blist($('bCountries'), d.top_countries, fmtBytes); blist($('bDomains'), d.top_domains.filter(x => x.k !== '–'), fmtN);
    blist($('bCats'), d.web_categories.filter(x => x.k !== '–'), fmtN);
    $('evTbl').innerHTML = d.events.length ? d.events.map(e => { const den = /denied|drop|block/i.test(e.sub);
      return `<tr><td>${new Date(e.t * 1000).toLocaleString(LOC, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })}</td>
      <td>${esc(e.type)}<div class="sub">${esc(e.comp)}</div></td><td class="${den ? 'st-bad' : 'st-off'}">${den ? '✕ ' : ''}${esc(SUB[e.sub] || e.sub)}</td>
      <td>${N[e.src] ? `${esc(N[e.src])}<div class="sub">${esc(e.src)}</div>` : esc(e.src)}</td><td>${esc(e.dst)}</td><td style="white-space:normal">${esc(e.msg)}</td></tr>`; }).join('')
      : `<tr><td colspan="6" class="empty">${_('Nessun evento nel periodo')}</td></tr>`;
  }

  // ---------- dispositivi ----------
  let devices = [], devSel = null;
  const ago = t => { if (!t) return '–'; const s = Date.now() / 1000 - t;
    return s < 90 ? _('adesso') : s < 3600 ? _('{n} min fa', { n: Math.round(s / 60) }) : s < 86400 ? _('{n} h fa', { n: Math.round(s / 3600) })
      : new Date(t * 1000).toLocaleDateString(LOC, { day: '2-digit', month: '2-digit', year: '2-digit' }); };
  const when = t => t ? new Date(t * 1000).toLocaleString(LOC, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '–';
  async function loadDevices() {
    try { devices = await (await fetch(q('/api/devices?range=' + range))).json(); } catch { return; }
    renderDevices(); renderMap();
    if (devSel) loadDevice(devSel);
  }
  function renderDevices() {
    const q = $('devSearch').value.trim().toLowerCase();
    const list = devices.filter(d => !q || [d.name, d.ip, d.mac, d.vendor, d.hostname, ...d.ips.map(i => i.ip)].join(' ').toLowerCase().includes(q))
      .sort((a, b) => (b.down + b.up) - (a.down + a.up) || (b.last_seen || 0) - (a.last_seen || 0));
    const known = devices.filter(d => !d.mac.startsWith('ip:')).length;
    $('devNote').textContent = _('{n} dispositivi riconosciuti dal MAC · traffico nel periodo scelto', { n: known });
    $('devTbl').innerHTML = list.map(d => {
      const old = d.ips.filter(i => i.ip !== d.ip).length;
      const nameSrc = d.alias ? _('nome assegnato da te') : d.hostname ? _('nome dichiarato via DHCP') : _('nome automatico');
      return `<tr data-mac="${esc(d.mac)}" class="${devSel === d.mac ? 'sel' : ''}">
        <td title="${esc(nameSrc)}"><b>${esc(d.name)}</b>${d.status === 'suspect' ? `<span class="badge suspect">⚠ ${_('sospetto')}</span>` : d.status === '' ? `<span class="badge newdev">${_('da riconoscere')}</span>` : ''}${d.alias && d.hostname ? `<div class="sub">DHCP: ${esc(d.hostname)}</div>` : ''}</td>
        <td class="fwcol">${esc((d.fws || [d.fw]).map(fwName).join(', '))}</td><td>${esc(d.vendor || '–')}</td><td class="mono">${d.mac.startsWith('ip:') ? `<span class="sub">${_('sconosciuto')}</span>` : esc(d.mac)}</td>
        <td>${esc(d.ip || '–')}${old ? ` <span class="sub" title="${esc(d.ips.filter(i => i.ip !== d.ip).map(i => i.ip).join(', '))}">${_('+{n} prec.', { n: old })}</span>` : ''}</td>
        <td>${ago(d.last_seen)}</td><td class="r">${fmtBytes(d.down)}</td><td class="r">${fmtBytes(d.up)}</td>
        <td class="r">${d.conns}</td><td class="r">${d.denied ? `<span class="st-bad">${d.denied}</span>` : '0'}</td></tr>`; }).join('')
      || `<tr><td colspan="10" class="empty">${_('Nessun dispositivo')}</td></tr>`;
  }
  $('devSearch').addEventListener('input', renderDevices);
  $('leaseBtn').onclick = () => { $('leaseRes').textContent = ''; $('leaseDlg').showModal(); $('leaseTxt').focus(); };
  $('leaseClose').onclick = () => $('leaseDlg').close();
  $('leaseGo').onclick = async () => {
    const txt = $('leaseTxt').value; if (!txt.trim()) return;
    $('leaseRes').textContent = _('importo…');
    try {
      const r = await (await fetch(q('/api/import-leases'), { method: 'POST', body: txt })).json();
      $('leaseRes').textContent = r.ok ? _('{n} lease letti · {named} con nome · {new} dispositivi nuovi', { n: r.leases, named: r.named, new: r.new_devices }) : _('errore');
      if (r.ok && r.leases) { $('leaseTxt').value = ''; loadDevices(); }
    } catch { $('leaseRes').textContent = _('errore di rete'); }
  };
  $('devTbl').addEventListener('click', e => { const tr = e.target.closest('tr[data-mac]'); if (tr) showDevice(tr.dataset.mac); });
  function showDevice(mac, scroll) {
    if (page !== 'devices') go('devices');
    devSel = mac; renderDevices(); $('devCard').hidden = false; loadDevice(mac);
    if (scroll) setTimeout(() => $('devCard').scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
  }
  window.showDevice = showDevice;
  $('dvClose').onclick = () => { devSel = null; $('devCard').hidden = true; renderDevices(); };
  async function loadDevice(mac) {
    let d; try { d = await (await fetch('/api/device?mac=' + encodeURIComponent(mac) + '&range=' + range)).json(); } catch { return; }
    if (devSel !== mac) return;
    $('dvName').textContent = d.name + (d.ip && d.ip !== d.name ? '  ·  ' + d.ip : ''); $('dvRename').hidden = mac.startsWith('ip:');
    $('dvInfo').innerHTML = `<div>MAC</div><div class="mono">${mac.startsWith('ip:') ? _('sconosciuto') : esc(mac)}${d.random ? ` <span class="sub">(${_('casuale')})</span>` : ''}</div>
      <div>${_('Produttore')}</div><div>${esc(d.vendor || '–')}</div><div>${_('Nome DHCP')}</div><div>${esc(d.hostname || '–')}</div>
      <div>${_('IP attuale')}</div><div>${esc(d.ip || '–')}</div><div>${_('Visto la prima volta')}</div><div>${when(d.first_seen)}</div>
      <div>${_('Ultima attività')}</div><div>${when(d.last_seen)} <span class="sub">${ago(d.last_seen)}</span></div>`;
    $('dvIps').innerHTML = d.ips.map(i => `<tr><td>${esc(i.ip)}</td><td>${when(i.first)}</td><td>${when(i.last)}</td></tr>`).join('')
      || '<tr><td colspan="3" class="empty">–</td></tr>';
    chart($('chDev'), [{ name: 'Download', color: COL.down, points: d.series.map(r => [r[0] + d.step, r[1] * 8 / d.step]) },
                       { name: 'Upload', color: COL.up, points: d.series.map(r => [r[0] + d.step, r[2] * 8 / d.step]) }], { fmt: fmtBits });
    blist($('dvApps'), d.apps, fmtBytes); blist($('dvDests'), d.dests, fmtBytes);
  }
  $('dvRename').onclick = async () => {
    const cur = devices.find(x => x.mac === devSel);
    const v = prompt(_('Nome per questo dispositivo (vuoto = torna al nome automatico):'), cur ? (cur.alias || cur.name) : '');
    if (v === null) return;
    await fetch('/api/device/alias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mac: devSel, alias: v }) });
    loadDevices();
  };

  // ---------- globo degli attacchi ----------
  // Terra a puntini in proiezione ortografica (dati Natural Earth incorporati in /static/globe.json, niente scaricato da internet).
  const gcv = $('gcv'), gctx = gcv.getContext('2d');
  const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let GEO = null, gW = 0, gH = 0, gR = 0, gSites = [], gArcs = [], gRings = [], gLast = 0, gSince = 0, gScope = '', gData = null;
  let gLon = 12, gLat = 32, gDrag = null, gIdleT = 0, gHome = 12, gFrameT = 0, gZ = 1, gBase = 1, BORD = null, bordP = null;
  const G_ZMAX = 8;
  const D2R = Math.PI / 180;
  const vec = (lat, lon) => [Math.cos(lat * D2R) * Math.cos(lon * D2R), Math.cos(lat * D2R) * Math.sin(lon * D2R), Math.sin(lat * D2R)];
  function proj(v, alt = 1) {     // vettore unitario sulla sfera -> [x, y, z] sullo schermo (z > 0 = lato visibile)
    const l0 = gLon * D2R, p0 = gLat * D2R;
    const x1 = -v[0] * Math.sin(l0) + v[1] * Math.cos(l0);
    const y1 = -v[0] * Math.cos(l0) * Math.sin(p0) - v[1] * Math.sin(l0) * Math.sin(p0) + v[2] * Math.cos(p0);
    const z1 = v[0] * Math.cos(l0) * Math.cos(p0) + v[1] * Math.sin(l0) * Math.cos(p0) + v[2] * Math.sin(p0);
    return [gW / 2 + x1 * gR * alt, gH / 2 - y1 * gR * alt, z1];
  }
  function slerp(a, b, t) {
    const d = Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2])));
    if (d < 1e-6) return a;
    const s1 = Math.sin((1 - t) * d) / Math.sin(d), s2 = Math.sin(t * d) / Math.sin(d);
    return [a[0] * s1 + b[0] * s2, a[1] * s1 + b[1] * s2, a[2] * s1 + b[2] * s2];
  }
  function globeResize() {
    const hdr = document.querySelector('header').offsetHeight + document.querySelector('.page[data-page="globe"] .bar').offsetHeight + 6;
    document.documentElement.style.setProperty('--ghdr', hdr + 'px');
    const dpr = devicePixelRatio || 1, r = gcv.getBoundingClientRect(); gW = r.width; gH = r.height;
    gcv.width = gW * dpr; gcv.height = gH * dpr; gctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    gBase = Math.min(gW, gH) * 0.42; gR = gBase * gZ; globeDraw(performance.now());
  }
  // ---- zoom: rotella, doppio clic, pizzico, pulsanti. Oltre 1,6× si disegnano i confini dei paesi (Natural Earth 1:50m)
  function unproj(mx, my) {      // punto dello schermo -> vettore sulla sfera (null se fuori dal globo)
    const x1 = (mx - gW / 2) / gR, y1 = -(my - gH / 2) / gR, r2 = x1 * x1 + y1 * y1; if (r2 > 1) return null;
    const z1 = Math.sqrt(1 - r2), l0 = gLon * D2R, p0 = gLat * D2R;
    return [-x1 * Math.sin(l0) - y1 * Math.cos(l0) * Math.sin(p0) + z1 * Math.cos(l0) * Math.cos(p0),
            x1 * Math.cos(l0) - y1 * Math.sin(l0) * Math.sin(p0) + z1 * Math.sin(l0) * Math.cos(p0),
            y1 * Math.cos(p0) + z1 * Math.sin(p0)];
  }
  function setZoom(z, mx, my, center) {
    z = Math.max(1, Math.min(G_ZMAX, z)); if (Math.abs(z - gZ) < 1e-3 && !center) return;
    const v = mx != null ? unproj(mx, my) : null;
    if (v) {   // il punto sotto il cursore si avvicina al centro (tutto, col doppio clic)
      const lat = Math.asin(Math.max(-1, Math.min(1, v[2]))) / D2R, lon = Math.atan2(v[1], v[0]) / D2R;
      const f = center ? 1 : Math.max(0, 1 - gZ / z), dl = ((lon - gLon + 540) % 360) - 180;
      gLon += dl * f; gLat = Math.max(-80, Math.min(80, gLat + (lat - gLat) * f));
    }
    gZ = z; gR = gBase * gZ; gIdleT = performance.now();
    $('gZl').textContent = gZ > 1.01 ? gZ.toLocaleString(LOC, { maximumFractionDigits: 1, minimumFractionDigits: 1 }) + '×' : '';
    if (gZ > 1.6 && !bordP) bordP = fetch('/static/borders.json').then(r => r.json()).then(d => {
      BORD = d.rings.map(r => { const v = []; let cx = 0, cy = 0, cz = 0;
        for (let i = 0; i < r.length; i += 2) { const p = vec(r[i], r[i + 1]); v.push(p); cx += p[0]; cy += p[1]; cz += p[2]; }
        const n = Math.hypot(cx, cy, cz) || 1, c = [cx / n, cy / n, cz / n];
        let rad = 0; for (const p of v) rad = Math.max(rad, Math.acos(Math.max(-1, Math.min(1, p[0] * c[0] + p[1] * c[1] + p[2] * c[2]))));
        return { v, c, rad }; });
    }).catch(() => { bordP = null; });
    if (gHover) tipShow(null);
    globeDraw(performance.now());
  }
  gcv.addEventListener('wheel', e => { e.preventDefault(); const r = gcv.getBoundingClientRect();
    setZoom(gZ * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  gcv.addEventListener('dblclick', e => { e.preventDefault(); const r = gcv.getBoundingClientRect(); setZoom(gZ * 2, e.clientX - r.left, e.clientY - r.top, true); });
  $('gZoom').addEventListener('click', e => { const b = e.target.closest('button[data-z]'); if (!b) return; e.stopPropagation();
    if (b.dataset.z === 'in') setZoom(gZ * 1.6); else if (b.dataset.z === 'out') setZoom(gZ / 1.6); else { setZoom(1); gIdleT = 0; } });
  $('gZoom').addEventListener('pointerdown', e => e.stopPropagation());
  function drawBorders(g) {
    if (!BORD || gZ <= 1.6) return;
    const a = Math.min(1, (gZ - 1.6) / 0.8), cx = gW / 2, cy = gH / 2, l0 = gLon * D2R, p0 = gLat * D2R;
    const view = [Math.cos(l0) * Math.cos(p0), Math.sin(l0) * Math.cos(p0), Math.sin(p0)];
    g.strokeStyle = `rgba(150,190,235,${(0.55 * a).toFixed(2)})`; g.lineWidth = 0.8; g.beginPath();
    for (const b of BORD) {
      const dz = b.c[0] * view[0] + b.c[1] * view[1] + b.c[2] * view[2];
      if (dz < -Math.sin(b.rad)) continue;                                      // tutto sul retro
      const pc = proj(b.c), m = gR * Math.sin(Math.min(1.5, b.rad)) + 4;       // fuori dallo schermo
      if (pc[0] + m < 0 || pc[0] - m > gW || pc[1] + m < 0 || pc[1] - m > gH) continue;
      let on = false;
      for (const v of b.v) { const p = proj(v); if (p[2] > 0) { on ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]); on = true; } else on = false; }
    }
    g.stroke();
  }
  addEventListener('resize', () => { if (page === 'globe') globeResize(); });
  async function loadGlobe() {
    if (!await geoReady()) return;
    const sc = SCOPE === 'tenant' ? groupIds().join(',') : FW;
    if (sc !== gScope) { gScope = sc; gArcs = []; gRings = []; gSince = 0; gData = null; gPer = null; }
    globeResize(); pollGlobe();
  }
  let geoP = null;      // dati del globo caricati una volta sola (anche se li chiedono insieme globo e periodo)
  const geoReady = () => geoP || (geoP = fetch('/static/globe.json').then(r => r.json()).then(d => { d.v = d.dots.map(x => vec(x[0], x[1])); GEO = d; return true; })
                                         .catch(() => { geoP = null; return false; }));
  // nome del paese: in italiano dal file del globo, nelle altre lingue dal browser (codice ISO a 2 lettere)
  const regionNames = (() => { try { return new Intl.DisplayNames([LOC], { type: 'region' }); } catch { return null; } })();
  const cName = c => { const g = GEO && GEO.countries[c];
    if (g && LANG !== 'it' && g[3] && regionNames) { try { return regionNames.of(g[3]); } catch {} }
    return (g && g[2]) || c || _('sconosciuto'); };
  const flag = c => { const a2 = GEO && GEO.countries[c] && GEO.countries[c][3]; return a2 ? String.fromCodePoint(...[...a2].map(x => 127397 + x.charCodeAt(0))) : '🏳'; };
  const portLbl = (p, name) => p ? `${p}${name ? ' · ' + name : ''}` : '–';
  const siteOf = id => (gSites.find(x => x.id === id) || fleet.find(f => f.id === id) || {}).site || id;
  function ipRows(el, ips) { [...el.querySelectorAll('.brow')].forEach((r, i) => { if (ips[i]) { r.dataset.ip = ips[i]; r.title = _('Clic per i dettagli su {ip}', { ip: ips[i] }); } }); }

  // ---- riquadro sul globo: paese / arco del periodo / lampo in diretta
  let gHover = null, gPin = false;
  function globeHit(mx, my) {
    const cx = gW / 2, cy = gH / 2;
    let best = null, bd = 14;
    for (const a of gArcs) {     // lampo in diretta: la testa dell'arco
      if (!a.info || !a.lastHead) continue; const d = Math.hypot(a.lastHead[0] - mx, a.lastHead[1] - my);
      if (d < bd) { bd = d; best = { kind: 'live', a: a.info }; } }
    if (best) return best;
    bd = 22;
    const cs = new Set((gPer && !RP.on ? gPer.countries : (gData && gData.countries) || []).map(c => c.k));
    for (const k of cs) { const cc = GEO.countries[k]; if (!cc) continue; const p = proj(vec(cc[0], cc[1])); if (p[2] <= 0) continue;
      const d = Math.hypot(p[0] - mx, p[1] - my); if (d < bd) { bd = d; best = { kind: 'country', c: k }; } }
    if (best) return best;
    if (gPer && !RP.on) { bd = 7;
      for (const a of gPer.arcs) for (const p of (a.pts || [])) { if (!p[2]) continue; const d = Math.hypot(p[0] - mx, p[1] - my); if (d < bd) { bd = d; best = { kind: 'country', c: a.c }; } } }
    return best;
  }
  function tipHtml(h) {
    if (h.kind === 'live') { const a = h.a;
      return `<h4><span class="fl">${flag(a.c)}</span>${esc(cName(a.c))}</h4><div class="r"><span>IP</span><span class="ipl" data-ip="${esc(a.ip)}">${esc(a.ip)}</span></div>
        <div class="r"><span>${_('Porta')}</span><span>${esc(portLbl(a.port, a.pname))}</span></div><div class="r"><span>${_('Sede')}</span><span>${esc(siteOf(a.fw))}</span></div>
        <div class="r"><span>${_('Quando')}</span><span>${new Date(a.t * 1000).toLocaleTimeString(LOC)}</span></div>
        <div class="hint">${gPin ? _("clic sull'IP per la scheda completa") : _('clic per fermare il riquadro')}</div>`; }
    const c = h.c, per = gPer && !RP.on, det = per && gPer.details ? gPer.details[c] : null;
    const tot = per ? (gPer.countries.find(x => x.k === c) || {}).v : ((gData && gData.countries.find(x => x.k === c)) || {}).v;
    const last = (gData && gData.recent || []).filter(a => a.c === c).pop();
    let h_ = `<h4><span class="fl">${flag(c)}</span>${esc(cName(c))}</h4>
      <div class="r"><span>${_('Blocchi')} · ${esc(per ? RANGE_LBL[range] : 'replay')}</span><b>${fmtN(tot || 0)}</b></div>`;
    if (last) h_ += `<div class="r"><span>${_('Ultimo')}</span><span>${ago(last.t)}</span></div>`;
    if (det) {
      if (det.ips.length) h_ += `<div class="lab">${_('IP più insistenti')}</div>` + det.ips.map(x => `<div class="r"><span class="ipl" data-ip="${esc(x.k)}">${esc(x.k)}</span><span>${fmtN(x.v)}</span></div>`).join('');
      if (det.ports.length) h_ += `<div class="lab">${_('Porte più provate')}</div>` + det.ports.map(x => `<div class="r"><span>${esc(portLbl(x.k, x.name))}</span><span>${fmtN(x.v)}</span></div>`).join('');
      if (SCOPE === 'tenant' && det.fws.length) h_ += `<div class="lab">${_('Sedi colpite')}</div>` + det.fws.map(x => `<div class="r"><span>${esc(siteOf(x.k))}</span><span>${fmtN(x.v)}</span></div>`).join('');
    }
    return h_ + `<div class="hint">${gPin ? _('clic su un IP per la scheda completa · clic fuori per chiudere') : _('clic per fermare il riquadro e aprire gli IP')}</div>`;
  }
  function tipShow(h, mx, my) {
    const t = $('gTip'); gHover = h;
    if (!h) { t.hidden = true; t.classList.remove('pin'); gPin = false; return; }
    t.innerHTML = tipHtml(h); t.classList.toggle('pin', gPin); t.hidden = false;
    const W = t.offsetWidth, H = t.offsetHeight;
    t.style.left = Math.min(gW - W - 8, mx + 16) + 'px'; t.style.top = Math.max(8, Math.min(gH - H - 8, my - H / 2)) + 'px';
  }
  gcv.addEventListener('pointermove', e => { if (gDrag || gPin || !GEO) return; const r = gcv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const h = globeHit(mx, my); gcv.style.cursor = h ? 'pointer' : 'grab'; if (h) tipShow(h, mx, my); else if (gHover) tipShow(null); });
  gcv.addEventListener('pointerleave', () => { if (!gPin && gHover) tipShow(null); });
  gcv.addEventListener('click', e => { if (gMoved) return; const r = gcv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const h = globeHit(mx, my); if (!h) { tipShow(null); return; }
    if (h.kind === 'live' && gPin === false) { gPin = true; tipShow(h, mx, my); return; }
    gPin = true; tipShow(h, mx, my); });

  // ---- scheda di un IP: cosa sappiamo + link esterni + vai ad Attacchi
  let ATTIP = '';
  const EXT = [['AbuseIPDB', _('segnalazioni di attacchi'), ip => 'https://www.abuseipdb.com/check/' + ip],
               ['VirusTotal', _('reputazione'), ip => 'https://www.virustotal.com/gui/ip-address/' + ip],
               ['Shodan', _("cosa espone quell'IP"), ip => 'https://www.shodan.io/host/' + ip],
               ['ipinfo', _('provider e posizione'), ip => 'https://ipinfo.io/' + ip],
               ['whois (RIPE)', _('a chi è assegnato'), ip => 'https://apps.db.ripe.net/db-web-ui/query?searchtext=' + ip]];
  const LISTS_LONG = { feodo: _('Feodo Tracker: server di botnet'), et_compromised: _('Emerging Threats: host compromesso'), firehol_level1: _('FireHOL livello 1: rete malevola'), tor_exit: _('Nodo di uscita Tor') };
  async function openIp(ip) {
    $('ipTitle').textContent = ip; $('ipSub').textContent = _('carico…'); $('ipBody').innerHTML = ''; $('ipActs').innerHTML = '';
    $('ipExt').innerHTML = EXT.map(([n, d, u]) => `<a href="${esc(u(encodeURIComponent(ip)))}" target="_blank" rel="noopener noreferrer">${esc(n)} ↗<small>${esc(d)}</small></a>`).join('');
    if (!$('ipDlg').open) $('ipDlg').showModal();
    const rg = RANGE_PAGES.has(page) ? range : '24h';
    let d; try { d = await (await fetch(q('/api/ipinfo?range=' + rg + '&ip=' + encodeURIComponent(ip)))).json(); await geoReady(); } catch { $('ipSub').textContent = _('dati non disponibili'); return; }
    if (d.error) { $('ipSub').textContent = d.error; return; }
    $('ipTitle').innerHTML = `${flag(d.country)} ${esc(ip)}`;
    $('ipSub').textContent = [d.country ? cName(d.country) : '', d.rdns].filter(Boolean).join(' · ') || _('nessun nome DNS');
    const chips = a => `<div class="chips">${a.join('')}</div>`;
    let h = `<div class="sec"><b>${esc(RANGE_LBL[rg] || rg)}</b><div style="font-size:15px">${d.total ? _('<b>{n}</b> connessioni bloccate', { n: fmtN(d.total) }) : _('Nessun blocco nel periodo')}${d.last ? _(", l'ultima {ago} ({when})", { ago: esc(ago(d.last)), when: esc(when(d.last)) }) : ''}</div></div>`;
    h += `<div class="sec"><b>${_('Liste di IP malevoli')}</b>${d.lists.length ? chips(d.lists.map(l => `<span class="bad">⚠ ${esc(LISTS_LONG[l] || l)}</span>`)) : `<div class="sub">${_('Non compare in nessuna lista (Feodo, Emerging Threats, FireHOL, Tor).')}</div>`}</div>`;
    if (d.ports.length) h += `<div class="sec"><b>${_('Porte provate')}</b>${chips(d.ports.map(p => `<span>${esc(portLbl(p.port, p.name))} <span class="sub">${esc(p.proto)} · ${fmtN(p.v)}</span></span>`))}</div>`;
    if (d.kinds.length) h += `<div class="sec"><b>${_('Tipo di blocco')}</b>${chips(d.kinds.map(k => `<span>${esc(ATT[k.k] || k.k)} <span class="sub">${fmtN(k.v)}</span></span>`))}</div>`;
    if (d.fws.length > 1 || SCOPE === 'tenant') h += `<div class="sec"><b>${_('Sedi colpite')}</b>${chips(d.fws.map(f => `<span>${esc(f.site || f.name)} <span class="sub">${fmtN(f.n)}</span></span>`))}</div>`;
    if (d.kinds.length && d.kinds.every(k => k.k === 'Invalid Traffic') && d.rdns)
      h += `<div class="sec sub">${_('Sono solo pacchetti fuori sessione da <strong>{who}</strong>: di solito risposte in ritardo di un servizio che usate, non un attacco.', { who: esc(d.rdns.split('.').slice(-2).join('.')) })}</div>`;
    $('ipBody').innerHTML = h;
    const targets = d.fws.length ? d.fws : (SCOPE === 'fw' ? [{ fw: FW, site: '' }] : []);
    $('ipActs').innerHTML = targets.map(f => `<button data-att="${esc(f.fw)}">${_('Vedi in Attacchi')}${targets.length > 1 ? ' · ' + esc(f.site || f.name) : ''}</button>`).join('')
      + `<button data-copy>${_('Copia IP')}</button>`
      + (window.canBlock && window.canBlock() ? `<button class="bad" data-blk-ip>${_('Blocca in {app}…', { app: esc(ME.app || '') })}</button>` : '');
    const bb = $('ipActs').querySelector('[data-blk-ip]');
    if (bb) bb.onclick = () => window.bvBlock({ what: 'ip', remote: ip, remote_name: d.rdns || '', country: d.country || '',
                                                 chains: (d.chains || []).join(','), port: ((d.ports || [])[0] || {}).port || '',
                                                 proto: (((d.ports || [])[0] || {}).proto || '').toLowerCase() });
    $('ipActs').querySelectorAll('[data-att]').forEach(b => b.onclick = () => { ATTIP = ip; $('ipDlg').close(); tipShow(null);
      const h_ = '#/' + b.dataset.att + '/attacks'; if (location.hash === h_) loadAttacks(); else location.hash = h_; });
    $('ipActs').querySelector('[data-copy]').onclick = e => { navigator.clipboard && navigator.clipboard.writeText(ip); e.target.textContent = _('Copiato'); };
  }
  window.openIp = openIp;
  $('ipClose').onclick = () => $('ipDlg').close();
  $('ipDlg').addEventListener('click', e => { if (e.target === $('ipDlg')) $('ipDlg').close(); });
  document.addEventListener('click', e => { const el = e.target.closest('.ipl[data-ip]'); if (!el) return;   /* non le righe del Live, che hanno anche loro data-ip */ e.preventDefault(); e.stopPropagation(); openIp(el.dataset.ip); }, true);

  // periodo scelto: archi fissi paese -> sede, spessore secondo i blocchi, con impulsi che scorrono
  let gPer = null;
  const RANGE_LBL = { '1h': _('ultima ora'), '6h': _('ultime 6 ore'), '24h': _('ultime 24 ore'), '7d': _('ultimi 7 giorni') };
  async function loadGlobePeriod() {
    if (page !== 'globe' || RP.on) return;
    const want = (SCOPE === 'tenant' ? groupIds().join(',') : FW) + '|' + range;
    $('gBigH').textContent = _('Bloccati da internet') + ' · ' + RANGE_LBL[range];
    if (!gPer || gPer.key !== want) { $('gBig').innerHTML = `<small style="margin:0">${_('carico…')}</small>`; }
    let d; try { d = await (await fetch(q('/api/globe/period?range=' + range))).json(); await geoReady(); } catch { return; }
    if ((SCOPE === 'tenant' ? groupIds().join(',') : FW) + '|' + range !== want) return;
    const mx = Math.max(1, ...d.flows.map(f => f.n));
    gPer = { key: want, ...d, arcs: d.flows.map((f, i) => ({ ...f, w: Math.log1p(f.n) / Math.log1p(mx), ph: (i * 0.37) % 1 })) };
    $('gBig').innerHTML = `${fmtN(d.total)}<small>${_('blocchi da {n} paesi', { n: d.countries.length })}</small>`;
    $('gTopH').textContent = _('Paesi da cui arrivano') + ' · ' + RANGE_LBL[range];
    blist($('gTop'), d.countries.map(c => ({ k: flag(c.k) + ' ' + cName(c.k), v: c.v })), fmtN);
    $('gIpsH').textContent = _('IP più insistenti') + ' · ' + RANGE_LBL[range]; $('gIpsH').hidden = $('gIps').hidden = false;
    blist($('gIps'), d.ips.map(x => ({ k: `${flag(x.c)} ${x.ip} · ${cName(x.c)}${SCOPE === 'tenant' ? ' → ' + ((fleet.find(f => f.id === x.fw) || {}).site || '') : ''}`, v: x.v })), fmtN);
    ipRows($('gIps'), d.ips.map(x => x.ip));
  }
  // replay: il globo riceve gli attacchi dalla stessa connessione del Live, con l'ora virtuale
  let gRp = { att: [], vt: 0 };
  function globeReplayReset() { gArcs = []; gRings = []; gRp = { att: [], vt: 0 }; gSince = 0; gData = null; if (!RP.on && page === 'globe') { pollGlobe(); loadGlobePeriod(); } }
  window.globeFeed = d => {
    if (!RP.on || !GEO || !d.globe) return;
    const g = d.globe, vt = d.replay.vt;
    gSites = g.sites.map(s => ({ ...s, v: vec(s.lat, s.lon) }));
    if (gSites.length) gHome = gSites.reduce((a, s) => a + s.lon, 0) / gSites.length;
    gRp.att = gRp.att.concat(g.attacks).filter(a => a.t > vt - 60); gRp.vt = vt;
    gData = { countries: g.countries };
    if (page !== 'globe') return;
    g.attacks.slice(-60).forEach((a, i, arr) => setTimeout(() => spawnArc(a), i / Math.max(1, arr.length) * 950));
    $('gBig').innerHTML = `${fmtN(gRp.att.length)}<small>${_('connessioni')}</small>`;
    $('gTopH').textContent = _('Paesi da cui arrivano') + ' · ' + _("dall'inizio del replay");
    $('gBigH').textContent = _('Bloccati · minuto del replay'); $('gNow').textContent = ''; $('gIpsH').hidden = $('gIps').hidden = true;
    blist($('gTop'), g.countries.map(c => ({ k: cName(c.k), v: c.v })), fmtN);
    $('gFeed').innerHTML = gRp.att.slice(-14).reverse().map(a => `<div><span>${new Date(a.t * 1000).toLocaleTimeString(LOC)}</span>
      <span><span class="ipl" data-ip="${esc(a.ip)}">${esc(a.ip)}</span> · ${esc(cName(a.c))}</span><span>${a.port ? _('porta {n}', { n: esc(a.port) }) : ''}${SCOPE === 'tenant' ? ' → ' + esc((gSites.find(s => s.id === a.fw) || {}).site || '') : ''}</span></div>`).join('')
      || `<div style="display:block;border:0" class="sub">${_('nessun tentativo in questo minuto')}</div>`;
  };
  async function pollGlobe() {
    if (!GEO || RP.on) return;
    let d; try { d = await (await fetch(q('/api/globe?since=' + gSince))).json(); } catch { return; }
    if (page !== 'globe') return;
    const first = !gData; gData = d;
    gSites = d.sites.map(s => ({ ...s, v: vec(s.lat, s.lon) }));
    if (gSites.length) { const lon = gSites.reduce((a, s) => a + s.lon, 0) / gSites.length; if (first) { gHome = lon; gLon = lon - 25; } else gHome = lon; }
    // nuovi blocchi: archi distribuiti nel tempo come sono arrivati (al primo giro solo gli ultimi 8 secondi)
    const fresh = d.recent.filter(a => a.t > gSince && (!first || a.t > d.now - 8));
    const t0 = fresh.length ? fresh[0].t : 0, span = fresh.length ? Math.max(1, fresh[fresh.length - 1].t - t0) : 1;
    for (const a of fresh) setTimeout(() => spawnArc(a), Math.min(1900, (a.t - t0) / span * 1900));
    if (d.recent.length) gSince = d.recent[d.recent.length - 1].t;
    const last = d.recent.length ? d.recent[d.recent.length - 1] : null, n60 = d.recent.filter(a => a.t > d.now - 60).length;
    $('gNow').textContent = _("in diretta: {n} nell'ultimo minuto", { n: n60 }) + (last ? ' · ' + _('ultimo {ago}, da {country}', { ago: ago(last.t), country: cName(last.c) }) : '');
    $('gFeed').innerHTML = d.recent.slice(-14).reverse().map(a => `<div><span>${new Date(a.t * 1000).toLocaleTimeString(LOC)}</span>
      <span><span class="ipl" data-ip="${esc(a.ip)}">${esc(a.ip)}</span> · ${esc(cName(a.c))}</span><span>${a.port ? _('porta {n}', { n: esc(a.port) }) : ''}${SCOPE === 'tenant' ? ' → ' + esc((gSites.find(s => s.id === a.fw) || {}).site || '') : ''}</span></div>`).join('')
      || `<div style="display:block;border:0" class="sub">${_("nessun tentativo nell'ultimo minuto: gli archi sul globo sono quelli del periodo scelto")}</div>`;
    const approx = gSites.filter(s => !s.exact);
    $('gNote').textContent = _("Origine al centro del paese (dal paese dell'IP, non la posizione esatta).") +
      (approx.length ? ' ' + _("Sede senza città ({names}): mostrata al centro dell'Italia, si può indicare con \"city\" in firewalls.json.", { names: approx.map(s => s.name).join(', ') }) : '');
  }
  function spawnArc(a) {
    if (page !== 'globe' || gArcs.length > 160) return;
    const c = GEO.countries[a.c], s = gSites.find(x => x.id === a.fw) || gSites[0];
    if (!c || !s) return;
    const j = () => (Math.random() - .5) * 3;
    const from = vec(c[0] + j(), c[1] + j()), to = s.v;
    const dist = Math.acos(Math.max(-1, Math.min(1, from[0] * to[0] + from[1] * to[1] + from[2] * to[2])));
    gArcs.push({ from, to, h: 0.06 + dist * 0.14, t: performance.now(), dur: REDUCED ? 1 : 900 + dist * 900, site: s, info: a });
  }
  function globeDraw(now) {
    const g = gctx; if (!gW) return;
    g.clearRect(0, 0, gW, gH);
    // alone e disco
    const cx = gW / 2, cy = gH / 2;
    const halo = g.createRadialGradient(cx, cy, gR * .9, cx, cy, gR * 1.18);
    halo.addColorStop(0, 'rgba(51,140,237,.18)'); halo.addColorStop(1, 'rgba(51,140,237,0)');
    g.fillStyle = halo; g.beginPath(); g.arc(cx, cy, gR * 1.18, 0, 7); g.fill();
    g.fillStyle = '#0f1724'; g.beginPath(); g.arc(cx, cy, gR, 0, 7); g.fill();
    if (!GEO) return;
    // terre emerse a puntini (più chiari al centro)
    const ds = Math.max(1.2, Math.min(gR / 230, 2.4 + gZ * 0.6));
    for (const v of GEO.v) { const p = proj(v); if (p[2] <= 0.02) continue;
      if (p[0] < -ds || p[0] > gW + ds || p[1] < -ds || p[1] > gH + ds) continue;
      g.fillStyle = `rgba(120,160,210,${((0.25 + 0.6 * p[2]) * (BORD && gZ > 1.6 ? Math.max(0.35, 1 - (gZ - 1.6) / 3) : 1)).toFixed(2)})`; g.fillRect(p[0] - ds / 2, p[1] - ds / 2, ds, ds); }
    drawBorders(g);
    // focolai: paesi con più blocchi nelle 24 ore
    const hot = RP.on ? (gData && gData.countries) : (gPer && gPer.countries);
    if (hot) { const mx = Math.max(1, ...hot.map(c => c.v));
      for (const c of hot) { const cc = GEO.countries[c.k]; if (!cc) continue; const p = proj(vec(cc[0], cc[1])); if (p[2] <= 0) continue;
        const r = 2 + 9 * Math.sqrt(c.v / mx), pulse = REDUCED ? 0 : (Math.sin(now / 500 + cc[1]) + 1) / 2;
        g.fillStyle = `rgba(220,60,61,${(0.18 + 0.15 * pulse).toFixed(2)})`; g.beginPath(); g.arc(p[0], p[1], r + pulse * 3, 0, 7); g.fill();
        g.fillStyle = 'rgba(255,120,110,.9)'; g.beginPath(); g.arc(p[0], p[1], 1.8, 0, 7); g.fill(); } }
    g.lineCap = 'round';
    // archi del periodo: fissi, più spessi e accesi per i paesi con più blocchi; un impulso li percorre
    if (gPer && !RP.on) {
      for (const a of gPer.arcs) {
        const c = GEO.countries[a.c], st = gSites.find(x => x.id === a.fw); if (!c || !st) continue;
        if (!a.v) a.v = vec(c[0], c[1]);
        const dist = Math.acos(Math.max(-1, Math.min(1, a.v[0] * st.v[0] + a.v[1] * st.v[1] + a.v[2] * st.v[2]))), h = 0.06 + dist * 0.14;
        const N = 36, pts = [];
        for (let i = 0; i <= N; i++) { const t = i / N, p = proj(slerp(a.v, st.v, t), 1 + h * Math.sin(Math.PI * t));
          pts.push([p[0], p[1], p[2] > 0 || Math.hypot(p[0] - cx, p[1] - cy) > gR]); }
        a.pts = pts;
        g.strokeStyle = `rgba(231,102,36,${(0.18 + 0.45 * a.w).toFixed(2)})`; g.lineWidth = 0.6 + 2.6 * a.w;
        g.beginPath(); let on = false;
        for (const p of pts) { if (p[2]) { on ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]); on = true; } else on = false; }
        g.stroke();
        if (!REDUCED) {    // impulso: più frequente per gli archi più carichi
          const k = ((now / (2600 - 1400 * a.w)) + a.ph) % 1, p = pts[Math.round(k * N)];
          if (p && p[2]) { g.fillStyle = `rgba(255,190,140,${(0.5 + 0.5 * a.w).toFixed(2)})`; g.beginPath(); g.arc(p[0], p[1], 1.5 + 2 * a.w, 0, 7); g.fill(); }
        }
      }
    }
    // archi in diretta: la testa corre dal paese alla sede lasciando una scia, poi l'arco sfuma
    gArcs = gArcs.filter(a => now - a.t < a.dur + 1400);
    for (const a of gArcs) {
      const k = Math.min(1, (now - a.t) / a.dur), fade = k < 1 ? 1 : Math.max(0, 1 - (now - a.t - a.dur) / 1400);
      const N = 40, head = Math.round(k * N), tail = k < 1 ? Math.max(0, head - 16) : Math.round((1 - fade) * N);
      let prev = null;
      for (let i = tail; i <= head; i++) {
        const t = i / N, p = proj(slerp(a.from, a.to, t), 1 + a.h * Math.sin(Math.PI * t));
        const vis = p[2] > 0 || Math.hypot(p[0] - cx, p[1] - cy) > gR;
        if (prev && vis && prev[3]) {
          const w = (i - tail) / Math.max(1, head - tail);
          g.strokeStyle = `rgba(255,${Math.round(90 + 80 * w)},${Math.round(60 + 40 * w)},${(fade * (0.15 + 0.85 * w)).toFixed(2)})`;
          g.lineWidth = 1 + 1.6 * w; g.beginPath(); g.moveTo(prev[0], prev[1]); g.lineTo(p[0], p[1]); g.stroke();
        }
        prev = [p[0], p[1], p[2], vis];
      }
      a.lastHead = k < 1 && prev && prev[3] ? prev : null;
      if (k >= 1 && !a.hit) { a.hit = true; gRings.push({ s: a.site, t: now }); }
    }
    // impatti sulla sede e sedi
    gRings = gRings.filter(r => now - r.t < 1200);
    for (const r of gRings) { const p = proj(r.s.v); if (p[2] <= 0) continue; const k = (now - r.t) / 1200;
      g.strokeStyle = `rgba(255,110,90,${(1 - k).toFixed(2)})`; g.lineWidth = 2; g.beginPath(); g.arc(p[0], p[1], 4 + k * 22, 0, 7); g.stroke(); }
    // sedi: un punto per città; etichette spostate se due sedi sono vicine sullo schermo
    const pts = [], placed = [];
    for (const s of gSites) { const key = s.lat + ',' + s.lon; if (pts.some(x => x.key === key)) continue;
      const p = proj(s.v); if (p[2] <= 0) continue;
      pts.push({ key, p, lbl: [...new Set(gSites.filter(x => x.lat + ',' + x.lon === key).map(x => SCOPE === 'tenant' ? x.site : x.name))].join(' · ') }); }
    g.font = '600 12px system-ui, sans-serif';
    for (const o of pts.sort((a, b) => a.p[1] - b.p[1])) {
      g.fillStyle = COL.down; g.strokeStyle = '#fff'; g.lineWidth = 1.5; g.beginPath(); g.arc(o.p[0], o.p[1], 5, 0, 7); g.fill(); g.stroke();
      const w = g.measureText(o.lbl).width;
      let x = o.p[0] + 9, y = o.p[1] + 4, align = 'left';
      const hit = (x0, y0) => placed.some(r => x0 < r[2] && x0 + w > r[0] && y0 - 11 < r[3] && y0 + 3 > r[1]);
      if (hit(x, y)) { x = o.p[0] - 9 - w; if (hit(x, y)) { x = o.p[0] + 9; y = o.p[1] + 18; } }
      placed.push([x, y - 11, x + w, y + 3]);
      g.textAlign = 'left'; g.fillStyle = '#fff'; g.shadowColor = '#000'; g.shadowBlur = 4; g.fillText(o.lbl, x, y); g.shadowBlur = 0;
    }
  }
  function globeTick(now) {
    if (page === 'globe') {
      const dt = Math.min(100, now - (gFrameT || now)); gFrameT = now;
      if (!gDrag && !REDUCED && gZ <= 1.01 && now - gIdleT > 6000) {   // con lo zoom il globo resta fermo dove l'hai lasciato   // rotazione lenta avanti e indietro, la sede resta sempre in vista
        const e = Math.min(1, dt / 1500);              // dopo un trascinamento torna dolcemente alla rotazione automatica
        gLon += (gHome + 55 * Math.sin(now / 24000) - gLon) * e; gLat += (32 - gLat) * e;
      }
      globeDraw(now);
    }
    requestAnimationFrame(globeTick);
  }
  requestAnimationFrame(globeTick);
  setInterval(() => { if (page === 'globe' && performance.now() - gFrameT > 400) globeDraw(performance.now()); }, 500);   // schede in background / screenshot
  let gMoved = false;
  const gPtr = new Map(); let gPinch = null;
  const pinchD = () => { const [a, b] = [...gPtr.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  gcv.addEventListener('pointerdown', e => { gPtr.set(e.pointerId, { x: e.clientX, y: e.clientY }); gcv.setPointerCapture(e.pointerId);
    if (gPtr.size === 2) { gPinch = { d: pinchD(), z: gZ }; gDrag = null; gMoved = true; return; }
    gDrag = { x: e.clientX, y: e.clientY, lon: gLon, lat: gLat }; gMoved = false; });
  gcv.addEventListener('pointermove', e => { if (gPtr.has(e.pointerId)) gPtr.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (gPinch && gPtr.size === 2) { const r = gcv.getBoundingClientRect(), [a, b] = [...gPtr.values()];
      setZoom(gPinch.z * pinchD() / Math.max(1, gPinch.d), (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top); return; }
    if (!gDrag) return;
    if (Math.hypot(e.clientX - gDrag.x, e.clientY - gDrag.y) > 4) { gMoved = true; if (gHover) tipShow(null); }
    gLon = gDrag.lon - (e.clientX - gDrag.x) / gR * 57; gLat = Math.max(-80, Math.min(80, gDrag.lat + (e.clientY - gDrag.y) / gR * 57)); gIdleT = performance.now(); });
  const gUp = e => { gPtr.delete(e.pointerId); if (gPtr.size < 2) gPinch = null; gDrag = null; gIdleT = performance.now(); };
  gcv.addEventListener('pointerup', gUp); gcv.addEventListener('pointercancel', gUp);

  // ---------- replay "macchina del tempo" (Live e Globo) ----------
  const RP = window.RP = { on: false, vt: 0, speed: 10, paused: false, min: 0, dragging: false };
  const pad = n => String(n).padStart(2, '0');
  const dayStart = t => { const p = tzParts(t); return tzLocal(p.year, p.month, p.day); };          // mezzanotte nel fuso dell'installazione
  const toLocalInput = t => { const p = tzParts(t); return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`; };
  function rpShowBar() {
    const show = (page === 'live' || page === 'globe') && !TV.on;
    if ($('rpBar').hidden === !show) return;
    $('rpBar').hidden = !show;
    if (page === 'live') window.liveResize && window.liveResize(); if (page === 'globe') globeResize();
  }
  function rpDraw() {
    $('rpClock').textContent = new Date(RP.vt * 1000).toLocaleString(LOC, { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
    $('rpPlay').textContent = RP.paused ? '▶' : '⏸';
    for (const b of $('rpSpeed').children) b.classList.toggle('on', +b.dataset.s === RP.speed);
    if (!RP.dragging) $('rpSlider').value = Math.round(RP.vt - dayStart(RP.vt));
    if (document.activeElement !== $('rpWhen')) $('rpWhen').value = toLocalInput(RP.vt);
  }
  window.rpUpdate = r => {
    if (!RP.on) return;
    RP.vt = r.vt; RP.min = r.min;
    $('rpEnd').textContent = r.at_end ? _('sei arrivato al presente') : '';
    rpDraw();
  };
  function rpSet(on, from) {
    RP.on = on; $('rpBar').classList.toggle('on', on);
    if (on) { RP.vt = from; RP.paused = false; $('rpWhen').min = toLocalInput(Date.now() / 1000 - 30 * 86400); $('rpWhen').max = toLocalInput(Date.now() / 1000); rpDraw(); }
    globeReplayReset();
    window.liveReconnect && window.liveReconnect();
  }
  function rpSeek(t) {
    t = Math.max(Date.now() / 1000 - 30 * 86400, Math.min(Date.now() / 1000 - 60, t));
    RP.vt = t; rpDraw(); globeReplayReset(); window.liveSend && window.liveSend({ cmd: 'seek', v: t });
  }
  $('rpStart').onclick = () => rpSet(true, Date.now() / 1000 - 3600);
  $('rpStop').onclick = () => rpSet(false);
  $('rpPlay').onclick = () => { RP.paused = !RP.paused; window.liveSend({ cmd: RP.paused ? 'pause' : 'play' }); rpDraw(); };
  $('rpSpeed').addEventListener('click', e => { const b = e.target.closest('button[data-s]'); if (!b) return; RP.speed = +b.dataset.s; window.liveSend({ cmd: 'speed', v: RP.speed }); rpDraw(); });
  $('rpSlider').addEventListener('input', () => { RP.dragging = true; const t = dayStart(RP.vt) + +$('rpSlider').value;
    $('rpClock').textContent = new Date(t * 1000).toLocaleString(LOC, { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); });
  $('rpSlider').addEventListener('change', () => { RP.dragging = false; rpSeek(dayStart(RP.vt) + +$('rpSlider').value); });
  $('rpWhen').addEventListener('change', () => { const v = $('rpWhen').value; if (!v) return; const m = v.match(/^(\d+)-(\d+)-(\d+)T(\d+):(\d+)/); if (m) rpSeek(tzLocal(+m[1], +m[2], +m[3], +m[4], +m[5])); });

  // ---------- modalità TV / NOC ----------
  // /?tv=1 = tutti i clienti a turno, /?tv=<cliente> = solo quello; &sec=30 = secondi per pagina.
  // Pagine: Globo, Live, Mappa (solo clienti con più firewall), Allarmi. Un nuovo allarme alto ferma la rotazione e lampeggia.
  const TV = { on: false, steps: [], i: 0, sec: 30, t0: 0, timer: null, alarm: null, seen: null, alarmT: 0 };
  const TV_PAGES = { globe: _('Globo'), live: 'Live', map: _('Mappa sedi e VPN'), alerts: _('Allarmi') };
  function tvSteps(only) {
    const tenants = [...new Set(fleet.map(f => f.tenant || ''))].filter(t => !only || only === '1' || t === only);
    const out = [];
    for (const t of tenants.sort((a, b) => (fleet.find(f => (f.tenant || '') === a && !f.demo) ? 0 : 1) - (fleet.find(f => (f.tenant || '') === b && !f.demo) ? 0 : 1) || a.localeCompare(b))) {
      const fws = fleet.filter(f => (f.tenant || '') === t);
      for (const pg of ['globe', 'live', 'map', 'alerts']) {
        if (fws.length > 1) out.push({ hash: '#/t/' + encodeURIComponent(t) + '/' + pg, title: t, pg, ids: fws.map(f => f.id) });
        else if (pg !== 'map') out.push({ hash: '#/' + fws[0].id + '/' + pg, title: t || fws[0].name, pg, ids: [fws[0].id] });
      }
    }
    return out;
  }
  function tvStart(only, sec) {
    TV.on = true; TV.sec = Math.max(10, +sec || 30); TV.steps = tvSteps(only); TV.i = 0; TV.seen = null;
    if (!TV.steps.length) return;
    if (RP.on) rpSet(false);
    document.body.classList.add('tv'); tvShow(); tvCheckAlarms();
    clearInterval(TV.timer); TV.timer = setInterval(tvTick, 250);
  }
  function tvShow() {
    const st = TV.steps[TV.i]; TV.t0 = Date.now();
    location.hash = st.hash;
    $('tvTitle').textContent = st.title; $('tvPage').textContent = TV_PAGES[st.pg];
    $('tvStep').textContent = `${TV.i + 1}/${TV.steps.length}`;
  }
  function tvTick() {
    $('tvClock').textContent = new Date().toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' });
    if (TV.alarm) { $('tvProg').style.width = '0'; if (Date.now() - TV.alarmT > 600000) tvAck(); return; }   // dopo 10 minuti riprende da sola
    const k = (Date.now() - TV.t0) / (TV.sec * 1000);
    $('tvProg').style.width = (Math.min(1, k) * 100).toFixed(1) + '%';
    if (k >= 1) { TV.i = (TV.i + 1) % TV.steps.length; tvShow(); }
  }
  async function tvCheckAlarms() {
    if (!TV.on || !fleet.length) return;
    let d; try { d = await (await fetch('/api/alerts?range=1h&fws=' + encodeURIComponent(fleet.map(f => f.id).join(',')))).json(); } catch { return; }
    const high = d.alerts.filter(a => a.severity === 3 && !a.ack);
    if (TV.seen === null) { TV.seen = new Set(high.map(a => a.id + ':' + a.count)); return; }   // quelli già aperti all'avvio non fermano la TV
    const fresh = high.filter(a => !TV.seen.has(a.id + ':' + a.count));
    for (const a of high) TV.seen.add(a.id + ':' + a.count);
    if (!fresh.length || TV.alarm) return;
    const a = fresh[0], fw = fleet.find(f => f.id === a.fw) || {};
    TV.alarm = a; TV.alarmT = Date.now();
    const j = TV.steps.findIndex(st => st.pg === 'alerts' && st.ids.includes(a.fw));
    if (j >= 0) { TV.i = j; tvShow(); }
    $('tvAlarm').innerHTML = `▲ ${_('ALLARME ALTO')} · ${esc(fw.tenant || '')} ${fw.name ? '· ' + esc(fw.name) : ''}<small>${esc(a.title)} — ${esc(a.name || a.ip || '')}${fw.demo ? ' · ' + _('DATI SIMULATI') : ''} · ${_('clicca o premi un tasto per riprendere')}</small>`;
    document.body.classList.add('alarm');
  }
  function tvAck() { TV.alarm = null; document.body.classList.remove('alarm'); TV.t0 = Date.now(); }
  function tvStop() {
    TV.on = false; clearInterval(TV.timer); tvAck(); document.body.classList.remove('tv');
    const u = new URL(location.href); u.searchParams.delete('tv'); u.searchParams.delete('sec'); history.replaceState(null, '', u);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }
  $('tvBtn').onclick = () => {
    const only = '1';                                // dal pulsante: tutti i clienti a turno
    const u = new URL(location.href); u.searchParams.set('tv', only); history.replaceState(null, '', u);
    document.documentElement.requestFullscreen?.().catch(() => {});
    tvStart(only, u.searchParams.get('sec'));
  };
  $('tvExit').onclick = tvStop;
  $('tvAlarm').onclick = tvAck;
  addEventListener('keydown', e => { if (!TV.on) return; if (TV.alarm) { tvAck(); return; } if (e.key === 'Escape') tvStop();
    if (e.key === 'ArrowRight') { TV.i = (TV.i + 1) % TV.steps.length; tvShow(); } if (e.key === 'ArrowLeft') { TV.i = (TV.i - 1 + TV.steps.length) % TV.steps.length; tvShow(); } });
  setInterval(tvCheckAlarms, 15000);

  // ---------- chi consuma la banda adesso (quota di ciascuno sul traffico internet totale) ----------
  function renderHogs(el, bw, wide) {
    if (!el || !bw) return;
    const hogs = bw.hogs || [], tot = bw.down_bps + bw.up_bps;
    const head = `<div class="note">${_('Totale verso internet:')} <b style="color:var(--ink)">↓ ${fmtBits(bw.down_bps)} &nbsp;↑ ${fmtBits(bw.up_bps)}</b></div>`;
    const rows = hogs.length ? hogs.map((h, i) => { const hot = h.share >= .7 && tot >= 5e6;
      return `<div class="who${hot ? ' hot' : ''}" data-mac="${esc(h.mac || '')}" title="${esc(h.ip)} · ${esc(fwName(h.fw))}">
        <span class="nm">${i + 1}. <b>${esc(h.name)}</b>${h.app ? ` <span class="sub">· ${esc(h.app)}</span>` : ''}</span>
        <span>${hot ? '<b>' : ''}${Math.round(h.share * 100)}%${hot ? '</b>' : ''} <span class="sub">↓ ${fmtBits(h.down_bps)} ↑ ${fmtBits(h.up_bps)}</span></span>
        <div class="track"><i style="width:${(h.share * 100).toFixed(1)}%;background:${COL.down}"></i></div></div>`; }).join('')
      : `<div class="note">${_("nessun traffico verso internet nell'ultimo minuto")}</div>`;
    el.innerHTML = wide ? `<div>${head}<div class="note" style="margin-top:6px">${_('% = quota del traffico internet totale. Se un solo dispositivo supera il 70% per più di 2 minuti (con almeno 5 Mbit/s in tutto) parte un allarme.')}</div></div><div style="display:flex;flex-direction:column;gap:8px">${rows}</div>` : head + rows;
  }
  window.renderHogs = renderHogs;
  for (const id of ['hogsLive', 'hogsStatus']) $(id).addEventListener('click', e => { const w = e.target.closest('.who[data-mac]');
    if (w && w.dataset.mac && !w.dataset.mac.startsWith('ip:')) showDevice(w.dataset.mac, true); });

  // ---------- caccia all'intruso: dispositivi mai visti da riconoscere ----------
  let hunt = { count: 0, items: [] }, huntCur = null;
  const huntSeen = new Set((() => { try { return JSON.parse(localStorage.getItem('huntSeen')) || []; } catch { return []; } })());
  async function loadHunt() {
    const url = page === 'overview' && SCOPE === 'fw' ? '/api/pending' : q('/api/pending');
    try { hunt = await (await fetch(url)).json(); } catch { return; }
    $('navDev').textContent = hunt.count || ''; $('navDev').className = 'cnt' + (hunt.count ? ' newdev' : '');
    renderHunt();
    // avviso per i dispositivi entrati nell'ultima ora e non ancora segnalati in questo browser
    for (const d of hunt.items) {
      if (huntSeen.has(d.mac)) continue;
      huntSeen.add(d.mac);
      if (Date.now() / 1000 - (d.first_seen || 0) < 3600) toast(d);
    }
    try { localStorage.setItem('huntSeen', JSON.stringify([...huntSeen].slice(-500))); } catch {}
  }
  const huntWho = d => d.random || (d.vendor || '').startsWith('MAC privato') ? _('MAC casuale: di solito un telefono o un PC con la privacy Wi-Fi attiva')
                                                                          : (d.vendor || _('produttore sconosciuto'));
  function renderHunt() {
    $('huntWrap').hidden = !hunt.count;
    $('huntNote').textContent = hunt.count ? _(hunt.count === 1 ? '{n} dispositivo mai visto prima: dicci chi è' : '{n} dispositivi mai visti prima: dicci chi sono', { n: hunt.count }) : '';
    $('huntList').innerHTML = hunt.items.map(d => `<div class="hunt-item" data-mac="${esc(d.mac)}">
      <div><span class="nm">${esc(d.name)}</span>${d.demo ? ` <span class="demo-tag" style="font-size:9px;padding:1px 5px">${_('SIMULATO')}</span>` : ''}</div>
      <div class="sub">${esc(huntWho(d))}</div>
      <div class="sub">${esc(d.ip || '–')} · ${esc(d.fws.map(fwName).join(', '))} · ${_('entrato {ago}', { ago: ago(d.first_seen) })}</div>
      <div class="row"><button class="mini prim" data-h="who">${_('Chi è?')}</button><button class="mini good" data-h="known">✓ ${_('Lo conosco')}</button><button class="mini bad" data-h="suspect">⚠ ${_('Sospetto')}</button></div></div>`).join('');
  }
  $('huntList').addEventListener('click', e => { const b = e.target.closest('button[data-h]'), it = e.target.closest('.hunt-item'); if (!b || !it) return;
    const mac = it.dataset.mac; if (b.dataset.h === 'who') huntOpen(mac); else if (b.dataset.h === 'known') huntSet(mac, 'known');
    else if (confirm(_('Segnare questo dispositivo come sospetto? Ogni sua connessione genererà un allarme alto.'))) huntSet(mac, 'suspect'); });
  function toast(d) {
    const el = document.createElement('div'); el.className = 'toast'; el.setAttribute('role', 'button'); el.tabIndex = 0;
    el.innerHTML = `<button class="x" aria-label="${_('Chiudi')}">✕</button><b>${_('Nuovo dispositivo in rete')}</b>${esc(d.name)} · <span class="sub">${esc(d.vendor || _('produttore sconosciuto'))}</span>
      <div class="sub">${esc(d.fws.map(fwName).join(', '))}${d.demo ? ' · ' + _('SIMULATO') : ''} — <u>${_('Chi è?')}</u></div>`;
    const close = () => el.remove();
    el.onclick = e => { close(); if (!e.target.closest('.x')) huntOpen(d.mac, d); };
    el.onkeydown = e => { if (e.key === 'Enter') { close(); huntOpen(d.mac, d); } };
    $('toasts').appendChild(el); setTimeout(close, 20000);
    while ($('toasts').children.length > 3) $('toasts').firstChild.remove();
  }
  function huntOpen(mac, d) {
    d = d || hunt.items.find(x => x.mac === mac); if (!d) return;
    huntCur = d;
    $('hdSub').innerHTML = esc(huntWho(d)) + (d.demo ? ` · <span class="demo-tag" style="font-size:10px;padding:1px 6px">${_('DATI SIMULATI')}</span>` : '');
    $('hdInfo').innerHTML = `<div>${_('Nome attuale')}</div><div>${esc(d.name)}</div><div>${_('Nome DHCP')}</div><div>${esc(d.hostname || '–')}</div>
      <div>MAC</div><div class="mono">${esc(d.mac)}</div><div>IP</div><div>${esc(d.ip || '–')}</div>
      <div>Firewall</div><div>${esc(d.fws.map(fwName).join(', '))}</div><div>${_('Entrato in rete')}</div><div>${when(d.first_seen)} <span class="sub">${ago(d.first_seen)}</span></div>
      ${d.apps.length ? `<div>App</div><div>${esc(d.apps.join(', '))}</div>` : ''}`;
    $('hdDests').innerHTML = d.dests.length ? d.dests.map(x => `<span>${esc(x)}</span>`).join('') : `<span class="sub" style="border:0;background:none">${_('ancora niente')}</span>`;
    $('hdName').value = d.hostname || '';
    $('huntDlg').showModal(); $('hdName').focus(); $('hdName').select();
  }
  async function huntSet(mac, status, alias) {
    try { await fetch('/api/device/status', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mac, status, alias: alias || '' }) }); } catch {}
    loadHunt(); loadAlerts(); if (page === 'devices') loadDevices();
  }
  $('hdKnown').onclick = () => { $('huntDlg').close(); huntSet(huntCur.mac, 'known', $('hdName').value.trim()); };
  $('hdSuspect').onclick = () => { if (!confirm(_('Segnare questo dispositivo come sospetto? Ogni sua connessione genererà un allarme alto.'))) return;
    $('huntDlg').close(); huntSet(huntCur.mac, 'suspect', $('hdName').value.trim()); };
  $('hdLater').onclick = () => $('huntDlg').close();
  $('hdName').addEventListener('keydown', e => { if (e.key === 'Enter') $('hdKnown').click(); });

  // ---------- allarmi ----------
  const SEV = { 3: ['st-bad', '▲', _('Alta')], 2: ['st-serious', '◆', _('Media')], 1: ['st-warn', '●', _('Bassa')] };
  let alFilter = 'open', alData = null;
  async function loadAlerts() {
    try { alData = await (await fetch(q('/api/alerts?range=' + range))).json(); } catch { return; }
    renderAlerts();
  }
  function renderAlerts() {
    const d = alData; if (!d) return;
    const o = d.open, nOpen = (o['3'] || 0) + (o['2'] || 0) + (o['1'] || 0);
    const k = $('kAlerts'); k.textContent = nOpen ? (o['3'] ? '▲ ' : o['2'] ? '◆ ' : '● ') + nOpen : '0';
    k.className = 'v ' + (o['3'] ? 'st-bad' : o['2'] ? 'st-serious' : o['1'] ? 'st-warn' : 'st-ok');
    $('navAl').textContent = nOpen || ''; $('navAl').className = 'cnt' + (o['3'] ? ' sev3' : o['2'] ? ' sev2' : o['1'] ? ' sev1' : '');
    $('alNote').textContent = nOpen ? _('{h} alta · {m} media · {l} bassa da vedere', { h: o['3'] || 0, m: o['2'] || 0, l: o['1'] || 0 }) : _('nessun allarme da vedere nel periodo');
    const list = d.alerts.filter(a => alFilter === 'all' || !a.ack);
    $('alTbl').innerHTML = list.map(a => { const [c, ic, lb] = SEV[a.severity] || SEV[1];
      const rem = a.remote ? `${esc(a.remote_name || a.remote)}${a.remote_name && a.remote_name !== a.remote ? `<div class="sub">${esc(a.remote)}</div>` : ''}${a.country ? ` <span class="sub">${esc(a.country)}</span>` : ''}` : '–';
      return `<tr style="${a.ack ? 'opacity:.55' : ''}"><td class="${c}"><b>${ic} ${lb}</b></td>
        <td>${when(a.last)}${a.count > 1 ? `<div class="sub">${_('{n} volte dal {when}', { n: a.count, when: when(a.first) })}</div>` : ''}</td><td class="fwcol">${esc(fwName(a.fw))}</td>
        <td>${a.mac && !a.mac.startsWith('ip:') ? `<a href="#" data-dev="${esc(a.mac)}" style="color:inherit">${esc(a.name)}</a>` : esc(a.name)}<div class="sub">${esc(a.ip)}</div></td>
        <td style="white-space:normal">${esc(a.title)}</td><td>${rem}</td><td style="white-space:normal" class="sub">${esc(a.detail)}</td>
        <td>${a.ack ? `<span class="sub">${_('visto')}</span>` : `<button class="mini" data-ack="${a.id}">✓ ${_('visto')}</button>`}</td></tr>`; }).join('')
      || `<tr><td colspan="8" class="empty">${alFilter === 'open' ? _('Nessun allarme da vedere') + ' 👍' : _('Nessun allarme nel periodo')}</td></tr>`;
    const L = d.lists || {}, names = { feodo: 'Feodo (botnet)', et_compromised: _('ET compromessi'), firehol_level1: 'FireHOL L1', tor_exit: 'Tor exit' };
    $('alLists').innerHTML = _('Liste di IP malevoli (confronto in locale):') + ' ' + Object.entries(L).map(([k, v]) =>
      `${esc(names[k] || k)} <span class="${v.error && !v.entries ? 'st-bad' : ''}">${v.entries ? _('{n} voci', { n: fmtN(v.entries) }) : (v.error ? _('errore: {e}', { e: esc(v.error) }) : _('in download…'))}</span>`).join(' · ') +
      (d.geoip ? ` · ${_('Paesi:')} <span class="${d.geoip.error ? 'st-bad' : ''}">${d.geoip.version ? 'DB-IP ' + esc(d.geoip.version) : d.geoip.updated ? 'DB-IP' : _('assente')}${d.geoip.error ? ' (' + esc(d.geoip.error) + ')' : ''}</span>` : '');
  }
  $('alFilter').addEventListener('click', e => { const b = e.target.closest('button[data-f]'); if (!b) return;
    alFilter = b.dataset.f; for (const x of $('alFilter').children) x.classList.toggle('on', x === b); renderAlerts(); });
  $('alTbl').addEventListener('click', async e => {
    const b = e.target.closest('button[data-ack]');
    if (b) { await fetch(q('/api/alerts/ack'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: [b.dataset.ack] }) }); loadAlerts(); return; }
    const a = e.target.closest('a[data-dev]'); if (a) { e.preventDefault(); showDevice(a.dataset.dev, true); }
  });
  $('alAckAll').onclick = async () => { if (!confirm(_('Segnare tutti gli allarmi come visti?'))) return;
    await fetch(q('/api/alerts/ack'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ all: true }) }); loadAlerts(); };

  // ---------- mappa della rete ----------
  const TYPES = [
    [/iphone|ipad|samsung|galaxy|huawei|xiaomi|redmi|oppo|pixel|android|oneplus|motorola|privato/i, '📱', _('Telefono')],
    [/shelly|espressif|tuya|sonoff|tasmota|esp|gbscontrol|ring|fridge|smart|tplink|meross|philips|hue|lg innotek|amazon|echo|chromecast|google/i, '💡', _('Smart home / IoT')],
    [/vivotek|hikvision|dahua|reolink|axis|camera|cam|ipc/i, '📷', _('Telecamera')],
    [/proxmox|synology|qnap|nas|server|pc engines|vm|docker/i, '🖥', _('Server / VM')],
    [/ubiquiti|mfi|unifi|mikrotik|tp-link|netgear|cisco|aruba|switch|router|ap/i, '📶', _('Apparato di rete')],
    [/debian|ubuntu|windows|desktop|laptop|macbook|imac|realtek|intel|liteon|dell|lenovo|hp|asus|pc/i, '💻', _('Computer')],
  ];
  const devType = d => { const txt = [d.alias, d.hostname, d.vendor, d.name].join(' ');
    for (const [rx, ic, lb] of TYPES) if (rx.test(txt)) return [ic, lb]; return ['❔', _('Sconosciuto')]; };
  const subnetOf = ip => /^\d+\.\d+\.\d+\.\d+$/.test(ip || '') ? ip.split('.').slice(0, 3).join('.') + '.0/24' : _('altro');
  function renderMap() {
    const now = Date.now() / 1000, showOff = $('mapOffline').checked;
    const devs = devices.filter(d => !d.mac.startsWith('ip:'));
    const online = d => d.last_seen && now - d.last_seen < 600;
    const groups = new Map();
    for (const d of devs) { if (!showOff && !online(d)) continue; const k = subnetOf(d.ip); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(d); }
    const nOn = devs.filter(online).length;
    $('mapNote').textContent = _('{n} attivi negli ultimi 10 minuti su {tot} conosciuti', { n: nOn, tot: devs.length });
    const ipNum = ip => ip.split('.').reduce((a, b) => a * 256 + (+b || 0), 0);
    $('netMap').innerHTML = [...groups.entries()].sort().map(([net, list]) => {
      list.sort((a, b) => ipNum(a.ip || '0.0.0.0') - ipNum(b.ip || '0.0.0.0'));
      const on = list.filter(online).length;
      return `<div class="card c6"><h3>${_('Rete {net}', { net: esc(net) })} <span class="sub">${_('{n} attivi · {tot} mostrati', { n: on, tot: list.length })}</span></h3><div class="tiles">` +
        list.map(d => { const [ic, lb] = devType(d), isOn = online(d), al = alData && alData.alerts.find(a => !a.ack && a.mac === d.mac);
          return `<div class="tile ${isOn ? '' : 'off'}" data-dev="${esc(d.mac)}" title="${esc(lb)} · ${esc(d.vendor || '')} · ${esc(d.mac)}">
            <div class="t1"><span aria-hidden="true">${ic}</span><span>${esc(d.name)}</span>${al ? `<span class="${(SEV[al.severity] || SEV[1])[0]}" title="${_('allarme aperto')}">⚠</span>` : ''}</div>
            <div class="t2"><span>${esc(d.ip)}</span><span class="${isOn ? 'st-ok' : 'st-off'}">${isOn ? '● ' + _('attivo') : '○ ' + ago(d.last_seen)}</span></div></div>`; }).join('') +
        '</div></div>'; }).join('') || `<div class="card c12 empty">${_('Nessun dispositivo attivo')}</div>`;
  }
  $('netMap').addEventListener('click', e => { const t = e.target.closest('[data-dev]'); if (t) showDevice(t.dataset.dev, true); });
  $('mapOffline').addEventListener('change', renderMap);

  // ---------- attacchi bloccati ----------
  const ATT = { 'Invalid Traffic': _('Pacchetti fuori sessione'), 'Firewall Rule': _('Connessioni bloccate da regola'), 'Local ACL': _('Accesso ai servizi del firewall'),
    'DoS Attack': _('Attacco DoS'), 'Anomaly': _('IPS (anomalia)'), 'Signatures': _('IPS (firma)'), 'IPS': 'IPS', 'Application': _('Controllo app'),
    'IP Spoof': _('IP falsificato'), 'Spoof': _('IP falsificato'), 'ICMP redirect': 'ICMP redirect', 'Source routed': 'Source routing', 'Fragmented': _('Frammenti') };
  const LISTN = { feodo: 'botnet', et_compromised: _('compromesso'), firehol_level1: _('malevolo'), tor_exit: 'Tor' };
  async function loadAttacks() {
    const chip = $('attIpChip'); chip.hidden = !ATTIP;
    if (ATTIP) { chip.innerHTML = `${_('solo IP')} <span class="ipl" data-ip="${esc(ATTIP)}">${esc(ATTIP)}</span><button title="${_('Togli il filtro')}">✕</button>`;
      chip.querySelector('button').onclick = () => { ATTIP = ''; loadAttacks(); }; }
    const d = await pfFetch(q('/api/attacks?range=' + range + pfQs() + (ATTIP ? '&ip=' + encodeURIComponent(ATTIP) : ''))); if (!d) return;
    const comps = Object.keys(d.by_comp).sort();
    const ser = d.series.sort((a, b) => comps.indexOf(a.label) - comps.indexOf(b.label)).map((x, i) => ({ name: ATT[x.label] || x.label, color: CAT[i % CAT.length], points: x.points }));
    $('attLeg').innerHTML = ser.map(x => `<span><i style="background:${x.color};height:8px;width:8px;border-radius:2px"></i>${esc(x.name)}</span>`).join('');
    chart($('chAtt'), ser, { fmt: v => fmtN(v), bars: true, step: d.step });
    $('attTot').textContent = _('{n} blocchi con sorgente esterna', { n: fmtN(d.total) });
    blist($('bAttType'), Object.entries(d.by_comp).map(([k, v]) => ({ k: ATT[k] || k, v })).sort((a, b) => b.v - a.v), fmtN);
    blist($('bAttIp'), d.attackers.map(a => ({ k: a.ip + (a.lists.length ? '  ⚠ ' + a.lists.map(l => LISTN[l] || l).join(', ') : ''), ip: [a.name, a.country].filter(Boolean).join(' · '), v: a.v })), fmtN);
    ipRows($('bAttIp'), d.attackers.map(a => a.ip));
    blist($('bAttPort'), d.ports.map(p => ({ k: p.k + (p.name ? ' · ' + p.name : ''), v: p.v })), fmtN);
    blist($('bAttCountry'), d.countries, fmtN);
    $('attTbl').innerHTML = d.recent.map(e => `<tr><td>${when(e.t)}</td><td>${esc(ATT[e.comp] || e.comp)}</td><td><span class="ipl" data-ip="${esc(e.src)}">${esc(e.src)}</span></td><td>${esc(e.country)}</td>
      <td>${esc(e.dst)}</td><td>${esc(e.port)} <span class="sub">${esc(e.proto)}</span></td><td class="sub" style="white-space:normal">${esc(e.msg)}</td></tr>`).join('')
      || `<tr><td colspan="7" class="empty">${_('Nessun blocco nel periodo')}</td></tr>`;
    const onlyInvalid = d.total > 0 && Object.keys(d.by_comp).every(k => k === 'Invalid Traffic' || k === 'Application');
    const w = $('attWarn'); w.hidden = !(onlyInvalid || d.total === 0);
    w.innerHTML = _('<b class="st-warn">● Vista parziale</b> — il firewall al momento registra solo i <b>pacchetti fuori sessione</b> (risposte arrivate in ritardo da server con cui i tuoi dispositivi avevano parlato: di solito innocui). I veri tentativi di connessione da internet (scansioni di porte, accessi a SSH/RDP…) vengono scartati dalla regola di default <b>senza log</b>. Per vederli: aggiungi in fondo alle regole firewall una regola <b>WAN → qualsiasi, azione Drop, “Log firewall traffic” attivo</b>, e nella colonna <b>Dashboard</b> di <i>Log settings</i> spunta IPS, DoS attack e Local ACLs.');
    $('attNote').textContent = _('traffico che arriva da internet e viene fermato dal firewall');
  }

  // ---------- configurazione ----------
  const CSEV = { 3: ['st-bad', '▲', _('Alta')], 2: ['st-serious', '◆', _('Media')], 1: ['st-warn', '●', _('Bassa')], 0: ['st-ok', '✓', 'OK'] };
  const ZSVC = [['HTTPS', _('Console web')], ['HTTP', 'HTTP'], ['SSH', 'SSH'], ['Telnet', 'Telnet'], ['Ping', 'Ping'], ['DNS', 'DNS'], ['SSLVPN', 'SSL VPN'], ['VPNPortal', _('Portale VPN')], ['UserPortal', _('Portale utenti')], ['SNMP', 'SNMP'], ['WebProxy', 'Proxy'], ['SMTPRelay', _('Relay SMTP')], ['CentralMgmt', _('Gestione centrale')]];
  const ZRISK = ['HTTPS', 'HTTP', 'SSH', 'Telnet', 'SNMP', 'UserPortal', 'CentralMgmt'];
  const anyL = (zs, nets) => esc([zs.join(', '), nets.length ? '(' + nets.join(', ') + ')' : ''].filter(Boolean).join(' ') || _('qualsiasi'));
  async function loadConfig() {
    let d; try { d = await (await fetch(q('/api/config'))).json(); } catch { return; }
    if (!d.fetched) { $('cfgNote').textContent = d.error ? _('errore: {e}', { e: d.error }) : _('lettura della configurazione in corso…'); return; }
    $('cfgNote').textContent = _('letta dal firewall alle {hm} · si aggiorna ogni 10 minuti · sola lettura', { hm: new Date(d.fetched * 1000).toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' }) }) +
      (d.denied.length ? ' · ' + _('senza permessi su: {list}', { list: d.denied.join(', ') }) : '') + (d.error ? ' · ' + _('ultimo errore: {e}', { e: d.error }) : '');
    const bad = d.checks.filter(c => c.severity > 0), ok = d.checks.filter(c => c.severity === 0);
    const cnt = k => bad.filter(c => c.severity === k).length;
    $('navCfg').textContent = cnt(3) + cnt(2) || ''; $('navCfg').className = 'cnt' + (cnt(3) ? ' sev3' : cnt(2) ? ' sev2' : '');
    $('chkSum').textContent = _('{h} alta · {m} media · {l} bassa · {ok} superati', { h: cnt(3), m: cnt(2), l: cnt(1), ok: ok.length });
    const row = c => { const [cl, ic, lb] = CSEV[c.severity];
      return `<div style="display:grid;grid-template-columns:90px 1fr;gap:4px 12px;padding:9px 0;border-bottom:1px solid #262626">
        <div class="${cl}"><b>${ic} ${lb}</b></div><div><b>${esc(c.title)}</b><div class="sub">${esc(c.why)}</div>
        ${c.fix ? `<div style="font-size:12px;margin-top:2px">→ ${esc(c.fix)}</div>` : ''}</div></div>`; };
    $('chkList').innerHTML = bad.map(row).join('') + (ok.length ? `<details style="margin-top:8px"><summary class="sub" style="cursor:pointer">✓ ${_('{n} controlli superati', { n: ok.length })}</summary>${ok.map(row).join('')}</details>` : '');
    $('cfgRules').innerHTML = d.rules.map(r => { const acc = r.action === 'Accept';
      const prot = [r.ips && r.ips !== 'None' ? 'IPS: ' + r.ips : '', r.web && r.web !== 'None' ? 'Web: ' + r.web : '', r.app && r.app !== 'None' ? 'App: ' + r.app : '',
        r.av ? 'Antivirus' : '', r.https ? _('Decifra HTTPS') : '', r.zeroday ? 'Zero-day' : ''].filter(Boolean);
      return `<tr style="${r.enabled ? '' : 'opacity:.5'}"><td>${r.pos}</td><td><b>${esc(r.name)}</b>${r.enabled ? '' : ` <span class="sub">(${_('disattivata')})</span>`}</td>
        <td class="${acc ? 'st-ok' : 'st-bad'}">${acc ? '✓ ' + _('consenti') : '✕ ' + (r.action === 'Drop' ? _('scarta') : r.action.toLowerCase())}</td>
        <td>${anyL(r.src_zones, r.src_nets)}</td><td>${anyL(r.dst_zones, r.dst_nets)}</td><td>${esc(r.services.join(', ') || _('qualsiasi'))}</td>
        <td style="white-space:normal">${prot.length ? prot.map(x => `<span class="chip" style="margin:1px">${esc(x)}</span>`).join(' ') : (acc ? `<span class="st-warn">● ${_('nessuna')}</span>` : '–')}</td>
        <td>${r.log ? '✓' : `<span class="st-warn">● ${_('no')}</span>`}</td></tr>`; }).join('');
    const zl = d.zones.filter(z => z.type !== 'LOCAL' && z.name !== 'Discover');
    const zsvc = ZSVC.filter(([k]) => ['HTTPS', 'SSH', 'Ping'].includes(k) || zl.some(z => z.access.includes(k)));     // solo le colonne che servono
    $('cfgZones').innerHTML = `<thead><tr><th>${_('Zona')}</th>${zsvc.map(([, l]) => `<th style="text-align:center">${esc(l)}</th>`).join('')}</tr></thead><tbody>` +
      zl.map(z => `<tr><td><b>${esc(z.name)}</b> <span class="sub">${esc(z.type)}</span></td>` +
        zsvc.map(([k]) => { const on = z.access.includes(k), risky = on && ((z.type === 'WAN' && ZRISK.includes(k)) || ['HTTP', 'Telnet'].includes(k));
          return `<td style="text-align:center" class="${risky ? 'st-bad' : on ? (z.type === 'WAN' ? 'st-warn' : 'st-ok') : 'st-off'}">${on ? '●' : '·'}</td>`; }).join('') + '</tr>').join('') + '</tbody>';
    $('cfgIf').innerHTML = d.interfaces.map(i => `<tr><td>${esc(i.port)}</td><td>${esc(i.name)}</td><td>${esc(i.zone)}</td>
      <td>${esc(i.ip)}${i.mask ? ' <span class="sub">/' + esc(i.mask) + '</span>' : ''} <span class="sub">${esc(i.mode)}</span></td>
      <td class="${/connected/i.test(i.status) ? 'st-ok' : 'st-off'}">${/connected/i.test(i.status) ? '● ' : '○ '}${esc(i.status.split(',')[0])}</td></tr>`).join('');
    $('cfgNat').innerHTML = d.nat.map(n => `<tr style="${n.enabled ? '' : 'opacity:.5'}"><td><b>${esc(n.name)}</b>${n.enabled ? '' : ` <span class="sub">(${_('disattivata')})</span>`}${n.linked && n.linked !== 'None' ? `<div class="sub">${_('regola: {name}', { name: esc(n.linked) })}</div>` : ''}</td>
      <td>${esc(n.src.join(', ') || _('qualsiasi'))} → ${esc(n.dst.join(', ') || _('qualsiasi'))}${n.svc.length ? ' <span class="sub">' + esc(n.svc.join(', ')) + '</span>' : ''}</td>
      <td class="sub">${n.to_src && n.to_src !== 'Original' ? _('sorgente') + ' → ' + esc(n.to_src === 'MASQ' ? _('IP del firewall (masquerade)') : n.to_src) : ''}${n.to_dst && n.to_dst !== 'Original' ? '<br>' + _('destinazione') + ' → ' + esc(n.to_dst) : ''}</td></tr>`).join('');
    $('cfgDhcp').innerHTML = d.dhcp.map(x => `<div style="margin-bottom:10px"><b>${esc(x.name)}</b> <span class="sub">${esc(x.interface)} · ${x.enabled ? _('attivo') : _('spento')} · lease ${Math.round((+x.lease_min || 0) / 60)} h</span>
      <div class="kv2" style="margin-top:4px"><div>${_('Indirizzi')}</div><div>${esc(x.ranges.join(', '))}</div><div>Gateway / DNS</div><div>${esc(x.gateway)} / ${esc(x.dns)}</div></div>
      ${x.static.length ? `<table class="tbl" style="margin-top:6px"><thead><tr><th>${_('Prenotazione')}</th><th>IP</th><th>MAC</th></tr></thead><tbody>${x.static.map(l => `<tr><td>${esc(l.host)}</td><td>${esc(l.ip)}</td><td class="mono">${esc(l.mac)}</td></tr>`).join('')}</tbody></table>` : ''}</div>`).join('');
    $('cfgUsers').innerHTML = d.users.map(u => `<tr><td><b>${esc(u.username)}</b></td><td>${u.type === 'Administrator' ? `<span class="st-serious">◆ ${_('amministratore')}</span>` : _('utente')}</td>
      <td>${esc(u.profile || u.group)}</td><td>${esc(u.sslvpn && u.sslvpn !== 'No Policy Applied' ? u.sslvpn : '–')}</td><td>${esc(u.status)}</td></tr>`).join('');
    const a = d.admin || {}, v = d.sslvpn || {};
    const has = o => o && Object.keys(o).length, flood = Object.entries(d.dos || {}).filter(([k]) => k.endsWith('Flood'));
    $('cfgAdmin').innerHTML = `<div>${_('Nome')}</div><div>${esc(a.hostname)}</div><div>${_('Console admin')}</div><div>${_('porta {n}', { n: esc(a.https_port) })}</div>` +
      (a.userportal_port || a.vpnportal_port ? `<div>${_('Portale utenti / VPN')}</div><div>${_('porte {a} / {b}', { a: esc(a.userportal_port), b: esc(a.vpnportal_port) })}</div>` : '') +
      (has(v) ? `<div>SSL VPN</div><div>${[v.proto, v.port, v.enc, v.host].filter(Boolean).map(esc).join(' · ')}</div>` : '') +
      `<div>Login</div><div>${a.block_login ? _('blocco dopo {n} tentativi', { n: esc(a.block_after) }) : _('nessun blocco')}${a.pwd_min ? ' · ' + _('password min {n} caratteri', { n: esc(a.pwd_min) }) : ''}</div>` +
      (has(d.atp) ? `<div>ATP</div><div>${d.atp.enabled ? `<span class="st-ok">● ${_('attiva')}</span> · ` + esc(d.atp.policy) : `<span class="st-bad">✕ ${_('spenta')}</span>`}</div>` : '') +
      (flood.length ? `<div>${_('Protezione flood')}</div><div>${flood.map(([k, on]) => `${esc(k.replace('Flood', ''))} ${on ? '<span class="st-ok">●</span>' : '<span class="st-off">○</span>'}`).join(' · ')}</div>` : '') +
      `<div>${_('DNS del firewall')}</div><div>${esc((d.dns || []).join(', '))}</div>
      <div>Gateway</div><div>${(d.gateways || []).map(g => esc(g.name + ' ' + g.ip)).join(', ')}</div>
      <div>${_('Notifiche email')}</div><div>${d.notify && d.notify.configured ? esc(d.notify.to) : `<span class="st-warn">● ${_('non configurate')}</span>`}</div>`;
  }

  // ---------- mappa dei servizi: chi parla con chi (driver che danno nome e gruppo alle due estremità) ----------
  let SMAP = null, svcSel = null;      // dati; selezione: {kind: 'edge'|'node', id}
  const nfmt = n => Math.round(n).toLocaleString(LOC);
  async function loadServices() {
    if (SCOPE !== 'fw') return;
    const fw = FW;
    let d; try { d = await (await fetch(q('/api/services', 'range=' + encodeURIComponent(range)))).json(); } catch { return; }
    if (fw !== FW || page !== 'services') return;
    // internet sia come origine sia come destinazione: due riquadri (a sinistra chi arriva, a destra dove si va)
    if (d.edges.some(e => e.src === 'internet')) {
      const n = d.nodes.find(x => x.id === 'internet');
      d.edges.forEach(e => { if (e.src === 'internet') e.src = 'internet:in'; });
      if (n) { d.nodes.push({ ...n, id: 'internet:in', group: 'internet:in' }); if (!d.edges.some(e => e.dst === 'internet')) d.nodes = d.nodes.filter(x => x.id !== 'internet'); }
    }
    SMAP = d; svcDraw(); svcSide();
  }
  const svcName = id => id === 'internet' || id === 'internet:in' ? _('Internet') : id;
  function svcLayout(d) {
    // gruppi in colonne nel verso del traffico (chi apre a sinistra, chi riceve a destra); internet sempre in fondo
    const groups = {};
    for (const n of d.nodes) (groups[n.group] = groups[n.group] || []).push(n);
    const gs = Object.keys(groups), rank = Object.fromEntries(gs.map(g => [g, 0])), gOf = Object.fromEntries(d.nodes.map(n => [n.id, n.group]));
    for (let it = 0; it < gs.length; it++)
      for (const e of d.edges) { const a = gOf[e.src], b = gOf[e.dst];
        if (a !== b && a !== 'internet' && b !== 'internet:in' && rank[b] < rank[a] + 1 && rank[a] + 1 < gs.length) rank[b] = rank[a] + 1; }
    const maxR = Math.max(0, ...gs.filter(g => g !== 'internet').map(g => rank[g]));
    if (groups.internet) rank.internet = maxR + 1;
    const cols = {}; for (const g of gs) (cols[rank[g]] = cols[rank[g]] || []).push(g);
    const tot = n => n.out + n.in + n.denied_in + n.denied_out;
    const CW = 220, GAP = 90, NH = 26, NG = 8, PAD = 12, HEAD = 26, P = {}, G = [];
    let H = 0;
    for (const [r, list] of Object.entries(cols)) {
      let y = 10;
      list.sort((a, b) => groups[b].reduce((s, n) => s + tot(n), 0) - groups[a].reduce((s, n) => s + tot(n), 0));
      for (const g of list) {
        const ns = groups[g].sort((a, b) => tot(b) - tot(a)), x = 10 + +r * (CW + GAP), h = HEAD + ns.length * (NH + NG) + PAD - NG;
        G.push({ g, x, y, w: CW, h });
        ns.forEach((n, i) => { P[n.id] = { x: x + PAD, y: y + HEAD + i * (NH + NG), w: CW - 2 * PAD, h: NH, col: +r }; });
        y += h + 18;
      }
      H = Math.max(H, y);
    }
    return { P, G, W: 10 + (Math.max(...Object.keys(cols).map(Number)) + 1) * (CW + GAP) - GAP + 10, H };
  }
  function svcDraw() {
    const d = SMAP, svg = $('svcSvg');
    if (!d) return;
    if (!d.available) { svg.innerHTML = ''; $('svcNote').textContent = _('non disponibile per questo firewall'); return; }
    $('svcNote').textContent = _('{n} servizi · {e} collegamenti', { n: d.nodes.length, e: d.edges.length });
    if (!d.edges.length) { svg.setAttribute('width', 400); svg.setAttribute('height', 60);
      svg.innerHTML = `<text x="10" y="30" fill="#9c9c9c">${esc(_('nessuna connessione nel periodo'))}</text>`; return; }
    const { P, G, W, H } = svcLayout(d);
    svg.setAttribute('width', W); svg.setAttribute('height', H); svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    const sw = n => (1.2 + Math.log10(1 + n) * 1.6).toFixed(1);
    const path = (a, b, off) => {
      if (b.col > a.col) { const x1 = a.x + a.w, y1 = a.y + a.h / 2 + off, x2 = b.x - 6, y2 = b.y + b.h / 2 + off, c = (x2 - x1) / 2;
        return `M${x1},${y1} C${x1 + c},${y1} ${x2 - c},${y2} ${x2},${y2}`; }
      const x1 = a.x + a.w, y1 = a.y + a.h / 2 + off, x2 = b.x + b.w + 6, y2 = b.y + b.h / 2 + off, bulge = 60 + Math.abs(y2 - y1) * .25;
      return `M${x1},${y1} C${x1 + bulge},${y1} ${x2 + bulge},${y2} ${x2},${y2}`;      // stessa colonna o all'indietro: giro a destra
    };
    let s = `<defs><marker id="svcA" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto"><path d="M0,0L10,5L0,10z" fill="rgba(51,140,237,.9)"/></marker>
      <marker id="svcB" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto"><path d="M0,0L10,5L0,10z" fill="rgba(220,60,61,.95)"/></marker></defs>`;
    for (const g of G) s += `<g class="grp"><rect x="${g.x}" y="${g.y}" width="${g.w}" height="${g.h}"/><text x="${g.x + 12}" y="${g.y + 17}">${esc(svcName(g.g))}</text></g>`;
    d.edges.forEach((e, i) => { const a = P[e.src], b = P[e.dst]; if (!a || !b) return;
      const tip = esc(`${svcName(e.src)} → ${svcName(e.dst)}: ` + _('{a} permesse, {d} bloccate', { a: nfmt(e.allowed), d: nfmt(e.denied) }));
      if (e.allowed) s += `<path class="ed ok" data-e="${i}" d="${path(a, b, e.denied ? -3 : 0)}" stroke-width="${sw(e.allowed)}" marker-end="url(#svcA)"><title>${tip}</title></path>`;
      if (e.denied) s += `<path class="ed bad" data-e="${i}" d="${path(a, b, e.allowed ? 3 : 0)}" stroke-width="${sw(e.denied)}" marker-end="url(#svcB)"><title>${tip}</title></path>`; });
    for (const n of d.nodes) { const p = P[n.id]; if (!p) continue;
      const label = n.id.includes('/') && n.group !== 'cluster' ? n.id.split('/').slice(1).join('/') : svcName(n.id);
      s += `<g class="nd${n.denied_out ? ' den' : ''}" data-n="${esc(n.id)}"><rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}"/>
        <text x="${p.x + 8}" y="${p.y + 17}">${esc(label.length > 30 ? label.slice(0, 29) + '…' : label)}${n.denied_out ? ' <tspan fill="#dc3c3d">●</tspan>' : ''}</text><title>${esc(n.id)}</title></g>`; }
    svg.innerHTML = s;
    svcApplySel();
  }
  function svcApplySel() {
    const svg = $('svcSvg'), d = SMAP; if (!d) return;
    svg.classList.toggle('focus', !!svcSel);
    for (const el of svg.querySelectorAll('.ed, .nd')) el.classList.remove('on', 'sel');
    if (!svcSel) return;
    if (svcSel.kind === 'edge') { const e = d.edges[svcSel.id]; if (!e) { svcSel = null; return svcApplySel(); }
      for (const el of svg.querySelectorAll(`.ed[data-e="${svcSel.id}"]`)) el.classList.add('on', 'sel');
      for (const el of svg.querySelectorAll('.nd')) if (el.dataset.n === e.src || el.dataset.n === e.dst) el.classList.add('on');
    } else {
      d.edges.forEach((e, i) => { if (e.src === svcSel.id || e.dst === svcSel.id) {
        for (const el of svg.querySelectorAll(`.ed[data-e="${i}"]`)) el.classList.add('on');
        for (const el of svg.querySelectorAll('.nd')) if (el.dataset.n === e.src || el.dataset.n === e.dst) el.classList.add('on'); } });
      for (const el of svg.querySelectorAll('.nd')) if (el.dataset.n === svcSel.id) el.classList.add('sel');
    }
  }
  function svcSide() {
    const d = SMAP, box = $('svcSide'); if (!d || !d.available) { box.innerHTML = ''; return; }
    const rows = (list, f) => list.map(f).join('');
    if (svcSel && svcSel.kind === 'edge' && d.edges[svcSel.id]) { const e = d.edges[svcSel.id];
      box.innerHTML = `<h3>${esc(svcName(e.src))} → ${esc(svcName(e.dst))}</h3>
        <div class="kv2"><div>${_('Permesse')}</div><div>${nfmt(e.allowed)}</div><div>${_('Bloccate')}</div><div class="${e.denied ? 'st-bad' : ''}">${nfmt(e.denied)}</div></div>
        <table class="tbl"><thead><tr><th>${_('Porta')}</th><th>${_('Permesse')}</th><th>${_('Bloccate')}</th></tr></thead><tbody>
        ${rows(e.ports, p => `<tr><td>${esc(p.port || '–')}</td><td>${nfmt(p.allowed)}</td><td class="${p.denied ? 'st-bad' : ''}">${nfmt(p.denied)}</td></tr>`)}</tbody></table>
        ${e.rules.length ? `<h3 style="margin-top:12px">${_('Regole e motivi')}</h3><div class="blist">${rows(e.rules, r => `<div><span>${esc(r.rule)}</span><span class="sub">${nfmt(r.n)}</span></div>`)}</div>` : ''}
        <p class="sub" style="margin-top:12px"><a href="#" id="svcClear">${_('mostra tutto')}</a></p>`;
    } else if (svcSel && svcSel.kind === 'node') { const id = svcSel.id, n = d.nodes.find(x => x.id === id) || {};
      const outs = d.edges.filter(e => e.src === id), ins = d.edges.filter(e => e.dst === id);
      const li = (list, k) => list.length ? `<div class="blist">${rows(list, e => `<div><span>${esc(svcName(e[k]))}</span><span class="sub">${nfmt(e.allowed)}${e.denied ? ` · <span class="st-bad">${nfmt(e.denied)} ✕</span>` : ''}</span></div>`)}</div>` : `<p class="sub">–</p>`;
      box.innerHTML = `<h3>${esc(svcName(id))}</h3><p class="sub">${esc(n.group && n.group.startsWith('internet') ? '' : n.group || '')}</p>
        <h3 style="margin-top:10px">${_('Si collega a')}</h3>${li(outs, 'dst')}<h3 style="margin-top:10px">${_('Riceve da')}</h3>${li(ins, 'src')}
        <p class="sub" style="margin-top:12px"><a href="#" id="svcClear">${_('mostra tutto')}</a></p>`;
    } else {
      const den = d.edges.filter(e => e.denied).sort((a, b) => b.denied - a.denied);
      const top = [...d.edges].sort((a, b) => b.allowed - a.allowed).slice(0, 8);
      box.innerHTML = `<h3>${_('Bloccati')}</h3>${den.length ? `<div class="blist">${rows(den.slice(0, 10), e => `<div><span>${esc(svcName(e.src))} → ${esc(svcName(e.dst))}</span><span class="sub st-bad">${nfmt(e.denied)}</span></div>`)}</div>` : `<p class="sub">${_('nessun blocco nel periodo')}</p>`}
        <h3 style="margin-top:12px">${_('Collegamenti più usati')}</h3><div class="blist">${rows(top, e => `<div><span>${esc(svcName(e.src))} → ${esc(svcName(e.dst))}</span><span class="sub">${nfmt(e.allowed)}</span></div>`)}</div>
        <p class="sub" style="margin-top:12px">${_('Clic su un servizio o su una freccia per i dettagli.')}</p>`;
    }
    const c = $('svcClear'); if (c) c.onclick = ev => { ev.preventDefault(); svcSel = null; svcApplySel(); svcSide(); };
  }
  $('svcSvg').addEventListener('click', ev => {
    const ed = ev.target.closest('.ed'), nd = ev.target.closest('.nd');
    svcSel = ed ? { kind: 'edge', id: +ed.dataset.e } : nd ? { kind: 'node', id: nd.dataset.n } : null;
    svcApplySel(); svcSide();
  });

  // ---------- panoramica di tutti i firewall ----------
  const fwAge = t => t ? Date.now() / 1000 - t : Infinity;
  // manutenzione automatica: backup notturno, database dei paesi (GeoIP), liste di IP malevoli
  async function loadMaint() {
    let d; try { d = await (await fetch('/api/maint')).json(); } catch { return; }
    const b = d.backup || {}, g = d.geoip || {}, L = d.lists || {};
    const lOk = Object.values(L).filter(v => v.entries).length, lErr = Object.entries(L).filter(([, v]) => v.error && !v.entries).map(([k]) => k);
    $('maint').innerHTML =
      `<div>${_('Backup notturno')}</div><div>${b.last ? _('ultimo {when}', { when: when(b.last) }) + ` <span class="sub">(${esc(b.file)} · ${_('ogni notte alle {h}:00, tenuti {n}', { h: b.hour, n: b.keep })})</span>` : `<span class="st-warn">${_('non ancora fatto')}</span>`}${b.error ? ` <span class="st-bad">${_('errore: {e}', { e: esc(b.error) })}</span>` : ''}</div>` +
      `<div>${_('Database dei paesi')}</div><div>${g.version ? 'DB-IP ' + esc(g.version) : g.updated ? _('installato il {when}', { when: when(g.updated) }) : `<span class="st-warn">${_('assente')}</span>`}${g.error ? ` <span class="st-bad">${_('aggiornamento non riuscito: {e}', { e: esc(g.error) })}</span>` : ` <span class="sub">(${_('si aggiorna da solo ogni mese')})</span>`}</div>` +
      `<div>${_('Liste di IP malevoli')}</div><div>${_('{n} di {tot} pronte', { n: lOk, tot: Object.keys(L).length })}${lErr.length ? ` <span class="st-bad">${_('errore: {e}', { e: esc(lErr.join(', ')) })}</span>` : ` <span class="sub">(${_('ogni 6 ore')})</span>`}</div>`;
  }

  $('bkDl').onclick = () => { location.href = '/api/backup'; };     // risposta "attachment": scarica senza lasciare la pagina

  async function loadFleet() {
    loadMaint();
    let d; try { d = await (await fetch('/api/firewalls')).json(); } catch { return; }
    fleet = d.firewalls; renderFwSel();
    const groups = new Map();
    for (const f of fleet) { if (SCOPE === 'tenant' && !groupIds().includes(f.id)) continue;
      const k = f.tenant || _('Senza tenant'); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(f); }
    const online = fleet.filter(f => f.snmp_up || fwAge(f.last_log) < 300).length;
    $('ovNote').textContent = _('{n} firewall · {on} raggiungibili · {t} tenant', { n: fleet.length, on: online, t: groups.size });
    $('fleet').innerHTML = [...groups.entries()].map(([t, list]) => `<div class="fleet-group"><h4>${esc(t)}${t !== _('Senza tenant') && list.length > 1 && SCOPE !== 'tenant' ? ` · <a href="#/t/${encodeURIComponent(t)}/live" style="color:var(--down);text-transform:none;letter-spacing:0">${_('live di tutto il cliente')} →</a> · <a href="#/t/${encodeURIComponent(t)}/map" style="color:var(--down);text-transform:none;letter-spacing:0">${_('mappa sedi e VPN')} →</a>` : ''}</h4><section class="grid" style="padding-top:8px">` +
      list.map(f => { const logOk = fwAge(f.last_log) < 300, cp = f.caps || {}, noSnmp = cp.installed !== undefined && !cp.metrics, ok = (f.snmp_up || noSnmp) && logOk;
        const a = f.alerts || {}, nA = (a['3'] || 0) + (a['2'] || 0) + (a['1'] || 0), c = f.checks || {};
        const st = cp.installed === false ? ['st-bad', '✕ ' + _('driver {name} non installato', { name: cp.label || f.type })] : !f.snmp_up && !logOk ? ['st-bad', '✕ ' + _('non raggiungibile')] : ok ? ['st-ok', '● ok'] : ['st-warn', !f.snmp_up && !noSnmp ? '● ' + _('{what} non risponde', { what: cp.metrics || 'SNMP' }) : '● ' + _('nessun log recente')];
        return `<div class="card c4 fwcard" data-fw="${esc(f.id)}" tabindex="0">
          <h3><span>${esc(f.name)} ${f.site && f.site !== f.name ? `<span class="sub">${_('sede {name}', { name: esc(f.site) })}</span> ` : ''}${f.demo ? `<span class="demo-tag">${_('DEMO · DATI SIMULATI')}</span>` : `<span class="sub">${esc(f.host)}</span>`}</span><span class="${st[0]}" style="font-weight:500">${st[1]}</span></h3>
          <div class="sub">${esc([f.model, f.firmware].filter(Boolean).join(' · ') || (f.type ? (cp.label || f.type) : '') || '–')}${f.uptime ? ' · ' + _('acceso da {t}', { t: fmtUp(f.uptime) }) : ''}</div>
          <div class="big"><div><b>${fmtBits(f.wan_in)}</b><span>WAN ↓</span></div><div><b>${fmtBits(f.wan_out)}</b><span>WAN ↑</span></div>
            <div><b>${fmtPct(f.cpu)}</b><span>CPU</span></div><div><b>${fmtPct(f.mem)}</b><span>RAM</span></div></div>
          <div class="kv2"><div>${_('Ultimo minuto')}</div><div>${_(f.hosts === 1 ? '1 host · {c} connessioni' : '{n} host · {c} connessioni', { n: f.hosts, c: f.conns })} · <span class="${f.denied ? 'st-bad' : ''}">${_('{n} bloccate', { n: f.denied })}</span></div>
            <div>${_('Allarmi da vedere')}</div><div>${nA ? `<span class="st-bad">▲ ${a['3'] || 0}</span> · <span class="st-serious">◆ ${a['2'] || 0}</span> · <span class="st-warn">● ${a['1'] || 0}</span>` : `<span class="st-ok">${_('nessuno')}</span>`}</div>
            <div>${_('Configurazione')}</div><div>${f.config_at ? `<span class="st-bad">▲ ${c['3'] || 0}</span> · <span class="st-serious">◆ ${c['2'] || 0}</span> · <span class="st-warn">● ${c['1'] || 0}</span> ${_('da sistemare')}` : (f.api ? (f.config_error ? '<span class="st-bad">' + esc(f.config_error) + '</span>' : _('lettura in corso…')) : cp.api === false ? `<span class="st-off">${_('non disponibile ({name}: solo log)', { name: esc(cp.label || f.type) })}</span>` : `<span class="st-off">${_('API non configurata')}</span>`)}</div>
            <div>${_('Servizi')}</div><div>${noSnmp ? '<span class="st-off">–</span>' : f.services_down ? `<span class="st-bad">${_('{n} fermi', { n: f.services_down })}</span>` : `<span class="st-ok">${_('tutti ok')}</span>`}</div>
            <div>${_('Ultimo log')}</div><div class="${logOk ? '' : 'st-warn'}">${f.last_log ? ago(f.last_log) : _('nessuno')}</div></div></div>`; }).join('') +
      '</section></div>').join('');
    const u = $('unkCard'); u.hidden = !d.unknown.length;
    u.innerHTML = `<h3>${_('Log da firewall non configurati')}</h3><div class="sub" style="margin-bottom:6px">${_('Arrivano syslog da questi mittenti, ma non sono agganciati a nessun firewall: agganciali per vederne i dati.')}</div>` +
      d.unknown.map((x, i) => `<div class="kv2"><div>${esc(x.sender)}</div><div>${esc([x.name, x.model, x.serial && _('seriale {s}', { s: x.serial })].filter(Boolean).join(' · '))} · ${_('ultimo log {ago}', { ago: ago(x.last) })}
        <button class="mini admin-only" data-hook="${i}">${_('Aggancia')}</button></div></div>`).join('');
    u.querySelectorAll('[data-hook]').forEach(b => b.onclick = () => window.manageHook && window.manageHook(d.unknown[+b.dataset.hook]));
  }
  $('fleet').addEventListener('click', e => { const c = e.target.closest('[data-fw]'); if (c) { setFw(c.dataset.fw); go('live'); } });
  $('fleet').addEventListener('keydown', e => { const c = e.target.closest('[data-fw]'); if (c && e.key === 'Enter') { setFw(c.dataset.fw); go('live'); } });

  // menu: clic sul nome del cliente = tutti i suoi firewall; poi le sedi con più firewall; poi i singoli firewall
  function curSel() { return SCOPE === 'tenant' ? (SITE == null ? 't:' + TENANT : 's:' + encodeURIComponent(TENANT) + '/' + encodeURIComponent(SITE)) : (FW || ''); }
  function renderFwSel() {
    const groups = new Map(), cur = curSel();
    for (const f of fleet) { const k = f.tenant || ''; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(f); }
    const item = (v, cls, label, n) => `<button type="button" class="${cls}${v === cur ? ' on' : ''}" data-v="${esc(v)}"><span>${label}</span>${n ? `<span class="n">${n}</span>` : ''}</button>`;
    const fwItem = (f, cls) => item(f.id, cls, esc(f.name) + (f.demo ? ' <span class="n">demo</span>' : ''), '');
    const html = [...groups.entries()].map(([t, list]) => {
      if (!t) return list.map(f => fwItem(f, 'tn')).join('');
      const head = item(list.length > 1 ? 't:' + t : list[0].id, 'tn', esc(t), list.length > 1 ? list.length + ' firewall' : esc(list[0].name));
      if (list.length === 1) return head;
      const sites = new Map(); for (const f of list) { if (!sites.has(f.site)) sites.set(f.site, []); sites.get(f.site).push(f); }
      return head + [...sites.entries()].map(([si, fl]) => fl.length > 1
        ? item('s:' + encodeURIComponent(t) + '/' + encodeURIComponent(si), 'si', _('Sede {name}', { name: esc(si) }), fl.length + ' firewall') + fl.map(f => fwItem(f, 'fw in-site')).join('')
        : fwItem(fl[0], 'fw')).join('');
    }).join('');
    const m = $('fwMenu'); if (m.dataset.h !== html) { m.innerHTML = html; m.dataset.h = html; }
    const f = fleet.find(x => x.id === FW) || {};
    $('fwBtn').textContent = SCOPE === 'tenant' ? (SITE == null ? TENANT : TENANT + ' › ' + _('Sede {name}', { name: SITE }))
      : (f.tenant && fleet.filter(x => x.tenant === f.tenant).length > 1 ? f.tenant + ' › ' : '') + (f.name || '…');
  }
  const menuOpen = on => { $('fwMenu').hidden = !on; $('fwBtn').setAttribute('aria-expanded', on); if (on) ($('fwMenu').querySelector('.on') || $('fwMenu').querySelector('button'))?.focus(); };
  $('fwBtn').addEventListener('click', () => menuOpen($('fwMenu').hidden));
  addEventListener('click', e => { if (!e.target.closest('.fwpick')) menuOpen(false); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !$('fwMenu').hidden) { menuOpen(false); $('fwBtn').focus(); } });
  $('fwMenu').addEventListener('keydown', e => { if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return; e.preventDefault();
    const b = [...$('fwMenu').querySelectorAll('button')], i = b.indexOf(document.activeElement); b[(i + (e.key === 'ArrowDown' ? 1 : -1) + b.length) % b.length].focus(); });
  $('fwMenu').addEventListener('click', e => { const b = e.target.closest('button[data-v]'); if (!b) return; menuOpen(false); pick(b.dataset.v); });
  function pick(v) {
    const gp = SCOPE === 'tenant' && ['overview', 'map', 'live', 'alerts', 'devices', 'globe'].includes(page) ? page : 'live';
    if (v.startsWith('t:')) { location.hash = '#/t/' + encodeURIComponent(v.slice(2)) + '/' + gp; return; }
    if (v.startsWith('s:')) { location.hash = '#/s/' + v.slice(2) + '/' + gp; return; }
    setFw(v); location.hash = '#/' + v + '/' + (SCOPE === 'fw' && page !== 'overview' && page !== 'map' ? page : 'live');}

  // ---------- mappa live del tenant ----------
  const mcv = $('mapCv'), mctx = mcv.getContext('2d');
  let MW = 0, MH = 0, topo = null, mparts = [], mhover = null, mlast = performance.now(), mframeT = 0;
  const VPNC = '#9887ef';
  function mapResize() {
    const hdr = document.querySelector('header').offsetHeight + document.querySelector('.page[data-page="map"] .bar').offsetHeight + 6;
    document.documentElement.style.setProperty('--hdr', hdr + 'px');
    const dpr = devicePixelRatio || 1, r = mcv.getBoundingClientRect(); MW = r.width; MH = r.height;
    mcv.width = MW * dpr; mcv.height = MH * dpr; mctx.setTransform(dpr, 0, 0, dpr, 0, 0); mapLayout(); mapDraw(performance.now(), true);
  }
  addEventListener('resize', () => { if (page === 'map') mapResize(); });
  async function loadMap() {
    if (SCOPE !== 'tenant') return;
    const ids = groupIds().join(',');
    let d; try { d = await (await fetch('/api/tenant?fws=' + encodeURIComponent(ids))).json(); } catch { return; }
    if (SCOPE !== 'tenant' || groupIds().join(',') !== ids) return;
    topo = d; mapLayout(); mapSide();
    if (!MW) mapResize();
    if (performance.now() - mframeT > 1500) mapDraw(performance.now(), true);
  }
  const P = {};   // posizioni: fw:<id>, net:<cidr>, ext:<id>
  function mapLayout() {
    if (!topo || !MW) return;
    const fws = topo.firewalls, nets = topo.networks;
    // ordina i firewall tenendo vicini quelli che condividono una rete
    const adj = new Map(fws.map(f => [f.id, new Set()]));
    for (const n of nets) for (const a of n.fws) for (const b of n.fws) if (a !== b) adj.get(a)?.add(b);
    for (const l of topo.links) if (adj.has(l.a) && adj.has(l.b)) { /* i tunnel non avvicinano: tengono le sedi separate */ }
    const order = [], seen = new Set();
    const grp = fws.map(f => f.id).sort((a, b) => adj.get(b).size - adj.get(a).size);
    for (const id of grp) { if (seen.has(id)) continue; const st = [id];
      while (st.length) { const x = st.shift(); if (seen.has(x)) continue; seen.add(x); order.push(x); for (const y of adj.get(x)) if (!seen.has(y)) st.push(y); } }
    const n = order.length, padX = 110, fy = MH * 0.44;
    order.forEach((id, i) => { P['fw:' + id] = { x: n === 1 ? MW / 2 : padX + (MW - 2 * padX) * i / (n - 1), y: fy }; });
    // reti sotto i firewall che le usano, senza sovrapporsi
    const items = nets.map(nt => { const xs = nt.fws.map(f => P['fw:' + f]).filter(Boolean).map(p => p.x);
      return { k: 'net:' + nt.cidr, x: xs.length ? xs.reduce((a, b) => a + b) / xs.length : MW / 2 }; }).sort((a, b) => a.x - b.x);
    // allontana le reti vicine finché non si sovrappongono (due file se non ci stanno in una)
    const rows = items.length * 180 > MW - 40 ? 2 : 1, gap = 180 / rows;
    for (let it = 0; it < 80; it++) {
      for (let i = 1; i < items.length; i++) { const d = items[i].x - items[i - 1].x; if (d < gap) { const m = (gap - d) / 2; items[i].x += m; items[i - 1].x -= m; } }
      for (const x of items) x.x = Math.max(90, Math.min(MW - 90, x.x));
    }
    items.forEach((it, i) => { P[it.k] = { x: it.x, y: MH * 0.8 + (rows === 2 ? (i % 2 ? 30 : -30) : 0) }; });
    topo.external.forEach((e, i) => { P['ext:' + e.id] = { x: i % 2 ? MW - 70 : 70, y: MH * 0.2 + i * 40 }; });
  }
  const FWW = 168, FWH = 74, INET_Y = 44;
  function linkCurve(l) {
    const a = P['fw:' + l.a] || P['ext:' + l.b.slice(4)] , b = P['fw:' + l.b] || P['ext:' + l.b];
    if (!a || !b) return null;
    const ax = a.x, ay = a.y - FWH / 2, bx = b.x, by = b.y - (P['fw:' + l.b] ? FWH / 2 : 0);
    const cy = Math.max(INET_Y + 40, Math.min(ay, by) - 60 - Math.abs(bx - ax) * 0.18);
    return [[ax, ay], [(ax + bx) / 2, cy], [bx, by]];
  }
  const qpt = (c, t) => { const u = 1 - t; return [u * u * c[0][0] + 2 * u * t * c[1][0] + t * t * c[2][0], u * u * c[0][1] + 2 * u * t * c[1][1] + t * t * c[2][1]]; };
  const rateOf = bps => bps > 0 ? Math.min(14, 0.6 + Math.log10(bps + 1) * 1.3) : 0;
  const sizeOf = bps => Math.max(2, Math.min(5.5, 1 + Math.log10(bps + 10) * 0.55));
  const macc = new Map();
  function mspawn(dt) {
    if (!topo || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const add = (key, bps, mk) => { const a = (macc.get(key) || 0) + rateOf(bps) * dt; let k = a; while (k >= 1 && mparts.length < 1800) { k--; mparts.push(mk()); } macc.set(key, k % 1); };
    for (const f of topo.firewalls) {
      const p = P['fw:' + f.id]; if (!p || !f.has_wan) continue;
      const din = f.wan_in ?? f.inet_bps * 0.8, dout = f.wan_out ?? f.inet_bps * 0.2;
      add('i' + f.id, din, () => ({ path: 'line', x0: p.x, y0: INET_Y + 16, x1: p.x, y1: p.y - FWH / 2, t: 0, sp: .7, c: COL.down, r: sizeOf(din) }));
      add('o' + f.id, dout, () => ({ path: 'line', x0: p.x + 6, y0: p.y - FWH / 2, x1: p.x + 6, y1: INET_Y + 16, t: 0, sp: .7, c: COL.up, r: sizeOf(dout) }));
      add('d' + f.id, f.inet_denied * 50, () => ({ path: 'line', x0: p.x - 6 + (Math.random() - .5) * 20, y0: INET_Y + 16, x1: p.x - 6, y1: p.y - FWH / 2 - 4, t: 0, sp: 1.1, c: '#dc3c3d', r: 2.5, deny: true }));
    }
    for (const nt of topo.networks) { const pn = P['net:' + nt.cidr]; if (!pn) continue;
      for (const [fid, tr] of Object.entries(nt.traffic)) { const pf = P['fw:' + fid]; if (!pf) continue;
        add('n' + fid + nt.cidr, tr.bps * .8, () => ({ path: 'line', x0: pf.x, y0: pf.y + FWH / 2, x1: pn.x, y1: pn.y - 18, t: 0, sp: .8, c: COL.down, r: sizeOf(tr.bps) }));
        add('m' + fid + nt.cidr, tr.bps * .2, () => ({ path: 'line', x0: pn.x + 5, y0: pn.y - 18, x1: pf.x + 5, y1: pf.y + FWH / 2, t: 0, sp: .8, c: COL.up, r: sizeOf(tr.bps * .2) })); } }
    for (const l of topo.links) { const c = linkCurve(l); if (!c || l.state === 'down') continue;
      add('a' + l.id, l.ab_bps, () => ({ path: 'curve', c, t: 0, sp: .45, c2: VPNC, r: sizeOf(l.ab_bps), rev: false }));
      add('b' + l.id, l.ba_bps, () => ({ path: 'curve', c, t: 0, sp: .45, c2: VPNC, r: sizeOf(l.ba_bps), rev: true })); }
  }
  const stCol = st => st === 'up' ? '#0aac23' : st === 'down' ? '#dc3c3d' : st === 'partial' ? '#fbb315' : '#9c9c9c';
  const stLbl = st => ({ up: '● ' + _('attivo'), down: '✕ ' + _('giù'), partial: '◐ ' + _('parziale'), unknown: '? ' + _('stato sconosciuto') })[st];
  function mapDraw(now, still) {
    mframeT = performance.now();
    const dt = Math.min(.1, (now - mlast) / 1000); mlast = now;
    const c = mctx; c.clearRect(0, 0, MW, MH);
    if (!topo) { c.fillStyle = '#9c9c9c'; c.font = '13px system-ui'; c.textAlign = 'center'; c.fillText(_('Carico la mappa…'), MW / 2, MH / 2); return; }
    // internet
    c.fillStyle = '#202020'; c.strokeStyle = '#474747'; c.lineWidth = 1.5;
    c.beginPath(); c.roundRect(MW * .06, INET_Y - 16, MW * .88, 32, 16); c.fill(); c.stroke();
    c.fillStyle = '#9c9c9c'; c.font = '600 11px system-ui'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText('INTERNET', MW / 2, INET_Y);
    // collegamenti firewall–internet e firewall–rete
    c.lineWidth = 1.5;
    for (const f of topo.firewalls) { const p = P['fw:' + f.id]; if (!p) continue;
      if (f.has_wan) { c.strokeStyle = '#3a4656'; c.beginPath(); c.moveTo(p.x, INET_Y + 16); c.lineTo(p.x, p.y - FWH / 2); c.stroke();
        const right = p.x > MW * .7; c.fillStyle = '#9c9c9c'; c.font = '11px system-ui'; c.textAlign = right ? 'right' : 'left';
        c.fillText((f.wan_ip ? f.wan_ip + ' · ' : '') + '↓ ' + fmtBits(f.wan_in ?? f.inet_bps * .8), p.x + (right ? -10 : 10), (INET_Y + p.y - FWH / 2) / 2 + 40); } }
    for (const nt of topo.networks) { const pn = P['net:' + nt.cidr]; if (!pn) continue;
      for (const fid of nt.fws) { const pf = P['fw:' + fid]; if (!pf) continue; c.strokeStyle = '#3a4656'; c.beginPath(); c.moveTo(pf.x, pf.y + FWH / 2); c.lineTo(pn.x, pn.y - 18); c.stroke(); } }
    // tunnel VPN
    for (const l of topo.links) { const cv = linkCurve(l); if (!cv) continue;
      c.strokeStyle = stCol(l.state); c.globalAlpha = l.state === 'up' ? .55 : .85; c.lineWidth = 2.5; c.setLineDash(l.state === 'up' ? [] : [7, 6]);
      c.beginPath(); c.moveTo(...cv[0]); c.quadraticCurveTo(...cv[1], ...cv[2]); c.stroke(); c.setLineDash([]); c.globalAlpha = 1;
      const m = qpt(cv, .5); const txt = l.name, sub = stLbl(l.state) + (l.state !== 'down' ? ' · ' + fmtBits(l.ab_bps + l.ba_bps) : '');
      c.font = '600 11px system-ui'; const w = Math.max(c.measureText(txt).width, c.measureText(sub).width) + 16;
      c.fillStyle = '#191919'; c.strokeStyle = stCol(l.state); c.lineWidth = 1; c.beginPath(); c.roundRect(m[0] - w / 2, m[1] - 17, w, 34, 6); c.fill(); c.stroke();
      c.fillStyle = '#efefef'; c.textAlign = 'center'; c.fillText(txt, m[0], m[1] - 6); c.font = '11px system-ui'; c.fillStyle = stCol(l.state); c.fillText(sub, m[0], m[1] + 8); }
    // particelle
    if (!still) mspawn(dt);
    for (let i = mparts.length - 1; i >= 0; i--) { const q = mparts[i]; q.t += q.sp * dt;
      if (q.t >= 1) { mparts.splice(i, 1); continue; }
      let x, y; if (q.path === 'line') { x = q.x0 + (q.x1 - q.x0) * q.t; y = q.y0 + (q.y1 - q.y0) * q.t; } else [x, y] = qpt(q.c, q.rev ? 1 - q.t : q.t);
      c.globalAlpha = Math.min(1, q.t * 5, (1 - q.t) * 5) * .95; c.fillStyle = q.c2 || q.c; c.beginPath(); c.arc(x, y, q.r, 0, 7); c.fill(); }
    c.globalAlpha = 1;
    // reti
    for (const nt of topo.networks) { const pn = P['net:' + nt.cidr]; if (!pn) continue;
      const bps = Object.values(nt.traffic).reduce((a, t) => a + t.bps, 0), shared = nt.fws.length > 1;
      const t1 = (nt.names[0] || nt.zone || _('Rete')) + (shared ? '  ⇄ ' + _('condivisa') : ''), t2 = nt.cidr + ' · ' + fmtBits(bps);
      c.font = '600 12px system-ui'; const w1 = c.measureText(t1).width; c.font = '11px system-ui'; const w = Math.max(w1, c.measureText(t2).width, 110) + 24; c.font = '600 12px system-ui';
      c.fillStyle = '#1d232b'; c.strokeStyle = mhover === 'net:' + nt.cidr ? '#efefef' : shared ? '#338ced' : '#474747'; c.lineWidth = shared ? 2 : 1.2;
      c.beginPath(); c.roundRect(pn.x - w / 2, pn.y - 18, w, 40, 8); c.fill(); c.stroke();
      c.fillStyle = '#efefef'; c.textAlign = 'center'; c.fillText(t1, pn.x, pn.y - 4); c.fillStyle = '#9c9c9c'; c.font = '11px system-ui'; c.fillText(t2, pn.x, pn.y + 11); }
    // firewall
    for (const f of topo.firewalls) { const p = P['fw:' + f.id]; if (!p) continue;
      const ok = f.snmp_up || (f.last_log && Date.now() / 1000 - f.last_log < 300), a = f.alerts || {}, sev = a['3'] ? 3 : a['2'] ? 2 : a['1'] ? 1 : 0;
      c.fillStyle = '#202020'; c.strokeStyle = mhover === 'fw:' + f.id ? '#efefef' : ok ? '#474747' : '#dc3c3d'; c.lineWidth = mhover === 'fw:' + f.id ? 2 : 1.5;
      c.beginPath(); c.roundRect(p.x - FWW / 2, p.y - FWH / 2, FWW, FWH, 10); c.fill(); c.stroke();
      c.textAlign = 'center'; c.fillStyle = '#efefef'; c.font = '600 12px system-ui'; c.fillText(f.name.slice(0, 24), p.x, p.y - 20);
      c.font = '11px system-ui'; c.fillStyle = ok ? '#0aac23' : '#dc3c3d'; c.fillText((ok ? '● ' : '✕ ') + (f.demo ? 'demo' : f.host), p.x, p.y - 4);
      c.fillStyle = '#9c9c9c'; c.fillText(`${_(f.hosts === 1 ? '1 host' : '{n} host', { n: f.hosts })} · ${f.has_wan ? _('accesso internet') : _('interno')}`, p.x, p.y + 12);
      if (sev) { c.fillStyle = ['', '#fbb315', '#f18a59', '#dc3c3d'][sev]; c.font = '600 11px system-ui'; const na = (a['3'] || 0) + (a['2'] || 0) + (a['1'] || 0); c.fillText('⚠ ' + _(na === 1 ? '1 allarme' : '{n} allarmi', { n: na }), p.x, p.y + 27); } }
    for (const e of topo.external) { const p = P['ext:' + e.id]; if (!p) continue;
      c.fillStyle = '#202020'; c.strokeStyle = '#474747'; c.beginPath(); c.arc(p.x, p.y, 14, 0, 7); c.fill(); c.stroke();
      c.fillStyle = '#9c9c9c'; c.font = '11px system-ui'; c.textAlign = 'center'; c.fillText(e.name + ' · ' + e.ip, p.x, p.y + 26); }
  }
  function mframe(now) { if (page === 'map' && MW) mapDraw(now, false); requestAnimationFrame(mframe); }
  requestAnimationFrame(mframe);
  function mapHit(x, y) {
    if (!topo) return null;
    for (const f of topo.firewalls) { const p = P['fw:' + f.id]; if (p && Math.abs(x - p.x) < FWW / 2 && Math.abs(y - p.y) < FWH / 2) return 'fw:' + f.id; }
    for (const nt of topo.networks) { const p = P['net:' + nt.cidr]; if (p && Math.abs(x - p.x) < 80 && Math.abs(y - p.y - 2) < 20) return 'net:' + nt.cidr; }
    for (const l of topo.links) { const cv = linkCurve(l); if (!cv) continue; const m = qpt(cv, .5); if (Math.abs(x - m[0]) < 70 && Math.abs(y - m[1]) < 18) return 'link:' + l.id; }
    return null;
  }
  mcv.addEventListener('mousemove', ev => { const r = mcv.getBoundingClientRect(), h = mapHit(ev.clientX - r.left, ev.clientY - r.top); mhover = h;
    mcv.style.cursor = h && h.startsWith('fw:') ? 'pointer' : 'default';
    if (!h) { hideTip(); return; }
    if (h.startsWith('fw:')) { const f = topo.firewalls.find(x => 'fw:' + x.id === h);
      showTip(ev, `<b>${esc(f.name)}</b><br><span class="sub">${esc(f.demo ? _('demo · dati simulati') : f.host)}${f.wan_ip ? ' · WAN ' + esc(f.wan_ip) : ''}</span><br>` +
        (f.has_wan ? `Internet ↓ ${fmtBits(f.wan_in ?? f.inet_bps)} · ↑ ${fmtBits(f.wan_out)}<br>${_('Bloccati da internet (1 min): {n}', { n: f.inet_denied })}<br>` : _('Senza accesso diretto a internet') + '<br>') +
        _(f.hosts === 1 ? '1 host attivo · clic per aprire' : '{n} host attivi · clic per aprire', { n: f.hosts })); }
    else if (h.startsWith('net:')) { const n = topo.networks.find(x => 'net:' + x.cidr === h);
      showTip(ev, `<b>${esc(n.names.join(' / ') || n.cidr)}</b><br><span class="sub">${esc(n.cidr)} · ${_('zona {name}', { name: esc(n.zone) })}</span><br>` +
        Object.entries(n.traffic).map(([fid, t]) => `${esc(fwName(fid))}: ${fmtBits(t.bps)} · ${t.conns} conn.`).join('<br>') +
        (n.fws.length > 1 ? `<br><span class="sub">${_('rete condivisa tra più firewall')}</span>` : '')); }
    else { const l = topo.links.find(x => 'link:' + x.id === h);
      showTip(ev, `<b>${esc(l.name)}</b> <span style="color:${stCol(l.state)}">${stLbl(l.state)}</span><br>${esc(fwName(l.a))} → ${esc(fwName(l.b))}: ${fmtBits(l.ab_bps)}<br>${esc(fwName(l.b))} → ${esc(fwName(l.a))}: ${fmtBits(l.ba_bps)}`); } });
  mcv.addEventListener('mouseleave', () => { mhover = null; hideTip(); });
  mcv.addEventListener('click', ev => { const r = mcv.getBoundingClientRect(), h = mapHit(ev.clientX - r.left, ev.clientY - r.top);
    if (h && h.startsWith('fw:')) { const id = h.slice(3); setFw(id); location.hash = '#/' + id + '/live'; } });
  function mapSide() {
    const L = topo.links, up = L.filter(l => l.state === 'up').length;
    $('mapNote2').textContent = _("{f} firewall · {n} reti · {t} tunnel ({up} attivi) · traffico dell'ultimo minuto", { f: topo.firewalls.length, n: topo.networks.length, t: L.length, up });
    $('mapLinks').innerHTML = L.map(l => `<div class="lk"><div class="t"><b>${esc(l.name)}</b><span style="color:${stCol(l.state)}">${stLbl(l.state)}</span></div>
      <div class="sub">${esc(fwName(l.a))} ⇄ ${esc(l.b.startsWith('ext:') ? l.b.slice(4) : fwName(l.b))} · IPsec</div>
      <div class="sub">→ ${fmtBits(l.ab_bps)} · ← ${fmtBits(l.ba_bps)}</div></div>`).join('') || `<div class="empty">${_('Nessun tunnel VPN tra i firewall del cliente')}</div>`;
    $('mapFws').innerHTML = topo.firewalls.map(f => { const a = f.alerts || {}, n = (a['3'] || 0) + (a['2'] || 0) + (a['1'] || 0);
      return `<div class="lk" data-fw="${esc(f.id)}"><div class="t"><b>${esc(f.name)}</b><span class="${f.snmp_up ? 'st-ok' : 'st-bad'}">${f.snmp_up ? '● ok' : '✕'}</span></div>
      <div class="sub">${f.has_wan ? 'Internet ↓ ' + fmtBits(f.wan_in ?? f.inet_bps) + ' · ' : ''}${_(f.hosts === 1 ? '1 host' : '{n} host', { n: f.hosts })}${n ? ` · <span class="${a['3'] ? 'st-bad' : a['2'] ? 'st-serious' : 'st-warn'}">${_(n === 1 ? '1 allarme' : '{n} allarmi', { n })}</span>` : ''}</div></div>`; }).join('');
    $('mapNets').innerHTML = topo.networks.map(n => `<div class="lk" style="cursor:default"><div class="t"><b>${esc(n.names[0] || n.cidr)}</b><span class="sub">${esc(n.cidr)}</span></div>
      <div class="sub">${n.fws.map(fwName).map(esc).join(' + ')}${n.fws.length > 1 ? ` · <span style="color:var(--down)">${_('condivisa')}</span>` : ''}</div></div>`).join('')
      + (topo.missing_config.length ? `<div class="sub" style="margin-top:8px">${_('Configurazione non ancora letta per: {list} (reti e tunnel compariranno appena disponibile).', { list: topo.missing_config.map(fwName).map(esc).join(', ') })}</div>` : '');
  }
  $('mapFws').addEventListener('click', e => { const d = e.target.closest('[data-fw]'); if (d) { setFw(d.dataset.fw); location.hash = '#/' + d.dataset.fw + '/live'; } });

  // ---------- navigazione: #/<firewall>/<sezione> ----------
  // ---------- filtro per porta / protocollo (Live, Traffico, Attacchi) ----------
  // filtro porta/protocollo: uno solo per tutta la dashboard (resta cambiando firewall e ricaricando la pagina);
  // PF.fws = firewall su cui vale (vuoto = tutti). Sugli altri il filtro c'è ma non si applica.
  const PF = Object.assign({ port: '', proto: '', fws: [], zone: '' }, (() => { try { return JSON.parse(localStorage.getItem('pf')) || {}; } catch { return {}; } })()),
        PF_PAGES = new Set(['live', 'traffic', 'attacks']);
  $('pfPort').value = PF.port;
  function pfQs() { return (PF.port ? '&port=' + encodeURIComponent(PF.port) : '') + (PF.proto ? '&proto=' + PF.proto : '') +
                           ((PF.port || PF.proto) && PF.fws.length ? '&pffws=' + encodeURIComponent(PF.fws.join(',')) : '') +
                           (PF.zone && viewHasZones() ? '&zone=' + encodeURIComponent(PF.zone) : ''); }
  const viewIds = () => SCOPE === 'tenant' ? groupIds() : (FW ? [FW] : []);
  function pfState() {     // aspetto del filtro per la vista corrente
    const on = !!(PF.port || PF.proto || (PF.zone && viewHasZones())), here = !PF.fws.length || viewIds().some(i => PF.fws.includes(i));
    $('pfSel').classList.toggle('act', on && here); $('pfSel').classList.toggle('off', on && !here);
    const names = PF.fws.map(i => (fleet.find(f => f.id === i) || {}).name || i);
    $('pfFwBtn').textContent = (!PF.fws.length ? _('tutti i firewall') : names.length === 1 ? _('solo {name}', { name: names[0] }) : names.length + ' firewall') + ' ▾';
    $('pfFwBtn').classList.toggle('lim', PF.fws.length > 0);
    $('pfFwBtn').title = _('Il filtro vale per: {list}', { list: PF.fws.length ? names.join(', ') : _('tutti i firewall') });
  }
  function pfMenu() {
    const groups = new Map(); for (const f of fleet) { const t = f.tenant || _('Senza tenant'); if (!groups.has(t)) groups.set(t, []); groups.get(t).push(f); }
    const ck = (cls, attr, on, label, n) => `<label class="${cls}"><input type="checkbox" ${attr} ${on ? 'checked' : ''}> ${esc(label)}${n ? `<span class="n">${esc(n)}</span>` : ''}</label>`;
    let h = ck('', 'data-all', !PF.fws.length, _('Tutti i firewall'), '') + '<hr>';
    for (const [t, list] of groups) {
      const all = list.every(f => PF.fws.includes(f.id));
      h += ck('tn', 'data-t="' + esc(t) + '"', all, t, list.length > 1 ? list.length + ' firewall' : '');
      if (list.length > 1) for (const f of list) h += ck('fw', 'data-f="' + esc(f.id) + '"', PF.fws.includes(f.id), f.name, f.site || '');
    }
    $('pfFwMenu').innerHTML = h;
  }
  function pfSave() { try { localStorage.setItem('pf', JSON.stringify(PF)); } catch {} }
  const pfMenuOpen = on => { if (on) pfMenu(); $('pfFwMenu').hidden = !on; $('pfFwBtn').setAttribute('aria-expanded', on); };
  $('pfFwBtn').addEventListener('click', e => { e.stopPropagation(); pfMenuOpen($('pfFwMenu').hidden); });
  $('pfFwMenu').addEventListener('click', e => e.stopPropagation());
  addEventListener('click', () => { if (!$('pfFwMenu').hidden) pfMenuOpen(false); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !$('pfFwMenu').hidden) { pfMenuOpen(false); $('pfFwBtn').focus(); } });
  $('pfFwMenu').addEventListener('change', e => {
    const c = e.target, set = new Set(PF.fws);
    if (c.dataset.all !== undefined) set.clear();
    else if (c.dataset.t !== undefined) for (const f of fleet) { if ((f.tenant || _('Senza tenant')) === c.dataset.t) c.checked ? set.add(f.id) : set.delete(f.id); }
    else c.checked ? set.add(c.dataset.f) : set.delete(c.dataset.f);
    if (set.size === fleet.length) set.clear();           // tutti spuntati = tutti
    PF.fws = fleet.map(f => f.id).filter(i => set.has(i)); pfMenu(); applyPF();
  });
  window.pfBad = msg => { $('pfPort').classList.add('bad'); $('pfPort').title = msg; };
  async function pfFetch(url) {
    let r; try { r = await fetch(url); } catch { return null; }
    if (r.status === 400) { window.pfBad(await r.text()); return null; }
    try { return await r.json(); } catch { return null; }
  }
  function applyPF() {
    $('pfPort').classList.remove('bad'); $('pfPort').title = _('Porta di destinazione: numeri, intervalli (8000-8100) o nomi (ssh, rdp, dns, https…), separati da virgola');
    pfSave(); pfState();
    for (const b of $('pfProto').children) b.classList.toggle('on', b.dataset.v === PF.proto);
    window.liveSetFilter && window.liveSetFilter(pfQs());
    if (page === 'traffic') loadSecurity(); if (page === 'attacks') loadAttacks();
  }
  let pft; $('pfPort').addEventListener('input', () => { clearTimeout(pft); pft = setTimeout(() => {
    const v = $('pfPort').value.trim().replace(/\s*([,;-])\s*/g, '$1');
    if (v && !v.split(/[\s,;]+/).filter(Boolean).every(t => /^(\d{1,5}(-\d{1,5})?|[a-z][\w ]*)$/i.test(t))) { window.pfBad(_('formato non valido')); return; }
    if (v !== PF.port) { PF.port = v; applyPF(); } else $('pfPort').classList.remove('bad'); }, 500); });
  $('pfProto').addEventListener('click', e => { const b = e.target.closest('button[data-v]'); if (b) { PF.proto = b.dataset.v; applyPF(); } });
  $('pfClear').addEventListener('click', () => { PF.port = PF.proto = PF.zone = ''; $('pfPort').value = ''; zoneOptions(); applyPF(); });

  // ---------- zone (firewallo): LAN / DMZ / VPN / WAN, traffico tra zone, peer WireGuard ----------
  const ZLBL = { lan: 'LAN', dmz: 'DMZ', vpns: 'VPN', wan: 'Internet / WAN', fw: 'Firewall', altro: _('Altro'), '?': _('sconosciuta') };
  const viewHasZones = () => viewIds().some(i => (fleet.find(f => f.id === i) || {}).type === 'firewallo');
  let znData = null, wgQ = '', rlData = null, rlAt = 0;
  const rlSel = {};          // firewall -> catena aperta nella scheda delle regole
  const rlOpen = new Set();  // sezioni <details> aperte (la pagina si ridisegna ogni 5 s: restano aperte)
  async function loadZones() {
    let d; try { d = await (await fetch(q('/api/zones'))).json(); } catch { return; }
    znData = d; zoneOptions(); if (page === 'zones') { renderZones(); if (Date.now() - rlAt > 30000) loadRules(); }
  }
  async function loadRules() {
    rlAt = Date.now();
    let d; try { d = await (await fetch(q('/api/rules'))).json(); } catch { return; }
    rlData = Object.fromEntries(d.firewalls.map(f => [f.id, f]));
    for (const f of d.firewalls) if (f.has_rules && !(f.id in rlSel)) {      // si apre da sola la prima catena con un avviso
      const w = Object.values(f.zones).find(z => z.warn.length); if (w) rlSel[f.id] = w.chain; }
    if (page === 'zones') renderZones();
  }
  // ---- regole di una catena: cosa permette, contatori, come finisce il resto, blocchi delle ultime 24 ore spiegati
  function rulesCard(f, R) {
    if (!R) return '';
    if (!R.has_rules) return `<div class="card c12"><h3>${_('Regole')}</h3><div class="sub">${_('Regole non ancora ricevute: sul firewall serve la versione aggiornata dello script <code>blueview-zones</code> (vedi docs/INSTALL-firewallo.md).')}</div></div>`;
    const warns = Object.values(R.zones).flatMap(z => z.warn.map(w => ({ c: z.chain, w })));
    let h = warns.length ? `<div class="card c12 rwarn">${warns.map(x => `<div data-rchain="${esc(x.c)}">⚠ <b>${esc(x.c)}</b>: ${esc(x.w)}</div>`).join('')}</div>` : '';
    const c = rlSel[f.id], z = c && R.zones[c];
    if (!z) return h + `<div class="card c12"><h3>${_('Regole')} <span class="sub">${_('{n} regole nft caricate · clic su una catena della tabella per vederne le regole', { n: R.total_rules })}</span></h3>${natHtml(R)}${commonHtml(R)}</div>`;
    const max = Math.max(1, ...z.rules.map(r => r.hits24 || 0));
    const fmtP = v => v == null ? '<span class="sub">–</span>' : fmtN(v);
    const rows = z.rules.map(r => { const off = r.packets === 0, act = r.action === 'accept' ? 'st-ok' : ['drop', 'reject'].includes(r.action) ? 'st-bad' : '';
      return `<tr class="${off ? 'unused' : ''}" title="${esc(r.text)}"><td>${r.pos}</td><td style="text-align:left"><b>${esc(r.what)}</b>${r.cond.length ? `<div class="sub">${esc(r.cond.join(' · '))}</div>` : ''}</td>
        <td style="text-align:left" class="${act}">${esc(r.label)}${r.log ? ` <span class="sub">· ${_('nei log')}</span>` : ''}</td>
        <td><div class="rbar"><span style="width:${Math.round(100 * (r.hits24 || 0) / max)}%"></span></div>${fmtP(r.hits24)}</td>
        <td>${off ? `<span class="sub">${_('mai usata')}</span>` : fmtP(r.packets)}</td></tr>`; }).join('')
      || `<tr><td colspan="5" class="empty">${_('Nessuna regola: in {chain} non è permesso niente', { chain: esc(c) })}</td></tr>`;
    const blk = z.blocks.length ? `<h3 style="margin-top:14px">${_('Bloccati nelle ultime 24 ore')} <span class="sub">${_('{n} in tutto · i più frequenti', { n: fmtN(z.blocked24) })}</span></h3>
      <table class="tbl"><thead><tr><th style="text-align:left">${_('Cosa')}</th><th>${_('Volte')}</th><th style="text-align:left">${_('Perché')}</th></tr></thead><tbody>` +
      z.blocks.map(b => `<tr><td style="text-align:left">${esc(b.proto)}${b.port ? ' ' + esc(b.port) : ''}${b.name ? ` <span class="sub">${esc(b.name)}</span>` : ''}</td><td>${fmtN(b.n)}</td>
        <td style="text-align:left;white-space:normal">${esc(b.why)}${b.hint ? `<div class="st-warn">⚠ ${esc(b.hint)}</div>` : ''}</td></tr>`).join('') + '</tbody></table>'
      : `<div class="sub" style="margin-top:10px">${_('Nessun blocco in {chain} nelle ultime 24 ore.', { chain: esc(c) })}</div>`;
    return h + `<div class="card c12"><h3><span>${_('Regole di <b>{chain}</b>', { chain: esc(c) })} <span class="sub">${esc(ZLBL[z.src] || z.src)} → ${esc(ZLBL[z.dst] || z.dst)}</span></span>
        <span><button class="mini" data-rlive="${esc(c)}">${_('Vedi nel Live')} →</button> <button class="mini" data-rclose="1">✕</button></span></h3>
      <div class="sub" style="margin-bottom:8px">${z.from.length ? _('entra da <b>{list}</b>', { list: esc(z.from.join(', ')) }) : _('parte dal firewall stesso')} → ${z.to.length ? _('esce da <b>{list}</b>', { list: esc(z.to.join(', ')) }) : _('arriva al firewall stesso')}
        · ${_('{n} pacchetti entrati', { n: fmtN(z.entered) })}${z.unused ? ' · ' + _(z.unused === 1 ? '{n} regola mai usata' : '{n} regole mai usate', { n: z.unused }) : ''} · ${_("contatori dall'ultimo caricamento delle regole")}</div>
      <div class="scroll" style="max-height:420px"><table class="tbl rtbl"><thead><tr><th>#</th><th style="text-align:left">${_('Cosa')}</th><th style="text-align:left">${_('Azione')}</th><th>${_('Ultime 24 h')}</th><th>${_('Totale')}</th></tr></thead><tbody>${rows}</tbody></table></div>
      <div class="rend">${esc(z.ends)}</div>${blk}${natHtml(R)}${commonHtml(R)}</div>`;
  }
  function commonHtml(R) {
    if (!R.common.length) return '';
    return `<details data-det="common" ${rlOpen.has('common') ? 'open' : ''} style="margin-top:12px"><summary class="sub">${_('Prima di ogni catena di zona il firewall applica:')} ${R.common.map(c => `<b>${esc(c.chain)}</b> (${c.rules.length})`).join(', ')}</summary>` +
      R.common.map(c => `<div style="margin:8px 0 2px"><b>${esc(c.chain)}</b></div>` + c.rules.slice(0, 40).map(r =>
        `<div class="sub">· ${esc(r.what)}${r.cond.length ? ' — ' + esc(r.cond.join(' · ')) : ''} → ${esc(r.label)}${r.packets ? ` <span>(${fmtN(r.packets)})</span>` : ''}</div>`).join('') +
        (c.rules.length > 40 ? `<div class="sub">… ${_('altre {n}', { n: c.rules.length - 40 })}</div>` : '')).join('') + '</details>';
  }
  function natHtml(R) {
    if (!R.nat.length) return '';
    return `<details data-det="nat" ${rlOpen.has('nat') ? 'open' : ''} style="margin-top:12px"><summary class="sub">NAT: ${_(R.nat.length === 1 ? '{n} regola (mascheramento e inoltri)' : '{n} regole (mascheramento e inoltri)', { n: R.nat.length })}</summary>` +
      R.nat.map(n => `<div class="sub">· ${esc(n.chain)}: ${esc(n.what)}${n.cond.length ? ' — ' + esc(n.cond.join(' · ')) : ''} → <b>${esc(n.label)}</b>${n.packets ? ` (${fmtN(n.packets)})` : n.packets === 0 ? ` <i>${_('mai usata')}</i>` : ''}</div>`).join('') + '</details>';
  }
  function zoneOptions() {
    const sel = $('liveZone'), d = znData; sel.hidden = !viewHasZones();
    if (!d) return;
    const opts = new Map();
    for (const f of d.firewalls) for (const z of f.zones) {
      if (!opts.has(z.zone)) opts.set(z.zone, new Set());
      for (const i of z.ifaces) opts.get(z.zone).add(i.device);
    }
    if (PF.zone && !opts.has(PF.zone.split('/')[0])) opts.set(PF.zone.split('/')[0], new Set());
    let h = `<option value="">${_('Tutte le zone')}</option>`;
    const chains = new Set(); for (const f of d.firewalls) for (const m of f.matrix) if (!m.chain.includes('?')) chains.add(m.chain);
    if (PF.zone && /^[a-z]+2[a-z]+$/.test(PF.zone)) chains.add(PF.zone);
    if (chains.size) h += `<optgroup label="${_('Catene (da zona → a zona)')}">` + [...chains].sort().map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('') + '</optgroup>';
    h += `<optgroup label="${_('Zone e interfacce')}">`;
    for (const [z, devs] of opts) {
      h += `<option value="${esc(z)}">${esc(ZLBL[z] || z)} (${_('tutta la zona')})</option>`;
      for (const dv of [...devs].sort()) h += `<option value="${esc(z + '/' + dv)}">  ${esc(ZLBL[z] || z)} · ${esc(dv)}</option>`;
    }
    h += '</optgroup>';
    sel.innerHTML = h; sel.value = PF.zone; if (sel.value !== PF.zone) sel.value = '';
    sel.classList.toggle('act', !!PF.zone);
  }
  function setZone(z) { PF.zone = z; zoneOptions(); applyPF(); }
  $('liveZone').addEventListener('change', e => setZone(e.target.value));
  function renderZones() {
    const d = znData; if (!d) return;
    $('znNote').textContent = _("traffico degli ultimi {n} secondi · clic su un'interfaccia per vederla nel Live", { n: d.window });
    const ageS = t => { if (!t) return _('mai'); const s = Date.now() / 1000 - t; return s < 90 ? _('{n} s fa', { n: Math.round(s) }) : s < 5400 ? _('{n} min fa', { n: Math.round(s / 60) }) : s < 172800 ? _('{n} h fa', { n: Math.round(s / 3600) }) : _('{n} giorni fa', { n: Math.round(s / 86400) }); };
    const multi = d.firewalls.length > 1;
    const scr = [...document.querySelectorAll('#znBody .scroll')].map(x => x.scrollTop);     // posizione delle tabelle, da ritrovare
    $('znBody').innerHTML = d.firewalls.map(f => {
      if (f.type !== 'firewallo') return multi ? `<div class="zfw"><b>${esc(f.name)}</b> <span class="sub">${_('zone disponibili solo per i firewallo')}</span></div>` : `<div class="empty" style="padding:20px">${_('Le zone sono disponibili solo per i firewall firewallo.')}</div>`;
      if (!f.has_map) return `<div class="zfw"><b>${esc(f.name)}</b></div><section class="grid"><div class="card c12"><div class="sub">${_('Mappa delle zone non ancora ricevuta: sul firewall serve lo script <code>blueview-zones</code> (vedi docs/INSTALL-firewallo.md).')}</div></div></section>`;
      const zc = f.zones.filter(z => z.zone !== 'fw').map(z => `<div class="card c3 zcard"><h3>${esc(ZLBL[z.zone] || z.label)} <span class="sub">${_(z.ifaces.length === 1 ? '{n} interfaccia' : '{n} interfacce', { n: z.ifaces.length })}</span></h3>` +
        z.ifaces.map(i => `<div class="if" data-zone="${esc(z.zone + '/' + i.device)}"><div><b>${esc(i.device)}</b><div class="sub">${esc(i.nets.join(', ') || _('nessun indirizzo'))}</div></div>
          <div class="r">${fmtBits(i.bps)}<div class="sub">${_(i.hosts === 1 ? '1 host' : '{n} host', { n: i.hosts })} · ${i.conns} conn.${i.denied ? ` · <span class="st-bad">${i.denied} ✕</span>` : ''}</div></div></div>`).join('') + '</div>').join('');
      const ZS = ['lan', 'dmz', 'vpns', 'wan', 'fw'], byC = Object.fromEntries(f.matrix.map(m => [m.chain, m]));
      const R = rlData && rlData[f.id], RZ = (R && R.zones) || {};
      const extra = f.matrix.filter(m => !ZS.includes(m.src) || !ZS.includes(m.dst));
      const grid = `<table class="zmx"><thead><tr><th class="rh">${_('da ↓ · verso →')}</th>${ZS.map(z => `<th>${esc(ZLBL[z])}</th>`).join('')}</tr></thead><tbody>` +
        ZS.map(a => `<tr><th class="rh">${esc(ZLBL[a])}</th>` + ZS.map(b => { const c = a + '2' + b, m = byC[c];
          const rz = RZ[c], nr = rz ? rz.rules.filter(r => r.action === 'accept').length : null;
          return `<td data-rchain="${c}" data-rfw="${esc(f.id)}" class="${m ? '' : 'idle'}${rlSel[f.id] === c ? ' sel' : ''}" title="${_('Catena {chain}: clic per vederne le regole', { chain: c })}"><div class="c">${c}${rz && rz.warn.length ? ' <span class="st-warn">⚠</span>' : ''}</div>` +
            (m ? `<b>${fmtBits(m.bps)}</b><div class="c">${m.conns} conn.${m.denied ? ` · <span class="st-bad">${m.denied} ✕</span>` : ''}</div>` : '<div class="c">–</div>') +
            (nr != null ? `<div class="c rk">${nr ? _(nr === 1 ? '{n} permesso' : '{n} permessi', { n: nr }) : _('nulla permesso')}</div>` : '') + '</td>'; }).join('') + '</tr>').join('') + '</tbody></table>' +
        (extra.length ? `<div class="sub" style="margin-top:6px">${_('Fuori dalle zone note:')} ${extra.map(m => `${esc(m.chain)} ${fmtBits(m.bps)}`).join(' · ')}</div>` : '');
      const mx = grid;
      const w = f.wg, ql = wgQ.toLowerCase();
      const peers = w.peers.filter(p => !ql || [p.peer, p.allowed_ips, p.endpoint, p.device].some(x => (x || '').toLowerCase().includes(ql)))
        .sort((a, b) => (a.online - b.online) || ((b.handshake || 0) - (a.handshake || 0)));
      const wg = w.total ? `<div class="card c12"><h3>WireGuard <span class="sub"><span class="st-ok">${_('{n} collegati', { n: w.online })}</span> · <span class="${w.total - w.online ? 'st-warn' : ''}">${_('{n} non collegati', { n: w.total - w.online })}</span> · ${w.total} peer</span></h3>
        <input class="wgq" type="search" placeholder="${_('cerca peer, IP, endpoint…')}" value="${esc(wgQ)}" style="margin-bottom:8px;width:280px">
        <div class="scroll" style="max-height:420px"><table class="tbl"><thead><tr><th style="text-align:left">${_('Stato')}</th><th style="text-align:left">Peer</th><th style="text-align:left">${_('Interfaccia')}</th><th style="text-align:left">${_('IP consentiti')}</th><th style="text-align:left">Endpoint</th><th>${_('Ultimo handshake')}</th><th>↓</th><th>↑</th></tr></thead><tbody>` +
        peers.slice(0, 300).map(p => `<tr><td style="text-align:left" class="${p.online ? 'st-ok' : 'st-warn'}">${p.online ? '● ' + _('collegato') : '○ ' + _('non collegato')}</td><td style="text-align:left"><code>${esc(p.peer)}…</code></td>
          <td style="text-align:left">${esc(p.device)}</td><td style="text-align:left">${esc(p.allowed_ips)}</td><td style="text-align:left">${esc(p.endpoint === '(none)' ? '–' : p.endpoint)}</td>
          <td>${ageS(p.handshake)}</td><td>${fmtBits(p.tx_bps)}</td><td>${fmtBits(p.rx_bps)}</td></tr>`).join('') +
        `</tbody></table>${peers.length > 300 ? `<div class="sub">${_('mostrati 300 di {n}: usa la ricerca', { n: peers.length })}</div>` : ''}</div></div>` : '';
      return (multi ? `<div class="zfw"><b>${esc(f.name)}</b> <span class="sub">${esc(f.site || '')}</span></div>` : '') +
        `<section class="grid" data-fwid="${esc(f.id)}"><div class="card c12"><h3>${_('Catene di firewallo')} <span class="sub">${_("traffico dell'ultimo minuto da zona a zona e regole · clic su una catena per vederne le regole")}</span></h3>${mx}</div>${rulesCard(f, R)}${zc}${wg}</section>`;
    }).join('');
    document.querySelectorAll('#znBody .scroll').forEach((x, i) => { if (scr[i]) x.scrollTop = scr[i]; });
  }
  $('znBody').addEventListener('click', e => {
    const fid = (e.target.closest('[data-fwid]') || {}).dataset?.fwid;
    const lv = e.target.closest('[data-rlive]'); if (lv) { setZone(lv.dataset.rlive); go('live'); return; }
    if (e.target.closest('[data-rclose]')) { rlSel[fid] = null; renderZones(); return; }
    const rc = e.target.closest('[data-rchain]'); if (rc) { rlSel[fid] = rlSel[fid] === rc.dataset.rchain && rc.tagName === 'TD' ? null : rc.dataset.rchain; renderZones(); return; }
    const r = e.target.closest('[data-zone]'); if (r) { setZone(r.dataset.zone); go('live'); } });
  $('znBody').addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.det; if (k) e.target.open ? rlOpen.add(k) : rlOpen.delete(k); }, true);
  $('znBody').addEventListener('input', e => { if (e.target.classList.contains('wgq')) { wgQ = e.target.value; const pos = e.target.selectionStart; renderZones();
    const n = document.querySelector('#znBody .wgq'); if (n) { n.focus(); n.setSelectionRange(pos, pos); } } });

  const PAGES = ['overview', 'map', 'globe', 'live', 'services', 'zones', 'alerts', 'devices', 'traffic', 'attacks', 'status', 'config', 'manage'];
  const RANGE_PAGES = new Set(['alerts', 'devices', 'traffic', 'attacks', 'status', 'globe', 'services']);
  const LOADERS = { overview: [loadFleet], map: [loadMap], live: [loadZones], zones: [loadZones], alerts: [loadAlerts], devices: [loadDevices, loadAlerts], traffic: [loadSecurity, loadZones],
                    attacks: [loadAttacks, loadZones], status: [loadStatus, loadHistory], config: [loadConfig], globe: [loadGlobe, loadGlobePeriod],
                    services: [loadServices], manage: [() => window.loadManage && window.loadManage()] };
  function setFw(fw) {
    if (!fw || fw === FW) return;
    FW = fw; const f = fleet.find(x => x.id === fw) || {};
    window.FWINFO = { name: f.name, host: f.demo ? _('demo · simulato') : f.host, demo: f.demo };
    $('demoTag').hidden = !f.demo;
    devSel = null; $('devCard').hidden = true; devices = []; alData = null;
    for (const id of ['tbl', 'devTbl', 'alTbl', 'evTbl', 'attTbl', 'chkList', 'cfgRules', 'netMap']) $(id).innerHTML = '';
    document.title = (f.name || 'Firewall') + ' – BlueView';
    window.liveSetFw && window.liveSetFw(fw);
    loadStatus(); loadAlerts(); loadConfig();
  }
  function go(p) {
    if (p === 'manage') { location.hash = '#/gestione'; return; }
    if (SCOPE === 'tenant') location.hash = (SITE == null ? '#/t/' + encodeURIComponent(TENANT) : '#/s/' + encodeURIComponent(TENANT) + '/' + encodeURIComponent(SITE)) + '/' + p;
    else location.hash = '#/' + (p === 'overview' ? 'panoramica' : p === 'manage' ? 'gestione' : FW + '/' + p);
  }
  function setScope(sc, tenant, site = null) {
    const changed = sc !== SCOPE || tenant !== TENANT || site !== SITE;
    SCOPE = sc; TENANT = tenant; SITE = site; document.body.classList.toggle('tenant', sc === 'tenant');
    if (changed) { devSel = null; $('devCard').hidden = true; devices = []; alData = null; for (const id of ['devTbl', 'alTbl', 'netMap']) $(id).innerHTML = ''; }
    $('demoTag').hidden = sc === 'tenant' ? !fleet.some(f => groupIds().includes(f.id) && f.demo) : !(fleet.find(f => f.id === FW) || {}).demo;
    if (sc === 'tenant') {
      document.title = (site == null ? tenant : _('Sede {name}', { name: site }) + ' · ' + tenant) + ' – dashboard';
      const ids = groupIds(), sites = new Map(); for (const f of fleet) if (ids.includes(f.id)) sites.set(f.site, (sites.get(f.site) || 0) + 1);
      window.liveSetFw && window.liveSetFw(ids); window.liveMergeAvail && window.liveMergeAvail([...sites.values()].some(n => n > 1));
      if (changed) { topo = null; mparts.length = 0; }
    } else { window.liveSetFw && FW && window.liveSetFw(FW); window.liveMergeAvail && window.liveMergeAvail(false); }
    renderFwSel();
  }
  function route() {
    const parts = location.hash.replace(/^#\/?/, '').split('/');
    let p = 'overview';
    if ((parts[0] === 't' && parts[1]) || (parts[0] === 's' && parts[2])) {
      const t = decodeURIComponent(parts[1]), si = parts[0] === 's' ? decodeURIComponent(parts[2]) : null, pg = parts[parts[0] === 's' ? 3 : 2];
      setScope('tenant', t, si); p = ['overview', 'map', 'live', 'zones', 'alerts', 'devices', 'globe'].includes(pg) ? pg : 'live';
      if (changedTenant !== t + '|' + si) { changedTenant = t + '|' + si; loadAlerts(); }
    } else if (parts[0] === 'gestione') { setScope('fw', null); changedTenant = null; p = 'manage';
    } else if (parts[0] && parts[0] !== 'panoramica') {
      if (fleet.some(f => f.id === parts[0])) setFw(parts[0]);
      setScope('fw', null); p = PAGES.includes(parts[1]) && parts[1] !== 'map' ? parts[1] : 'live'; changedTenant = null;
      const ff = fleet.find(f => f.id === FW) || {}, fc = ff.caps || {};      // firewall senza SNMP/API (es. firewallo): niente Stato/Configurazione
      if ((p === 'status' && fc.installed !== undefined && !fc.metrics) || (p === 'config' && (fc.api === false || ff.api === false)) || (p === 'services' && !fc.servicemap)) p = 'live';
    } else { setScope('fw', null); changedTenant = null; }
    page = p;
    for (const el of document.querySelectorAll('.page')) el.classList.toggle('on', el.dataset.page === p);
    for (const a of document.querySelectorAll('#nav a[data-p]')) a.classList.toggle('on', a.dataset.p === p);
    { const ff = SCOPE === 'fw' ? (fleet.find(f => f.id === FW) || {}) : {}, fc = ff.caps || {};
      for (const a of document.querySelectorAll('#nav a[data-p="status"], #nav a[data-p="config"]')) a.style.display = (a.dataset.p === 'status' ? fc.installed !== undefined && !fc.metrics : fc.api === false || ff.api === false) ? 'none' : '';
      document.querySelector('#nav a[data-p="zones"]').style.display = viewHasZones() ? '' : 'none';
      document.querySelector('#nav a[data-p="services"]').style.display = SCOPE === 'fw' && fc.servicemap ? '' : 'none';
      $('liveZone').hidden = !viewHasZones(); window.liveSetFilter && window.liveSetFilter(pfQs()); }
    $('kpis').hidden = p === 'overview' || p === 'manage' || SCOPE === 'tenant'; $('fwBtn').style.opacity = (p === 'overview' || p === 'manage') && SCOPE === 'fw' ? .6 : 1;
    $('rangeSel').hidden = !RANGE_PAGES.has(p); $('pfSel').hidden = !(PF_PAGES.has(p) && (p === 'live' || SCOPE === 'fw')); pfState();
    if (p === 'live') window.liveResize && window.liveResize();
    if (p === 'map') mapResize();
    for (const fn of LOADERS[p]) fn();
    loadHunt(); rpShowBar();
    scrollTo(0, 0);
  }
  $('nav').addEventListener('click', e => { const a = e.target.closest('a[data-p]'); if (!a) return; e.preventDefault(); go(a.dataset.p); });
  document.querySelector('[data-go="alerts"]').addEventListener('click', e => { e.preventDefault(); go('alerts'); });
  addEventListener('hashchange', route);

  $('rangeSel').addEventListener('click', e => { const b = e.target.closest('button[data-r]'); if (!b) return;
    range = b.dataset.r; for (const x of $('rangeSel').children) x.classList.toggle('on', x === b); for (const fn of LOADERS[page]) fn(); });
  let rt; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { if (page === 'status') loadHistory(); if (page === 'traffic') loadSecurity(); if (page === 'attacks') loadAttacks(); }, 250); });

  // aggiornamenti periodici: intestazione sempre, il resto solo per la pagina aperta
  let changedTenant = null;
  const every = (ms, pages, fn, fwOnly) => setInterval(() => { if (FW && (!pages || pages.includes(page)) && !(fwOnly && SCOPE === 'tenant')) fn(); }, ms);
  every(10000, null, loadStatus, true); every(15000, null, loadAlerts); every(15000, null, loadHunt); every(60000, null, loadConfig, true);
  every(2000, ['map'], loadMap); every(2000, ['globe'], pollGlobe); every(60000, ['globe'], loadGlobePeriod);
  every(10000, ['overview'], loadFleet); every(30000, ['devices'], loadDevices); every(30000, ['status'], loadHistory);
  every(30000, ['traffic'], loadSecurity); every(5000, ['zones'], loadZones); every(30000, ['zones'], loadRules); every(30000, ['attacks'], loadAttacks); every(15000, ['services'], loadServices, true);

  (async () => {
    await loadFleet();
    PF.fws = PF.fws.filter(i => fleet.some(f => f.id === i));      // firewall tolti da firewalls.json
    for (const b of $('pfProto').children) b.classList.toggle('on', b.dataset.v === PF.proto);
    window.liveSetFilter && window.liveSetFilter(pfQs());            // prima della prima connessione del live
    const first = location.hash.replace(/^#\/?/, '').split('/')[0];
    setFw(fleet.some(f => f.id === first) ? first : ((fleet.find(f => !f.demo) || fleet[0] || {}).id));
    if (!location.hash) location.hash = fleet.length > 1 ? '#/panoramica' : '#/' + FW + '/live';
    route();
    const tvq = new URLSearchParams(location.search);
    if (tvq.get('tv')) tvStart(tvq.get('tv'), tvq.get('sec'));
    else if (tvq.get('replay')) {        // ?replay=2026-12-10T03:00 (ora locale) o secondi epoch: apre il replay da quell'istante
      const r = tvq.get('replay'), t = /^\d+(\.\d+)?$/.test(r) ? +r : new Date(r).getTime() / 1000;
      if (t) rpSet(true, Math.max(Date.now() / 1000 - 30 * 86400, Math.min(Date.now() / 1000 - 60, t)));
    }
  })();
})();
