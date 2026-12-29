/* devtasks web app — vanilla JS, no external dependencies. */
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const api = async (path, opts = {}) => {
  const r = await fetch('/api/' + path, { headers: { 'Content-Type': 'application/json' }, ...opts,
    body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
};
const toast = (msg) => { const t = $('#toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 3000); };
const stClass = s => s === 'Done' ? 'st-Done' : s === 'Blocked' ? 'st-Blocked' : 'st-In';
const fmtDay = d => { const x = new Date(d + 'T00:00:00'); return x.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }); };
// local-date ISO (toISOString() is UTC and shifts the day back in UTC+ timezones like Asia/Dhaka)
const isoLocal = x => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
const addDays = (d, n) => { const x = new Date(d + 'T00:00:00'); x.setDate(x.getDate() + n); return isoLocal(x); };
const COLORS = Array.from({ length: 12 }, (_, i) => `var(--c${i + 1})`);
let META = { categories: [], statuses: [], projects: [], today: isoLocal(new Date()) };

/* ---------- theme ---------- */
try { const t = localStorage.getItem('devtasks-theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
$('#themeBtn').onclick = () => {
  const cur = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('devtasks-theme', next); } catch (e) {}
};

/* ---------- sync button + status polling ---------- */
async function pollSync() {
  try {
    const s = await api('sync');
    const btn = $('#syncBtn');
    btn.disabled = s.running;
    btn.textContent = s.running ? '⟳ Syncing…' : '⟳ Sync now';
    const last = (s.history || [])[0];
    $('#syncState').textContent = s.running ? (s.log.slice(-1)[0] || 'starting…').slice(0, 70)
      : last ? `last sync ${last.started.replace('T', ' ').slice(0, 16)} · ${last.status}` : 'never synced';
    if (s.running) setTimeout(pollSync, 2000);
    else if (pollSync.wasRunning) { toast(s.error ? 'Sync failed: ' + s.error : 'Sync finished'); route(); }
    pollSync.wasRunning = s.running;
  } catch (e) { $('#syncState').textContent = 'server offline'; }
}
async function startSync(body = { mode: 'recent' }) {
  try { await api('sync', { method: 'POST', body }); toast('Sync started'); pollSync.wasRunning = true; setTimeout(pollSync, 500); }
  catch (e) { toast(e.message); }
}
$('#syncBtn').onclick = () => startSync({ mode: 'recent' });

/* ---------- task dialog ---------- */
function openTask(t, onSaved) {
  const f = $('#taskForm');
  $('#taskDlgTitle').textContent = t.id ? 'Edit task' : 'Add task';
  f.category.innerHTML = META.categories.map(c => `<option>${esc(c)}</option>`).join('');
  f.status.innerHTML = META.statuses.map(c => `<option>${esc(c)}</option>`).join('');
  for (const k of ['day', 'project', 'module', 'category', 'status', 'hours', 'task', 'details', 'refs']) f[k].value = t[k] ?? '';
  if (!t.day) f.day.value = META.today;
  if (!t.category) f.category.value = 'Feature';
  if (!t.status) f.status.value = 'Done';
  const dlg = $('#taskDlg');
  dlg.onclose = async () => {
    if (dlg.returnValue !== 'save') return;
    const body = Object.fromEntries(new FormData(f));
    body.hours = body.hours ? Number(body.hours) : null;
    try {
      if (t.id) await api('tasks/' + t.id, { method: 'PUT', body }); else await api('tasks', { method: 'POST', body });
      toast('Saved'); onSaved && onSaved();
    } catch (e) { toast(e.message); }
  };
  dlg.returnValue = '';
  dlg.showModal();
}
async function setStatus(id, status, cb) { await api('tasks/' + id, { method: 'PUT', body: { status } }); cb && cb(); }
async function delTask(id, cb) { if (!confirm('Delete this task?')) return; await api('tasks/' + id, { method: 'DELETE' }); toast('Deleted'); cb && cb(); }

function taskHTML(t) {
  return `<div class="task" data-id="${t.id}">
    <input type="checkbox" class="chk" ${t.status === 'Done' ? 'checked' : ''} title="Done">
    <div><div class="t">${esc(t.task)} ${t.status !== 'Done' ? `<span class="pill ${stClass(t.status)}">${esc(t.status)}</span>` : ''}</div>
      <div class="d">${esc(t.details)}</div>
      <div class="src">${t.module ? `<span class="pill">${esc(t.module)}</span> ` : ''}${esc(t.category)}${t.refs ? ' · ' + esc(t.refs) : ''} · ${esc(t.source || t.origin)}${t.edited ? ' · edited' : ''}</div></div>
    <div class="tools"><button class="ed">Edit</button><button class="del danger">✕</button></div></div>`;
}
function wireTasks(root, all, refresh) {
  root.querySelectorAll('.task').forEach(el => {
    const t = all.find(x => x.id == el.dataset.id);
    el.querySelector('.chk').onchange = e => setStatus(t.id, e.target.checked ? 'Done' : 'In progress', refresh);
    el.querySelector('.ed').onclick = () => openTask(t, refresh);
    el.querySelector('.del').onclick = () => delTask(t.id, refresh);
  });
}

/* ---------- charts (SVG / CSS) ---------- */
function bars(items, max = 12) {
  const top = items.slice(0, max), m = Math.max(1, ...top.map(i => i.n));
  return top.map((i, k) => `<div class="bar-row"><span class="name" title="${esc(i.k)}">${esc(i.k || '—')}</span>
    <div class="track"><div class="bar" style="width:${(i.n / m * 100).toFixed(1)}%;background:${COLORS[k % 12]}"></div></div><b>${i.n}</b></div>`).join('') || '<p class="muted">No data</p>';
}
function columns(items, kind) {
  if (!items.length) return '<p class="muted">No data</p>';
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const n = items.length, W = Math.max(640, n * 16), H = 190, top = 18, left = 6;
  const bw = (W - left * 2) / n, m = Math.max(1, ...items.map(i => i.n)), barW = Math.min(bw * 0.72, 56);
  const step = Math.max(1, Math.ceil(n / Math.floor(W / 54)));
  const label = (k, i) => {
    if (kind === 'month') { const [y, mo] = k.split('-'); return [MON[+mo - 1], (i === 0 || mo === '01') ? y : '']; }
    const [y, mo, d] = k.split('-'); return [String(+d), (i === 0 || d === '01') ? MON[+mo - 1] : ''];
  };
  return `<svg viewBox="0 0 ${W} ${H + top + 34}" width="100%" style="max-height:300px" preserveAspectRatio="xMidYMid meet" role="img">
    ${items.map((it, k) => { const h = it.n / m * H, cx = left + k * bw + bw / 2, [a, b] = label(it.k, k);
      return `<g><title>${it.k}: ${it.n} tasks</title>
      <rect x="${cx - barW / 2}" y="${top + H - h}" width="${barW}" height="${Math.max(h, it.n ? 2 : 0)}" fill="var(--accent)" rx="3"></rect>
      ${it.n && (bw >= 20 || it.n === m) ? `<text x="${cx}" y="${top + H - h - 5}" font-size="11" text-anchor="middle" fill="var(--muted)">${it.n}</text>` : ''}
      ${k % step === 0 || b ? `<text x="${cx}" y="${top + H + 15}" font-size="11" text-anchor="middle" fill="var(--muted)">${a}</text>` : ''}
      ${b ? `<text x="${cx}" y="${top + H + 29}" font-size="10.5" font-weight="600" text-anchor="middle" fill="var(--text)">${b}</text>` : ''}</g>`; }).join('')}
  </svg>`;
}

function donut(items) {
  const total = items.reduce((a, b) => a + b.n, 0) || 1; let acc = 0;
  const r = 60, c = 2 * Math.PI * r;
  const segs = items.map((i, k) => { const len = i.n / total * c; const s = `<circle r="${r}" cx="80" cy="80" fill="none" stroke="${COLORS[k % 12]}" stroke-width="26"
      stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-acc}" transform="rotate(-90 80 80)"><title>${esc(i.k)}: ${i.n}</title></circle>`; acc += len; return s; }).join('');
  return `<div class="row" style="align-items:flex-start"><svg viewBox="0 0 160 160" width="160" height="160">${segs}
    <text x="80" y="86" text-anchor="middle" font-size="20" font-weight="700" fill="var(--text)">${total}</text></svg>
    <div class="legend" style="flex-direction:column">${items.map((i, k) => `<span><i style="background:${COLORS[k % 12]}"></i>${esc(i.k)} — ${i.n}</span>`).join('')}</div></div>`;
}
function heatmap(cells, startDay, endDay) {
  const map = Object.fromEntries(cells.map(c => [c.k, c.n]));
  const first = new Date(startDay + 'T00:00:00'), end = new Date(endDay + 'T00:00:00');
  const start = new Date(first); start.setDate(start.getDate() - start.getDay());
  const weeks = Math.floor((end - start) / 864e5 / 7) + 1, s = 16, L = 34, T = 18;
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const out = []; let lastLabelX = -99, lastMonth = -1;
  for (let w = 0; w < weeks; w++) for (let y = 0; y < 7; y++) {
    const d = new Date(start); d.setDate(d.getDate() + w * 7 + y);
    if (d < first || d > end) continue;
    const key = iso(d), n = map[key] || 0, lvl = n === 0 ? 0 : n < 3 ? 1 : n < 6 ? 2 : n < 10 ? 3 : 4;
    out.push(`<rect x="${L + w * s}" y="${T + y * s}" width="${s - 3}" height="${s - 3}" rx="3" fill="var(--heat${lvl})" data-d="${key}" style="cursor:pointer"><title>${key}: ${n} tasks</title></rect>`);
    if (d.getMonth() !== lastMonth && (y === 0 || d.getDate() === 1 || +d === +first)) {
      lastMonth = d.getMonth();
      const x = L + w * s;
      if (x - lastLabelX >= 3 * s) { lastLabelX = x;
        out.push(`<text x="${x}" y="11" font-size="10.5" fill="var(--muted)">${d.toLocaleDateString(undefined, { month: 'short' })}${d.getMonth() === 0 || out.length < 2 ? ' ' + d.getFullYear() : ''}</text>`); }
    }
  }
  ['Mon', 'Wed', 'Fri'].forEach((l, i) => out.push(`<text x="0" y="${T + (i * 2 + 1) * s + 10}" font-size="10" fill="var(--muted)">${l}</text>`));
  const W = L + weeks * s, H = T + 7 * s;
  return `<div class="heat"><svg viewBox="0 0 ${W} ${H}" id="heatSvg" style="width:100%;max-width:${weeks * 30 + L}px;height:auto;display:block">${out.join('')}</svg></div>`;
}

/* ---------- pages ---------- */
const RANGES = { all: ['', ''], year: () => [new Date().getFullYear() + '-01-01', ''], month: () => [META.today.slice(0, 8) + '01', ''],
  d30: () => [addDays(META.today, -30), ''], week: () => [addDays(META.today, -7), ''] };
let dashRange = 'all';

async function pageDashboard(app) {
  const [frm, to] = typeof RANGES[dashRange] === 'function' ? RANGES[dashRange]() : RANGES[dashRange];
  const [s, days] = await Promise.all([api(`summary?from=${frm}&to=${to}`), api('days')]);
  const start = frm || s.first_day || META.today, end = to || META.today;
  const span = Math.round((new Date(end) - new Date(start)) / 864e5) + 1;
  // short ranges: tasks per day (zeros filled in); long ranges: tasks per month
  let chartTitle = 'Tasks per month', chart = columns(s.by_month, 'month');
  if (span <= 62) {
    const m = Object.fromEntries(s.heatmap.map(c => [c.k, c.n])), items = [];
    for (let d = start, i = 0; d <= end && i < 400; d = addDays(d, 1), i++) items.push({ k: d, n: m[d] || 0 });
    chartTitle = 'Tasks per day'; chart = columns(items, 'day');
  }
  const recent = days.filter(d => d.day >= start && d.day <= end).slice(0, 8);
  const label = { all: 'All time', year: 'This year', month: 'This month', d30: 'Last 30 days', week: 'Last 7 days' };
  app.innerHTML = `
  <div class="row" style="justify-content:space-between;margin-bottom:12px"><h2 style="margin:0">Dashboard</h2>
    <div class="row">${Object.entries(label).map(([k, l]) => `<button class="${k === dashRange ? 'primary' : ''}" data-r="${k}">${l}</button>`).join('')}</div></div>
  <div class="kpis">
    ${[['Tasks', s.tasks], ['Done', s.done], ['Open', s.open], ['Days worked', s.days], ['Commits', s.commits],
       ['Hours with Claude', s.hours], ['Tasks / day', s.days ? (s.tasks / s.days).toFixed(1) : 0], ['Work-day streak', s.streak]]
      .map(([l, v]) => `<div class="card kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('')}
  </div>
  <div class="card section"><div class="row" style="justify-content:space-between"><h3>Activity — ${label[dashRange].toLowerCase()}</h3>
    <span class="muted small">${fmtDay(start)} → ${fmtDay(end)}</span></div>${heatmap(s.heatmap, start, end)}
    <div class="legend muted"><span>Less</span>${[0, 1, 2, 3, 4].map(l => `<i style="background:var(--heat${l})"></i>`).join('')}<span>More · click a day to open it</span></div></div>
  <div class="dash">
    <div class="card span2"><h3>${chartTitle}</h3>${chart}</div>
    <div class="card recent"><h3>Recent days</h3><div class="daylist">${recent.map(d => `
      <a href="#/day/${d.day}" class="recent-item"><div class="row" style="justify-content:space-between">
        <b>${fmtDay(d.day)}</b><span class="pill">${d.tasks} tasks</span></div>
        <div class="muted small">${esc((d.projects || '').split(',').join(', '))}</div></a>`).join('') || '<p class="muted">No days in this range.</p>'}</div></div>
    <div class="card"><h3>By category</h3>${donut(s.by_category)}</div>
    <div class="card span2"><h3>By project</h3>${bars(s.by_project, 20)}</div>
  </div>
  <p class="muted small">Last sync: ${s.last_sync ? esc(s.last_sync.started.replace('T', ' ')) + ' — ' + esc(s.last_sync.message || s.last_sync.status) : 'never'}</p>`;
  app.querySelectorAll('[data-r]').forEach(b => b.onclick = () => { dashRange = b.dataset.r; route(); });
  app.querySelectorAll('#heatSvg rect').forEach(r => r.onclick = () => location.hash = '#/day/' + r.dataset.d);
}

async function pageDays(app) {
  const days = await api('days');
  app.innerHTML = `<div class="row" style="justify-content:space-between"><h2>Days</h2>
    <div class="row"><input id="dq" placeholder="Filter by project or date…" style="width:260px">
    <input type="date" id="dgo" value="${META.today}" style="width:160px"><button id="dgoBtn">Open day</button></div></div>
    <div class="daylist" id="dl"></div>`;
  const draw = () => {
    const q = $('#dq').value.toLowerCase();
    $('#dl').innerHTML = days.filter(d => !q || d.day.includes(q) || (d.projects || '').toLowerCase().includes(q)).map(d => `
      <div class="card dayitem" data-d="${d.day}"><div><div class="date">${fmtDay(d.day)}</div><div class="muted small">${d.day}</div></div>
        <div><div>${esc(d.projects)}</div>${d.notes ? `<div class="muted small">📝 ${esc(d.notes)}</div>` : ''}</div>
        <div class="row"><span class="pill">${d.tasks} tasks</span><span class="pill st-Done">${d.done || 0} done</span>
          <span class="pill">${d.commits} commits</span>${d.active_hours ? `<span class="pill">${d.active_hours} h</span>` : ''}</div></div>`).join('')
      || '<div class="empty">No days yet. Press <b>Sync now</b>, or run <code>devtasks sync --full</code>.</div>';
    app.querySelectorAll('.dayitem').forEach(el => el.onclick = () => location.hash = '#/day/' + el.dataset.d);
  };
  $('#dq').oninput = draw; $('#dgoBtn').onclick = () => location.hash = '#/day/' + $('#dgo').value;
  draw();
}

async function pageDay(app, day) {
  const d = await api('day/' + day);
  const groups = {};
  d.tasks.forEach(t => (groups[t.project || 'Other'] ||= []).push(t));
  const info = d.info || {};
  app.innerHTML = `
  <div class="row" style="justify-content:space-between;margin-bottom:12px">
    <div class="row"><button id="prev">◀</button><h2 style="margin:0">${fmtDay(day)}</h2><button id="next">▶</button>
      <input type="date" id="pick" value="${day}" style="width:160px"></div>
    <div class="row"><button id="add" class="primary">+ Add task</button><button id="sday">Re-sync this day</button></div></div>
  <div class="kpis">${[['Tasks', d.tasks.length], ['Done', d.tasks.filter(t => t.status === 'Done').length],
    ['Commits', d.commits.length], ['Hours with Claude', info.active_hours || 0], ['Chat sessions', d.chat.length]]
    .map(([l, v]) => `<div class="card kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('')}</div>
  <div class="grid g2">
    <div class="card"><h3>Tasks</h3><div id="tl">${Object.entries(groups).map(([p, ts]) =>
      `<div class="proj-group"><h4>${esc(p)}</h4>${ts.map(taskHTML).join('')}</div>`).join('') || '<p class="muted">No tasks for this day.</p>'}</div></div>
    <div>
      <div class="card section"><h3>Notes for the day</h3><textarea id="notes" rows="3" placeholder="Meetings, blockers, anything to remember…">${esc(info.notes || '')}</textarea>
        <div class="row end" style="margin-top:6px"><button id="saveNotes">Save notes</button></div></div>
      <div class="card section"><h3>Commits (${d.commits.length})</h3>${d.commits.map(c => `<div style="padding:4px 0;border-bottom:1px solid var(--line)">
        <span class="muted small">${c.ts.slice(11, 16)}</span> <span class="pill">${esc(c.repo)}</span> <code class="small">${c.hash.slice(0, 7)}</code> ${esc(c.subject)}
        ${c.modules ? `<div class="src">${esc(c.modules)}</div>` : ''}</div>`).join('') || '<p class="muted">No commits.</p>'}</div>
      <div class="card"><h3>Claude chats (${d.chat.length})</h3>${d.chat.map(s => `<div style="padding:4px 0;border-bottom:1px solid var(--line)">
        <span class="muted small">${s.first_ts.slice(11, 16)} · ${(s.active / 3600).toFixed(1)} h · session ${s.session.slice(0, 8)}</span>
        <ul style="margin:4px 0 0 18px;padding:0">${s.tasks.map(t => `<li>${esc(t.task)}</li>`).join('')}</ul></div>`).join('') || '<p class="muted">No chats.</p>'}</div>
    </div></div>`;
  const refresh = () => pageDay(app, day);
  wireTasks(app, d.tasks, refresh);
  $('#prev').onclick = () => location.hash = '#/day/' + addDays(day, -1);
  $('#next').onclick = () => location.hash = '#/day/' + addDays(day, 1);
  $('#pick').onchange = e => location.hash = '#/day/' + e.target.value;
  $('#add').onclick = () => openTask({ day }, refresh);
  $('#sday').onclick = () => startSync({ mode: 'since', since: day, force: true });
  $('#saveNotes').onclick = async () => { await api('day/' + day, { method: 'PUT', body: { notes: $('#notes').value } }); toast('Notes saved'); };
}

let taskFilters = { from: '', to: '', project: '', category: '', status: '', q: '' };
async function pageTasks(app) {
  const qs = new URLSearchParams(taskFilters).toString();
  const tasks = await api('tasks?' + qs);
  const multi = (k, arr) => { const sel = taskFilters[k] ? taskFilters[k].split(',') : [];
    return `<details class="ms" id="f_${k}"><summary>${sel.length ? esc(sel.length > 2 ? sel.length + ' selected' : sel.join(', ')) : 'All'}</summary>
      <div class="ms-menu"><div class="row ms-act"><a href="#" data-all>All</a><a href="#" data-none>Clear</a></div>
      ${arr.map(x => `<label><input type="checkbox" value="${esc(x)}" ${sel.includes(x) ? 'checked' : ''}> ${esc(x)}</label>`).join('')}</div></details>`; };
  app.innerHTML = `
  <div class="row" style="justify-content:space-between"><h2>Tasks <span class="muted small">${tasks.length}</span></h2>
    <div class="row"><button id="add" class="primary">+ Add task</button>
      <select id="fmt" style="width:auto"><option value="xlsx">Excel (.xlsx)</option><option value="csv">CSV</option><option value="json">JSON</option><option value="md">Markdown</option></select>
      <button id="exp">⬇ Export</button><button id="imp">⬆ Import</button><input type="file" id="impFile" accept=".json,.csv,.xlsx" hidden></div></div>
  <div class="card section filters">
    <label>From<input type="date" id="f_from" value="${taskFilters.from}"></label>
    <label>To<input type="date" id="f_to" value="${taskFilters.to}"></label>
    <div class="flabel">Project${multi('project', META.projects)}</div>
    <div class="flabel">Category${multi('category', META.categories)}</div>
    <div class="flabel">Status${multi('status', META.statuses)}</div>
    <label>Search<input id="f_q" value="${esc(taskFilters.q)}" placeholder="text, module, PR…"></label>
  </div>
  <div class="card" style="overflow:auto;max-height:70vh"><table><thead><tr><th>Date</th><th>Project</th><th>Module</th><th>Task</th><th>Category</th><th>Status</th><th>Refs</th><th></th></tr></thead>
  <tbody>${tasks.map(t => `<tr data-id="${t.id}"><td style="white-space:nowrap"><a href="#/day/${t.day}">${t.day}</a></td><td>${esc(t.project)}</td><td class="small">${esc(t.module)}</td>
    <td><b>${esc(t.task)}</b><div class="muted small">${esc(t.details)}</div></td><td class="small">${esc(t.category)}</td>
    <td><select class="st" style="width:auto">${META.statuses.map(s => `<option ${s === t.status ? 'selected' : ''}>${s}</option>`).join('')}</select></td>
    <td class="small">${esc(t.refs)}</td><td style="white-space:nowrap"><button class="ed">Edit</button> <button class="del danger">✕</button></td></tr>`).join('')}</tbody></table>
    ${tasks.length ? '' : '<div class="empty">No tasks match.</div>'}</div>`;
  for (const k of ['from', 'to', 'q']) { const el = $('#f_' + k); el.onchange = () => { taskFilters[k] = el.value; route(); }; }
  // multi-selects: tick several, the list reloads when the dropdown closes
  app.querySelectorAll('details.ms').forEach(dd => {
    const k = dd.id.slice(2), boxes = [...dd.querySelectorAll('input')];
    const val = () => boxes.filter(b => b.checked).map(b => b.value).join(',');
    const sum = dd.querySelector('summary');
    const label = () => { const v = val().split(',').filter(Boolean); sum.textContent = !v.length ? 'All' : v.length > 2 ? v.length + ' selected' : v.join(', '); };
    boxes.forEach(b => b.onchange = label);
    dd.querySelector('[data-all]').onclick = e => { e.preventDefault(); boxes.forEach(b => b.checked = true); label(); };
    dd.querySelector('[data-none]').onclick = e => { e.preventDefault(); boxes.forEach(b => b.checked = false); label(); };
    dd.ontoggle = () => { if (!dd.open && val() !== taskFilters[k]) { taskFilters[k] = boxes.every(b => b.checked) ? '' : val(); route(); } };
  });
  document.onclick = e => app.querySelectorAll('details.ms[open]').forEach(dd => { if (!dd.contains(e.target)) dd.open = false; });
  const refresh = () => pageTasks(app);
  app.querySelectorAll('tbody tr').forEach(tr => {
    const t = tasks.find(x => x.id == tr.dataset.id);
    tr.querySelector('.st').onchange = e => setStatus(t.id, e.target.value, () => toast('Status updated'));
    tr.querySelector('.ed').onclick = () => openTask(t, refresh);
    tr.querySelector('.del').onclick = () => delTask(t.id, refresh);
  });
  $('#add').onclick = () => openTask({}, refresh);
  $('#exp').onclick = () => { location.href = `/api/export?format=${$('#fmt').value}&${qs}`; };
  $('#imp').onclick = () => $('#impFile').click();
  $('#impFile').onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    const buf = new Uint8Array(await file.arrayBuffer()); let bin = '';
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    try { const r = await api('import', { method: 'POST', body: { filename: file.name, content: btoa(bin) } });
      toast(`Imported ${r.added} tasks, skipped ${r.skipped}`); refresh(); } catch (err) { toast(err.message); }
  };
}

async function pageOpen(app) {
  const tasks = await api('open');
  app.innerHTML = `<h2>Open items <span class="muted small">${tasks.length} in progress or blocked</span></h2>
    <p class="muted">Work that wasn't finished on the day it was logged. Tick a task when it's done, or edit it.</p>
    <div class="card" id="ol">${tasks.map(t => `<div class="muted small" style="margin-top:8px"><a href="#/day/${t.day}">${fmtDay(t.day)}</a> · ${esc(t.project)}</div>${taskHTML(t)}`).join('')
      || '<div class="empty">Nothing open. 🎉</div>'}</div>`;
  wireTasks(app, tasks, () => pageOpen(app));
}

async function pageReports(app) {
  const monday = (() => { const x = new Date(META.today + 'T00:00:00'); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return isoLocal(x); })();
  app.innerHTML = `<h2>Reports</h2><div class="grid g2">
    <div class="card"><h3>Daily standup</h3><div class="row"><input type="date" id="sd" value="${META.today}" style="width:170px"><button id="sgo" class="primary">Generate</button><button id="scp">Copy</button></div>
      <pre class="out" id="sout">…</pre></div>
    <div class="card"><h3>Period report</h3><div class="row">
      <button data-p="week">This week</button><button data-p="lweek">Last week</button><button data-p="month">This month</button><button data-p="lmonth">Last month</button></div>
      <div class="row" style="margin-top:8px"><input type="date" id="rf" value="${monday}" style="width:160px"><input type="date" id="rt" value="${META.today}" style="width:160px">
      <button id="rgo" class="primary">Generate</button><button id="rcp">Copy</button></div><pre class="out" id="rout">…</pre></div></div>`;
  const standup = async () => { $('#sout').textContent = (await api('standup?date=' + $('#sd').value)).text; };
  const report = async () => { $('#rout').textContent = (await api(`report?from=${$('#rf').value}&to=${$('#rt').value}`)).text; };
  $('#sgo').onclick = standup; $('#rgo').onclick = report;
  $('#scp').onclick = () => navigator.clipboard.writeText($('#sout').textContent).then(() => toast('Copied'));
  $('#rcp').onclick = () => navigator.clipboard.writeText($('#rout').textContent).then(() => toast('Copied'));
  app.querySelectorAll('[data-p]').forEach(b => b.onclick = () => {
    const t = META.today, first = t.slice(0, 8) + '01';
    const lmEnd = addDays(first, -1), lmStart = lmEnd.slice(0, 8) + '01';
    const r = { week: [monday, t], lweek: [addDays(monday, -7), addDays(monday, -1)], month: [first, t], lmonth: [lmStart, lmEnd] }[b.dataset.p];
    $('#rf').value = r[0]; $('#rt').value = r[1]; report();
  });
  standup(); report();
}

async function pageSettings(app) {
  const [cfg, sch, st] = await Promise.all([api('config'), api('schedule'), api('sync')]);
  const wd = META.weekdays;
  app.innerHTML = `<h2>Settings</h2>
  <div class="grid g2">
    <div class="card"><h3>End-of-shift schedule</h3>
      <p class="muted small">Every work day at this time, devtasks reads your new commits and Claude chats, updates the task list, writes today's tasks into your Obsidian daily note and refreshes the Excel file.</p>
      <div class="grid2"><label>Shift ends at<input type="time" id="shift" value="${esc(cfg.shift_end)}"></label>
        <label>Time zone<input id="tz" value="${esc(cfg.timezone)}"></label></div>
      <label>Work days</label><div class="chips">${wd.map(d => `<label><input type="checkbox" class="wd" value="${d}" ${cfg.workdays.includes(d) ? 'checked' : ''}>${d}</label>`).join('')}</div>
      <p class="small" style="margin-top:10px">Status: <b>${sch.installed ? '✅ scheduled' : '⏸ not scheduled'}</b> · ${esc(sch.time)} on ${esc(sch.workdays.join(', '))}</p>
      <div class="row"><button id="schOn" class="primary">${sch.installed ? 'Update schedule' : 'Turn on schedule'}</button>${sch.installed ? '<button id="schOff" class="danger">Turn off</button>' : ''}</div>
      <p class="muted small">Update right now from a terminal: <code>${esc(sch.command.replace('--recent', ''))}--today</code></p></div>

    <div class="card"><h3>Sync now</h3>
      <div class="row"><button data-m="today">Today</button><button data-m="recent" class="primary">Last 2 days</button>
        <input type="date" id="since" style="width:160px"><button data-m="since">Since date</button>
        <button data-m="full" title="Reads all history; can take a while">Full history</button></div>
      <label style="margin-top:8px"><input type="checkbox" id="force" style="width:auto"> Re-analyse days even if nothing changed</label>
      <pre class="out" id="slog">${esc((st.log || []).join('\n')) || 'No sync running.'}</pre>
      <table class="small"><thead><tr><th>Started</th><th>Mode</th><th>Result</th></tr></thead><tbody>
      ${(st.history || []).slice(0, 8).map(h => `<tr><td>${esc(h.started.replace('T', ' '))}</td><td>${esc(h.mode)}</td><td>${esc(h.message || h.status)}</td></tr>`).join('')}</tbody></table></div>

    <div class="card"><h3>You</h3>
      <label>Name<input id="developer" value="${esc(cfg.developer)}"></label>
      <label>Git author emails (one per line) — commits by these count as yours<textarea id="emails" rows="5">${esc(cfg.author_emails.join('\n'))}</textarea></label>
      <label>Folders that contain your repos (one per line)<textarea id="roots" rows="2">${esc(cfg.repos_roots.join('\n'))}</textarea></label>
      <button id="disc">Find new repos</button></div>

    <div class="card"><h3>Data sources</h3>
      <label><input type="checkbox" id="src_git" style="width:auto" ${cfg.sources.git ? 'checked' : ''}> Git commits</label>
      <label>Read commits since<input type="date" id="git_since" value="${esc(cfg.sources.git_since)}"></label>
      <label><input type="checkbox" id="src_chats" style="width:auto" ${cfg.sources.chats ? 'checked' : ''}> Claude Code chats</label>
      <label>Chat transcripts<input id="tglob" value="${esc(cfg.sources.transcripts_glob)}"></label>
      <div class="grid2"><label>Claude model<select id="model">${['sonnet', 'haiku', 'opus'].map(m => `<option ${m === cfg.claude.model ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
      <label>Parallel calls<input type="number" min="1" max="8" id="par" value="${cfg.claude.parallel}"></label></div>
      <label>Claude command (blank = find automatically)<input id="cbin" value="${esc(cfg.claude.bin)}"></label></div>

    <div class="card"><h3>Obsidian vault & Excel</h3>
      <label>Vault folder<input id="vpath" value="${esc(cfg.vault.path)}"></label>
      <label><input type="checkbox" id="vwrite" style="width:auto" ${cfg.vault.write_daily_notes ? 'checked' : ''}> Write tasks into daily notes</label>
      <div class="grid2"><label>Section heading<input id="vsec" value="${esc(cfg.vault.section)}"></label>
      <label>Only for the last N days<input type="number" min="0" id="vdays" value="${cfg.vault.recent_days}"></label></div>
      <label><input type="checkbox" id="xauto" style="width:auto" ${cfg.export.auto_xlsx ? 'checked' : ''}> Refresh the Excel file on every sync</label>
      <label>Excel file<input id="xpath" value="${esc(cfg.export.xlsx_path)}"></label></div>

    <div class="card" style="grid-column:1/-1"><h3>Repositories → project</h3>
      <p class="muted small">Each repo's commits are filed under its project. Rename projects to whatever you call them; several repos can share one project.</p>
      <table><thead><tr><th>On</th><th>Repo</th><th>Project</th><th class="small">Path</th></tr></thead><tbody>
      ${cfg.repos.map((r, i) => `<tr><td><input type="checkbox" class="r_on" data-i="${i}" style="width:auto" ${r.enabled ? 'checked' : ''}></td><td><b>${esc(r.name)}</b></td>
        <td><input class="r_proj" data-i="${i}" value="${esc(r.project)}" list="projList"></td><td class="small muted">${esc(r.path)}</td></tr>`).join('')}</tbody></table></div>

    <div class="card" style="grid-column:1/-1"><h3>Projects</h3>
      <p class="muted small">Claude files chat work under these names. The description helps it choose.</p>
      <table><thead><tr><th style="width:28%">Name</th><th>Description</th><th></th></tr></thead><tbody id="ptb">
      ${cfg.projects.map(p => `<tr><td><input class="p_name" value="${esc(p.name)}"></td><td><input class="p_desc" value="${esc(p.description)}"></td><td><button class="p_del danger">✕</button></td></tr>`).join('')}</tbody></table>
      <button id="padd" style="margin-top:8px">+ Add project</button></div>
  </div>
  <div class="row end" style="margin-top:16px;position:sticky;bottom:10px"><button id="save" class="primary">Save settings</button></div>`;

  const collect = () => {
    const c = structuredClone(cfg);
    c.developer = $('#developer').value.trim();
    c.shift_end = $('#shift').value || '18:00'; c.timezone = $('#tz').value.trim() || 'Asia/Dhaka';
    c.workdays = [...app.querySelectorAll('.wd:checked')].map(x => x.value);
    c.author_emails = $('#emails').value.split('\n').map(s => s.trim()).filter(Boolean);
    c.repos_roots = $('#roots').value.split('\n').map(s => s.trim()).filter(Boolean);
    c.sources.git = $('#src_git').checked; c.sources.chats = $('#src_chats').checked;
    c.sources.git_since = $('#git_since').value; c.sources.transcripts_glob = $('#tglob').value;
    c.claude.model = $('#model').value; c.claude.parallel = Number($('#par').value) || 4; c.claude.bin = $('#cbin').value.trim();
    c.vault.path = $('#vpath').value.trim(); c.vault.write_daily_notes = $('#vwrite').checked;
    c.vault.section = $('#vsec').value.trim() || 'Tasks'; c.vault.recent_days = Number($('#vdays').value) || 0;
    c.export.auto_xlsx = $('#xauto').checked; c.export.xlsx_path = $('#xpath').value.trim();
    app.querySelectorAll('.r_on').forEach(x => c.repos[x.dataset.i].enabled = x.checked);
    app.querySelectorAll('.r_proj').forEach(x => c.repos[x.dataset.i].project = x.value.trim() || c.repos[x.dataset.i].name);
    c.projects = [...app.querySelectorAll('#ptb tr')].map(tr => ({ name: $('.p_name', tr).value.trim(), description: $('.p_desc', tr).value.trim() })).filter(p => p.name);
    for (const r of c.repos) if (!c.projects.some(p => p.name === r.project)) c.projects.push({ name: r.project, description: 'git repo ' + r.name });
    return c;
  };
  const save = async (quiet) => { await api('config', { method: 'PUT', body: collect() }); if (!quiet) toast('Settings saved'); await loadMeta(); };
  $('#save').onclick = () => save().then(() => pageSettings(app));
  $('#schOn').onclick = async () => { await save(true); await api('schedule', { method: 'POST', body: { action: 'install' } }); toast('Schedule on'); pageSettings(app); };
  if ($('#schOff')) $('#schOff').onclick = async () => { await api('schedule', { method: 'POST', body: { action: 'remove' } }); toast('Schedule off'); pageSettings(app); };
  $('#disc').onclick = async () => { await save(true); await api('discover', { method: 'POST', body: { roots: collect().repos_roots } }); toast('Repos refreshed'); pageSettings(app); };
  $('#padd').onclick = () => { $('#ptb').insertAdjacentHTML('beforeend', '<tr><td><input class="p_name"></td><td><input class="p_desc"></td><td><button class="p_del danger">✕</button></td></tr>'); wireDel(); };
  const wireDel = () => app.querySelectorAll('.p_del').forEach(b => b.onclick = () => b.closest('tr').remove());
  wireDel();
  app.querySelectorAll('[data-m]').forEach(b => b.onclick = async () => {
    const m = b.dataset.m; if (m === 'since' && !$('#since').value) return toast('Pick a date first');
    if (m === 'full' && !confirm('Read all history? This can take a long time the first time.')) return;
    await startSync({ mode: m, since: $('#since').value, force: $('#force').checked });
    const tick = async () => { const s = await api('sync'); if (!$('#slog')) return; $('#slog').textContent = s.log.join('\n'); $('#slog').scrollTop = 1e9; if (s.running) setTimeout(tick, 1500); };
    tick();
  });
}

/* ---------- router ---------- */
async function loadMeta() {
  META = await api('meta');
  $('#dev').textContent = META.developer ? '· ' + META.developer : '';
  $('#projList').innerHTML = META.projects.map(p => `<option value="${esc(p)}">`).join('');
}
async function route() {
  const [, page = 'dashboard', arg] = location.hash.split('/');
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#/' + (page === 'day' ? 'days' : page)));
  const app = $('#app');
  try {
    const fn = { dashboard: pageDashboard, days: pageDays, day: pageDay, tasks: pageTasks, open: pageOpen, reports: pageReports, settings: pageSettings }[page] || pageDashboard;
    await fn(app, arg || META.today);
  } catch (e) { app.innerHTML = `<div class="card empty">Could not load: ${esc(e.message)}</div>`; }
}
window.addEventListener('hashchange', route);
loadMeta().then(route).then(pollSync).catch(e => { $('#app').innerHTML = `<div class="card empty">Server not reachable: ${esc(e.message)}</div>`; });
