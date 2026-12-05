/* permitA38 – boss pages: customers, projects, offers/invoices, expenses, money, team, settings. */

/* Money helpers (decimal strings, see web/money.js): "0.00" is truthy and strings compare as text, so test with these. */
const mPos = v => Money.cmp(v, 0) > 0, mNeg = v => Money.isNeg(v), mZero = v => v == null || Money.isZero(v);
const mNegate = v => Money.fromCents(-Money.cents(v));

/* ================= CUSTOMERS ================= */
PAGES.customers = async () => {
  await loadAll(['customers', 'projects', 'invoices', 'offers']);
  const cs = S.d.customers.sort((a, b) => a.name.localeCompare(b.name));
  return `<div class="head"><div><h1>Customers</h1><div class="muted">Business info, contacts and everything you did for them.</div></div><button class="primary" data-a="editCustomer">+ New customer</button></div>
  <div class="card">${cs.length ? `<table><tr><th>Name</th><th>Contact</th><th>City</th><th class="num">Rate</th><th class="num">Open</th></tr>${cs.map(c => {
    const open = Money.sum(S.d.invoices.filter(i => i.customer_id === c.id).map(invOpenDue));
    return `<tr class="click" data-href="#/customer/${c.id}"><td><b>${esc(c.name)}</b></td><td>${esc(c.contact || '')}<div class="small muted">${esc(c.email || '')}</div></td><td>${esc(c.city || '')}</td><td class="num">${mZero(c.rate) ? '' : eur(c.rate) + '/h'}</td><td class="num">${mZero(open) ? '' : eur(open)}</td></tr>`;
  }).join('')}</table>` : '<div class="empty">No customers yet. Add your first one – you need one before you can send an offer.</div>'}</div>`;
};
const CUSTOMER_FIELDS = [
  { k: 'name', l: 'Company / name' }, { k: 'customer_no', l: 'Customer no.', row: 1 }, { k: 'rate', l: 'Default hourly rate (€)', t: 'number', m: true, row: 1 },
  { k: 'street', l: 'Street & number' }, { k: 'zip', l: 'ZIP', row: 2 }, { k: 'city', l: 'City', row: 2 }, { k: 'country', l: 'Country', row: 2, ph: 'Germany' },
  { k: 'tax_number', l: 'Tax number (Steuernr.)', row: 3 }, { k: 'vat_id', l: 'VAT ID (USt-IdNr.)', row: 3 },
  { k: 'contact', l: 'Point of contact' }, { k: 'email', l: 'E-mail', row: 4 }, { k: 'phone', l: 'Phone', row: 4 },
  { k: 'notes', l: 'Notes', t: 'area', rows: 4 }];
A.editCustomer = el => {
  const c = el?.dataset?.id ? S.d.customers.find(x => x.id === el.dataset.id) : {};
  openForm({
    title: c.id ? 'Edit customer' : 'New customer', fields: CUSTOMER_FIELDS, vals: c, wide: true, note: impressumRow(),
    save: async v => { if (!v.name) throw new Error('Name is required'); const r = await save('customers', v); if (!c.id) location.hash = '#/customer/' + r.id; else render(); },
    del: c.id ? async () => { await api('DELETE', 'customers/' + c.id); location.hash = '#/customers'; await loadAll(['customers']); render(); } : null
  });
  bindImpressum();
};

/* ---- prefill a customer from the Impressum (legal notice) of their website -------------------------------
   The server only reads and parses the page; nothing is saved. Everything that comes from the server is put into
   the page with textContent / dataset (never as HTML). Existing input is never overwritten without a click. */
const IMP_FIELDS = ['name', 'street', 'zip', 'city', 'country', 'email', 'phone', 'vat_id', 'tax_number', 'contact'];
const IMP_LABELS = { name: 'Company', street: 'Street', zip: 'ZIP', city: 'City', country: 'Country', email: 'E-mail', phone: 'Phone', vat_id: 'VAT ID', tax_number: 'Tax number', contact: 'Contact', notes: 'Notes' };
let IMP = null;
function impressumRow() {
  if (S.features && S.features.impressum_lookup === false) return '';
  return `<div class="hint imp-box"><label for="imp_url">Prefill from a company website (Impressum)</label>
    <div class="row" style="align-items:center"><input id="imp_url" type="text" inputmode="url" autocomplete="off" placeholder="www.example.com – or the address of the Impressum page"><div class="auto"><button type="button" id="imp_go">Look up</button></div></div>
    <div class="small muted" style="margin-top:6px">permitA38 requests this web page and reads the legal notice. Nothing is saved until you press Save.</div><div id="imp_out" class="imp-out"></div></div>`;
}
function impEl(tag, text, cls) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; }
function impBadge(key, evidence, confidence) {
  const label = $('label[for="f_' + key + '"]'); if (!label) return;
  label.querySelectorAll('.imp-badge').forEach(b => b.remove());
  const b = impEl('span', 'from Impressum', 'pill blue imp-badge');
  b.title = (confidence != null ? 'Confidence ' + Math.round(confidence * 100) + ' % – ' : '') + (evidence || '');
  label.appendChild(b);
}
function impSet(key, value, evidence, confidence) {
  const input = $('#f_' + key); if (!input) return false;
  input.value = value; impBadge(key, evidence, confidence); return true;
}
function impNotes(res) {
  const f = res.fields, parts = [];
  const reg = [f.register_number, f.register_court].filter(Boolean).join(', ');
  if (reg) parts.push('Handelsregister: ' + reg);
  if (Array.isArray(f.managing_directors) && f.managing_directors.length) parts.push('Geschäftsführer: ' + f.managing_directors.join(', '));
  return parts.join('\n');
}
function impShow(out, res) {
  out.replaceChildren();
  const filled = [], conflicts = [];
  for (const k of IMP_FIELDS) {
    const v = res.fields[k]; if (typeof v !== 'string' || !v) continue;
    const input = $('#f_' + k); if (!input) continue;
    if (!input.value.trim()) { impSet(k, v, res.evidence[k], res.confidence[k]); filled.push(k); }
    else if (input.value.trim() !== v) conflicts.push(k);
  }
  const notes = $('#f_notes'), noteText = impNotes(res);
  if (noteText && notes && !notes.value.trim()) { notes.value = noteText; impBadge('notes', 'Register data and managing directors from the Impressum', 0.7); filled.push('notes'); }
  out.appendChild(impEl('div', filled.length ? 'Filled in: ' + filled.map(k => IMP_LABELS[k]).join(', ') + '. Please check the values before saving.' : 'Nothing new to fill in – the form already has these values.', 'imp-summary'));
  if (conflicts.length || Object.keys(res.candidates || {}).some(k => IMP_FIELDS.includes(k))) {
    const list = impEl('ul', undefined, 'imp-list');
    const addOption = (k, label, value, evidence, confidence) => {
      const li = impEl('li'); li.appendChild(impEl('span', label + ': ', 'muted')); li.appendChild(impEl('b', value));
      const btn = impEl('button', 'Use', 'sm'); btn.type = 'button'; btn.dataset.a = 'impUse'; btn.dataset.k = k; btn.dataset.v = value; btn.dataset.e = evidence || ''; btn.dataset.c = confidence != null ? String(confidence) : '';
      li.appendChild(document.createTextNode(' ')); li.appendChild(btn); list.appendChild(li);
    };
    for (const k of conflicts) addOption(k, IMP_LABELS[k] + ' (Impressum says; you typed something else)', res.fields[k], res.evidence[k], res.confidence[k]);
    for (const k of IMP_FIELDS) for (const c of (res.candidates?.[k] || []).slice(0, 3)) if (typeof c.value === 'string') addOption(k, 'Other ' + IMP_LABELS[k] + ' found', c.value, c.evidence, c.confidence);
    if (list.childNodes.length) { out.appendChild(impEl('div', 'Different or alternative values – click Use to replace the field:', 'small muted')); out.appendChild(list); }
  }
  if (res.warnings && res.warnings.length) { const w = impEl('ul', undefined, 'imp-list imp-warn'); res.warnings.forEach(t => w.appendChild(impEl('li', '⚠ ' + t))); out.appendChild(w); }
  const src = res.impressum_url || res.source_url;
  if (src && /^https?:\/\//i.test(src)) { const p = impEl('div', 'Source: ', 'small muted'); const a = impEl('a', src); a.href = src; a.target = '_blank'; a.rel = 'noopener noreferrer'; p.appendChild(a); out.appendChild(p); }
}
A.impUse = el => { impSet(el.dataset.k, el.dataset.v, el.dataset.e, el.dataset.c === '' ? null : Number(el.dataset.c)); el.disabled = true; el.textContent = 'Used'; };
function bindImpressum() {
  const go = $('#imp_go'), url = $('#imp_url'), out = $('#imp_out'); if (!go) return;
  const run = async () => {
    const value = url.value.trim(); if (!value) { url.focus(); return; }
    go.disabled = true; go.textContent = 'Looking up…'; out.replaceChildren(impEl('div', 'Reading the website …', 'small muted'));
    try { IMP = await api.post('customers/lookup-impressum', { url: value }); impShow(out, IMP); }
    catch (e) { out.replaceChildren(impEl('div', e.message || 'The lookup failed.', 'imp-error')); }
    finally { go.disabled = false; go.textContent = 'Look up'; }
  };
  go.onclick = run;
  url.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); run(); } };  // Enter must not submit the form
}
PAGES.customer = async id => {
  await loadAll(['customers', 'projects', 'invoices', 'offers', 'entries']);
  const c = S.d.customers.find(x => x.id === id); if (!c) return '<div class="card">Customer not found.</div>';
  const projects = S.d.projects.filter(p => p.customer_id === id), pids = new Set(projects.map(p => p.id));
  const offers = S.d.offers.filter(o => o.customer_id === id), invs = S.d.invoices.filter(o => o.customer_id === id);
  const unbilled = S.d.entries.filter(e => pids.has(e.project_id) && !e.invoice_id && e.billable !== false).reduce((a, e) => a + e.minutes, 0) / 60;
  const addr = [c.street, [c.zip, c.city].filter(Boolean).join(' '), c.country].filter(Boolean).map(esc).join('<br>');
  return `<div class="head"><div><a href="#/customers" class="small">← Customers</a><h1>${esc(c.name)}</h1></div><div class="row tight" style="flex:none"><button data-a="editCustomer" data-id="${id}">Edit</button><button data-a="newDoc" data-coll="offers" data-cust="${id}">+ Offer</button><button class="primary" data-a="newDoc" data-coll="invoices" data-cust="${id}">+ Invoice</button></div></div>
  <div class="grid g2"><div class="card"><h3>Business info</h3><div>${addr || '<span class="muted">No address</span>'}</div><p class="small">${c.tax_number ? 'Tax no.: ' + esc(c.tax_number) + '<br>' : ''}${c.vat_id ? 'VAT ID: ' + esc(c.vat_id) + '<br>' : ''}${c.customer_no ? 'Customer no.: ' + esc(c.customer_no) : ''}</p>
    <h3>Contact</h3><div>${esc(c.contact || '–')}<br><span class="small muted">${esc(c.email || '')} ${esc(c.phone || '')}</span></div></div>
    <div class="card"><h3>Notes</h3><div style="white-space:pre-wrap">${esc(c.notes || '–')}</div></div></div>
  ${unbilled ? `<div class="banner info">⏱ ${hm(unbilled)} h of unbilled time. <a data-a="billTime" data-cust="${id}">Create invoice from time →</a></div>` : ''}
  <div class="card"><h2>Projects</h2>${projects.length ? `<table>${projects.map(p => `<tr class="click" data-href="#/project/${p.id}"><td><span class="dot" style="background:${esc(p.color || '#888')}"></span><b>${esc(p.name)}</b></td><td><span class="pill">${esc(p.status || 'active')}</span></td></tr>`).join('')}</table>` : '<div class="empty">No projects yet.</div>'}</div>
  <div class="card"><h2>Offers & invoices</h2>${docTable([...offers.map(o => ['offers', o]), ...invs.map(o => ['invoices', o])])}</div>`;
};
function docTable(rows) {
  if (!rows.length) return '<div class="empty">Nothing here yet.</div>';
  const withPo = rows.some(([coll]) => coll === 'order_confirmations');
  return `<table><tr><th>No.</th><th>Type</th><th>Customer</th><th>Date</th>${withPo ? '<th>PO number</th>' : ''}<th class="num">Total</th><th>Status</th></tr>${rows.sort((a, b) => (b[1].date || '') < (a[1].date || '') ? -1 : 1).map(([coll, d]) => `<tr class="click${coll !== 'offers' && d.status === 'cancelled' ? ' cancelled-row' : ''}" data-href="#/doc/${coll}/${d.id}"><td><b>${d.number ? esc(d.number) : d.kind === 'credit_note' ? '<span class="muted">write-off</span>' : '<span class="muted">No number yet</span>'}</b>${d.imported ? ' <span class="pill">imported</span>' : ''}<div class="small muted">${esc(d.title || '')}</div></td><td>${coll === 'offers' ? 'Offer' : coll === 'order_confirmations' ? 'Order confirmation' : d.kind === 'credit_note' ? `<span class="pill warn" data-cn-kind="${esc(d.credit_kind || '')}">${esc(cnKindLabel(d.credit_kind))}</span>` : 'Invoice'}</td><td>${esc(nameOf('customers', d.customer_id))}</td><td>${fmtDate(d.date)}</td>${withPo ? `<td>${esc(d.po_number || '')}</td>` : ''}<td class="num">${d.kind === 'credit_note' ? eur(cnSigned(d)) : eur(docTotal(d))}</td><td>${d.kind === 'credit_note' ? '' : statusPill(coll, d)}</td></tr>`).join('')}</table>`;
}
/** Credit notes (credit-notes-payments.md 4): the kind label, the gross as the issued snapshot says, shown negative in lists. */
const CN_KINDS = { storno: 'Cancellation', partial: 'Credit note', discount: 'Discount', write_off: 'Write-off', write_off_reversal: 'Write-off reversal' };
const cnKindLabel = k => CN_KINDS[k] || 'Credit note';
const negMoney = v => { const x = Money.str(v); return Money.isZero(x) ? x : Money.isNeg(x) ? Money.abs(x) : '-' + x; };
const cnSigned = d => negMoney(d.issued && d.issued.gross != null ? d.issued.gross : docTotal(d));
/** Derived in JS: the net write-off (write-offs minus reversals; the server returns reversals negative) is > 0, nothing is open
 * any more and the derived server status is neither paid nor cancelled (those win). */
function isWrittenOff(d) {
  const open = d && invOpenAmount(d);
  if (!d || d.kind === 'credit_note' || open === null || Money.cmp(open, 0) > 0 || d.status === 'cancelled' || d.status === 'paid') return false;
  const wo = (d.credit_notes || []).filter(n => n.credit_kind === 'write_off' || n.credit_kind === 'write_off_reversal').map(n => Money.str(n.gross));
  return wo.length > 0 && Money.cmp(Money.sum(wo), 0) > 0;
}
function statusPill(coll, d) {
  const late = coll === 'invoices' && isOverdue(d), wo = coll === 'invoices' && isWrittenOff(d);
  const cls = late ? 'bad' : wo ? '' : { paid: 'good', accepted: 'good', sent: 'blue', rejected: 'bad', cancelled: 'bad', draft: 'warn', final: 'warn' }[d.status] || '';
  return `<span class="pill ${cls}">${late ? 'overdue' : wo ? 'written off' : d.status === 'final' ? 'not sent' : esc(d.status)}</span>`;
}

/* ================= PROJECTS ================= */
const COLORS = ['#2563eb', '#16a34a', '#d97706', '#dc2626', '#7c3aed', '#0891b2', '#db2777', '#4b5563'];
function invoiceProjectBtn(p, r) {
  const customer = (p.kind || (p.customer_id ? 'customer' : 'internal')) !== 'internal';
  return customer && !mZero(r.unbilled_revenue) && !mNeg(r.unbilled_revenue) && can('invoices', 'write') ? ` <button class="sm" data-a="invoiceProject" data-id="${p.id}">Invoice</button>` : '';
}
PAGES.projects = async () => {
  await loadAll(['projects', 'customers', 'tasks']);
  const rep = await api('GET', 'project-report');
  const ps = S.d.projects.filter(p => p.status !== 'archived');
  return `<div class="head"><div><h1>Projects</h1><div class="muted">Customer work and internal projects – hours, rates and margin.</div></div><button class="primary" data-a="editProject">+ New project</button></div>
  <div class="card">${ps.length ? `<table><tr><th>Project</th><th>Customer</th><th class="num">Hours</th><th>Budget</th><th class="num">Revenue</th><th class="num">Unbilled</th><th class="num">Margin</th></tr>${ps.map(p => {
    const r = rep[p.id] || {}, pct = p.budget_hours ? Math.min(100, r.hours / p.budget_hours * 100) : 0;
    return `<tr class="click" data-href="#/project/${p.id}"><td><span class="dot" style="background:${esc(p.color || '#888')}"></span><b>${esc(p.name)}</b>${(p.kind || (p.customer_id ? 'customer' : 'internal')) === 'internal' ? ' <span class="pill">internal</span>' : ''}</td><td>${esc(nameOf('customers', p.customer_id))}</td><td class="num">${hm(r.hours || 0)}</td>
    <td style="min-width:110px">${p.budget_hours ? `<div class="bar ${pct > 100 ? '' : ''}"><div style="width:${pct}%;${r.hours > p.budget_hours ? 'background:var(--bad)' : ''}"></div></div><span class="small muted">${num(r.hours, 0)} / ${p.budget_hours} h</span>` : '<span class="muted small">–</span>'}</td>
    <td class="num">${(p.kind || (p.customer_id ? 'customer' : 'internal')) === 'internal' ? '' : eur(r.revenue)}</td><td class="num">${mZero(r.unbilled_revenue) ? '' : eur(r.unbilled_revenue)}${invoiceProjectBtn(p, r)}</td><td class="num ${mNeg(r.margin) ? 'free-bad' : ''}">${(p.kind || (p.customer_id ? 'customer' : 'internal')) === 'internal' ? '' : eur(r.margin)}</td></tr>`;
  }).join('')}</table>` : '<div class="empty">No projects yet. Create one to start tracking time.</div>'}</div>`;
};
A.editProject = el => {
  const p0 = el?.dataset?.id ? S.d.projects.find(x => x.id === el.dataset.id) : null;
  const p = p0 ? { ...p0, kind: p0.kind || (p0.customer_id ? 'customer' : 'internal') } : { kind: 'customer', status: 'active', color: COLORS[S.d.projects.length % COLORS.length] };
  if (el?.dataset?.cust) p.customer_id = el.dataset.cust;
  openForm({
    title: p.id ? 'Edit project' : 'New project', vals: p,
    fields: [{ k: 'name', l: 'Project name' }, { k: 'kind', l: 'Kind', t: 'select', o: [['customer', 'Customer project'], ['internal', 'Internal project (no customer, never billed)']] },
      { k: 'customer_id', l: 'Customer', t: 'select', o: [['', '— choose —'], ...S.d.customers.map(c => [c.id, c.name])] },
      { k: 'rate', l: 'Hourly rate (€)', t: 'number', m: true, row: 1, h: 'Overrides the customer rate' }, { k: 'budget_hours', l: 'Budget (hours)', t: 'number', row: 1 },
      { k: 'start', l: 'Start (period)', t: 'date', row: 3, h: 'Required for customer projects' }, { k: 'end', l: 'End (period)', t: 'date', row: 3 },
      { k: 'status', l: 'Status', t: 'select', o: ['active', 'paused', 'done', 'archived'], row: 2 }, { k: 'color', l: 'Colour', t: 'color', row: 2 },
      { k: 'notes', l: 'Notes', t: 'area' }],
    save: async v => { if (!v.name) throw new Error('Name is required'); if (v.kind !== 'internal' && !v.customer_id) throw new Error('A customer project needs a customer'); if (v.kind !== 'internal' && (!v.start || !v.end)) throw new Error('Customer projects need a start and an end date'); if (!(v.budget_hours > 0)) v.budget_hours = null; v.customer_id = v.customer_id || null; if (v.kind === 'internal') v.customer_id = null; const r = await save('projects', v); if (!p.id) location.hash = '#/project/' + r.id; else render(); },
    del: p.id ? async () => { await api('DELETE', 'projects/' + p.id); location.hash = '#/projects'; await loadAll(['projects']); render(); } : null
  });
  const kindEl = $('#f_kind'), custEl = $('#f_customer_id');   // internal projects have no customer
  const syncKind = () => { const f = custEl && custEl.closest('.field'); if (f) f.style.display = kindEl.value === 'internal' ? 'none' : ''; if (kindEl.value === 'internal' && custEl) custEl.value = ''; };
  if (kindEl) { kindEl.addEventListener('change', syncKind); syncKind(); }
};
PAGES.project = async id => {
  await loadAll(['projects', 'customers', 'tasks', 'entries', 'expenses', 'contracts']);   // loadAll skips contracts without the right
  const p = S.d.projects.find(x => x.id === id); if (!p) return '<div class="card">Not found.</div>';
  const r = (await api('GET', 'project-report'))[id] || {}, tasks = S.d.tasks.filter(t => t.project_id === id);
  const contracts = can('contracts') ? S.d.contracts : [];
  await loadClosing();
  const mine = contracts.filter(c => c.project_id === id).sort((a, b) => a.start < b.start ? -1 : 1);
  const others = p.customer_id && (p.kind || 'customer') !== 'internal' ? contracts.filter(c => c.customer_id === p.customer_id && !c.project_id).length : 0;
  const writeC = can('contracts', 'write');
  const th = t => S.d.entries.filter(e => e.task_id === t.id).reduce((a, e) => a + e.minutes, 0) / 60;
  const ex = S.d.expenses.filter(e => e.project_id === id);
  return `<div class="head"><div><a href="#/projects" class="small">← Projects</a><h1><span class="dot" style="background:${esc(p.color || '#888')}"></span>${esc(p.name)}</h1><div class="muted">${esc(nameOf('customers', p.customer_id) || ((p.kind || (p.customer_id ? 'customer' : 'internal')) === 'internal' ? 'Internal project' : ''))}</div></div><span>${can('planning') ? `<button data-a="allocations" data-project="${esc(id)}">Allocations</button> ` : ''}${invoiceProjectBtn(p, r).trim()} <button data-a="editProject" data-id="${id}">Edit</button></span></div>
  <div class="grid g4"><div class="card kpi"><div class="l">Hours</div><div class="v">${hm(r.hours || 0)}</div></div><div class="card kpi"><div class="l">Revenue (at rates)</div><div class="v">${eur(r.revenue)}</div></div><div class="card kpi"><div class="l">Costs</div><div class="v">${eur((r.cost || 0) + (r.expenses || 0))}</div><span class="small muted">team ${eur(r.cost)} · expenses ${eur(r.expenses)}</span></div><div class="card kpi ${mNeg(r.margin) ? 'bad' : 'good'}"><div class="l">Margin</div><div class="v">${eur(r.margin)}</div></div></div>
  ${can('contracts') ? `<div class="card"><div class="row" style="align-items:center"><h2 style="margin:0">Contracts</h2><div class="right auto">${writeC ? `<button class="primary" data-a="editContract" data-proj="${esc(id)}">+ New contract</button>` : ''}</div></div>
  ${mine.length ? `<table><tr><th>Contract</th><th>Period</th><th class="num">Hours</th><th class="num">Rate</th><th>Status</th></tr>${mine.map(c => `<tr data-id="${c.id}"${writeC ? ' class="click" data-a="editContract"' : ''}><td><b>${esc(c.title)}</b></td><td class="nowrap">${contractPeriod(c)}</td><td class="num">${contractHours(c)}</td><td class="num">${mZero(c.rate) ? '' : eur(c.rate)}</td><td>${contractPill(c)}</td></tr>`).join('')}</table>` : '<div class="empty">No contracts for this project yet.</div>'}
  ${others ? `<div class="small muted" style="margin-top:10px">${others} more ${others === 1 ? 'contract' : 'contracts'} of ${esc(nameOf('customers', p.customer_id))} without a project${can('planning') ? ' – <a href="#/plan/contracts">show in Planning</a>' : ''}</div>` : ''}</div>` : ''}
  <div class="card"><div class="row" style="align-items:center"><h2 style="margin:0">Tasks & task rates</h2><div class="right auto"><button data-a="editTask" data-proj="${id}">+ Task</button></div></div>
  ${tasks.length ? `<table><tr><th>Task</th><th class="num">Hours</th><th class="num">Rate</th></tr>${tasks.map(t => `<tr class="click" data-a="editTask" data-id="${t.id}" data-proj="${id}"><td>${esc(t.name)}</td><td class="num">${hm(th(t))}</td><td class="num">${mZero(t.rate) ? '<span class="muted">project rate</span>' : eur(t.rate)}</td></tr>`).join('')}</table>` : '<div class="empty">No tasks. Tasks are optional – use them when different work has a different rate (e.g. "Consulting" vs "Development").</div>'}</div>
  ${can('time') ? await timesheetCard(id) : ''}
  ${ex.length ? `<div class="card"><h2>Expenses on this project</h2><table>${ex.map(e => `<tr><td>${fmtDate(e.date)}</td><td>${esc(e.vendor || '')}</td><td class="num">${eur(e.net)}</td></tr>`).join('')}</table></div>` : ''}`;
};
/* project time sheet card: GET projects/{id}/timesheet; the options live in TS (per page visit, not stored) */
let TS = { group: 'week', from: '', to: '', data: null };
async function timesheetCard(id) {
  if (TS.id !== id) TS = { id, group: 'week', from: '', to: '', data: null };
  let t = null, err = '';
  try { t = TS.data = await api('GET', `projects/${id}/timesheet?group=${TS.group}${TS.from ? '&from=' + TS.from : ''}${TS.to ? '&to=' + TS.to : ''}`); } catch (e) { err = e.message || String(e); TS.data = null; }
  const lab = d => TS.group === 'month' ? fmtDate(d).slice(3) : fmtDate(d).slice(0, 5);
  const link = pp => pp.user_id ? `<a href="#/time/${mondayOf(t.from || todayISO())}/${esc(pp.user_id)}">${esc(pp.name)}</a>` : esc(pp.name);
  const cell = h => h ? num(h, 2) : '<span class="muted">–</span>';
  const tbl = t && t.people.length ? `<div style="overflow-x:auto"><table><tr><th>Person</th>${t.periods.map(d => `<th class="num nowrap">${lab(d)}</th>`).join('')}<th class="num">Hours</th><th class="num">Billable</th><th class="num">Unbilled</th></tr>
    ${t.people.map(pp => `<tr><td>${link(pp)}</td>${pp.by_period.map(h => `<td class="num">${cell(h)}</td>`).join('')}<td class="num"><b>${num(pp.hours, 2)}</b></td><td class="num">${num(pp.billable_hours, 2)}</td><td class="num">${num(pp.unbilled_hours, 2)}</td></tr>`).join('')}
    <tr><td><b>Total</b></td>${t.total.by_period.map(h => `<td class="num"><b>${cell(h)}</b></td>`).join('')}<td class="num"><b>${num(t.total.hours, 2)}</b></td><td class="num"><b>${num(t.total.billable_hours, 2)}</b></td><td class="num"><b>${num(t.total.unbilled_hours, 2)}</b></td></tr></table></div>` : (err ? '' : '<div class="empty">No time booked on this project in this range.</div>');
  return `<div class="card"><div class="row" style="align-items:center"><h2 style="margin:0">Time sheet</h2><div class="right auto row tight" style="align-items:center">
    <select style="width:auto" data-change="tsOpt" data-k="group" aria-label="Group by"><option value="week" ${TS.group === 'week' ? 'selected' : ''}>Week</option><option value="month" ${TS.group === 'month' ? 'selected' : ''}>Month</option></select>
    <label class="small muted" for="ts_from">From</label><input type="date" id="ts_from" style="width:auto" value="${esc(TS.from)}" data-change="tsOpt" data-k="from">
    <label class="small muted" for="ts_to">To</label><input type="date" id="ts_to" style="width:auto" value="${esc(TS.to)}" data-change="tsOpt" data-k="to">
    <button data-a="tsCsv" ${t && t.people.length ? '' : 'disabled'}>CSV</button></div></div>
    ${err ? `<div class="banner warn">${esc(err)}</div>` : `<div class="small muted">${t && t.from ? fmtDate(t.from) + ' – ' + fmtDate(t.to) + ' · ' : ''}hours; a name opens that person's week in the time view</div>`}${tbl}</div>`;
}
A.tsOpt = el => { TS[el.dataset.k] = el.value; render(); };
A.tsCsv = () => {
  const t = TS.data; if (!t) return;
  const cellText = v => { let x = typeof v === 'number' ? String(v).replace('.', ',') : String(v ?? ''); if (typeof v !== 'number' && /^[=+\-@\t\r]/.test(x)) x = "'" + x; return /[;"\n\r]/.test(x) ? '"' + x.replace(/"/g, '""') + '"' : x; };
  const rows = [['Person', ...t.periods, 'Hours', 'Billable', 'Unbilled'], ...t.people.map(p => [p.name, ...p.by_period, p.hours, p.billable_hours, p.unbilled_hours]), ['Total', ...t.total.by_period, t.total.hours, t.total.billable_hours, t.total.unbilled_hours]];
  const url = URL.createObjectURL(new Blob(['﻿' + rows.map(r => r.map(cellText).join(';')).join('\r\n') + '\r\n'], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a'); a.href = url; a.download = `timesheet-${t.project_id}-${t.group}.csv`; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
};
A.editTask = el => {
  const t = el.dataset.id ? S.d.tasks.find(x => x.id === el.dataset.id) : { project_id: el.dataset.proj };
  openForm({ title: t.id ? 'Edit task' : 'New task', vals: t, fields: [{ k: 'name', l: 'Task name' }, { k: 'rate', l: 'Hourly rate (€) – optional', t: 'number', m: true, h: 'Overrides project and customer rate' }],
    save: async v => { if (!v.name) throw new Error('Name required'); await save('tasks', v); render(); },
    del: t.id ? async () => { await api('DELETE', 'tasks/' + t.id); await loadAll(['tasks']); render(); } : null });
};

/* ================= OFFERS & INVOICES ================= */
/** "Not sent" invoices whose VAT month (calendar month) or year has ended (docs/specs/alpha9-fixes.md G). Warns only. */
const finalPastPeriod = (d, today = todayISO()) => d.status === 'final' && !!d.date && d.date < today.slice(0, 7) + '-01';
const finalPastYear = (d, today = todayISO()) => finalPastPeriod(d, today) && d.date.slice(0, 4) < today.slice(0, 4);
function finalPastText(n, m) {
  return `${n} finalized ${n === 1 ? 'invoice' : 'invoices'} not sent although their VAT month has ended. Mark them as sent or cancel them before your VAT return.`
    + (m ? ` ${m} of them ${m === 1 ? 'is' : 'are'} from an earlier year: resolve them before the year-end closing.` : '');
}
function finalPastBanner() {
  if (!can('invoices')) return '';
  const late = (S.d.invoices || []).filter(i => finalPastPeriod(i)), n = late.length;
  if (!n) return '';
  const m = late.filter(i => finalPastYear(i)).length;
  return `<div class="banner ${m ? 'bad' : 'warn'}" data-banner="final-past-period"><a href="#/sales/invoices">${esc(finalPastText(n, m))}</a></div>`;
}

PAGES.sales = async (tab = 'invoices') => {
  await loadAll(['offers', 'order_confirmations', 'invoices', 'customers', 'projects', 'entries']);
  await DS.load();   // document scan: the scans that wait for a check (docscan.js)
  const rep = await api('GET', 'project-report'), unbilled = Money.sum(Object.values(rep).map(r => r.unbilled_revenue));
  const rows = (S.d[tab] || []).map(d => [tab, d]);
  const sum = (f) => Money.sum(S.d.invoices.filter(f).map(docTotal));
  const sumOpen = (f) => Money.sum(S.d.invoices.filter(f).map(i => invOpenAmount(i) ?? docTotal(i)));   // what is still owed
  return `<div class="head"><div><h1>Offers & Invoices</h1><div class="muted">Offer → order → confirmation → contract → invoice.</div></div><div class="row tight" style="flex:none">${DS.uploadButton()}<button data-a="newDoc" data-coll="offers">+ Offer</button><button class="primary" data-a="newDoc" data-coll="invoices">+ Invoice</button></div></div>
  ${DS.pageTop()}${DS.flaggedSection()}<div class="grid g3"><div class="card kpi warn"><div class="l">Unbilled work</div><div class="v">${eur(unbilled)}</div><a data-a="billTime" class="small">Invoice tracked time →</a></div><div class="card kpi"><div class="l">Outstanding</div><div class="v">${eur(Money.sum(S.d.invoices.map(invOpenDue)))}</div></div><div class="card kpi bad"><div class="l">Overdue</div><div class="v">${eur(sumOpen(i => isOverdue(i)))}</div></div></div>
  ${finalPastBanner()}
  <div class="tabs"><a href="#/sales/invoices" class="${tab === 'invoices' ? 'on' : ''}">Invoices</a><a href="#/sales/offers" class="${tab === 'offers' ? 'on' : ''}">Offers</a>${can('offers') ? `<a href="#/sales/order_confirmations" class="${tab === 'order_confirmations' ? 'on' : ''}">Order confirmations</a>` : ''}</div><div class="card">${docTable(rows)}</div>`;
};
A.newDoc = el => { location.hash = `#/doc/${el.dataset.coll}/new${el.dataset.cust ? '-' + el.dataset.cust : ''}`; };
A.billTime = el => {
  openForm({
    title: 'Create invoice from tracked time', saveLabel: 'Create draft',
    vals: { customer_id: el?.dataset?.cust || '' }, fields: [{ k: 'customer_id', l: 'Customer', t: 'select', o: [['', '— choose a customer —'], ...S.d.customers.map(c => [c.id, c.name])] }, { k: 'from', l: 'From', t: 'date', row: 1 }, { k: 'to', l: 'To', t: 'date', row: 1 }],
    note: '<p class="muted small">All unbilled, billable time of the chosen customer’s projects is grouped by project, task and rate. An invoice goes to one customer only; internal projects are never billed.</p>',
    save: async v => { if (!v.customer_id) throw new Error('Choose a customer'); const inv = await api('POST', 'invoices/from-time', { customer_id: v.customer_id || null, from: v.from || null, to: v.to || null }); location.hash = '#/doc/invoices/' + inv.id; }
  });
};

/* Step buttons of an invoice / order confirmation (spec W): Back, Next (primary), Cancel; a button without a step is not shown. */
function stepButtons(coll, d) {
  const isInv = coll === 'invoices', st = d.status, b = [], issued = !!d.issued;   // issued: the invoice has its snapshot (sent); credit notes and payments correct it
  if (isInv && isBoss() && ['sent', 'cancelled'].includes(st) && !issued) b.push('<button data-a="docReopen">← Back to not sent…</button>');
  if (isInv && st === 'paid' && !issued) b.push('<button data-a="docMarkUnpaid">← Mark unpaid</button>');
  if (!isInv && st === 'cancelled') b.push('<button data-a="docUndoCancel">← Undo cancel</button>');
  if (st === 'final') b.push('<button class="primary" data-a="docMarkSent">Mark as sent</button>');
  if (isInv && st === 'sent') b.push('<button class="primary" data-a="docMarkPaid">Mark as paid</button>');
  if (st === 'final' || (st === 'sent' && !(isInv && issued))) b.push('<button class="danger" data-a="docCancel">Cancel</button>');   // an issued invoice is cancelled with a storno credit note
  return b.join('');
}
let DOC = null;
/** An issued invoice (numbered, not a draft) is frozen (credit-notes-payments.md 2.1). */
const isFrozen = d => !!d && d.coll === 'invoices' && !!d.id && (d.kind === 'credit_note' || (!!d.number && d.status !== 'draft' && d.status !== 'final'));
/** Tax treatment of an invoice (spec 5): standard or eu_b2b_service; small_business is set by the year and shown fixed. */
function taxField(d, frozen, smallYear) {
  const cur = d.tax_treatment || 'standard', fixed = smallYear || cur === 'small_business';
  const names = { standard: 'Standard (with VAT)', eu_b2b_service: 'EU B2B service (reverse charge, 0 % VAT)', small_business: 'Small business (§ 19 UStG)' };
  if (fixed || frozen) return `<div class="field"><label>Tax treatment</label><select id="d_tt" disabled><option>${esc(names[fixed ? 'small_business' : cur] || cur)}</option></select>${fixed && !frozen ? '<div class="small muted">Set by the year: small business.</div>' : ''}</div>`;
  return `<div class="field"><label>Tax treatment</label><select id="d_tt">${['standard', 'eu_b2b_service'].map(v => `<option value="${v}" ${v === cur ? 'selected' : ''}>${esc(names[v])}</option>`).join('')}</select>${cur === 'eu_b2b_service' ? '<div class="small muted">Needs an EU VAT id (not DE) at the customer.</div>' : ''}</div>`;
}
let PAY_WARN = { id: null, list: [] };   // warnings of the last payment action (overpayment, vat_drift), for this invoice
/** Payments panel of an issued invoice: derived amounts, the payment list, record / reverse. Money is only formatted and summed with Money. */
function paymentsPanel(d) {
  const m = v => (v === null || v === undefined ? null : Money.str(v)), amt = v => (v === null ? '—' : eur(v));   // a credit note has no open amount
  const paid = m(d.paid_amount), credited = m(d.credited_amount), open = m(d.open_amount), isCn = d.kind === 'credit_note';
  const pays = d.payments || [], reversed = new Set(pays.filter(p => p.reverses_id).map(p => p.reverses_id));
  const warns = PAY_WARN.id === d.id ? PAY_WARN.list : [];
  const rows = pays.map(p => `<tr data-pay="${esc(p.id || 'legacy')}"><td class="nowrap">${fmtDate(p.date)}</td><td class="num">${eur(p.amount)}</td><td>${esc(p.kind || '')}</td><td>${esc(p.method || '')}</td><td class="small muted">${esc(p.note || '')}</td><td>${['payment', 'refund'].includes(p.kind) && !reversed.has(p.id) ? `<button class="sm" data-a="payReverse" data-id="${esc(p.id || '')}">Reverse</button>` : ''}</td></tr>`).join('');
  return `<div class="card" id="pay_panel"><h2>Payments</h2>
    ${warns.map(w => `<div class="banner" data-warn="${esc(w.code)}">${esc(w.message)}</div>`).join('')}
    <div class="grid g4"><div class="kpi"><div class="l">Total</div><div class="v small" id="pay_total">${[open, paid, credited].includes(null) ? '—' : eur(Money.sum([open, paid, credited]))}</div></div><div class="kpi"><div class="l">Paid</div><div class="v small" id="pay_paid">${amt(paid)}</div></div><div class="kpi"><div class="l">Credited</div><div class="v small" id="pay_credited">${amt(credited)}</div></div><div class="kpi ${open !== null && Money.cmp(open, 0) > 0 ? 'warn' : ''}"><div class="l">Open</div><div class="v small" id="pay_open">${amt(open)}</div></div></div>
    <div class="small muted" style="margin:6px 0">Status: <b id="pay_status">${esc(d.status)}</b>${d.paid_date ? ' · paid on ' + fmtDate(d.paid_date) : ''}</div>
    ${rows ? `<table id="pay_list"><tr><th>Date</th><th class="num">Amount</th><th>Kind</th><th>Method</th><th>Note</th><th></th></tr>${rows}</table>` : '<div class="empty">No payments yet.</div>'}
    ${isCn ? '' : '<button class="sm primary" data-a="payRecord" style="margin-top:8px">Record payment</button>'}</div>${isCn ? '' : creditPanel(d)}`;
}
/** Credit notes of an issued invoice and the actions that issue them (credit-notes-payments.md 3, 4). */
function creditPanel(d) {
  const open = invOpenAmount(d), cns = d.credit_notes || [];
  const canCredit = d.status !== 'cancelled' && Money.cmp(remainingGross(d), 0) > 0, canOpen = open !== null && Money.cmp(open, 0) > 0;
  const rows = cns.map(n => `<tr data-cn="${esc(n.id || '')}"><td>${n.number ? `<a href="${esc(api.url('invoices/' + n.id + '/pdf'))}" target="_blank" class="cn-pdf">${esc(n.number)}</a>` : '<span class="muted">write-off</span>'}</td><td class="nowrap">${fmtDate(n.date)}</td><td>${esc(cnKindLabel(n.credit_kind))}</td><td class="cn-reason">${esc(n.reason || '')}</td><td class="num">${eur(n.gross)}</td></tr>`).join('');
  return `<div class="card" id="cn_panel"><h2>Credit notes</h2>
    ${isWrittenOff(d) ? '<div class="small muted" style="margin-bottom:6px">This invoice is <span class="pill">written off</span>: nothing is open any more.</div>' : ''}
    ${rows ? `<table id="cn_list"><tr><th>No.</th><th>Date</th><th>Kind</th><th>Reason</th><th class="num">Gross</th></tr>${rows}</table>` : '<div class="empty">No credit notes yet.</div>'}
    <div class="row tight" style="margin-top:8px;flex-wrap:wrap">
      ${canCredit ? '<button class="sm" data-a="cnStorno">Cancel (storno)</button><button class="sm" data-a="cnPartial">Partial credit</button>' : ''}
      ${canOpen ? '<button class="sm" data-a="cnWriteOff">Write off</button><button class="sm" data-a="cnSettle">Settle with discount</button>' : ''}</div></div>`;
}
/** Gross still creditable: invoice gross minus what was credited. */
function remainingGross(d) {
  const gross = Money.str(d.issued && d.issued.gross != null ? d.issued.gross : docTotal(d)), cr = d.credited_amount == null ? '0.00' : Money.str(d.credited_amount);
  return Money.sum([gross, negMoney(cr)]);
}
PAGES.doc = async (coll, id) => {
  await loadAll(['customers', 'projects', 'users', 'offers', 'invoices', 'order_confirmations', 'contracts']);
  const s = S.settings, isInv = coll === 'invoices', isOc = coll === 'order_confirmations', isOffer = coll === 'offers', kindName = isInv ? 'invoice' : isOc ? 'order confirmation' : 'offer';
  const route = coll + '/' + id;
  if (id.startsWith('new')) {
    if (!DOC || DOC.__route !== route) {   // keep the in-progress draft across re-renders (add/delete line)
      DOC = { __route: route, coll, customer_id: id.slice(4) || '', date: todayISO(), status: 'draft', lines: [{ description: '', qty: 1, unit: 'h', price: s.default_rate ?? '0' }], template_id: s.default_template, vat_rate: s.vat_rate };
      SUGGESTED_RATE = suggestedRate(DOC.customer_id, null); DOC.lines[0].price = SUGGESTED_RATE; AUTO_PRICED.add(DOC.lines[0]);
    }
  } else if (!DOC || DOC.id !== id || DOC.coll !== coll) {
    const rec = (S.d[coll] || []).find(x => x.id === id);
    if (!rec) { DOC = null; return `<div class="card"><h2>Not found</h2><p class="muted">This ${kindName} does not exist (any more).</p><a href="#/sales/${coll}">← Back to ${kindName}s</a></div>`; }
    DOC = { coll, ...rec, lines: rec.lines || [] };
  }
  const d = DOC, isFinal = d.status === 'final', locked = d.number && d.status !== 'draft' && !isFinal, isNew = !d.id;
  let nextNoHTML = '';
  if (isOffer && d.id && d.number) await loadClosing();
  if (d.status === 'draft' && !d.number && can('settings', 'write') && scopeOf('settings') === 'all') {
    try { const pv = await api('GET', 'numbering/preview?type=' + (isInv ? 'invoice' : isOc ? 'order_confirmation' : 'offer')); if (pv?.next?.[0]) nextNoHTML = ` The next number is currently <b>${esc(pv.next[0])}</b> (<a href="#/numbering">change numbering</a>).`; } catch (e) { /* keep the plain banner */ }
  }
  const frozen = isFrozen(d), fz = frozen ? 'disabled' : '';   // an issued invoice: only the labels, due date, notes, reference change
  let smallYear = false;   // the year's regime sets small_business on a document; it is not chosen (credit-notes-payments.md 5)
  if (isInv && !frozen) {
    try { const ys = await api('GET', 'accounting/years'), y = ys.find(r => String(r.year) === String(d.date || '').slice(0, 4)); smallYear = y ? !!y.small_business : !!s.kleinunternehmer; } catch { smallYear = !!s.kleinunternehmer; }
  }
  const opt = (arr, cur) => arr.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`).join('');
  const klein = s.kleinunternehmer;
  const statuses = [['sent', 'Sent'], ['accepted', 'Accepted'], ['rejected', 'Rejected']];   // offers only: invoices and order confirmations use step buttons
  const plan = d.plan || {};
  const contract = isOffer && d.id ? (S.d.contracts || []).find(c => c.offer_id === d.id) : null;
  const canPo = isOffer && d.id && d.number && ['sent', 'accepted'].includes(d.status);
  const liveOc = isOffer && d.id ? (S.d.order_confirmations || []).find(o => o.offer_id === d.id && o.status !== 'cancelled') : null;
  const hasProject = isOffer && d.id && (S.d.projects || []).some(p => p.offer_id === d.id);
  const canAccept = isOffer && d.id && d.number && (d.status === 'sent' || (d.status === 'accepted' && !contract && !hasProject && (!d.project_id || (d.plan && d.plan.start)))) && (can('contracts') || d.status !== 'accepted');
  const heading = isInv ? 'Invoice' : isOc ? 'Order confirmation' : 'Offer';
  return `<div class="head"><div><a href="#/sales/${coll}" class="small">← ${isInv ? 'Invoices' : isOc ? 'Order confirmations' : 'Offers'}</a><h1>${heading} ${esc(d.number || '')} ${d.id ? statusPill(coll, d) : '<span class="pill warn">draft – not saved yet</span>'}</h1></div>
    <div class="row tight" style="flex:none">${d.id ? `<button data-a="docPdf">Preview PDF</button>` : ''}<button class="${d.number ? '' : 'primary'}" data-a="docSave">${d.status === 'draft' ? 'Save draft' : 'Save'}</button>
    ${d.id && d.number && (isInv || isOc) ? stepButtons(coll, d) : ''}
    ${d.id && !d.number ? `<button class="primary" data-a="docFinalize">Finalize & number</button>` : ''}${d.id && !d.number ? `<button class="danger" data-a="docDelete">Delete draft</button>` : ''}${d.id && d.number && isOffer ? `<select style="width:auto" data-change="docStatus"><option value="">Set status…</option>${opt(statuses, '')}</select>` : ''}
    ${canPo ? `<button data-a="docRecordPo">${d.po_number ? 'Change order (PO)…' : 'Record order (PO)…'}</button>` : ''}${isOffer && d.po_number && !liveOc ? `<button data-a="docToOc">→ Order confirmation</button>` : ''}
    ${canAccept ? `<button data-a="docAccept">Create contract &amp; project</button>` : ''}${d.id && isOffer ? `<button data-a="docToInvoice">→ Invoice</button>` : ''}</div></div>
  ${isOffer && d.id && d.number ? progressStrip(d, contract) : ''}
  ${d.po_number ? `<div class="small" data-po-line>Customer order <b>${esc(d.po_number)}</b>${d.po_date ? ' of ' + esc(fmtDate(d.po_date)) : ''}${d.po_attachment && can('attachments') ? ` · <a href="${api.url('attachments/' + encodeURIComponent(d.po_attachment))}" target="_blank" rel="noopener">View the order file</a>` : ''}</div>` : ''}
  ${d.status === 'draft' && !d.number ? `<div class="banner info">This is a <b>draft</b>: it has no number yet, is not counted in revenue or planning, and the PDF is marked as a draft. It gets its ${kindName} number when you press <b>Finalize &amp; number</b>.${nextNoHTML}</div>` : ''}
  ${(isInv || isOc) && isFinal ? `<div class="banner info">Finalized as ${esc(d.number)}, not sent yet. You can still change it. Press Mark as sent once you have sent it.</div>` : ''}
  ${frozen ? '<div class="banner info" id="d_frozen">Issued invoices are frozen; issue a credit note to correct one. Only the status label, due date, reference and notes can still be changed.</div>' : ''}
  ${isInv && isFinal && finalPastPeriod(d) ? `<div class="banner ${finalPastYear(d) ? 'bad' : 'warn'}">${esc(finalPastText(1, finalPastYear(d) ? 1 : 0))}</div>` : ''}
  ${locked && !frozen ? '<div class="banner">This document has a number and was probably sent. Changing it now changes the PDF – only edit for corrections.</div>' : ''}
  <div class="card"><div class="grid g3"><div class="field"><label>Customer</label><select id="d_cust" ${fz}>${opt([['', '— choose —'], ...S.d.customers.map(c => [c.id, c.name])], d.customer_id)}</select></div>
    <div class="field"><label>Project</label><select id="d_proj" ${fz}>${opt(projectOptions(true, d.customer_id || '', d.project_id, true), d.project_id || '')}</select></div><div class="field"><label>Title / subject</label><input id="d_title" ${fz} value="${esc(d.title || '')}"></div>
    <div class="field"><label>Date</label><input type="date" id="d_date" ${fz} value="${esc(d.date || '')}"></div>
    ${isOc ? '' : isInv ? `<div class="field"><label>Due date</label><input type="date" id="d_due" value="${esc(d.due_date || '')}"></div>${taxField(d, frozen, smallYear)}` : `<div class="field"><label>Valid until</label><input type="date" id="d_valid" value="${esc(d.valid_until || '')}"></div>`}
    <div class="field"><label>Service period from</label><input type="date" id="d_sf" ${fz} value="${esc(d.service_from || '')}"></div><div class="field"><label>to</label><input type="date" id="d_st" ${fz} value="${esc(d.service_to || '')}"></div>
    <div class="field"><label>Your reference / PO number</label><input id="d_ref" value="${esc(d.reference || '')}"></div>
    <div class="field"><label>Template</label><select id="d_tpl" ${fz}>${opt(S.templates.map(t => [t.id, t.name]), d.template_id)}</select></div>
    <div class="field"><label>Language</label><select id="d_lang" ${fz}>${opt([['', 'Template default'], ['de', 'Deutsch'], ['en', 'English']], d.language || '')}</select></div>
    ${klein ? '' : `<div class="field"><label>Default VAT %</label><input type="number" id="d_vat" ${fz} value="${esc(d.vat_rate ?? s.vat_rate)}"></div>`}</div></div>
  <div class="card"><h2>Items</h2><table class="lines"><tr><th>Description</th><th style="width:80px">Qty</th><th style="width:70px">Unit</th><th style="width:110px">Unit price €</th>${klein ? '' : '<th style="width:70px">VAT %</th>'}<th class="num" style="width:110px">Amount</th><th></th></tr>
    ${d.lines.map((l, i) => `<tr><td><input data-l="${i}" data-k="description" ${fz} value="${esc(l.description)}" placeholder="What did you deliver?"></td><td><input data-l="${i}" data-k="qty" type="number" step="any" ${fz} value="${esc(l.qty)}"></td><td><input data-l="${i}" data-k="unit" ${fz} value="${esc(l.unit)}"></td><td><input data-l="${i}" data-k="price" type="text" inputmode="decimal" ${fz} value="${esc(l.price)}"></td>${klein ? '' : `<td><input data-l="${i}" data-k="vat" type="number" ${fz} value="${esc(l.vat ?? '')}" placeholder="${esc(d.vat_rate ?? s.vat_rate)}"></td>`}<td class="num" id="amt${i}">${eur(Money.fromCents(Money.lineCents(l.qty, l.price)))}</td><td>${frozen ? '' : `<button class="ghost sm" data-a="delLine" data-i="${i}">✕</button>`}</td></tr>`).join('')}</table>
    ${frozen ? '' : `<button class="sm" data-a="addLine" style="margin-top:8px">+ Add line</button>${isInv ? ' <button class="sm" data-a="billTimeInto">+ Add unbilled time…</button>' : ''}`}
    <div class="right" id="d_totals" style="margin-top:12px"></div></div>
  <div class="card"><div class="grid g2"><div class="field"><label>Intro text (empty = from template)</label><textarea id="d_intro" rows="4" ${fz}>${esc(d.intro || '')}</textarea></div><div class="field"><label>Closing text (empty = from template)</label><textarea id="d_outro" rows="4" ${fz}>${esc(d.outro || '')}</textarea></div></div>
    <div class="field"><label>Internal notes (not printed)</label><textarea id="d_notes" rows="2">${esc(d.notes || '')}</textarea></div></div>
  ${frozen ? paymentsPanel(d) : ''}
  ${isInv || isOc ? '' : `<div class="card"><h2>Planning (optional)</h2><div class="muted small" style="margin-bottom:8px">When should this work happen? Enter hours per week or total hours, not both; without hours, the offer's hour lines are booked on acceptance. While the offer is open, it shows up in the planning Overview as possible work; once accepted it becomes a contract.</div><div class="row"><div><label>Start</label><input type="date" id="p_s" value="${esc(plan.start || '')}"></div><div><label>End</label><input type="date" id="p_e" value="${esc(plan.end || '')}"></div><div><label>Hours per week</label><input type="number" min="0" step="any" id="p_hpw" value="${esc(plan.hours_per_week ?? '')}"></div><div><label>or total hours</label><input type="number" min="0" step="any" id="p_tot" value="${esc(plan.total_hours ?? '')}"></div></div></div>`}`;
};
// Hourly rate for a new document: project > customer > your default (the same order the time entries use).
const AUTO_PRICED = new WeakSet();   // lines whose price was set by us, not typed by hand
let SUGGESTED_RATE = null;   // set only while editing a new, unsaved document; saved documents are never repriced
/* Effective hourly rate: project, then customer, then the user's rate, then the user's default, then the settings default. null when none is set. */
function effectiveRate(customerId, projectId) {
  const pick = x => (x === null || x === undefined || x === '' ? null : Money.str(x));   // a decimal string, never a float
  return pick(S.d.projects.find(p => p.id === projectId)?.rate) ?? pick(S.d.customers.find(c => c.id === customerId)?.rate)
    ?? pick(S.me?.rate) ?? pick(S.me?.default_rate) ?? pick(S.settings.default_rate);
}
function suggestedRate(customerId, projectId) { return effectiveRate(customerId, projectId) ?? '0'; }
function repriceNewDoc() {
  if (!DOC || DOC.id || SUGGESTED_RATE === null) return;
  syncDoc();
  const rate = suggestedRate(DOC.customer_id, DOC.project_id);
  let changed = false;   // only lines we priced ourselves are touched, never a price typed by hand
  DOC.lines.forEach((l, i) => {
    if (!AUTO_PRICED.has(l) || rate === SUGGESTED_RATE) return;
    l.price = rate; changed = true;
    const inp = document.querySelector(`[data-l="${i}"][data-k="price"]`); if (inp) inp.value = rate;
  });
  SUGGESTED_RATE = rate; if (changed) recalcDoc();   // in place: an async re-render here would drop what is typed while it loads
}
const _origDoc = PAGES.doc;
PAGES.doc = async (...a) => {
  const h = await _origDoc(...a);
  render.after = () => {
    recalcDoc();
    $('#d_cust')?.addEventListener('change', e => { refreshProjectSelect($('#d_proj'), e.target.value, true); repriceNewDoc(); });
    $('#d_proj')?.addEventListener('change', repriceNewDoc);
  };
  return h;
};
/** A typed unit price as the decimal string the API takes; text that is not a valid amount is kept as typed (the totals
 *  count it as 0) and refused when the document is saved. */
const docPrice = text => { const r = Money.parseInput(text); return r.ok ? (r.value ?? '0') : String(text); };
function syncDoc() {
  if (!DOC || !$('#d_cust')) return;
  const g = i => $('#' + i)?.value, d = DOC;
  if (isFrozen(d)) { Object.assign(d, { due_date: g('d_due') || null, reference: g('d_ref'), notes: g('d_notes') }); return; }   // frozen: nothing else is read back
  Object.assign(d, { customer_id: g('d_cust'), project_id: g('d_proj') || null, title: g('d_title'), date: g('d_date'), service_from: g('d_sf') || null, service_to: g('d_st') || null, reference: g('d_ref'), template_id: g('d_tpl'), language: g('d_lang'), intro: g('d_intro'), outro: g('d_outro'), notes: g('d_notes') });
  if (d.coll === 'invoices') Object.assign(d, { due_date: g('d_due') || null, ...($('#d_tt') && !$('#d_tt').disabled ? { tax_treatment: g('d_tt') } : {}) }); else if (d.coll === 'order_confirmations') { /* no due date, validity or plan */ } else Object.assign(d, { valid_until: g('d_valid') || null, plan: g('p_s') && g('p_e') ? { start: g('p_s'), end: g('p_e'), hours_per_week: +g('p_hpw') > 0 ? +g('p_hpw') : null, total_hours: +g('p_hpw') > 0 ? null : +g('p_tot') > 0 ? +g('p_tot') : null } : null });
  if ($('#d_vat')) d.vat_rate = +g('d_vat');
  document.querySelectorAll('[data-l]').forEach(inp => { const l = d.lines[+inp.dataset.l], k = inp.dataset.k; l[k] = k === 'price' ? docPrice(inp.value) : ['qty', 'vat'].includes(k) ? (inp.value === '' ? (k === 'vat' ? null : 0) : parseFloat(inp.value)) : inp.value; });
}
function recalcDoc() {
  syncDoc(); const d = DOC; if (!d || !$('#d_totals')) return;
  const klein = S.settings.kleinunternehmer, t = Money.totals(d, S.settings);   // exact cents, half-up VAT per rate
  t.lines.forEach((c, i) => { const el = $('#amt' + i); if (el) el.textContent = eur(Money.fromCents(c)); });
  const vat = Object.entries(t.vat).filter(([r]) => +r);
  $('#d_totals').innerHTML = `Net <b>${eur(Money.fromCents(t.net))}</b>${vat.map(([r, c]) => ` · VAT ${r}% ${eur(Money.fromCents(c))}`).join('')} · <span style="font-size:20px">Total <b>${eur(Money.fromCents(t.gross))}</b></span>${klein ? '<div class="small muted">Kleinunternehmer (§19 UStG): no VAT charged.</div>' : ''}`;
}
document.addEventListener('input', e => {
  if (!e.target.closest('[data-l],#d_vat')) return;
  if (e.target.dataset?.k === 'price' && DOC?.lines) AUTO_PRICED.delete(DOC.lines[+e.target.dataset.l]);   // typed by hand
  recalcDoc();
});
A.addLine = () => {
  syncDoc();
  const line = { description: '', qty: 1, unit: 'h', price: DOC.id ? S.settings.default_rate ?? '0' : suggestedRate(DOC.customer_id, DOC.project_id) };
  if (!DOC.id) AUTO_PRICED.add(line);
  DOC.lines.push(line); render();
};
A.delLine = el => { syncDoc(); DOC.lines.splice(+el.dataset.i, 1); render(); };
/** Warnings are response-only; never echo them back into a PUT body. */
function stripWarnings(o) { delete o.sanity_warnings; delete o.planning_warnings; return o; }
/** Fields the server derives (credit-notes-payments.md 2.3): never sent back. */
const DERIVED_INVOICE = ['paid_amount', 'credited_amount', 'open_amount', 'payments', 'credit_notes', 'creditable'];
async function persistDoc(setStatus) {
  syncDoc(); const d = DOC;
  if (!d.customer_id) throw new Error('Choose a customer first');
  d.lines.forEach((l, i) => { const r = Money.parseInput(l.price); if (!r.ok) throw new Error(`Line ${i + 1}, unit price: ${r.error}`); });
  let body;
  if (isFrozen(d)) { body = { id: d.id, due_date: d.due_date || null, reference: d.reference || '', notes: d.notes || '' }; if (setStatus) body.status = setStatus; }   // frozen: never the whole record
  else {
    const { coll: _c, __route, ...rest } = d; body = stripWarnings(rest);
    if (setStatus) body.status = setStatus;
    if (d.coll === 'invoices') DERIVED_INVOICE.forEach(k => delete body[k]);
  }
  const coll = d.coll;
  const r = await api.upsert(coll, body); DOC = { coll, ...stripWarnings({ ...r }) };
  await loadAll([coll]); return r;
}
A.docSave = async () => { const wasNew = !DOC.id; const r = await persistDoc(); toast('Saved'); if (wasNew) location.hash = `#/doc/${DOC.coll}/${r.id}`; else render(); };
A.docFinalize = async () => {
  await persistDoc();
  const url = `${DOC.coll}/${DOC.id}/finalize`;
  let r;
  try { r = await api('POST', url); }
  catch (e) {
    // numbering.date_order, side "before": the draft is dated before an issued invoice; offer to move the date to suggested_date.
    // Side "after" or missing fields: the error toast with the message. Only the structured body fields are read, never the message.
    const d = e.data;
    const ok = e.status === 409 && d?.code === 'numbering.date_order' && d.side === 'before' && d.bound_number && d.bound_date && d.suggested_date;
    if (!ok) throw e;
    const nd = d.suggested_date;
    if (!confirm(`The invoice date is before the last issued invoice (${d.bound_number}, ${d.bound_date}). Set the date to ${nd} and finalize?`)) return;
    const inp = $('#d_date'); if (inp) inp.value = nd; else DOC.date = nd;
    await persistDoc();
    r = await api('POST', url);
  }
 DOC = { coll: DOC.coll, ...stripWarnings({ ...r }) }; toast(r.status === 'final' ? `Finalized as ${r.number} – not sent yet` : 'Finalized as ' + r.number); await loadAll([DOC.coll]); location.hash = `#/doc/${DOC.coll}/${r.id}`; render(); };
A.docDelete = async () => {
  if (!window.confirm('Delete this draft? This cannot be undone.')) return;
  const coll = DOC.coll;
  await api('DELETE', `${coll}/${DOC.id}`);
  await loadAll([coll]);
  location.hash = `#/sales/${coll}`;
};
A.docPdf = async () => { await persistDoc(); window.open(api.url(`${DOC.coll}/${DOC.id}/pdf`), '_blank'); };
A.docMarkSent = async () => { await persistDoc('sent'); toast('Marked as sent'); render(); };
A.docReopen = async () => {
  const reason = (window.prompt('Only if this invoice never left your hands. Reason (kept in the numbering history):') || '').trim();
  if (!reason) return;
  const r = await api('POST', `invoices/${DOC.id}/reopen`, { reason });
  DOC = { coll: 'invoices', ...stripWarnings({ ...r }) };
  await loadAll(['invoices']); toast('Back to not sent'); render();
};
A.invoiceProject = async el => {
  const inv = await api('POST', 'invoices/from-time', { project_id: el.dataset.id });   // errors show as a toast through guard()
  await loadAll(['invoices', 'entries']); location.hash = '#/doc/invoices/' + inv.id;
};
A.docMarkPaid = async () => {   // the server turns "paid" into a payment of the open amount dated today; other dates / partial amounts: payments panel
  await persistDoc('paid'); toast('Marked as paid'); render();
};
A.docMarkUnpaid = async () => {
  if (!confirm('Mark invoice ' + DOC.number + ' as unpaid? The payment date is cleared.')) return;
  syncDoc(); DOC.paid_date = null;
  const pd = $('#d_paid'); if (pd) pd.value = '';
  await persistDoc('sent'); toast('Marked as unpaid'); render();
};
A.docCancel = async () => {
  const inv = DOC.coll === 'invoices';
  if (!confirm(inv ? `Cancel invoice ${DOC.number}? It keeps its number; the PDF is stamped STORNIERT.` : `Cancel order confirmation ${DOC.number}? It keeps its number.`)) return;
  await persistDoc('cancelled'); toast('Cancelled'); render();
};
A.docUndoCancel = async () => { await persistDoc('sent'); toast('Cancel undone'); render(); };
A.docStatus = async el => {
  if (!el.value) return;
  syncDoc();
  await persistDoc(el.value); toast('Status: ' + el.value); render();
};
A.docAccept = async () => { await persistDoc(); const r = await api('POST', `offers/${DOC.id}/accept`); await loadAll(['offers', 'projects', 'contracts']); DOC = null; toast('Accepted – project' + (r.contract ? ' and contract' : '') + ' created'); location.hash = '#/project/' + r.project.id; };
A.docToInvoice = async () => { await persistDoc(); const r = await api('POST', `offers/${DOC.id}/to-invoice`); DOC = null; await loadAll(['invoices']); location.hash = '#/doc/invoices/' + r.id; };
/** Record a payment or refund (POST invoices/{id}/payments); the amount is parsed with Money, the server does the maths. */
A.payRecord = () => {
  const d = DOC, open = d.open_amount == null ? null : Money.str(d.open_amount);
  openForm({
    title: 'Record payment', saveLabel: 'Record', vals: { date: todayISO(), amount: open !== null && Money.cmp(open, 0) > 0 ? open : '', kind: 'payment', method: 'bank', note: '' },
    fields: [{ k: 'date', l: 'Date', t: 'date', row: 1 }, { k: 'amount', l: 'Amount €', m: true, row: 1 }, { k: 'kind', l: 'Kind', t: 'select', o: [['payment', 'Payment'], ['refund', 'Refund']], row: 2 }, { k: 'method', l: 'Method', t: 'select', o: [['bank', 'Bank'], ['cash', 'Cash']], row: 2 }, { k: 'note', l: 'Note' }],
    save: async v => {
      const a = Money.parseInput(v.amount);
      if (!a.ok || a.value === null) throw new Error(a.ok ? 'Enter the amount' : a.error);
      if (!v.date) throw new Error('Enter the date');
      await payResult(await api('POST', `invoices/${d.id}/payments`, { date: v.date, amount: a.value, kind: v.kind, method: v.method, note: (v.note || '').trim() || null }), 'Payment recorded');
    }
  });
};
/** A credit-note action: the dialog is the confirmation (it states what will happen); API errors show as a message (toast). */
function cnDialog({ title, saveLabel, note, fields, vals, save }) {
  openForm({ title, saveLabel, vals, fields, note: `<p class="small" id="cn_confirm">${note}</p>`, save });
}
const cnReason = [{ k: 'reason', l: 'Reason', t: 'area', rows: 2 }];
const needReason = v => { if (!(v.reason || '').trim()) throw new Error('Enter a reason'); if (!v.date) throw new Error('Enter the date'); };
async function cnResult(msg) {
  const inv = await api('GET', `invoices/${DOC.id}`);
  DOC = { coll: 'invoices', ...stripWarnings({ ...inv }) };
  PAY_WARN = { id: DOC.id, list: [] };
  await loadAll(['invoices']); toast(msg); render();
}
A.cnStorno = () => {
  const d = DOC, rest = remainingGross(d);
  cnDialog({ title: 'Cancel invoice (storno)', saveLabel: 'Issue cancellation', note: `This issues a cancellation credit note for the remaining <b>${esc(eur(rest))}</b> and cancels the invoice. It cannot be undone.`,
    vals: { date: todayISO(), reason: '' }, fields: [{ k: 'date', l: 'Date', t: 'date' }, ...cnReason],
    save: async v => { needReason(v); await api('POST', `invoices/${d.id}/credit-notes`, { credit_kind: 'storno', date: v.date, reason: v.reason.trim() }); await cnResult('Invoice cancelled'); } });
};
A.cnPartial = () => {
  const d = DOC, rates = Object.entries((d.issued && d.issued.rates) || {}).sort((a, b) => Number(a[0]) - Number(b[0]));
  if (!rates.length) { toast('This invoice has no VAT rate groups', true); return; }
  const cr = d.creditable || {};   // the server's net still creditable per rate (decimal strings)
  const fields = [{ k: 'date', l: 'Date', t: 'date' }, ...rates.map(([r, g], i) => ({ k: 'amt' + i, l: `Net to credit at ${r} % VAT € (invoice net ${eur(g.net)}, still creditable ${eur(cr[r] != null ? cr[r] : g.net)})`, m: true })), ...cnReason];
  cnDialog({ title: 'Partial credit note', saveLabel: 'Issue credit note', note: 'This issues a credit note for the net amounts you enter per VAT rate; the server adds the VAT. It cannot be undone.',
    vals: { date: todayISO(), reason: '', ...Object.fromEntries(rates.map(([r], i) => [`amt${i}`, cr[r] != null && Money.cmp(cr[r], 0) > 0 ? Money.str(cr[r]).replace('.', ',') : ''])) }, fields,
    save: async v => {
      needReason(v);
      const amounts = {};
      rates.forEach(([r], i) => { const a = v['amt' + i]; if (a !== null && a !== undefined && a !== '') amounts[r] = a; });
      if (!Object.keys(amounts).length) throw new Error('Enter an amount for at least one VAT rate');
      await api('POST', `invoices/${d.id}/credit-notes`, { credit_kind: 'partial', date: v.date, reason: v.reason.trim(), amounts }); await cnResult('Credit note issued');
    } });
};
A.cnWriteOff = () => {
  const d = DOC, open = invOpenAmount(d);
  cnDialog({ title: 'Write off', saveLabel: 'Write off', note: `This writes off the open amount of <b>${esc(eur(open))}</b> (an internal voucher: no number, no PDF). It cannot be undone.`,
    vals: { date: todayISO(), reason: '' }, fields: [{ k: 'date', l: 'Date', t: 'date' }, ...cnReason],
    save: async v => { needReason(v); await api('POST', `invoices/${d.id}/credit-notes`, { credit_kind: 'write_off', date: v.date, reason: v.reason.trim() }); await cnResult('Written off'); } });
};
A.cnSettle = () => {
  const d = DOC, open = invOpenAmount(d);
  cnDialog({ title: 'Settle with discount', saveLabel: 'Settle', note: `Open: <b>${esc(eur(open))}</b>. This records the payment you enter and a discount credit note for the rest, so the invoice is settled exactly (open 0,00 €).`,
    vals: { date: todayISO(), amount_paid: '', note: '' }, fields: [{ k: 'date', l: 'Date', t: 'date', row: 1 }, { k: 'amount_paid', l: 'Amount paid €', m: true, row: 1 }, { k: 'note', l: 'Note' }],
    save: async v => {
      if (v.amount_paid === null || v.amount_paid === undefined || v.amount_paid === '') throw new Error('Enter the amount paid');
      if (!v.date) throw new Error('Enter the date');
      await api('POST', `invoices/${d.id}/settle-discount`, { date: v.date, amount_paid: v.amount_paid, note: (v.note || '').trim() || null }); await cnResult('Settled with discount');
    } });
};
A.payReverse = async el => {
  if (!window.confirm('Reverse this payment? Use this only for an entry made by mistake; a returned transfer is a refund.')) return;
  const path = el.dataset.id ? `payments/${el.dataset.id}/reverse` : `invoices/${DOC.id}/payments/legacy/reverse`;
  await payResult(await api('POST', path, {}), 'Payment reversed');
};
async function payResult(r, msg) {
  DOC = { coll: 'invoices', ...stripWarnings({ ...r.invoice }) };
  PAY_WARN = { id: DOC.id, list: r.warnings || [] };
  await loadAll(['invoices']); toast(msg); render();
}
/* progress strip of a numbered offer: Offer, PO, Order confirmation, Contract, Invoices, Paid, Fulfilled */
function progressStrip(d, contract) {
  const ocs = (S.d.order_confirmations || []).filter(o => o.offer_id === d.id && o.status === 'sent');
  const cl = contract ? S.closing?.[contract.id] : null;   // GET contracts/closing: the same attribution as "Ready to close"
  const fulfilled = contract?.status === 'done';   // closing lists confirmed contracts only; a fulfilled one was invoiced and paid
  const invoiced = fulfilled || (!!cl && Money.cmp(cl.invoiced, 0) > 0), allPaid = fulfilled || (invoiced && cl.all_paid === true);
  const projHref = contract?.project_id ? '#/project/' + contract.project_id : '';
  const steps = [
    ['offer', 'Offer', true, ''],
    ['po', 'PO', !!d.po_number, d.po_attachment && can('attachments') ? api.url('attachments/' + encodeURIComponent(d.po_attachment)) : ''],
    ['oc', 'Order confirmation', ocs.length > 0, ocs.length ? '#/doc/order_confirmations/' + ocs[0].id : ''],
    ['contract', 'Contract', !!contract, projHref],
    ['invoices', 'Invoices', invoiced, invoiced ? '#/sales/invoices' : ''],
    ['paid', 'Paid', allPaid, allPaid ? '#/sales/invoices' : ''],
    ['fulfilled', 'Fulfilled', contract?.status === 'done', projHref]];
  const cur = steps.findIndex(x => !x[2]);
  return `<div class="progress-strip" data-progress>${steps.map(([k, l, done, link], i) => {
    const cls = `step ${done ? 'done' : ''} ${i === cur ? 'current' : ''}`, txt = `${done ? '✓ ' : ''}${esc(l)}`;
    return `<span class="${cls}" data-step="${k}" ${done ? 'data-done="1"' : ''}>${done && link ? `<a href="${esc(link)}"${k === 'po' ? ' target="_blank" rel="noopener"' : ''}>${txt}</a>` : txt}</span>`;
  }).join('<span class="arrow" aria-hidden="true">→</span>')}</div>`;
}
const PO_ACCEPT = 'application/pdf,image/png,image/jpeg';
A.docRecordPo = async () => {
  await persistDoc();
  const o = DOC, canFile = can('attachments', 'write'), st = { att: o.po_attachment || null, gen: 0, typed: new Set() };
  openForm({
    title: 'Record the customer’s order (PO)', saveLabel: 'Record order', vals: { po_number: o.po_number || '', po_date: o.po_date || todayISO() },
    fields: [{ k: 'po_number', l: 'PO number' }, { k: 'po_date', l: 'PO date', t: 'date' }],
    extra: `${canFile ? `<div class="field"><label for="po_file">Order file (PDF / photo, optional)</label><input type="file" id="po_file" accept="${PO_ACCEPT}">` : ''}${canFile && o.po_attachment ? `<div class="small"><a href="${api.url('attachments/' + encodeURIComponent(o.po_attachment))}" target="_blank" rel="noopener">Current file</a></div>` : ''}${canFile ? '</div>' : ''}<div id="po_notes" class="small" aria-live="polite"></div>`,
    note: '<p class="muted small">Choose the file first: the number and date are read from it and filled in for you to check.</p>',
    save: async v => {
      if (!v.po_number || !v.po_date) throw new Error('PO number and date are required');
      const body = { po_number: v.po_number, po_date: v.po_date }; if (st.att) body.po_attachment = st.att;
      await api('POST', `offers/${o.id}/order`, body);
      await loadAll(['offers']); DOC = null; toast('Order recorded'); render();
    }
  });
  ['po_number', 'po_date'].forEach(k => $('#f_' + k)?.addEventListener('input', () => { st.typed.add(k); $('#po_hint_' + k)?.remove(); }));
  $('#po_file')?.addEventListener('change', guard(async ev => {
    const f = ev.target.files[0]; if (!f) return;
    const gen = ++st.gen, box = $('#po_notes'); box.textContent = 'Reading the file…';
    const up = await api.upload(f); if (gen !== st.gen) return;
    st.att = up.name;
    let r; try { r = await api('POST', `offers/${o.id}/order/read`, { po_attachment: up.name }); } catch (e) { box.textContent = 'The file could not be read; please type the values.'; return; }
    if (gen !== st.gen || !$('#po_notes')) return;
    // never overwrite what the user typed: a field is filled only while it is untouched and empty (or still holds the default)
    ['po_number', 'po_date'].forEach(k => {
      const el = $('#f_' + k), dflt = k === 'po_date' && !o.po_date ? todayISO() : (o[k] || '');
      if (!el || !r[k] || st.typed.has(k) || (el.value && el.value !== dflt)) return;
      el.value = r[k]; $('#po_hint_' + k)?.remove();
      el.insertAdjacentHTML('afterend', `<div class="small muted" id="po_hint_${k}" data-detected="${k}">detected – please check</div>`);
    });
    const warnTotal = r.total_matches === false, warnCust = r.customer_matches === false;
    const lines = (r.notes || []).map(n => [n, (warnTotal && /total|differ/i.test(n)) || (warnCust && /customer|company/i.test(n))]);
    if (warnTotal && !lines.some(l => l[1] && /total|differ/i.test(l[0]))) lines.push(['The total differs from the offer.', true]);
    if (warnCust && !lines.some(l => l[1] && /customer|company/i.test(l[0]))) lines.push(['The customer on the order does not match the offer.', true]);
    box.innerHTML = lines.map(([n, w]) => `<div class="po-note${w ? ' warn' : ''}" ${w ? 'data-warn' : ''}>${esc(n)}</div>`).join('');
  }));
};
A.docToOc = async () => { await persistDoc(); const r = await api('POST', `offers/${DOC.id}/to-order-confirmation`); DOC = null; await loadAll(['order_confirmations']); toast('Order confirmation draft created'); location.hash = '#/doc/order_confirmations/' + r.id; };
A.billTimeInto = () => A.billTime({ dataset: { cust: DOC.customer_id } });

/* ================= EXPENSES ================= */
const EXP_CATS = ['Software & subscriptions', 'Hardware & equipment', 'Office & coworking', 'Travel', 'Transportation', 'Accommodation', 'Material', 'Business meals', 'Gifts', 'Marketing', 'Insurance', 'Phone & internet', 'Training', 'Subcontractors', 'Fees & bank', 'Other'];
// The two tiles on the Expenses page, as /api/finance counts them (core/calc.py `finance`): the cost on the paid date under
// `eur` (empty = bill date) and on the bill date under `accrual`, the input VAT always on the bill date; a business meal
// counts its own deductible shares line by line; a Kleinunternehmer's cost is the gross and has no input VAT.
const isoDay = v => {   // a real calendar day as YYYY-MM-DD, else ''  (the backend's d(): a damaged date is no date)
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(v ?? ''));
  if (!m) return '';
  const t = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return t.getUTCFullYear() === +m[1] && t.getUTCMonth() === +m[2] - 1 && t.getUTCDate() === +m[3] ? m[0] : '';
};
// Bills only: the trip amounts that calc.finance adds to the expenses are not part of this tile.
/* Tax treatment of a bill (docs/specs/credit-notes-payments.md section 5, accounting.md 9.4). '' = automatic: the server derives it. */
const EXP_TREATMENTS = [
  ['', 'Automatic (the server decides)'], ['standard', 'Standard: input VAT as on the bill'], ['no_input_vat', 'No input VAT'],
  ['reverse_charge_eu_service', 'Reverse charge § 13b: service from the EU'], ['reverse_charge_third_country', 'Reverse charge § 13b: service from a third country']];
const EXP_TREATMENT_HELP = {
  '': 'Automatic: the server derives the treatment from the supplier and the reverse-charge flag.',
  standard: 'Domestic bill with VAT: the input VAT is reclaimed.',
  no_input_vat: 'The bill shows no VAT you may reclaim (e.g. a small-business supplier): the gross is the cost.',
  reverse_charge_eu_service: 'Service from an EU supplier without VAT: you owe the VAT yourself and reclaim it (§ 13b), dated by the service date.',
  reverse_charge_third_country: 'Service from a supplier outside the EU: you owe the VAT yourself and reclaim it (§ 13b).' };
const EXP_RC_TREATMENTS = ['reverse_charge_eu_service', 'reverse_charge_third_country'];
const EXP_TREATMENT_TAG = { no_input_vat: 'no input VAT', reverse_charge_eu_service: '§ 13b EU', reverse_charge_third_country: '§ 13b third country' };
/** Short tag of the treatment in the list; a standard bill gets none; an old bill with only the reverse-charge flag keeps its tag. */
function treatmentTag(e) {
  const t = EXP_TREATMENT_TAG[e.tax_treatment] || (e.reverse_charge && !e.tax_treatment ? 'reverse charge' : '');
  return t ? ` <span class="pill warn" data-treatment="${esc(e.tax_treatment || 'reverse_charge')}">${esc(t)}</span>` : '';
}
/** Warnings of a saved bill (accounting_warnings, never stored): shown longer than a normal toast. */
function showAccountingWarnings(list) {
  const msgs = (Array.isArray(list) ? list : []).map(w => w && w.message).filter(Boolean);
  if (!msgs.length) return;
  toast('Saved. ' + msgs.join(' '), true);
  clearTimeout(toast.t); toast.t = setTimeout(() => { $('#toast').className = ''; }, 9000);
}
function expenseTiles(list, y) {
  const accrual = S.settings.accounting === 'accrual', klein = !!S.settings.kleinunternehmer, year = String(y);
  let cost = 0n, vat = 0n;   // whole cents (BigInt)
  for (const e of list) {
    const bill = isoDay(e.date), paid = accrual ? bill : (isoDay(e.paid_on) || bill);
    for (const ln of (e.lines && e.lines.length ? e.lines : [e])) {
      if (!ln) continue;
      const pct = ln.deductible ?? 100, vatPct = ln.vat_deductible ?? ln.deductible ?? 100;   // percents
      if (paid.startsWith(year)) cost += Money.pct(klein ? Money.sum([ln.net, ln.vat]) : ln.net, pct);
      if (!klein && bill.startsWith(year)) vat += Money.pct(ln.vat, vatPct);
    }
  }
  return { cost: Money.fromCents(cost), vat: Money.fromCents(vat) };
}
PAGES.expenses = async () => {
  await loadAll(['expenses', 'projects', 'trips']);   // trips: the bill dialog's trip select
  await RCPT.load();   // receipt scan: capabilities and the bills that need a check (receipts.js)
  if (window.SUP) await SUP.load();   // suppliers: the bill dialog's supplier select
  const y = new Date().getFullYear(), list = S.d.expenses.sort((a, b) => a.date < b.date ? 1 : -1), tiles = expenseTiles(list, y);
  return `<div class="head"><div><h1>Expenses</h1><div class="muted">Bills you pay – general or tied to a project.</div></div><div class="rcpt-actions">${RCPT.uploadButton()}<button class="primary" data-a="editExpense">+ Add bill</button></div></div>
  ${RCPT.pageTop()}<div class="grid g3"><div class="card kpi"><div class="l">${y} ${S.settings.kleinunternehmer ? 'bills (gross)' : 'net bills'}</div><div class="v">${eur(tiles.cost)}</div></div><div class="card kpi"><div class="l">Input VAT ${y}</div><div class="v">${S.settings.kleinunternehmer ? '–' : eur(tiles.vat)}</div></div></div>
  ${RCPT.flaggedSection()}<div class="card">${list.length ? `<table><tr><th>Date</th><th>Vendor</th><th>Category</th><th>Project</th><th class="num">Net</th><th class="num">VAT</th><th></th></tr>${list.map(e => `<tr class="click" data-a="editExpense" data-id="${e.id}"><td class="nowrap">${fmtDate(e.date)}</td><td><b>${esc(e.vendor || '')}</b>${e.supplier_id ? ` <a href="#/suppliers/${esc(e.supplier_id)}" class="pill sup-tag" data-stop>supplier</a>` : ''}${treatmentTag(e)}${RCPT.pills(e)}<div class="small muted">${esc(e.description || '')}</div>${e.lines?.length ? `<div class="small muted">${e.lines.length === 1 ? '1 item' : e.lines.length + ' items'}</div>` : ''}</td><td>${esc(e.category || '')}</td><td>${esc(nameOf('projects', e.project_id) || 'General')}</td><td class="num">${eur(e.net)}</td><td class="num">${eur(e.vat)}</td><td>${e.attachment ? `<a href="${api.url('attachments/' + e.attachment)}" target="_blank" data-stop>📎</a>` : ''}</td></tr>`).join('')}</table>` : '<div class="empty">No expenses yet.</div>'}</div>`;
};
/* ----- itemised bills: lines table, live totals, bill preview (docs/specs/itemised-expenses.md) ----- */
const LINE_RATES = [19, 7, 0], MAX_LINES = 50;
const PREVIEW_IMAGE = ['png', 'jpg', 'jpeg', 'webp', 'gif'];
let LN = [];   // lines of the open dialog, as typed: {description, gross, vat_rate, deductible, vat_deductible, extra}
let PV = null; // bill preview of the open dialog: {kind, name, src, own, zoom, fit, nw}
let DRAG = null;
let PV_GEN = 0;  // bumped when the dialog closes or the chosen file changes: a late load of a stored bill then does nothing
const kindOf = name => { const ext = String(name).split('.').pop().toLowerCase(); return ext === 'pdf' ? 'pdf' : PREVIEW_IMAGE.includes(ext) ? 'image' : 'other'; };
/** MIME type of a previewable file, from its extension (the same rule as kindOf); '' for other files. */
const MIME_BY_EXT = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif' };
const mimeFor = name => MIME_BY_EXT[String(name).split('.').pop().toLowerCase()] || '';
/** A percent or other plain number typed into a field (never money: see Money.parseInput). */
const toNum = x => { const t = String(x ?? '').trim().replace(',', '.'); return t === '' ? NaN : Number(t); };
const lineHTML = (l, i) => {
  // a stored rate outside LINE_RATES (e.g. 5.5 or 16 from the API) is offered too, so the select shows what the totals use
  const rates = LINE_RATES.map(String).includes(String(l.vat_rate)) ? LINE_RATES : [...LINE_RATES, l.vat_rate];
  return `<tr data-line="${i}">
  <td><input data-f="description" value="${esc(l.description)}" maxlength="200" aria-label="Line ${i + 1}: description"></td>
  <td><input data-f="gross" type="text" inputmode="decimal" value="${esc(l.gross)}" aria-label="Line ${i + 1}: amount on the bill, gross EUR"></td>
  <td><select data-f="vat_rate" aria-label="Line ${i + 1}: VAT rate">${rates.map(r => `<option value="${esc(r)}" ${String(r) === String(l.vat_rate) ? 'selected' : ''}>${esc(r)} %</option>`).join('')}</select></td>
  <td><input data-f="deductible" type="number" step="any" min="0" max="100" inputmode="decimal" value="${esc(l.deductible)}" aria-label="Line ${i + 1}: deductible %"></td>
  <td><button type="button" class="ghost sm" data-a="removeLine" data-i="${i}" aria-label="Remove line ${i + 1}" ${LN.length < 2 ? 'disabled' : ''}>✕</button></td></tr>`;
};
function renderLines() {
  $('#e_lines').innerHTML = LN.map(lineHTML).join('');
  $('#e_addline').disabled = LN.length >= MAX_LINES;
  refreshLineTotals();
}
/** Totals and the switch rule. The arithmetic is the server's (money.js mirrors money.split_gross); the server recomputes on save. */
function refreshLineTotals() {
  const many = LN.length > 1;
  $('#e_itemise_hint').hidden = !many;
  $('#f_itemise').disabled = many;
  const t = Money.lineTotals(LN.map(l => [l.gross || 0, l.vat_rate]));
  $('#e_tot_gross').textContent = eur(t.gross);
  $('#e_tot_net').textContent = eur(t.net);
  $('#e_tot_vat').textContent = eur(t.vat);
  $('#e_tot_rates').innerHTML = Object.entries(t.byRate).map(([k, v]) => `<tr><th scope="row">VAT ${esc(k)} %</th><td data-tot-vat="${esc(k)}">${eur(v)}</td></tr>`).join('');
}
function setItemised(on) {
  $('#e_itemised').hidden = !on;
  for (const k of ['gross', 'vat_rate', 'deductible']) $('#f_' + k).closest('.field').hidden = on;
  $('#modal-root .modal').classList.toggle('exp-two', on);
  $('#e_body').classList.toggle('two', on);
  if (on) renderLines();
}
function addLine() {
  if (LN.length >= MAX_LINES) return toast(`At most ${MAX_LINES} lines per bill`, true);
  const cat = $('#f_category')?.value;
  LN.push({ description: '', gross: '', vat_rate: '19', deductible: cat === 'Business meals' ? '70' : '100', vat_deductible: null, extra: {} });
  renderLines();
  $('#e_lines tr[data-line="' + (LN.length - 1) + '"] [data-f=description]').focus();
}
function removeLine(i) {
  if (LN.length < 2) return;
  LN.splice(i, 1);
  renderLines();
  $('#e_addline').focus();
}
/** Preview of the chosen or stored bill. A chosen file is shown through a blob: URL that is revoked when replaced. */
function pvRelease() {
  if (PV && PV.own) URL.revokeObjectURL(PV.src);
  PV = null; DRAG = null;
}
/** Shows a bill. src: the object URL (blob:) of the chosen or loaded file; href: the link to open (default src). */
function pvSet(kind, name, src, own, href = src, note = '') {
  pvRelease();
  const box = $('#e_preview');
  $('#modal-root .modal').classList.toggle('exp-bill', kind === 'image' || kind === 'pdf');   // landscape: bill beside the fields
  if (!kind) { box.hidden = true; box.innerHTML = ''; return; }
  PV = { kind, name, src, own, zoom: 100, fit: kind === 'image', nw: 0, nh: 0 };
  box.hidden = false;
  box.dataset.kind = kind;
  box.dataset.zoom = '100';
  const link = kind === 'other'
    ? `<a id="e_preview_open" href="${esc(href)}" download="${esc(name)}">Download ${esc(name)}</a>`
    : `<a id="e_preview_open" href="${esc(href)}" target="_blank" rel="noopener">Open in a new tab</a>`;
  // a visible line under every PDF or image: the browser may download a PDF or show it blank, and the page cannot tell
  const help = kind === 'other' ? '' : `<p id="e_preview_help" class="small">Not showing? <a id="e_preview_help_open" href="${esc(href)}" target="_blank" rel="noopener">Open</a> or <a id="e_preview_download" href="${esc(href)}" download="${esc(name)}">download</a> the bill.</p>`;
  if (kind === 'image') {
    box.innerHTML = `<div class="exp-zoombar" role="group" aria-label="Zoom">
        <button type="button" data-a="zoomOut" aria-label="Zoom out">−</button>
        <button type="button" data-a="zoomIn" aria-label="Zoom in">+</button>
        <button type="button" data-a="zoomFit" aria-label="Fit the bill into the pane">Fit</button>
        <button type="button" data-a="zoom100" aria-label="Zoom to 100 %">100 %</button>
        <span id="e_zoom_label" class="small muted" aria-live="polite"></span>${link}</div>
      ${help}
      <div id="e_stage" class="exp-stage"><div id="e_wrap" class="exp-wrap"><img id="e_img" alt="${esc(name)}" src="${esc(src)}" draggable="false"><div id="e_layer" class="rcpt-layer" hidden></div></div></div>`;
    const img = $('#e_img');
    img.addEventListener('load', () => { if (!PV || PV.src !== src) return; PV.nw = img.naturalWidth; PV.nh = img.naturalHeight; if (PV.fit) pvZoomTo(fitZoom(), null, true); else pvApply(); });
  } else if (kind === 'pdf') {
    box.innerHTML = `<div class="exp-zoombar">${link}</div>
      ${help}
      <iframe id="e_pdf" class="exp-pdf" src="${esc(src)}" title="Bill preview: ${esc(name)}"></iframe>
      <p id="e_preview_fallback" class="small muted">If the preview stays blank, this browser cannot show PDFs here. Use “Open in a new tab”.</p>`;
  } else {
    box.innerHTML = `<div class="exp-zoombar">${link}</div><p class="small muted">${esc(note || 'No preview for this file type.')}</p>`;
  }
  RCPT.afterPreview();   // detected-fields layer of a scanned bill (receipts.js); does nothing for manual bills
}
/** The stored bill, fetched with the token (an img or iframe cannot send it) and shown from a blob: URL. */
async function pvStored(name) {
  const gen = PV_GEN, kind = kindOf(name), link = api.url('attachments/' + encodeURIComponent(name));
  if (kind === 'other') return pvSet('other', name, null, false, link);
  let src;
  try {
    const t = api.token.get();
    const r = await fetch(link, { headers: t ? { Authorization: 'Bearer ' + t } : {}, credentials: 'include' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    src = URL.createObjectURL(await r.blob());
  } catch {
    if (gen === PV_GEN) pvSet('other', name, null, false, link, 'The preview could not be loaded. Use the link to open the bill.');
    return;
  }
  if (gen !== PV_GEN) return URL.revokeObjectURL(src);
  pvSet(kind, name, src, true, link);
}
function fitZoom() {
  const stage = $('#e_stage'), img = $('#e_img');
  if (!stage || !img || !PV.nw) return 100;
  const fitWidth = stage.clientWidth / PV.nw;
  if (PV.nh / PV.nw > 2) return Math.min(100, 100 * fitWidth);   // a long till receipt: readable width, scroll down the rest
  return Math.min(100, 100 * Math.min(fitWidth, stage.clientHeight / (PV.nh || 1)));
}
/** Sets the zoom (clamped to 25..800 %) and keeps the point under the pointer (or the centre) where it is. */
function pvZoomTo(z, anchor, fit = false) {
  const box = $('#e_preview'), stage = $('#e_stage'), img = $('#e_img');
  if (!PV || PV.kind !== 'image') return;
  const old = PV.zoom, next = Math.min(800, Math.max(25, z));
  PV.zoom = Math.round(next * 100) / 100;
  PV.fit = fit;
  box.dataset.zoom = String(PV.zoom);
  $('#e_zoom_label').textContent = PV.zoom + ' %';
  if (!img || !PV.nw) return;
  img.style.width = (PV.nw * PV.zoom / 100) + 'px';
  if (stage) {
    // keep the image point under the anchor where it was; a narrower image is centred by its margins (auto)
    const ax = anchor ? anchor.x : stage.clientWidth / 2, ay = anchor ? anchor.y : stage.clientHeight / 2;
    const offset = (w) => Math.max(0, (stage.clientWidth - w) / 2);
    const ow = PV.nw * old / 100, nw = PV.nw * PV.zoom / 100;
    const fx = (stage.scrollLeft + ax - offset(ow)) / ow, fy = (stage.scrollTop + ay) / (PV.nh * old / 100);
    stage.scrollLeft = fx * nw + offset(nw) - ax;
    stage.scrollTop = fy * (PV.nh * PV.zoom / 100) - ay;
  }
}
function pvApply() { if (PV && PV.kind === 'image') pvZoomTo(PV.zoom, null); }
function pvKey(e) {
  if (!PV || PV.kind !== 'image') return;
  const stage = $('#e_stage');
  const step = { '+': () => pvZoomTo(PV.zoom * 1.25), '=': () => pvZoomTo(PV.zoom * 1.25), '-': () => pvZoomTo(PV.zoom / 1.25),
    '0': () => pvZoomTo(fitZoom(), null, true), ArrowLeft: () => stage.scrollBy(-40, 0), ArrowRight: () => stage.scrollBy(40, 0),
    ArrowUp: () => stage.scrollBy(0, -40), ArrowDown: () => stage.scrollBy(0, 40) }[e.key];
  if (step) { e.preventDefault(); step(); }
}
function bindPreview(box) {
  box.addEventListener('keydown', pvKey);
  box.addEventListener('wheel', e => {
    if (!PV || PV.kind !== 'image') return;
    e.preventDefault();
    // proportional to the wheel distance (x1.25 per 100 px, at most 300 px per event); up zooms in, down zooms out
    const dy = Math.max(-300, Math.min(300, e.deltaY * (e.deltaMode === 1 ? 33 : 1)));
    const r = $('#e_stage').getBoundingClientRect();
    pvZoomTo(PV.zoom * Math.pow(1.25, -dy / 100), { x: e.clientX - r.left, y: e.clientY - r.top });
  }, { passive: false });
  // drag to pan (the stage scrolls); pointer events cover mouse, pen and touch
  box.addEventListener('pointerdown', e => {
    const stage = $('#e_stage');
    if (!stage || e.button !== 0 || !stage.contains(e.target)) return;
    DRAG = { id: e.pointerId, x: e.clientX, y: e.clientY, l: stage.scrollLeft, t: stage.scrollTop };
    stage.setPointerCapture(e.pointerId);
  });
  box.addEventListener('pointermove', e => {
    if (!DRAG || DRAG.id !== e.pointerId) return;
    const stage = $('#e_stage');
    stage.scrollLeft = DRAG.l - (e.clientX - DRAG.x);
    stage.scrollTop = DRAG.t - (e.clientY - DRAG.y);
  });
  const end = e => { if (DRAG && DRAG.id === e.pointerId) DRAG = null; };
  box.addEventListener('pointerup', end);
  box.addEventListener('pointercancel', end);
}
/** Buttons of the lines table and of the preview. Handled here so the page-wide [data-a] actions (A.addLine works on offers) never see them. */
function bindExpenseDialog(modalEl) {
  const typed = e => {
    const tr = e.target.closest('#e_lines tr[data-line]'); if (!tr || !e.target.dataset.f) return;
    LN[+tr.dataset.line][e.target.dataset.f] = e.target.value; refreshLineTotals();
  };
  modalEl.addEventListener('input', typed);
  modalEl.addEventListener('change', typed);
  modalEl.addEventListener('click', e => {
    const b = e.target.closest('[data-a]'); if (!b || !modalEl.contains(b)) return;
    const act = b.dataset.a;
    const zoomNow = {
      addLine: () => addLine(), removeLine: () => removeLine(+b.dataset.i),
      zoomIn: () => pvZoomTo(PV.zoom * 1.25), zoomOut: () => pvZoomTo(PV.zoom / 1.25),
      zoomFit: () => pvZoomTo(fitZoom(), null, true), zoom100: () => pvZoomTo(100),
    }[act];
    if (!zoomNow || (act.startsWith('zoom') && !PV)) return;
    e.stopPropagation(); e.preventDefault();
    zoomNow();
  });
}
function lineError(l, i) {
  const n = i + 1, g = Money.parseInput(l.gross), d = toNum(l.deductible);
  if (!g.ok) return `Line ${n}: ${g.error}`;
  if (g.value === null) return `Line ${n}: enter the amount on the bill`;
  if (Money.isNeg(g.value)) return `Line ${n}: the amount must not be negative (book refunds as a credit-note invoice)`;
  if (Number.isNaN(d) || d < 0 || d > 100) return `Line ${n}: the deductible share must be between 0 and 100 %`;
  return null;
}
A.editExpense = el => {
  // a new bill can be started from a business trip: data-trip, data-category and data-project preselect those fields
  if (el?.dataset?.id && !S.d.expenses.some(x => x.id === el.dataset.id)) return toast('This bill was not found', true);
  const e = el?.dataset?.id ? S.d.expenses.find(x => x.id === el.dataset.id) : { date: todayISO(), deductible: 100, vat_rate: 19, category: el?.dataset?.category || EXP_CATS[0], project_id: el?.dataset?.project || '', trip_id: el?.dataset?.trip || '', trip_item_id: el?.dataset?.item || '' };
  expenseDialog(e, null, !!el?.dataset?.trip);
};
/** A refused save stays in the dialog as an alert (the locked-period 409 included); the toast shows it too. */
function showSaveError(msg) {
  let box = $('#e_save_err');
  if (!box) { box = document.createElement('div'); box.id = 'e_save_err'; box.className = 'small'; box.setAttribute('role', 'alert'); box.style.color = 'var(--bad, #c0392b)'; $('#modal-root .modal-scroll')?.appendChild(box); }
  box.textContent = msg;
}
/** Help text of the treatment, the bound of the service date, and the read-only VAT for the reverse-charge treatments. */
function bindTreatment(hasSup) {
  const sel = $('#f_tax_treatment'), sd = $('#f_service_date'), dt = $('#f_date'); if (!sel || !sd || !dt) return;
  sel.closest('.field').insertAdjacentHTML('beforeend', '<div class="muted small" id="e_tt_help"></div><div class="small" id="e_rc_note" hidden>VAT: calculated by the server from the net amount and the VAT %.</div>');
  sd.closest('.field').insertAdjacentHTML('beforeend', '<div class="muted small" id="e_sd_help"></div>');
  const sync = () => {
    const rc = EXP_RC_TREATMENTS.includes(sel.value);
    $('#e_tt_help').textContent = EXP_TREATMENT_HELP[sel.value] || '';
    $('#e_rc_note').hidden = !rc;
    const rv = $('#f_rc_vat');   // the typed value is kept while the field is read-only and restored on "automatic"
    if (rv) { if (rc && !rv.readOnly) { rv.dataset.typed = rv.value; rv.value = ''; } else if (!rc && rv.readOnly) rv.value = rv.dataset.typed ?? rv.value; rv.readOnly = rc; }
    const cb = $('#f_reverse_charge'); if (cb) cb.disabled = !!sel.value;
    const last = /^\d{4}-\d{2}-\d{2}$/.test(dt.value) ? addDays(dt.value, 366) : '';
    $('#e_sd_help').textContent = 'Empty = the bill date. At most 366 days after the bill date' + (last ? ' (latest ' + last + ')' : '') + '.';
  };
  sel.addEventListener('change', sync); dt.addEventListener('input', sync); dt.addEventListener('change', sync); sync();
}
/** The bill dialog. scan: a flagged receipt ("Check receipt", draft filled in, Save confirms it) or null (a manual or booked bill). */
function expenseDialog(e, scan, fromTrip = false) {
  const cats = e.category && !EXP_CATS.includes(e.category) ? [...EXP_CATS, e.category] : EXP_CATS;   // keep a category entered elsewhere
  const stored = Array.isArray(e.lines) ? e.lines : [];
  // a stored line keeps the fields this dialog does not show (line category, unknown fields); net/vat are derived
  LN = stored.map(l => {
    const { description, gross, vat_rate, deductible, vat_deductible, net, vat, ...extra } = l;
    return { description: description ?? '', gross: String(gross ?? ''), vat_rate: String(vat_rate ?? 19), deductible: String(deductible ?? 100), vat_deductible: vat_deductible ?? null, extra };
  });
  const v0 = { ...e, gross: e.net != null && !stored.length ? Money.sum([e.net, e.reverse_charge ? 0 : e.vat]) : (e.gross ?? ''), vat_rate: e.reverse_charge && !+e.vat_rate ? 19 : (e.vat_rate ?? 19), itemise: stored.length > 0, rc_vat: e.reverse_charge ? e.vat : '', tax_treatment: e.tax_treatment || '', service_date: e.service_date || '' };
  const hasSup = !!window.SUP && can('suppliers');   // supplier, allocation and reverse-charge fields (docs/contracts/subcontractors.md)
  const supFields = hasSup ? [{ k: 'supplier_id', l: 'Supplier', t: 'select', o: [['', '— none (free-text vendor) —'], ...SUP.options(e.supplier_id)] },
    { k: 'allocation_id', l: 'Subcontractor allocation', t: 'select', o: [['', '— none —']] },
    { k: 'reverse_charge', l: 'Reverse charge: the VAT is owed by me, not charged on the bill (verify with your tax adviser)', t: 'check' },
    { k: 'rc_vat', l: 'Self-assessed VAT €', t: 'number', m: true, h: 'Enter the amount on the bill above; this is the VAT you owe yourself. Not used for itemised bills.' }] : [];
  openForm({
    title: scan ? 'Check receipt' : e.id ? 'Edit bill' : 'Add bill', vals: v0, wide: true, note: scan ? RCPT.dialogTop(scan) : '',
    fields: [{ k: 'date', l: 'Bill date', t: 'date', row: 1 }, { k: 'paid_on', l: 'Paid on', t: 'date', h: 'Empty = same as the bill date.', row: 1 }, { k: 'invoice_no', l: 'Invoice number', row: 1 }, { k: 'vendor', l: 'Vendor' }, { k: 'description', l: 'Description' }, ...supFields,
      { k: 'itemise', l: 'Itemise this bill (several lines, e.g. a hotel invoice with different VAT rates)', t: 'check' },
      { k: 'gross', l: 'Amount on the bill (gross) €', t: 'number', m: true, row: 2 }, { k: 'vat_rate', l: 'VAT %', t: 'select', o: e.vat_rate != null && !LINE_RATES.includes(+e.vat_rate) ? [...LINE_RATES, e.vat_rate] : LINE_RATES, row: 2 },
      { k: 'tax_treatment', l: 'Tax treatment', t: 'select', o: EXP_TREATMENTS, row: 5 }, { k: 'service_date', l: 'Service date (optional)', t: 'date', row: 5 },
      { k: 'category', l: 'Category', t: 'select', o: cats, row: 3 }, { k: 'project_id', l: 'Project', t: 'select', o: [['', 'General expense'], ...projectOptions(false)], row: 3 },
      { k: 'trip_id', l: 'Business trip', t: 'select', o: [['', '— no trip —'], ...tripOptions(e.trip_id)], row: 4 },
      { k: 'trip_item_id', l: 'Planned item of the trip', t: 'select', o: [['', '— not planned —'], ...tripItemOptions(e.trip_id)], row: 4 },
      { k: 'deductible', l: 'Deductible %', t: 'number', h: '100 normally; 70 for business meals with business partners (set automatically with that category). Input VAT of business meals is reclaimed in full.' }],
    extra: `${scan ? RCPT.dialogAccept(scan) : ''}<div id="e_body" class="exp-body">
      <div id="e_itemised" class="exp-itemised" hidden>
        <div id="e_itemise_hint" class="muted small" hidden>Several lines: remove lines until one is left to switch itemising off.</div>
        <div class="exp-table-wrap"><table class="exp-lines">
          <thead><tr><th scope="col">Description</th><th scope="col">Gross €</th><th scope="col">VAT</th><th scope="col">Deductible</th><th scope="col"><span class="sr-only">Remove</span></th></tr></thead>
          <tbody id="e_lines"></tbody></table></div>
        <div class="exp-addrow"><button type="button" class="ghost sm" data-a="addLine" id="e_addline">+ Add line</button></div>
        <table class="exp-totals" aria-label="Totals of the bill"><tbody>
          <tr><th scope="row">Gross</th><td id="e_tot_gross"></td></tr>
          <tr><th scope="row">Net</th><td id="e_tot_net"></td></tr>
          <tr><th scope="row">VAT</th><td id="e_tot_vat"></td></tr></tbody>
          <tbody id="e_tot_rates"></tbody></table>
      </div>
      <div class="exp-side">
        <div class="field" ${scan ? 'hidden' : ''}><label for="e_file">Attach the bill (PDF / photo)</label><input type="file" id="e_file" accept=".pdf,.png,.jpg,.jpeg,.webp,.gif">${e.attachment ? `<div class="small"><a href="${api.url('attachments/' + esc(e.attachment))}" target="_blank" rel="noopener">Current attachment</a></div>` : ''}</div>
        <div id="e_preview" class="exp-preview" tabindex="0" aria-label="Bill preview" hidden></div>
      </div></div>`,
    save: async v => {
      const itemised = !!v.itemise, gross = v.gross;
      delete v.itemise; delete v.gross;
      const bmeal = v.category === 'Business meals';
      v.paid_on = v.paid_on || null;   // empty = same as the bill date
      v.invoice_no = (v.invoice_no || '').trim() || null;
      v.project_id = v.project_id || null;
      v.trip_id = v.trip_id || null;   // a bill belongs to one business trip (or none)
      // a planned item belongs to the trip it was listed under: switching the trip drops the item
      v.trip_item_id = v.trip_id && v.trip_id === (e.trip_id || null) ? (v.trip_item_id || null) : null;
      const rcVat = v.rc_vat; delete v.rc_vat;
      v.tax_treatment = v.tax_treatment || null;   // null = automatic: the server decides
      v.service_date = v.service_date || null;
      const rcExplicit = EXP_RC_TREATMENTS.includes(v.tax_treatment);
      if (hasSup) { v.supplier_id = v.supplier_id || null; v.allocation_id = v.supplier_id ? (v.allocation_id || null) : null; v.reverse_charge = !!(v.supplier_id && v.reverse_charge); }
      if (v.tax_treatment) v.reverse_charge = rcExplicit;   // an explicit treatment wins over the old checkbox
      const rc = rcExplicit || (!v.tax_treatment && !!v.reverse_charge);
      v.vat_deductible = bmeal ? 100 : null;   // the 30 % that is not deductible does not touch the input VAT
      if (itemised) {
        if (!LN.length) throw new Error('Add at least one line');
        const bad = LN.map(lineError).find(Boolean); if (bad) throw new Error(bad);
        if (!v.date) throw new Error('Pick the bill date');
        v.lines = LN.map(l => ({ ...l.extra, description: l.description, gross: Money.parseInput(l.gross).value, vat_rate: Number(l.vat_rate),
          deductible: toNum(l.deductible), vat_deductible: l.vat_deductible ?? (bmeal ? 100 : null) }));
        delete v.net; delete v.vat; delete v.vat_rate;   // derived by the server from the lines
      } else {
        delete v.lines;
        if (gross === null || gross === undefined || Money.isZero(gross)) throw new Error('Enter the amount');
        const r = +v.vat_rate || 0;
        if (Money.isNeg(gross)) throw new Error('The amount must not be negative (book refunds as a credit-note invoice)');
        if (!v.date) throw new Error('Pick the bill date');
        const noInput = v.tax_treatment === 'no_input_vat';   // the gross is the cost: net = gross, vat 0
        Object.assign(v, Money.splitGrossStr(gross, rc || noInput ? 0 : r)); v.vat_rate = r;   // the selected rate is always sent
        if (rcExplicit || noInput) v.vat = '0';   // reverse charge: computed by the server from the net amount and the VAT %   // computed by the server from the net amount and the VAT %
        else if (rc) v.vat = rcVat != null && mPos(rcVat) ? rcVat : '0';   // the self-assessed VAT, as typed
      }
      if (scan) return RCPT.confirm(scan, v);   // POST /api/receipts/{id}/confirm; the server sets attachment and external_id
      const f = $('#e_file').files[0];
      if (f) v.attachment = (await api.upload(f)).name;
      let r;
      try { r = await api.upsert('expenses', v); }   // not through save(): a refused save keeps the dialog and the input
      catch (err) { showSaveError(err.message); throw err; }
      toast('Saved'); await loadAll(['expenses']); render();
      showAccountingWarnings(r && r.accounting_warnings);
    },
    del: e.id && !scan ? async () => { await api('DELETE', 'expenses/' + e.id); await loadAll(['expenses']); render(); } : null
  });
  if (fromTrip && e.trip_id) {   // opened from a trip page: the bill stays on that trip (move it on the Expenses page)
    const ts = $('#f_trip_id');
    if (ts) { ts.value = e.trip_id; ts.disabled = true; ts.title = 'Opened from this trip; move the bill to another trip on the Expenses page'; }
  }
  if (hasSup) SUP.bindExpense(e);
  bindTreatment(hasSup);
  const modalEl = $('#modal-root .modal');
  closeModal.onClose = () => { PV_GEN++; pvRelease(); LN = []; RCPT.closeDialog(); };
  bindExpenseDialog(modalEl);
  bindPreview($('#e_preview'));
  RCPT.bindDialog(modalEl, scan);
  // Business meals are 70 % deductible: choosing the category proposes that, leaving it restores 100 (a hand-typed value stays)
  $('#f_category')?.addEventListener('change', ev => {
    const ded = $('#f_deductible'); if (!ded) return;
    if (ev.target.value === 'Business meals' && +ded.value === 100) ded.value = 70;
    else if (ev.target.value !== 'Business meals' && +ded.value === 70) ded.value = 100;
  });
  $('#f_itemise').addEventListener('change', ev => {
    if (ev.target.checked) {
      LN = [{ description: $('#f_description').value, gross: $('#f_gross').value, vat_rate: $('#f_vat_rate').value,
        deductible: $('#f_deductible').value || '100', vat_deductible: null, extra: {} }];
    } else {
      if (LN.length !== 1) { ev.target.checked = true; return; }
      const l = LN[0];
      $('#f_gross').value = l.gross; $('#f_vat_rate').value = l.vat_rate; $('#f_deductible').value = l.deductible;
      if (l.description) $('#f_description').value = l.description;
      LN = [];
    }
    setItemised(ev.target.checked);
  });
  $('#e_file').addEventListener('change', ev => {
    PV_GEN++;
    const f = ev.target.files[0];
    if (f) {
      // the browser's guessed type is not trusted: a previewed file is typed by its extension (an HTML file named .pdf is not text/html)
      const kind = kindOf(f.name);
      return pvSet(kind, f.name, URL.createObjectURL(kind === 'other' ? f : new Blob([f], { type: mimeFor(f.name) })), true);
    }
    if (e.attachment) pvStored(e.attachment); else pvSet(null);
  });
  if (stored.length) setItemised(true);
  if (scan) RCPT.openPreview(scan);
  else if (RCPT.isScanned(e)) RCPT.openBooked(e);   // loads the scan for the overlay; falls back to the plain preview
  else if (e.attachment) pvStored(e.attachment);
}

/* ================= MONEY & TAXES ================= */
/* Boss view of Money & Taxes (docs/specs/tax-burden-and-settings.md, UI): every figure is shown as the API returns it. */
const CURMONTH = 'Current month includes the catch-up of tax on the profit so far.';
const TAXNOTE = 'Estimate only – not tax advice.';
function reserveLine(f, year, cur) {
  const r = f.reserve, thisYear = new Date().getFullYear();
  if (year < thisYear) return 'Year closed';
  if (mZero(r.monthly)) {
    if (mZero(r.due_year)) return 'No further reserve needed';
    return `Set aside ${eur(cur ? cur.tax_set_aside : r.owed_now)} now` + (year === thisYear && !f.extrapolated ? '; the monthly reserve starts once 60 days of the year have passed' : '');
  }
  return `Set aside <b>${eur(r.monthly)}</b> per month for the remaining ${r.months_left} months (${eur(r.remaining)} of ${eur(r.due_year)} still to reserve)` + (mPos(r.owed_now) ? `, plus <b>${eur(r.owed_now)}</b> now` : '');
}
function taxBurdenCards(f, year, cur, s) {
  const tp = f.tax_projected, o = f.tax_owed, ins = tp.insurance || {}, gmbh = f.company_type === 'gmbh';
  const row = (l, v, cls = '') => `<tr><td>${l}</td><td class="num ${cls}" data-k="${esc(l)}">${eur(v)}</td></tr>`;
  const vp = tp.vorsorge || {};
  const burden = `<div class="card" id="card-tax-burden"><h2>Tax burden ${year}</h2><table>
    ${gmbh ? row('Körperschaftsteuer (15 %)', tp.kst) + row('Solidaritätszuschlag on Körperschaftsteuer', tp.kst_soli)
      : row('Einkommensteuer' + (mPos(tp.kg_added) ? ' (incl. Kindergeld added back)' : ''), tp.est) + row('Solidaritätszuschlag', tp.soli) + (mZero(tp.church) ? '' : row('Kirchensteuer', tp.church))}
    ${f.company_type !== 'freiberufler' ? `<tr><td>Gewerbesteuer (Hebesatz ${s.hebesatz || 400} %)${mZero(tp.gewst_credit) ? '' : `<div class="small muted">incl. ${eur(tp.gewst_credit)} credited against income tax (§35 EStG)</div>`}</td><td class="num" data-k="gewst">${eur(tp.gewst)}</td></tr>` : ''}
    <tr><td><b>Total taxes (full year)</b></td><td class="num" data-k="tax_due"><b>${eur(tp.tax_due)}</b></td></tr>
    ${mPos(tp.withheld) ? row('Already withheld', tp.withheld) : ''}
    ${tp.balance != null ? row('Expected back payment / refund', tp.balance) : ''}
    <tr><td colspan="2"><b>Social insurance</b> (self-paid, full year)</td></tr>
    ${row('Health insurance', ins.kv)}${row('Care insurance', ins.pv)}${row('Pension insurance', ins.rv)}${row('Unemployment insurance', ins.alv)}${mPos(ins.subsidy) ? row('Employer subsidy', mNegate(ins.subsidy)) : ''}
    <tr><td>Umsatzsteuer (VAT) payable</td><td class="num">${f.kleinunternehmer && mZero(f.totals.vat_due) ? '–' : eur(f.totals.vat_due)}</td></tr>
    <tr><td><b>What stays with you</b> (months begun)</td><td class="num"><b class="${f.take_home != null && !mNeg(f.take_home) ? 'free-good' : 'free-bad'}" data-k="take_home">${eur(f.take_home)}</b></td></tr></table>
    <details><summary class="small">How this was computed</summary><ul class="small">
      <li>Taxable income (zvE): ${eur(tp.zve)}</li><li>Pension provision deduction: ${eur(vp.dA)}</li><li>Other provision deduction: ${eur(vp.dBO)}</li><li>Projected full-year profit: ${eur(f.projected_profit)}</li></ul></details>
    <p class="small muted">Projected full-year profit: ${eur(f.projected_profit)} → tax rate ${num(f.effective_rate * 100, 1)} %. ${TAXNOTE} <a href="#/me/tax">Edit personal tax profile</a></p></div>`;
  const owed = o ? `<div class="card" id="card-tax-owed"><h2>Owed on the profit booked so far (as of ${esc(fmtDate(o.as_of))})</h2><table>
    ${row('Profit booked so far', o.profit_ytd)}${row('Taxes on it', o.tax_due)}${mPos(o.withheld) ? row('Already withheld', o.withheld) : ''}
    <tr><td><b>${mNeg(o.owed) ? 'Refund so far' : 'Owed'}</b></td><td class="num" data-k="owed"><b>${eur(Money.abs(o.owed))}</b></td></tr></table>
    <p class="small muted">Advance payments (Vorauszahlungen) are not taken into account.</p></div>` : '';
  const reserve = `<div class="card" id="card-reserve"><h2>Monthly reserve</h2><p id="reserve-line">${reserveLine(f, year, cur)}</p></div>`;
  return burden + `<div>${owed}${reserve}</div>`;
}
PAGES.money = async (year) => {
  // the API accepts 2000..2100 only: clamp a typed or stale route instead of showing a validation error
  year = Math.min(2100, Math.max(2000, Math.trunc(+year) || new Date().getFullYear()));
  if (can('invoices')) await loadAll(['invoices']);
  const f = await api('GET', 'finance?year=' + year), s = S.settings, m = new Date().getMonth(), cur = year === new Date().getFullYear() ? f.months[m] : null;
  const T = f.totals, ta = f.tax_actual, tp = f.tax_projected;
  const red = !!f.redacted, th = v => v == null ? '–' : eur(v);   // non-boss: business figures only; null take-home = "–"
  const MN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const px = v => Money.decNum(Money.parse(v));   // pixel geometry only, never shown as money
  const mx = Math.max(100, ...f.months.map(x => Math.max(px(x.revenue), px(x.expenses), 0))), H = 170, bw = 900 / 12;
  const chart = `<svg class="chart" viewBox="0 0 940 ${H + 28}"><g transform="translate(36,6)">${[0, .5, 1].map(k => `<line x1="0" x2="900" y1="${H - H * k}" y2="${H - H * k}" stroke="var(--line)"/><text x="-6" y="${H - H * k + 4}" text-anchor="end">${num(mx * k, 0)}</text>`).join('')}
    ${f.months.map((x, i) => `<g><title>${MN[i]}: revenue ${eur(x.revenue)}, expenses ${eur(x.expenses)}, profit ${eur(x.profit)}</title><rect x="${i * bw + 8}" y="${H - Math.max(0, px(x.revenue)) / mx * H}" width="${bw / 2 - 9}" height="${Math.max(0, px(x.revenue)) / mx * H}" fill="var(--accent)" rx="2"/><rect x="${i * bw + bw / 2}" y="${H - Math.max(0, px(x.expenses)) / mx * H}" width="${bw / 2 - 9}" height="${Math.max(0, px(x.expenses)) / mx * H}" fill="var(--warn)" rx="2"/><text x="${i * bw + bw / 2}" y="${H + 16}" text-anchor="middle">${MN[i]}</text></g>`).join('')}</g></svg>`;
  const typeName = { freiberufler: 'Freiberufler (EÜR, no trade tax)', gewerbe: 'Gewerbetreibender / Einzelunternehmen', gmbh: 'UG / GmbH' }[f.company_type];
  return `<div class="head"><div><h1>Money & Taxes</h1><div class="muted">${esc(typeName)}${f.kleinunternehmer ? ' · Kleinunternehmer' : ''} · ${s.accounting === 'accrual' ? 'by invoice date' : 'by payment date (EÜR)'}</div>${f.approximate ? '<div class="small muted" id="approximate-note">approximate until accounting is set up</div>' : ''}</div>
    <div class="row tight" style="flex:none;align-items:center"><button data-a="goto" data-to="money/${year - 1}" ${year <= 2000 ? 'disabled' : ''}>←</button><b>${year}</b><button data-a="goto" data-to="money/${year + 1}" ${year >= 2100 ? 'disabled' : ''}>→</button></div></div>
  ${f.warnings.map(w => `<div class="banner">⚠ ${esc(w)}</div>`).join('')}
  ${finalPastBanner()}
  ${!red && year === new Date().getFullYear() && !f.extrapolated ? '<div class="banner" id="not-extrapolated">Not yet extrapolated. The full-year estimate starts after 60 days of the year; until then the figures cover only the profit booked so far.</div>' : ''}
  ${cur ? (red ? `<div class="card" style="border-color:var(--accent)"><h2>Set aside for ${MN[m]} (so far)</h2><div class="grid g4"><div><div class="muted small">Profit this month</div><div style="font-size:22px;font-weight:700">${eur(cur.profit)}</div></div><div><div class="muted small">VAT to pay</div><div style="font-size:22px;font-weight:700">${eur(cur.vat_set_aside)}</div></div></div></div>` : `<div class="card" style="border-color:var(--accent)"><h2>Set aside for ${MN[m]} (so far)</h2><div class="grid g4"><div><div class="muted small">Profit this month</div><div style="font-size:22px;font-weight:700">${eur(cur.profit)}</div></div><div><div class="muted small">Tax reserve (${num(f.effective_rate * 100, 1)} %)</div><div style="font-size:22px;font-weight:700">${eur(cur.tax_set_aside)}</div></div><div><div class="muted small">VAT to pay</div><div style="font-size:22px;font-weight:700">${eur(cur.vat_set_aside)}</div></div><div><div class="muted small">Social insurance</div><div style="font-size:22px;font-weight:700">${eur(cur.social)}</div></div></div>
    <div style="margin-top:10px">→ You can take home about <b class="${cur.take_home != null && !mNeg(cur.take_home) ? 'free-good' : 'free-bad'}" style="font-size:20px">${th(cur.take_home)}</b> this month.</div></div>`) : ''}
  <div class="grid g4"><div class="card kpi"><div class="l">Revenue (net)</div><div class="v">${eur(T.revenue)}</div></div><div class="card kpi"><div class="l">Expenses (net)</div><div class="v">${eur(T.expenses)}</div></div><div class="card kpi ${mNeg(T.profit) ? 'bad' : 'good'}"><div class="l">Profit</div><div class="v">${eur(T.profit)}</div></div><div class="card kpi ${f.open_receivables ? 'warn' : ''}"><div class="l">Open receivables</div><div class="v">${eur(f.open_receivables)}</div></div></div>
  <div class="grid g2">${red ? `<div class="card"><h2>Business taxes ${year}</h2><table>
    ${f.company_type === 'gmbh' ? `<tr><td>Körperschaftsteuer (15 %)</td><td class="num">${eur(ta.kst)}</td></tr><tr><td>Solidaritätszuschlag on Körperschaftsteuer</td><td class="num">${eur(ta.kst_soli)}</td></tr>` : ''}
    ${f.company_type !== 'freiberufler' ? `<tr><td>Gewerbesteuer (Hebesatz ${s.hebesatz || 400} %)</td><td class="num">${eur(ta.gewst)}</td></tr>` : '<tr><td>No business taxes (Freiberufler)</td><td class="num">–</td></tr>'}
    <tr><td>Umsatzsteuer (VAT) payable</td><td class="num">${f.kleinunternehmer && mZero(T.vat_due) ? '–' : eur(T.vat_due)}</td></tr></table>
    <p class="small muted">Income tax, social insurance and take-home are shown to the owner only.</p>
    <p class="small muted">Based on profit to date. Projected full-year profit: ${eur(f.projected_profit)}. Estimate only – not tax advice.</p></div>` : taxBurdenCards(f, year, cur, s)}
  <div class="card"><h2>Expenses by category</h2>${Object.keys(f.categories).length ? `<table>${Object.entries(f.categories).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${eur(v)}</td></tr>`).join('')}</table>` : '<div class="empty">No expenses this year.</div>'}</div></div>
  <div class="card"><h2>Month by month</h2>${chart}<div class="small muted"><span class="dot" style="background:var(--accent)"></span>revenue <span class="dot" style="background:var(--warn);margin-left:10px"></span>expenses</div>
  <table style="margin-top:12px"><tr><th>Month</th><th class="num">Revenue</th><th class="num">Expenses</th><th class="num">Profit</th><th class="num">VAT due</th>${red ? '' : '<th class="num">Tax reserve</th><th class="num">Social</th><th class="num">Take-home</th>'}</tr>${f.months.map((x, i) => `<tr><td>${MN[i]}</td><td class="num">${eur(x.revenue)}</td><td class="num">${eur(x.expenses)}</td><td class="num ${mNeg(x.profit) ? 'free-bad' : ''}">${eur(x.profit)}</td><td class="num">${eur(x.vat_due)}</td>${red ? '' : `<td class="num"${cur && i === m ? ' title="' + CURMONTH + '"' : ''}>${eur(x.tax_set_aside)}</td><td class="num">${eur(x.social)}</td><td class="num"><b>${th(x.take_home)}</b></td>`}</tr>`).join('')}</table>${cur && !red ? `<p class="small muted" id="month-footnote">${CURMONTH}</p>` : ''}</div>`;
};

/* ================= TEAM ================= */
const WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
PAGES.team = async () => {
  await loadAll(['users', 'entries']);
  const dashes = await Promise.all(S.d.users.filter(u => u.active !== false).map(async u => [u, await api('GET', 'dashboard?user_id=' + u.id)]));
  return `<div class="head"><div><h1>Team</h1><div class="muted">You (boss) plan; employees track their own time; accountants read the books.</div></div><button class="primary" data-a="editUser">+ Add person</button></div>
  <div class="card"><table><tr><th>Person</th><th>Role</th><th class="num">Weekly h</th><th>This week</th><th class="num">Rate</th><th class="num">Cost/h</th></tr>${dashes.map(([u, d]) => `<tr class="click" data-a="editUser" data-id="${u.id}"><td><span class="dot" style="background:${esc(u.color || '#888')}"></span><b>${esc(u.name)}</b></td><td><span class="pill ${u.role === 'boss' ? 'blue' : ''}">${u.role}</span> ${can('planning') ? `<button class="ghost sm" data-a="allocations" data-user="${esc(u.id)}">Allocations</button> ` : ''}${u.totp_enabled ? `<span class="pill good" title="Two-factor authentication is on">2FA</span> <button class="ghost sm" data-a="resetTotp" data-id="${u.id}">Reset 2FA</button>` : ''}</td><td class="num">${u.weekly_hours || 0}</td><td style="min-width:140px"><div class="bar"><div style="width:${d.target ? Math.min(100, d.worked / d.target * 100) : 0}%"></div></div><span class="small muted">${hm(d.worked)} / ${hm(d.target)}</span></td><td class="num">${u.default_rate ? eur(u.default_rate) : ''}</td><td class="num">${u.cost_rate ? eur(u.cost_rate) : ''}</td></tr>`).join('')}</table></div>
  <div class="hint">🔒 Passwords keep team members out of each other's data inside the app. Because the data is plain files in a synced folder, anyone with access to that folder can read everything – share it only with people you trust.</div>`;
};
A.editUser = el => {
  const u = el?.dataset?.id ? S.d.users.find(x => x.id === el.dataset.id) : { role: 'employee', weekly_hours: 40, color: COLORS[S.d.users.length % COLORS.length], active: true };
  openForm({
    title: u.id ? 'Edit person' : 'Add person', vals: u,
    fields: [{ k: 'name', l: 'Name' }, { k: 'role', l: 'Role', t: 'select', o: [['employee', 'Employee – tracks own time and time off'], ['accountant', 'Accountant – reads the books, enters expenses'], ['boss', 'Boss – plans & sees everything']], row: 1 }, { k: 'color', l: 'Colour', t: 'color', row: 1 },
      { k: 'weekly_hours', l: 'Weekly hours', t: 'number', row: 2 }, { k: 'tracking_start', l: 'Tracking since', t: 'date', row: 2, h: 'Starts the flex-time balance' },
      { k: 'work_start', l: 'Working day from', t: 'time', row: 4, h: 'Calendar busy time counts only inside this window' }, { k: 'work_end', l: 'Working day until', t: 'time', row: 4 },
      { k: 'timezone', l: 'Time zone of the working day', ph: 'Europe/Berlin', h: 'IANA name, empty = Europe/Berlin' },
      { k: 'default_rate', l: 'Billing rate €/h', t: 'number', m: true, row: 3, h: 'Fallback when project/customer have none' }, { k: 'cost_rate', l: 'Cost €/h', t: 'number', m: true, row: 3, h: 'For project margins' },
      { k: 'username', l: 'Username', h: 'Used to sign in (letters, digits, . - _)' }, { k: 'password', l: u.id ? 'New password (leave empty to keep)' : 'Password (min. 8 characters)', t: 'password', h: 'At least 8 characters' }, { k: 'active', l: 'Active', t: 'check' }],
    extra: `<div class="field"><label>Working days</label>${WD.map((d, i) => `<label style="display:inline-block;margin-right:12px"><input type="checkbox" class="wd" value="${i}" ${(u.workdays || [0, 1, 2, 3, 4]).includes(i) ? 'checked' : ''}> ${d}</label>`).join('')}</div>`,
    save: async v => { if (!v.name) throw new Error('Name required'); if (!v.username) throw new Error('Username required'); if (!u.id && (!v.password || v.password.length < 8)) throw new Error('A password with at least 8 characters is required'); if (v.password && v.password.length < 8) throw new Error('The password must be at least 8 characters long'); v.workdays = [...document.querySelectorAll('.wd:checked')].map(x => +x.value); if (!v.workdays.length) throw new Error('Pick at least one working day'); if (!v.password) delete v.password; delete v.has_password; await save('users', v); if (u.id === S.me.id) await bootstrap(); render(); },
    del: u.id && u.id !== S.me.id ? async () => { await api('DELETE', 'users/' + u.id); await loadAll(['users']); render(); } : null
  });
};

/* ================= SETTINGS ================= */
const LOGO_W = 900, LOGO_H = 360, LOGO_ERROR = 'This image cannot be used as a logo. Choose a PNG, SVG or JPEG file.';
let logoPng = null, logoBlobUrl = null;   // the converted file chosen but not saved yet, and its preview URL
/* An SVG without width/height but with a viewBox rasterises at an unreliable size: give it the viewBox size first.
   The SVG is only ever drawn through <img> (never inserted into the DOM). */
async function logoSvgBlob(file) {
  const doc = new DOMParser().parseFromString(await file.text(), 'image/svg+xml');
  const root = doc.documentElement;
  if (doc.getElementsByTagName('parsererror').length || !root || root.localName !== 'svg') throw new Error('svg');
  const missing = a => { const v = (root.getAttribute(a) || '').trim(); return !v || v.endsWith('%'); };
  if (missing('width') || missing('height')) {
    const vb = (root.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
    if (vb.length === 4 && vb.every(Number.isFinite) && vb[2] > 0 && vb[3] > 0) { root.setAttribute('width', String(vb[2])); root.setAttribute('height', String(vb[3])); }
  }
  return new Blob([new XMLSerializer().serializeToString(doc)], { type: 'image/svg+xml' });
}
/* Normalise the chosen logo into an 8-bit RGBA PNG (transparency kept) that fits 900x360 px (about 500 dpi at 45x18 mm). */
async function logoAsPng(file) {
  let bmp, url;
  try {
    let src, w, h, fill = false;
    if (file.type === 'image/svg+xml' || /\.svg$/i.test(file.name || '')) {
      url = URL.createObjectURL(await logoSvgBlob(file));
      const img = new Image(); img.src = url; await img.decode();
      src = img; fill = true;
      w = img.naturalWidth || LOGO_W; h = img.naturalHeight || LOGO_H;
      if (!img.naturalWidth || !img.naturalHeight) { w = LOGO_W; h = LOGO_H; }
    } else {
      bmp = await createImageBitmap(file); src = bmp; w = bmp.width; h = bmp.height;
    }
    const k = Math.min(fill ? Infinity : 1, LOGO_W / w, LOGO_H / h);
    const cw = Math.max(1, Math.round(w * k)), ch = Math.max(1, Math.round(h * k));
    const cv = document.createElement('canvas'); cv.width = cw; cv.height = ch;
    cv.getContext('2d').drawImage(src, 0, 0, cw, ch);
    const blob = await new Promise(res => cv.toBlob(res, 'image/png'));
    if (!blob) throw new Error('encode');
    return new File([blob], 'logo.png', { type: 'image/png' });
  } catch (e) { throw new Error(LOGO_ERROR); } finally { if (bmp && bmp.close) bmp.close(); if (url) URL.revokeObjectURL(url); }
}
let logoSeq = 0, logoRemoved = false;   // choice counter (late conversions are dropped); Remove pressed but not saved yet
function logoReset() { ++logoSeq; logoRemoved = false; if (logoBlobUrl) URL.revokeObjectURL(logoBlobUrl); logoBlobUrl = null; logoPng = null; }
/* Restore the logo card to its stored state: stored logo (or none), default note, no pending conversion. */
function logoShowStored() {
  const box = $('#logo_box'), note = $('#logo_note'), cur = S.settings && S.settings.logo;
  if (box) {
    box.textContent = '';
    if (cur && !logoRemoved) { const img = document.createElement('img'); img.id = 'logo_preview'; img.alt = 'Current logo'; img.src = api.url('attachments/' + encodeURIComponent(cur)); box.appendChild(img); }
    box.hidden = !box.firstChild;
  }
  if (logoBlobUrl) URL.revokeObjectURL(logoBlobUrl);   // the <img> above no longer uses it
  logoBlobUrl = null; logoPng = null;
  if (note) { note.className = 'small muted logo-note'; note.textContent = logoRemoved ? 'Logo will be removed – click Save to apply.' : cur ? 'A logo is set. Choose a new file to replace it.' : ''; }
}
PAGES.settings = async () => {
  const canNumbering = can('settings', 'write') && scopeOf('settings') === 'all';
  const nextNo = type => canNumbering ? api('GET', 'numbering/status?type=' + type).catch(() => null) : Promise.resolve(null);
  const [, numInv, numOff] = await Promise.all([(async () => { S.settings = await api('GET', 'settings'); await loadAll(['templates']); logoReset(); })(), nextNo('invoice'), nextNo('offer')]);
  const s = S.settings;
  const numLine = (label, st) => `<p>${label}: <b>${esc(st?.next?.[0] ?? '—')}</b>${st?.pattern ? ` <span class="muted small">(pattern ${esc(st.pattern)})</span>` : ''}</p>`;
  const numberingCard = canNumbering ? `<div class="card" id="card-numbering"><h2>Document numbering</h2>${numLine('Next invoice number', numInv)}${numLine('Next offer number', numOff)}
    <p><a class="btn" href="#/numbering" id="numbering-link">Change numbering…</a></p><p class="muted small">Pattern, start number, reset (yearly/monthly) and the history of changes.</p></div>` : '';
  const f = (k, l, t = 'text', extra = '') => fieldHTML({ k, l, t, ...extra }, s);
  const tpls = S.d.templates || [];
  const hebesatz = ['gewerbe', 'gmbh'].includes(s.company_type);
  return `<div class="head"><div><h1>Business settings</h1><div class="muted">Your business, documents and data. Personal items (profile, tax profile, calendars, tokens) are under <a href="#/me">My settings</a>.</div></div><button class="primary" data-a="saveSettings">Save settings</button></div>
  <div class="grid g2"><div class="card" id="card-identity"><h2>Business identity</h2>${f('company_name', 'Business name')}${f('owner_name', 'Your name (signature)')}${f('street', 'Street & number')}<div class="row">${f('zip', 'ZIP')}${f('city', 'City')}</div><div class="row">${f('email', 'E-mail')}${f('phone', 'Phone')}</div>${f('website', 'Website')}<div class="row">${f('tax_number', 'Tax number (Steuernr.)')}${f('vat_id', 'VAT ID (USt-IdNr.)')}</div></div>
  <div class="card" id="card-bank"><h2>Bank and logo</h2>${f('bank_name', 'Bank')}<div class="row">${f('iban', 'IBAN')}${f('bic', 'BIC')}</div>
    <div class="field"><label for="logo_file">Logo for documents (PNG, SVG or JPEG)</label><input type="file" id="logo_file" data-change="logoChosen" accept="image/png,image/svg+xml,image/jpeg,image/webp,image/gif">
      <div class="logo-preview logo-checker" id="logo_box" ${s.logo ? '' : 'hidden'}>${s.logo ? `<img id="logo_preview" alt="Current logo" src="${esc(api.url('attachments/' + encodeURIComponent(s.logo)))}">` : ''}</div>
      <div class="small muted logo-note" id="logo_note">${s.logo ? 'A logo is set. Choose a new file to replace it.' : ''}</div>
      ${s.logo && !/\.(png|jpe?g)$/i.test(s.logo) ? '<p class="small" id="logo_hint">The stored logo cannot be printed. Choose the file again; it is converted automatically.</p>' : ''}
      ${s.logo ? '<button class="sm" data-a="removeLogo">Remove logo</button>' : ''}</div></div></div>
  <div class="card" id="card-tax"><h2>Business tax set-up</h2>
    ${fieldHTML({ k: 'company_type', l: 'Company type', t: 'select', o: [['freiberufler', 'Freiberufler (EÜR, no trade tax)'], ['gewerbe', 'Gewerbetreibender / Einzelunternehmen'], ['gmbh', 'UG / GmbH']] }, s).replace('<select ', '<select data-change="settingsCompanyType" ')}
    ${fieldHTML({ k: 'state', l: 'Federal state (public holidays)', t: 'select', o: Object.entries(S.states || {}) }, s)}
    ${f('kleinunternehmer', 'Kleinunternehmer (§19 UStG) – no VAT on invoices', 'check')}
    <div class="row">${fieldHTML({ k: 'vat_rate', l: 'Default VAT %', t: 'select', o: [19, 7, 0] }, s)}<div id="hebesatz_wrap" ${hebesatz ? '' : 'hidden'}>${f('hebesatz', 'Gewerbesteuer Hebesatz %', 'number')}</div></div>
    ${fieldHTML({ k: 'accounting', l: 'Revenue counted…', t: 'select', o: [['eur', 'when paid (EÜR / Ist-Versteuerung)'], ['accrual', 'when invoiced (Soll)']] }, s)}
    <p class="small muted">Tax figures are planning estimates (Einkommensteuer tariff §32a, Soli, Gewerbesteuer incl. §35 credit). Always confirm with your Steuerberater.</p></div>
  <div class="card" id="card-defaults"><h2>Documents and defaults</h2><div class="row">${fieldHTML({ k: 'default_rate', l: 'Default hourly rate €', t: 'number', m: true }, s)}${f('payment_days', 'Payment term (days)', 'number')}${f('offer_valid_days', 'Offers valid (days)', 'number')}${fieldHTML({ k: 'default_template', l: 'Default template', t: 'select', o: S.templates.map(t => [t.id, t.name]) }, s)}</div>
    <h3 style="margin-top:12px">Document templates</h3><div class="row" style="align-items:center"><div class="right auto"><button data-a="editTemplate">+ New template</button></div></div><table>${S.templates.map(t => `<tr><td><b>${esc(t.name)}</b> <span class="muted small">${esc(t.layout)} · ${esc(t.language)}</span></td><td><span class="dot" style="background:${esc(t.accent)}"></span></td><td class="right"><button class="sm" data-a="editTemplate" data-id="${t.id}">${tpls.find(x => x.id === t.id) ? 'Edit' : 'Copy & customise'}</button></td></tr>`).join('')}</table></div>
  ${numberingCard}
  ${teamVisibilityCard()}
  <div class="card" id="card-data"><h2>Data & sync</h2><p>Data folder on this device:<br><code>${esc(S.data_dir || '')}</code></p><p class="muted small">Put this folder inside a Syncthing-shared folder and start permitA38 with <code>permita38 --data &lt;that folder&gt;</code> on each device. See the README for details.</p>
    ${can('settings', 'write') && scopeOf('settings') === 'all' ? `<h3 style="margin-top:12px">Data transfer</h3>
    <p class="small"><a href="#/dataexport">Data export and import</a>: a copy of all your data, or fill a new empty instance.</p>
    <p class="small"><a href="#/import">Import documents from another tool</a>: offers, invoices, customers and expenses.</p>` : ''}</div>`;
};
A.logoChosen = async el => {
  const f = el.files[0], my = ++logoSeq;
  logoShowStored();
  if (!f) return;
  try {
    const png = await logoAsPng(f);
    if (my !== logoSeq) return;   // a newer choice (or a re-render) started meanwhile
    const box = $('#logo_box'), note = $('#logo_note');
    if (!box || !note) return;    // the page was left
    logoPng = png; logoRemoved = false; logoShowStored(); logoPng = png;
    logoBlobUrl = URL.createObjectURL(png);
    let img = $('#logo_preview'); if (!img) { img = document.createElement('img'); img.id = 'logo_preview'; img.alt = 'Current logo'; box.appendChild(img); }
    img.src = logoBlobUrl; box.hidden = false; note.className = 'small muted logo-note'; note.textContent = 'Not saved yet – click Save to use this logo.';
  } catch (e) {
    if (my !== logoSeq) return;
    el.value = ''; logoShowStored();
    const note = $('#logo_note'); if (note) { note.className = 'small logo-note warn'; note.textContent = e.message; }
  }
};
A.removeLogo = () => {
  ++logoSeq; logoRemoved = true;
  const fi = $('#logo_file'); if (fi) fi.value = '';
  const hint = $('#logo_hint'); if (hint) hint.hidden = true;
  logoShowStored();
};
A.settingsCompanyType = el => { const w = $('#hebesatz_wrap'); if (w) w.hidden = !['gewerbe', 'gmbh'].includes(el.value); };
A.saveSettings = async () => {
  const s = { ...S.settings };
  const txt = ['company_name', 'owner_name', 'street', 'zip', 'city', 'email', 'phone', 'website', 'tax_number', 'vat_id', 'bank_name', 'iban', 'bic', 'company_type', 'state', 'accounting', 'default_template'];
  const nums = ['hebesatz', 'payment_days', 'offer_valid_days', 'vat_rate'];   // plain numbers; the money field default_rate is read below
  txt.forEach(k => { const e = $('#f_' + k); if (e) s[k] = e.value; });
  nums.forEach(k => { const e = $('#f_' + k); if (e) s[k] = e.value === '' ? 0 : parseFloat(e.value); });
  const dr = $('#f_default_rate');
  if (dr) { const r = Money.parseInput(dr.value); if (!r.ok) throw new Error(`Default hourly rate: ${r.error}`); s.default_rate = r.value ?? '0'; }
  s.kleinunternehmer = $('#f_kleinunternehmer').checked;
  delete s.personal_tax;
  if ($('#f_tl_employee')) s.team_timeline_visibility = { employee: $('#f_tl_employee').value, accountant: $('#f_tl_accountant').value };
  const lf = $('#logo_file').files[0];
  if (logoRemoved) s.logo = null;
  else if (lf) {
    if (!logoPng) { try { logoPng = await logoAsPng(lf); } catch (e) { return toast(e.message, true); } }
    s.logo = (await api.upload(logoPng)).name;
  }
  S.settings = await api('PUT', 'settings', s); delete S.settings.sanity_warnings; toast('Settings saved'); render();
};
A.editTemplate = el => {
  const all = S.templates, src = el?.dataset?.id ? all.find(t => t.id === el.dataset.id) : { layout: 'classic', accent: '#1f4e79', language: 'de', show_logo: true };
  const custom = (S.d.templates || []).find(t => t.id === src.id), t = custom ? src : { ...src, id: undefined, name: src.name ? src.name + ' (copy)' : '' };
  openForm({
    title: custom ? 'Edit template' : 'New template', vals: t, wide: true,
    note: '<p class="muted small">Placeholders: {customer_name} {contact} {number} {date} {valid_until} {due_date} {company} {owner}</p>',
    fields: [{ k: 'name', l: 'Template name' }, { k: 'layout', l: 'Layout', t: 'select', o: [['classic', 'Classic – colour bar'], ['modern', 'Modern – header band'], ['minimal', 'Minimal – black & white']], row: 1 }, { k: 'accent', l: 'Accent colour', t: 'color', row: 1 }, { k: 'language', l: 'Language', t: 'select', o: [['de', 'Deutsch'], ['en', 'English']], row: 1 },
      { k: 'intro_offer', l: 'Offer – intro', t: 'area' }, { k: 'outro_offer', l: 'Offer – closing', t: 'area', rows: 2 }, { k: 'intro_invoice', l: 'Invoice – intro', t: 'area' }, { k: 'outro_invoice', l: 'Invoice – closing / payment note', t: 'area', rows: 2 }, { k: 'closing', l: 'Sign-off', row: 2 }, { k: 'show_logo', l: 'Show logo', t: 'check', row: 2 }],
    save: async v => { if (!v.name) throw new Error('Name required'); await api.upsert('templates', v); toast('Template saved'); await bootstrap(); render(); },
    del: custom ? async () => { await api('DELETE', 'templates/' + t.id); await bootstrap(); render(); } : null
  });
};
document.addEventListener('click', e => { if (e.target.closest('[data-stop]')) e.stopPropagation(); }, true);
