// BlueView: pagina Gestione (solo admin). Struttura clienti -> sedi -> firewall, firewall in attesa (log da mittenti
// non configurati) e procedura "Aggiungi firewall": dove, cosa, collegamento con prova, istruzioni, semafori dopo il salvataggio.
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ago = t => { if (!t) return '–'; const s = Date.now() / 1000 - t;
    return s < 90 ? _('adesso') : s < 3600 ? _('{n} min fa', { n: Math.round(s / 60) }) : s < 86400 ? _('{n} h fa', { n: Math.round(s / 3600) })
      : new Date(t * 1000).toLocaleDateString(LOC, { day: '2-digit', month: '2-digit', year: '2-digit' }); };
  const NEW = '__nuovo__';
  let M = null, checkTimer = null, prefill = null, editing = null;

  async function loadManage() {
    try { M = await (await fetch('/api/manage')).json(); } catch { return; }
    if (M.error || !M.types) return;
    $('mgNote').textContent = M.writable ? '' : _('firewalls.json non è scrivibile da BlueView: si può solo guardare (vedi la guida, permessi del file).');
    $('mgAdd').disabled = !M.writable;
    const w = $('mgWait'); w.hidden = !M.unknown.length;
    w.innerHTML = `<h3>${_('Firewall in attesa')}</h3><div class="sub" style="margin-bottom:8px">${_('Arrivano log da questi indirizzi, ma non sono agganciati a nessun firewall: i loro dati non si vedono.')}</div>` +
      M.unknown.map((x, i) => `<div class="mg-row"><div><b>${esc(x.sender)}</b> <span class="sub">${esc([typeLabel(x.vendor), x.name, x.model, x.serial && _('seriale {s}', { s: x.serial })].filter(Boolean).join(' · '))}</span>
        <div class="sub">${_('ultimo log {ago}', { ago: ago(x.last) })}${x.n ? ' · ' + _(x.n === 1 ? '1 log' : '{n} log', { n: x.n }) : ''}</div></div>
        <button class="prim" data-hook="${i}"${M.writable ? '' : ' disabled'}>${_('Aggancia')}</button></div>`).join('');
    $('mgTree').innerHTML = M.tree.length ? M.tree.map(t => `<div class="mg-tenant"><h4>${esc(t.tenant || _('(senza cliente)'))}
        ${t.tenant ? `<button class="mini" data-rentenant="${esc(t.tenant)}"${M.writable ? '' : ' disabled'}>${_('Rinomina')}</button>` : ''}</h4>` +
      t.sites.map(s => `<div class="mg-site"><div class="mg-sname">${esc(s.site)}${s.city ? ` <span class="sub">· ${esc(s.city)}</span>` : ''}
          <button class="mini" data-rensite="${esc(t.tenant)}|${esc(s.site)}"${M.writable ? '' : ' disabled'}>${_('Modifica sede')}</button>
          <button class="mini" data-addsite="${esc(t.tenant)}|${esc(s.site)}"${M.writable ? '' : ' disabled'}>+ ${_('firewall in questa sede')}</button></div>` +
        s.fws.map(f => `<div class="mg-fw"><a href="#/${esc(f.id)}/live">${esc(f.name)}</a><span class="sub">${esc(typeLabel(f.type))}${f.host ? ' · ' + esc(f.host) : ''}${f.demo ? ' · ' + _('demo · simulato') : ''}</span>
          <span class="mg-acts"><button class="mini" data-edit="${esc(f.id)}"${M.writable ? '' : ' disabled'}>${_('Modifica')}</button><button class="mini bad" data-del="${esc(f.id)}|${esc(f.name)}"${M.writable ? '' : ' disabled'}>${_('Elimina')}</button></span></div>`).join('') + '</div>').join('') + '</div>').join('')
      : `<div class="sub">${_('Nessun firewall: aggiungi il primo.')}</div>`;
    $('mgPairs').innerHTML = `<div class="sub" style="margin-bottom:8px">${_("Applicazioni che mostrano un firewall di BlueView dentro le loro pagine. Si collegano da loro (pulsante Collega), con il tuo consenso.")}</div>` +
      (M.pairs.length || M.manual.length ? M.pairs.map((x, i) => `<div class="mg-row"><div><b>${esc(x.app)}</b> <span class="sub">${esc(x.origin)}</span>
          <div class="sub">${_('firewall {fw}', { fw: esc(x.fw_name) })} · ${_('collegata {ago}', { ago: ago(x.created) })}${x.by ? ' · ' + esc(x.by) : ''}</div></div>
          <button class="bad" data-unpair="${i}">${_('Scollega {app}', { app: esc(x.app) })}</button></div>`).join('') : `<div class="sub">${_('Nessuna applicazione collegata.')}</div>`) +
      M.manual.map((x, i) => `<div class="mg-row"><div><b>${_('Cornice di {fw}', { fw: esc(x.fw_name) })}</b> <span class="sub">${_('collegata a mano: chiave {env} nel file .env', { env: esc(x.env) })}${x.active ? '' : ' · ' + _('chiave mancante o troppo corta')}</span>
          <div class="sub">${_('vale per gli indirizzi in BLUEVIEW_FRAME_ORIGINS: {list}', { list: esc(M.env_origins.join(', ') || '–') })}</div></div>
          <button class="bad" data-unembed="${i}"${M.writable ? '' : ' disabled'}>${_('Scollega la cornice')}</button></div>`).join('');
    if (prefill) { const p = prefill; prefill = null; openAdd(p); }
  }
  const typeLabel = t => ((M && M.types.find(x => x.type === t)) || {}).label || t || '';

  $('mgWait').addEventListener('click', e => { const b = e.target.closest('[data-hook]'); if (!b) return; const x = M.unknown[+b.dataset.hook];
    openAdd({ sender: x.sender, serial: x.serial, name: x.name, type: M.types.some(t => t.type === x.vendor) ? x.vendor : '' }); });
  const cut = s => { const i = s.indexOf('|'); return [s.slice(0, i), s.slice(i + 1)]; };
  $('mgTree').addEventListener('click', async e => {
    const b = e.target.closest('button'); if (!b) return; const d = b.dataset;
    if (d.addsite) { const [tenant, site] = cut(d.addsite); openAdd({ tenant, site }); }
    else if (d.edit) { let f; try { f = await (await fetch('/api/manage/fw?fw=' + encodeURIComponent(d.edit))).json(); } catch { return; } if (f.id) openAdd({ ...f, edit: f.id }); }
    else if (d.del) { const [id, name] = cut(d.del);
      if (!confirm(_('Togliere {name} da BlueView? Non si vedrà più; se i suoi log continuano ad arrivare, compare tra i Firewall in attesa. I dati già raccolti restano finché scadono. Le sue applicazioni collegate vengono scollegate.', { name }))) return;
      const r = await (await fetch('/api/manage/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) })).json().catch(() => ({}));
      if (!r.ok) alert(Object.values(r.errors || {})[0] || _('Operazione non riuscita.')); loadManage(); }
    else if (d.rentenant) openRename({ tenant: d.rentenant });
    else if (d.rensite) { const [tenant, site] = cut(d.rensite); openRename({ tenant, site }); }
  });
  $('mgAdd').onclick = () => openAdd({});
  $('mgPairs').addEventListener('click', async e => { const b = e.target.closest('[data-unpair]'); if (!b) return; const x = M.pairs[+b.dataset.unpair];
    if (!confirm(_('Scollegare {app} ({origin}) dal firewall {fw}? Non potrà più mostrarlo finché non lo ricolleghi.', { app: x.app, origin: x.origin, fw: x.fw_name }))) return;
    await fetch('/api/pair/remove', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fw: x.fw, origin: x.origin }) });
    loadManage(); });
  $('mgPairs').addEventListener('click', async e => { const b = e.target.closest('[data-unembed]'); if (!b) return; const x = M.manual[+b.dataset.unembed];
    if (!confirm(_('Scollegare {fw}? BlueView toglie il collegamento dal firewall; la riga {env} nel file .env non serve più e puoi cancellarla.', { fw: x.fw_name, env: x.env }))) return;
    await fetch('/api/manage/unembed', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fw: x.fw }) });
    loadManage(); });
  $('mgClose').onclick = () => $('mgDlg').close();
  $('mgDlg').addEventListener('close', () => { clearInterval(checkTimer); checkTimer = null; loadManage(); });
  // dalla Panoramica (pulsante Aggancia): si apre la Gestione con la procedura già compilata
  window.manageHook = x => { prefill = { sender: x.sender, serial: x.serial, name: x.name, type: x.vendor }; location.hash = '#/gestione'; };
  window.loadManage = loadManage;

  // ---------- procedura ----------
  const opt = (v, l, sel) => `<option value="${esc(v)}"${sel ? ' selected' : ''}>${esc(l)}</option>`;
  const field = (id, label, extra = '', hint = '') => `<label class="mg-f"><span>${label}</span><input id="${id}" ${extra}><small class="mg-err" data-err="${id.replace(/^mg_/, '')}"></small>${hint ? `<small class="sub">${hint}</small>` : ''}</label>`;

  function openAdd(p) {
    const tenants = M.tree.map(t => t.tenant);
    const typ = p.type || M.types[0].type;
    $('mgBody').innerHTML = `
      <fieldset><legend>1 · ${_('Dove')}</legend><div class="mg-2">
        <label class="mg-f"><span>${_('Cliente')}</span><select id="mg_tenant_sel">${tenants.map(t => opt(t, t || _('(senza cliente)'), t === (p.tenant ?? tenants[0]))).join('')}${opt(NEW, _('Nuovo cliente…'), !tenants.length)}</select>
          <input id="mg_tenant" placeholder="${esc(_('nome del cliente'))}" hidden><small class="mg-err" data-err="tenant"></small></label>
        <label class="mg-f"><span>${_('Sede')}</span><select id="mg_site_sel"></select>
          <input id="mg_site" placeholder="${esc(_('nome della sede'))}" hidden><small class="mg-err" data-err="site"></small></label>
        ${field('mg_city', _('Città della sede'), `value="${esc(p.city || '')}" placeholder="Perugia"`, _('serve per la mappa e il globo'))}</div></fieldset>
      <fieldset><legend>2 · ${_('Cosa')}</legend><div class="mg-2">
        <label class="mg-f"><span>${_('Tipo')}</span><select id="mg_type">${M.types.map(t => opt(t.type, t.label, t.type === typ)).join('')}</select><small class="mg-err" data-err="type"></small></label>
        ${field('mg_name', _('Nome'), `value="${esc(p.name || '')}" placeholder="${esc(_('es. Firewall sede Roma'))}"`)}</div></fieldset>
      <fieldset id="mgConn"><legend>3 · ${_('Collegamento')}</legend><div class="mg-2">
        ${field('mg_host', _('Indirizzo di gestione'), `value="${esc(p.host ?? p.sender ?? '')}" placeholder="192.0.2.10"`, _('da qui BlueView legge le metriche'))}
        ${field('mg_syslog_from', _('Log in arrivo da'), `value="${esc(p.syslog_from ?? p.sender ?? '')}"`, _("vuoto = lo stesso indirizzo; più indirizzi separati da spazi"))}
        ${field('mg_serial', _('Numero di serie'), `value="${esc(p.serial || '')}"`, _('facoltativo: utile se i log arrivano da un indirizzo che cambia'))}
        ${field('mg_wan_if', _('Interfacce WAN'), `value="${esc(p.wan_if || '')}"`, _('separate da spazi; con Prova le scegli da quelle del firewall'))}</div>
        <div class="mg-probe"><button id="mgProbe" type="button">${_('Prova il collegamento')}</button><span id="mgProbeRes" class="sub"></span></div>
        <div id="mgIfs" class="chips"></div>
        <details id="mgCred"><summary>${_('Credenziali (API, SNMP)')}</summary>
          <div class="sub" style="margin:6px 0">${_('Le password non passano da questa pagina: qui scrivi solo il NOME della variabile; il valore lo metti tu nel file .env di BlueView.')}</div>
          <div class="mg-2">${field('mg_api_token_env', _('Variabile del token API'), `value="${esc(p.api_token_env || '')}" placeholder="FW_ROMA_TOKEN"`)}${field('mg_api_user_env', _("Variabile dell'utente API"), `value="${esc(p.api_user_env || '')}" placeholder="FW_ROMA_USER"`)}
          ${field('mg_api_pass_env', _('Variabile della password API'), `value="${esc(p.api_pass_env || '')}" placeholder="FW_ROMA_PASS"`)}${field('mg_snmp_auth', _('Autenticazione SNMP'), `value="${esc(p.snmp_auth || '')}"`, _('nome definito nel driver'))}</div></details></fieldset>
      <fieldset id="mgOnFw"><legend>4 · ${_('Sul firewall')}</legend>
        ${field('mg_bv', _('Indirizzo di BlueView visto dal firewall'), `value="${esc(M.bv)}"`)}
        <div id="mgSteps"></div></fieldset>
      <div class="mg-err" data-err="_"></div>
      <div class="acts"><button id="mgSave" class="prim">${p.edit ? _('Salva') : _('Aggiungi firewall')}</button></div>`;
    editing = p.edit || null;
    $('mg_type').disabled = !!editing;                              // il tipo non si cambia: lo storico è di quel driver
    $('mgConn').hidden = $('mgOnFw').hidden = !!p.demo;             // dimostrativo: solo nome e posizione
    const tsel = $('mg_tenant_sel'), ssel = $('mg_site_sel');
    const sitesOf = t => ((M.tree.find(x => x.tenant === t) || {}).sites || []);
    const fillSites = keep => { const ss = sitesOf(tsel.value); ssel.innerHTML = ss.map(s => opt(s.site, s.site, s.site === keep)).join('') + opt(NEW, _('Nuova sede…'), !ss.length || (keep && !ss.some(s => s.site === keep)));
      if (keep && !ss.some(s => s.site === keep)) $('mg_site').value = keep; syncNew(true); };
    const syncNew = first => { $('mg_tenant').hidden = tsel.value !== NEW; $('mg_site').hidden = ssel.value !== NEW;
      const s = sitesOf(tsel.value).find(x => x.site === ssel.value);
      if (!(first && p.edit)) $('mg_city').value = s ? s.city || '' : $('mg_city').value;
      $('mg_city').disabled = !p.edit && !!(s && s.city); };
    tsel.onchange = () => fillSites(); ssel.onchange = () => syncNew();
    if (p.tenant !== undefined && !tenants.includes(p.tenant)) { tsel.value = NEW; $('mg_tenant').value = p.tenant; }
    fillSites(p.site);
    const syncType = () => { const t = M.types.find(x => x.type === $('mg_type').value) || {};
      $('mg_wan_if').placeholder = t.default_wan_if || 'ppp0'; $('mgProbe').hidden = !t.probe;
      $('mgCred').hidden = !t.api && !t.snmp; loadSteps(); };
    $('mg_type').onchange = syncType; $('mg_host').onchange = loadSteps; $('mg_bv').onchange = loadSteps;
    $('mgProbe').onclick = probe; $('mgSave').onclick = save;
    syncType();
    if (!$('mgDlg').open) $('mgDlg').showModal();
    $('mgTitle').textContent = p.edit ? _('Modifica {name}', { name: p.name }) : p.sender ? _('Aggancia {ip}', { ip: p.sender }) : _('Aggiungi firewall');
  }

  // ---------- rinomina un cliente; rinomina una sede, la sposta in un altro cliente o ne cambia la città ----------
  function openRename(p) {
    const site = p.site !== undefined, tenants = M.tree.map(t => t.tenant);
    const cur = site ? ((M.tree.find(t => t.tenant === p.tenant) || { sites: [] }).sites.find(s => s.site === p.site) || {}) : {};
    $('mgTitle').textContent = site ? _('Modifica la sede {site}', { site: p.site }) : _('Rinomina il cliente {tenant}', { tenant: p.tenant });
    $('mgBody').innerHTML = `<fieldset><div class="mg-2">
        ${field('mg_new', site ? _('Nome della sede') : _('Nome del cliente'), `value="${esc(site ? p.site : p.tenant)}"`)}
        ${site ? `<label class="mg-f"><span>${_('Cliente')}</span><select id="mg_newt">${tenants.map(t => opt(t, t || _('(senza cliente)'), t === p.tenant)).join('')}</select><small class="mg-err" data-err="new_tenant"></small></label>
          ${field('mg_rcity', _('Città della sede'), `value="${esc(cur.city || '')}"`, _('serve per la mappa e il globo'))}` : ''}</div>
        <div class="sub">${site ? _('Vale per tutti i firewall di questa sede. I dati già raccolti restano.') : _('Vale per tutti i firewall di questo cliente. I dati già raccolti restano.')}</div></fieldset>
      <div class="mg-err" data-err="_"></div><div class="acts"><button id="mgRen" class="prim">${_('Salva')}</button></div>`;
    $('mgRen').onclick = async () => {
      document.querySelectorAll('#mgBody .mg-err').forEach(x => x.textContent = '');
      const body = { tenant: p.tenant, new: $('mg_new').value.trim() };
      if (site) Object.assign(body, { site: p.site, new_tenant: $('mg_newt').value, city: $('mg_rcity').value.trim() });
      const d = await (await fetch('/api/manage/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json().catch(() => ({ errors: { _: _('salvataggio non riuscito') } }));
      if (!d.ok) { for (const [k, m] of Object.entries(d.errors || {})) (document.querySelector(`#mgBody [data-err="${k}"]`) || document.querySelector('#mgBody [data-err="_"]')).textContent = m; return; }
      $('mgDlg').close();
    };
    if (!$('mgDlg').open) $('mgDlg').showModal();
  }

  async function loadSteps() {
    const qs = new URLSearchParams({ type: $('mg_type').value, host: $('mg_host').value, bv: $('mg_bv').value });
    let d; try { d = await (await fetch('/api/manage/steps?' + qs)).json(); } catch { return; }
    $('mgSteps').innerHTML = d.steps.map((s, i) => `<details${i === 0 ? ' open' : ''}><summary>${esc(s.title)}</summary><p class="sub">${esc(s.text)}</p>
      ${s.code ? `<div class="mg-code"><pre>${esc(s.code)}</pre><button class="mini" data-copy="${i}">${_('Copia')}</button></div>` : ''}</details>`).join('');
    $('mgSteps').querySelectorAll('[data-copy]').forEach(b => b.onclick = () => { navigator.clipboard && navigator.clipboard.writeText(d.steps[+b.dataset.copy].code); b.textContent = _('Copiato'); });
  }

  async function probe() {
    const r = $('mgProbeRes'); r.className = 'sub'; r.textContent = _('provo…');
    let d; try { d = await (await fetch('/api/manage/probe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ type: $('mg_type').value, host: $('mg_host').value }) })).json(); }
    catch { r.textContent = _('prova non riuscita'); return; }
    if (d.ok === null) { r.textContent = _('questo tipo di firewall non ha una prova'); return; }
    if (!d.ok) { r.className = 'st-bad'; r.textContent = _('metriche non raggiungibili ({err}): controlla node_exporter e le regole (passi 2 e 3)', { err: d.error || '?' }); return; }
    r.className = 'st-ok'; r.textContent = '✓ ' + _('metriche raggiungibili') + (d.hostname ? ' · ' + d.hostname : '');
    if (d.hostname && !$('mg_name').value) $('mg_name').value = d.hostname;
    const cur = new Set($('mg_wan_if').value.split(/\s+/).filter(Boolean));
    if (!cur.size) d.ifaces.filter(i => i.wan).forEach(i => cur.add(i.name));
    $('mgIfs').innerHTML = `<span class="sub">${_('Quali sono WAN?')}</span>` + d.ifaces.map(i => `<label class="mg-if"><input type="checkbox" value="${esc(i.name)}"${cur.has(i.name) ? ' checked' : ''}> ${esc(i.name)}${i.up ? '' : ' <span class="sub">(' + _('giù') + ')</span>'}</label>`).join('');
    const sync = () => { $('mg_wan_if').value = [...$('mgIfs').querySelectorAll('input:checked')].map(x => x.value).join(' '); };
    $('mgIfs').onchange = sync; sync();
  }

  const val = id => ($(id) && !$(id).hidden ? $(id).value.trim() : '');
  async function save() {
    document.querySelectorAll('#mgBody .mg-err').forEach(e => e.textContent = '');
    const tenant = $('mg_tenant_sel').value === NEW ? val('mg_tenant') : $('mg_tenant_sel').value;
    const site = $('mg_site_sel').value === NEW ? val('mg_site') : $('mg_site_sel').value;
    const body = { tenant, site, city: $('mg_city').value.trim(), type: $('mg_type').value, name: val('mg_name'), host: val('mg_host'),
      syslog_from: val('mg_syslog_from'), serial: val('mg_serial'), wan_if: val('mg_wan_if'),
      api_token_env: val('mg_api_token_env'), api_user_env: val('mg_api_user_env'), api_pass_env: val('mg_api_pass_env'), snmp_auth: val('mg_snmp_auth') };
    if ($('mg_tenant_sel').value === NEW && !tenant) { document.querySelector('#mgBody [data-err="tenant"]').textContent = _('scrivi il nome del cliente'); return; }
    $('mgSave').disabled = true;
    if (editing) body.id = editing;
    let r, d; try { r = await fetch(editing ? '/api/manage/update' : '/api/manage/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); d = await r.json(); }
    catch { d = { errors: { _: _('salvataggio non riuscito') } }; }
    $('mgSave').disabled = false;
    if (!d.ok) { for (const [k, m] of Object.entries(d.errors || {})) { const e = document.querySelector(`#mgBody [data-err="${k}"]`) || document.querySelector('#mgBody [data-err="_"]'); e.textContent = m; }
      const first = document.querySelector('#mgBody .mg-err:not(:empty)'); first && first.scrollIntoView({ block: 'center' }); return; }
    if (editing) { $('mgDlg').close(); return; }
    done(d);
  }

  function done(d) {
    const f = d.fw;
    $('mgTitle').textContent = _('{name} aggiunto', { name: f.name });
    $('mgBody').innerHTML = `<p>${_('Il firewall è attivo in BlueView. Qui sotto vedi se arriva quello che serve: si aggiorna da solo.')}</p>
      <div class="kv2 mg-lights" id="mgLights"></div>
      ${d.env.length ? `<div class="sec"><b>${_('Da aggiungere al file .env di BlueView')}</b><div class="mg-code"><pre>${esc(d.env.join('\n'))}</pre></div>
        <div class="sub">${_('Scrivi i valori dopo il segno =, poi riavvia flowviz: sudo docker compose up -d --force-recreate flowviz')}</div></div>` : ''}
      <div class="acts"><button class="prim" id="mgOpen">${_('Apri il firewall')}</button><button id="mgAnother">${_('Aggiungi un altro')}</button></div>`;
    $('mgOpen').onclick = () => { $('mgDlg').close(); location.hash = '#/' + f.id + '/live'; };
    $('mgAnother').onclick = () => { clearInterval(checkTimer); openAdd({ tenant: f.tenant || '', site: f.site }); };
    const light = (lbl, s, okTxt, waitTxt) => `<div>${lbl}</div><div class="${s.ok ? 'st-ok' : 'st-warn'}">${s.ok ? '● ' + okTxt : '○ ' + waitTxt}</div>`;
    const check = async () => {
      let c; try { c = await (await fetch('/api/manage/check?fw=' + encodeURIComponent(f.id))).json(); } catch { return; }
      $('mgLights').innerHTML = light(_('Log'), c.logs, _('arrivano ({ago})', { ago: ago(c.logs.last) }), _('in attesa: controlla il passo 1 (rsyslog) e le regole'))
        + (c.metrics ? light(_('Metriche'), c.metrics, _('lette ({src})', { src: c.metrics.source }), _('in attesa: Prometheus le legge ogni 30 secondi circa')) : '')
        + (c.api ? light(_('API'), c.api, _('configurazione letta'), c.api.error || _('in attesa: servono le credenziali nel file .env')) : '');
    };
    check(); clearInterval(checkTimer); checkTimer = setInterval(check, 5000);
  }
})();
