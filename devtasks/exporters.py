"""Exports (xlsx, csv, json, markdown), imports, and text reports (standup, weekly)."""
import base64, csv, datetime as dt, io, json, os, site, sys
from . import config, db

sys.path.append(site.getusersitepackages())  # openpyxl may live in the user site-packages

COLS = ['id', 'day', 'project', 'module', 'task', 'category', 'status', 'details', 'refs', 'source', 'origin', 'hours']


def _multi(val):
    """'a,b' / ['a','b'] / 'a' -> list of non-empty values (project, category, status allow several)."""
    if not val:
        return []
    items = val if isinstance(val, (list, tuple)) else str(val).split(',')
    return [v.strip() for v in items if v and v.strip()]


def query_tasks(con, frm=None, to=None, project=None, category=None, status=None, q=None):
    sql, args = 'SELECT * FROM tasks WHERE hidden=0', []
    for col, val, op in (('day', frm, '>='), ('day', to, '<=')):
        if val:
            sql += f' AND {col}{op}?'
            args.append(val)
    for col, val in (('project', project), ('category', category), ('status', status)):
        vals = _multi(val)
        if vals:
            sql += f" AND {col} IN ({','.join('?' * len(vals))})"
            args += vals
    if q:
        sql += ' AND (task LIKE ? OR details LIKE ? OR refs LIKE ? OR module LIKE ?)'
        args += [f'%{q}%'] * 4
    return db.rows(con, sql + ' ORDER BY day DESC, project, id', args)


# --- simple formats ----------------------------------------------------------------------------
def to_csv(tasks):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, extrasaction='ignore')
    w.writeheader()
    w.writerows(tasks)
    return buf.getvalue().encode('utf-8-sig')  # BOM so Excel opens UTF-8 correctly


def to_json(con, tasks):
    days = db.rows(con, "SELECT day, notes FROM days WHERE notes!=''")
    return json.dumps({'app': 'devtasks', 'exported': db.now(), 'tasks': [{k: t.get(k) for k in COLS} for t in tasks],
                       'day_notes': days}, indent=1, ensure_ascii=False).encode()


def to_markdown(con, tasks, title='Task report'):
    out = [f'# {title}', '']
    by_day = {}
    for t in tasks:
        by_day.setdefault(t['day'], []).append(t)
    for day in sorted(by_day, reverse=True):
        d = dt.date.fromisoformat(day)
        out.append(f'## {d:%A}, {d.day} {d:%B %Y}')
        for t in by_day[day]:
            mark = 'x' if t['status'] == 'Done' else ' '
            mod = f" `{t['module']}`" if t['module'] else ''
            out.append(f"- [{mark}] **{t['project']}**{mod}: {t['task']}" +
                       ('' if t['status'] == 'Done' else f" _({t['status']})_"))
        note = con.execute('SELECT notes FROM days WHERE day=?', (day,)).fetchone()
        if note and note['notes']:
            out.append(f"\n> {note['notes']}")
        out.append('')
    return '\n'.join(out).encode()


# --- import ------------------------------------------------------------------------------------
def import_file(con, filename, data):
    """Import tasks from .json/.csv/.xlsx (as exported here). Rows identical to existing ones are skipped."""
    name = filename.lower()
    if name.endswith('.json'):
        obj = json.loads(data.decode('utf-8-sig'))
        items = obj.get('tasks', obj) if isinstance(obj, dict) else obj
    elif name.endswith('.csv'):
        items = list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
    elif name.endswith('.xlsx'):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True)
        ws = wb['Tasks'] if 'Tasks' in wb.sheetnames else wb.active
        it = ws.iter_rows(values_only=True)
        head = [str(h or '').strip().lower() for h in next(it)]
        items = [dict(zip(head, r)) for r in it]
    else:
        raise ValueError('use a .json, .csv or .xlsx file')
    added = skipped = 0
    for raw in items:
        t = {k.lower(): v for k, v in raw.items() if k}
        day = t.get('day') or t.get('date')
        if isinstance(day, (dt.date, dt.datetime)):
            day = day.strftime('%Y-%m-%d')
        day = str(day or '')[:10]
        task = str(t.get('task') or '').strip()
        if not day or not task:
            skipped += 1
            continue
        if con.execute('SELECT 1 FROM tasks WHERE day=? AND task=? AND hidden=0', (day, task)).fetchone():
            skipped += 1
            continue
        status = t.get('status') if t.get('status') in config.STATUSES else 'Done'
        cat = t.get('category') if t.get('category') in config.CATEGORIES else 'Other'
        db.add_task(con, {'day': day, 'project': str(t.get('project') or ''), 'module': str(t.get('module') or t.get('sub-area') or ''),
                          'task': task, 'category': cat, 'status': status, 'details': str(t.get('details') or ''),
                          'refs': str(t.get('refs') or t.get('references') or ''), 'source': 'import',
                          'origin': 'import', 'hours': t.get('hours') or None})
        added += 1
    con.commit()
    return {'added': added, 'skipped': skipped}


# --- text reports ------------------------------------------------------------------------------
def standup(con, cfg, day):
    """Yesterday / today / blockers text for a daily standup."""
    prev = db.rows(con, 'SELECT DISTINCT day FROM tasks WHERE hidden=0 AND day<? ORDER BY day DESC LIMIT 1', (day,))
    prev_day = prev[0]['day'] if prev else None
    done = db.rows(con, "SELECT * FROM tasks WHERE hidden=0 AND day=? ORDER BY project", (prev_day,)) if prev_day else []
    today = db.rows(con, "SELECT * FROM tasks WHERE hidden=0 AND day=? ORDER BY project", (day,))
    open_ = db.rows(con, "SELECT * FROM tasks WHERE hidden=0 AND status='In progress' AND day>=? "
                         "ORDER BY day DESC", (str(dt.date.fromisoformat(day) - dt.timedelta(days=14)),))
    blocked = db.rows(con, "SELECT * FROM tasks WHERE hidden=0 AND status='Blocked' AND day>=? ORDER BY day DESC",
                      (str(dt.date.fromisoformat(day) - dt.timedelta(days=14)),))
    fmt = lambda t: f"- [{t['project']}] {t['task']}" + (f" ({t['status']})" if t['status'] != 'Done' else '')
    out = [f"Standup — {day}", '', f"Done ({prev_day or 'n/a'}):"]
    out += [fmt(t) for t in done] or ['- (nothing recorded)']
    out += ['', 'Today:']
    seen = set()
    for t in today + open_:
        if t['task'] not in seen:
            seen.add(t['task'])
            out.append(fmt(t))
    if len(out) and out[-1] == 'Today:':
        out.append('- (plan your day)')
    out += ['', 'Blockers:'] + ([fmt(t) for t in blocked] or ['- none'])
    return '\n'.join(out)


def period_report(con, frm, to):
    tasks = query_tasks(con, frm, to)
    by_proj = {}
    for t in tasks:
        by_proj.setdefault(t['project'] or 'Other', []).append(t)
    hours = con.execute('SELECT COALESCE(SUM(active_hours),0) FROM days WHERE day BETWEEN ? AND ?', (frm, to)).fetchone()[0]
    commits = con.execute('SELECT COUNT(*) FROM commits WHERE day BETWEEN ? AND ?', (frm, to)).fetchone()[0]
    out = [f'Work report {frm} → {to}', '',
           f'{len(tasks)} tasks · {sum(t["status"] == "Done" for t in tasks)} done · {commits} commits · '
           f'{hours:.1f} h active with Claude', '']
    for proj in sorted(by_proj, key=lambda p: -len(by_proj[p])):
        out.append(f'{proj} ({len(by_proj[proj])})')
        for t in by_proj[proj]:
            out.append(f"  - {t['day']}: {t['task']}" + ('' if t['status'] == 'Done' else f" [{t['status']}]"))
        out.append('')
    return '\n'.join(out)


# --- Excel -------------------------------------------------------------------------------------
def xlsx(con, cfg, path=None, filters=None):
    """filters: frm, to, project, category, status, q (same as query_tasks). None = everything."""
    filters = {k: v for k, v in (filters or {}).items() if v}
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, PieChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    F = 'Arial'
    hf, hfill = Font(name=F, bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1F3864')
    body, wrap = Font(name=F, size=10), Alignment(wrap_text=True, vertical='top')
    line = Border(bottom=Side(style='thin', color='D9D9D9'))
    tasks = query_tasks(con, **filters)
    days = db.rows(con, 'SELECT * FROM days ORDER BY day DESC')
    by_day = {}
    for t in tasks:
        by_day.setdefault(t['day'], []).append(t)
    days = [d for d in days if d['day'] in by_day]

    wb = Workbook()
    dash = wb.active
    dash.title = 'Dashboard'
    summ, tsheet, csheet, about = (wb.create_sheet(n) for n in ('Daily summary', 'Tasks', 'Commits', 'About'))

    def header(ws, cols, widths):
        for i, (c, w) in enumerate(zip(cols, widths), 1):
            cell = ws.cell(row=1, column=i, value=c)
            cell.font, cell.fill = hf, hfill
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = 'A2'

    def put(ws, r, vals, date_cols=(1,)):
        for c, v in enumerate(vals, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.font, cell.alignment, cell.border = body, wrap, line
        for c in date_cols:
            ws.cell(row=r, column=c).number_format = 'yyyy-mm-dd'

    header(tsheet, ['Date', 'Day', 'Month', 'Project', 'Module', 'Task', 'Category', 'Status', 'Details',
                    'References', 'Source'], [12, 6, 9, 24, 22, 44, 16, 12, 70, 26, 10])
    for r, t in enumerate(tasks, 2):
        put(tsheet, r, [dt.date.fromisoformat(t['day']), f'=TEXT(A{r},"ddd")', f'=TEXT(A{r},"yyyy-mm")',
                        t['project'], t['module'], t['task'], t['category'], t['status'], t['details'], t['refs'],
                        t['source']])
    last = max(len(tasks) + 1, 2)
    tsheet.auto_filter.ref = f'A1:K{last}'
    for col, opts in (('G', config.CATEGORIES), ('H', config.STATUSES)):
        dv = DataValidation(type='list', formula1='"' + ','.join(opts) + '"', allow_blank=True)
        tsheet.add_data_validation(dv)
        dv.add(f'{col}2:{col}{last + 500}')

    header(summ, ['Date', 'Day', 'Tasks', 'Done', 'Open', 'Commits', 'Active hours', 'Projects', 'Tasks worked on', 'Notes'],
           [12, 6, 8, 8, 8, 9, 10, 36, 90, 30])
    for r, d in enumerate(days, 2):
        ts = by_day[d['day']]
        projs = []
        for t in ts:
            if t['project'] not in projs:
                projs.append(t['project'])
        put(summ, r, [dt.date.fromisoformat(d['day']), f'=TEXT(A{r},"ddd")', f'=COUNTIF(Tasks!$A:$A,A{r})',
                      f'=COUNTIFS(Tasks!$A:$A,A{r},Tasks!$H:$H,"Done")', f'=C{r}-D{r}', d['commits'] or 0,
                      d['active_hours'] or 0, ', '.join(projs), '• ' + '\n• '.join(t['task'] for t in ts),
                      d.get('notes') or ''])
        summ.cell(row=r, column=7).number_format = '0.0'
    summ.auto_filter.ref = f'A1:J{max(len(days) + 1, 2)}'

    csql, cargs = 'SELECT * FROM commits WHERE 1=1', []
    if filters.get('frm'):
        csql, cargs = csql + ' AND day>=?', cargs + [filters['frm']]
    if filters.get('to'):
        csql, cargs = csql + ' AND day<=?', cargs + [filters['to']]
    if _multi(filters.get('project')):
        pv = _multi(filters['project'])
        csql, cargs = csql + f" AND project IN ({','.join('?' * len(pv))})", cargs + pv
    commits = db.rows(con, csql + ' ORDER BY ts DESC', cargs)
    header(csheet, ['Date', 'Time', 'Repo', 'Project', 'Commit', 'Subject', 'Modules'], [12, 7, 22, 22, 10, 70, 30])
    for r, c in enumerate(commits, 2):
        put(csheet, r, [dt.date.fromisoformat(c['day']), c['ts'][11:16], c['repo'], c['project'], c['hash'][:8],
                        c['subject'], c['modules']])
    csheet.auto_filter.ref = f'A1:G{max(len(commits) + 1, 2)}'

    dash.column_dimensions['A'].width = 34
    dash['A1'] = 'Developer Task Report' + (f" — {cfg.get('developer')}" if cfg.get('developer') else '')
    dash['A1'].font = Font(name=F, size=16, bold=True, color='1F3864')
    shown = {'frm': 'from', 'to': 'to', 'project': 'project', 'category': 'category', 'status': 'status', 'q': 'search'}
    desc = '; '.join(f"{shown[k]} {', '.join(_multi(v)) if k in ('project', 'category', 'status') else v}" for k, v in filters.items() if k in shown)
    dash['A2'] = (f'From git commits and Claude Code chats · generated {db.now().replace("T", " ")}'
                  + (f' · filtered: {desc}' if desc else ''))
    dash['A2'].font = Font(name=F, size=9, italic=True, color='808080')
    kpis = [('Total tasks', '=COUNTA(Tasks!F:F)-1', '0'), ('Days worked', "=COUNTA('Daily summary'!A:A)-1", '0'),
            ('Commits', '=COUNTA(Commits!E:E)-1', '0'), ("Active hours with Claude", "=SUM('Daily summary'!G:G)", '0.0'),
            ('Tasks per day (avg)', '=IFERROR(B4/B5,0)', '0.0'), ('Tasks done', '=COUNTIF(Tasks!H:H,"Done")', '0'),
            ('Tasks open', '=B4-B9', '0')]
    for i, (label, f, fmt) in enumerate(kpis, 4):
        dash.cell(row=i, column=1, value=label).font = Font(name=F, bold=True)
        c = dash.cell(row=i, column=2, value=f)
        c.font, c.number_format = Font(name=F, size=12), fmt

    def table(top, title, items, formula):
        for col, v in ((1, title), (2, 'Tasks')):
            c = dash.cell(row=top, column=col, value=v)
            c.font, c.fill = hf, hfill
        for i, it in enumerate(items, top + 1):
            dash.cell(row=i, column=1, value=it).font = body
            dash.cell(row=i, column=2, value=formula.format(r=i)).font = body
        return top + 1, top + len(items)

    months = sorted({t['day'][:7] for t in tasks})
    projects = sorted({t['project'] for t in tasks if t['project']}, key=lambda p: -sum(t['project'] == p for t in tasks))
    m1, m2 = table(13, 'Month', months, '=COUNTIF(Tasks!C:C,A{r})')
    c1, c2 = table(m2 + 2, 'Category', config.CATEGORIES, '=COUNTIF(Tasks!G:G,A{r})')
    p1, p2 = table(c2 + 2, 'Project', projects, '=COUNTIF(Tasks!D:D,A{r})')

    def bar(title, a, b, anchor, horizontal=False):
        ch = BarChart()
        ch.type = 'bar' if horizontal else 'col'
        ch.title, ch.style, ch.height, ch.width = title, 10, 8, 16
        ch.add_data(Reference(dash, min_col=2, min_row=a - 1, max_row=b), titles_from_data=True)
        ch.set_categories(Reference(dash, min_col=1, min_row=a, max_row=b))
        ch.legend = None
        ch.roundedCorners = False
        ch.x_axis.delete = False
        ch.y_axis.delete = False
        dash.add_chart(ch, anchor)

    if months:
        bar('Tasks per month', m1, m2, 'D4')
    pie = PieChart()
    pie.title, pie.height, pie.width = 'Tasks by category', 8, 16
    pie.add_data(Reference(dash, min_col=2, min_row=c1 - 1, max_row=c2), titles_from_data=True)
    pie.set_categories(Reference(dash, min_col=1, min_row=c1, max_row=c2))
    pie.roundedCorners = False
    pie.legend.overlay = False
    dash.add_chart(pie, 'D21')
    if projects:
        bar('Tasks by project', p1, p2, 'D38', horizontal=True)

    about.column_dimensions['A'].width = 110
    notes = ['About this report',
             'Built by devtasks from git commits (author emails in Settings) and Claude Code chat history on this computer.',
             'Each day is analysed by Claude: commits and chat work about the same thing are merged into one task.',
             'Active hours = time between Claude chat messages, gaps over 15 minutes count as breaks. It is not total work time.',
             'This file is regenerated on every sync: edit tasks in the devtasks web app, not here.']
    for i, txt in enumerate(notes, 1):
        c = about.cell(row=i, column=1, value=txt)
        c.font = Font(name=F, bold=(i == 1), size=12 if i == 1 else 10)
        c.alignment = Alignment(wrap_text=True)
    wb.calculation.fullCalcOnLoad = True
    if path is None:
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp.xlsx'
    wb.save(tmp)
    os.replace(tmp, path)
    return path
