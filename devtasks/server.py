"""Local web app + JSON API (stdlib only). Binds to 127.0.0.1 by default."""
import base64, datetime as dt, json, mimetypes, os, threading, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from . import config, db, exporters, scheduler, sources, sync

WEB = os.path.join(config.APP_DIR, 'web')
STATE = {'running': False, 'log': [], 'started': None, 'error': None}


def _sync_thread(mode, since, force):
    STATE.update(running=True, log=[], started=db.now(), error=None)
    try:
        sync.run(mode, since=since, force=force, log=lambda m: STATE['log'].append(f'{db.now()[11:]} {m}'))
    except Exception as e:
        STATE['error'] = repr(e)
        STATE['log'].append(f'ERROR {e!r}')
    finally:
        STATE['running'] = False


def summary(con, frm, to):
    w, args = ' WHERE hidden=0', []
    if frm:
        w, args = w + ' AND day>=?', args + [frm]
    if to:
        w, args = w + ' AND day<=?', args + [to]
    one = lambda sql: con.execute(sql, args).fetchone()[0]
    dw = w.replace('hidden=0', '1=1')
    group = lambda col: db.rows(con, f'SELECT {col} AS k, COUNT(*) AS n FROM tasks{w} GROUP BY {col} ORDER BY n DESC', args)
    return {
        'tasks': one(f'SELECT COUNT(*) FROM tasks{w}'),
        'done': one(f"SELECT COUNT(*) FROM tasks{w} AND status='Done'"),
        'open': one(f"SELECT COUNT(*) FROM tasks{w} AND status!='Done'"),
        'days': one(f'SELECT COUNT(DISTINCT day) FROM tasks{w}'),
        'commits': con.execute(f'SELECT COUNT(*) FROM commits{dw}', args).fetchone()[0],
        'hours': round(con.execute(f'SELECT COALESCE(SUM(active_hours),0) FROM days{dw}', args).fetchone()[0], 1),
        'by_month': db.rows(con, f"SELECT substr(day,1,7) AS k, COUNT(*) AS n FROM tasks{w} GROUP BY k ORDER BY k", args),
        'by_category': group('category'), 'by_project': group('project'), 'by_status': group('status'),
        'heatmap': db.rows(con, f'SELECT day AS k, COUNT(*) AS n FROM tasks{w} GROUP BY day', args),
        'streak': _streak(con),
        'first_day': con.execute('SELECT MIN(day) FROM tasks WHERE hidden=0').fetchone()[0],
        'last_sync': (db.rows(con, 'SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1') or [None])[0],
    }


def _streak(con):
    days = {r['day'] for r in db.rows(con, 'SELECT DISTINCT day FROM tasks WHERE hidden=0')}
    cfg = config.load()
    work = set(cfg['workdays'])
    d, n = sources.today(cfg), 0
    if str(d) not in days:
        d -= dt.timedelta(days=1)
    for _ in range(400):
        if d.strftime('%a') not in work:
            d -= dt.timedelta(days=1)
            continue
        if str(d) not in days:
            break
        n += 1
        d -= dt.timedelta(days=1)
    return n


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json', extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n) or b'{}') if n else {}

    def do_GET(self):
        self._route('GET')

    def do_POST(self):
        self._route('POST')

    def do_PUT(self):
        self._route('PUT')

    def do_DELETE(self):
        self._route('DELETE')

    def _route(self, method):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        parts = [p for p in u.path.split('/') if p]
        try:
            if not parts or parts[0] != 'api':
                return self._static(u.path)
            con = db.connect()
            cfg = config.load()
            r = parts[1] if len(parts) > 1 else ''
            if r == 'summary':
                return self._send(200, summary(con, q.get('from'), q.get('to')))
            if r == 'days':
                ds = db.rows(con, 'SELECT * FROM days WHERE day>=? AND day<=? ORDER BY day DESC',
                             (q.get('from', '0000'), q.get('to', '9999')))
                counts = {x['day']: x for x in db.rows(con, "SELECT day, COUNT(*) AS tasks, SUM(status='Done') AS done, "
                          "GROUP_CONCAT(DISTINCT project) AS projects FROM tasks WHERE hidden=0 GROUP BY day")}
                out = []
                for d in ds:
                    c = counts.get(d['day'])
                    if c or d['notes']:
                        out.append(dict(d, tasks=c['tasks'] if c else 0, done=c['done'] if c else 0,
                                        projects=(c['projects'] or '') if c else ''))
                return self._send(200, out)
            if r == 'day' and len(parts) > 2:
                day = parts[2]
                if method == 'PUT':
                    con.execute('INSERT INTO days(day, notes) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET notes=excluded.notes',
                                (day, self._body().get('notes', '')))
                    con.commit()
                return self._send(200, {
                    'day': day, 'info': (db.rows(con, 'SELECT * FROM days WHERE day=?', (day,)) or [{}])[0],
                    'tasks': db.rows(con, 'SELECT * FROM tasks WHERE day=? AND hidden=0 ORDER BY project, id', (day,)),
                    'commits': db.rows(con, 'SELECT * FROM commits WHERE day=? ORDER BY ts', (day,)),
                    'chat': [dict(s, tasks=json.loads(s['tasks'] or '[]')) for s in db.rows(
                        con, "SELECT session, first_ts, active, tasks FROM chat_segments WHERE day=? AND tasks!='[]' "
                             "ORDER BY first_ts", (day,))]})
            if r == 'tasks':
                if method == 'GET':
                    return self._send(200, exporters.query_tasks(con, q.get('from'), q.get('to'), q.get('project'),
                                                                 q.get('category'), q.get('status'), q.get('q')))
                if method == 'POST':
                    t = self._body()
                    t.setdefault('day', str(sources.today(cfg)))
                    t.setdefault('status', 'Done')
                    t.setdefault('category', 'Other')
                    tid = db.add_task(con, dict(t, origin='manual', source='manual'))
                    con.commit()
                    return self._send(201, {'id': tid})
                tid = int(parts[2])
                if method == 'PUT':
                    db.update_task(con, tid, self._body())
                elif method == 'DELETE':
                    db.delete_task(con, tid)
                con.commit()
                return self._send(200, {'ok': True})
            if r == 'open':
                return self._send(200, db.rows(con, "SELECT * FROM tasks WHERE hidden=0 AND status!='Done' "
                                                    "ORDER BY day DESC"))
            if r == 'standup':
                return self._send(200, {'text': exporters.standup(con, cfg, q.get('date') or str(sources.today(cfg)))})
            if r == 'report':
                return self._send(200, {'text': exporters.period_report(con, q['from'], q['to'])})
            if r == 'meta':
                return self._send(200, {'categories': config.CATEGORIES, 'statuses': config.STATUSES,
                                        'weekdays': config.WEEKDAYS, 'today': str(sources.today(cfg)),
                                        'projects': sorted({p['name'] for p in cfg['projects']} |
                                                           {x['k'] for x in db.rows(con, 'SELECT DISTINCT project AS k FROM tasks') if x['k']}),
                                        'developer': cfg.get('developer', '')})
            if r == 'config':
                if method == 'PUT':
                    new = self._body()
                    config.save(config._merge(config.DEFAULTS, new))
                    if scheduler.status()['installed']:
                        scheduler.install()  # apply a new shift time / workdays at once
                return self._send(200, config.load())
            if r == 'discover' and method == 'POST':
                roots = self._body().get('roots') or cfg['repos_roots']
                return self._send(200, config.init(roots))
            if r == 'sync':
                if method == 'POST':
                    if STATE['running']:
                        return self._send(409, {'error': 'a sync is already running'})
                    b = self._body()
                    threading.Thread(target=_sync_thread, args=(b.get('mode', 'recent'), b.get('since'),
                                                                bool(b.get('force'))), daemon=True).start()
                    return self._send(202, {'started': True})
                return self._send(200, dict(STATE, history=db.rows(con, 'SELECT * FROM sync_runs ORDER BY id DESC LIMIT 20')))
            if r == 'schedule':
                if method == 'POST':
                    act = self._body().get('action', 'install')
                    return self._send(200, scheduler.install() if act == 'install' else scheduler.remove())
                return self._send(200, scheduler.status())
            if r == 'export':
                fmt = q.get('format', 'xlsx')
                flt = {'frm': q.get('from'), 'to': q.get('to'), 'project': q.get('project'),
                       'category': q.get('category'), 'status': q.get('status'), 'q': q.get('q')}
                tasks = exporters.query_tasks(con, **flt)
                fparts = [v.replace(',', '+') for k, v in flt.items() if v and k != 'q']
                stamp = (dt.date.today().isoformat() + ''.join('_' + p for p in fparts)).replace(' ', '-').replace('/', '-')[:150]
                if fmt == 'xlsx':
                    data, ctype = exporters.xlsx(con, cfg, filters=flt), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                elif fmt == 'csv':
                    data, ctype = exporters.to_csv(tasks), 'text/csv'
                elif fmt == 'md':
                    data, ctype = exporters.to_markdown(con, tasks), 'text/markdown'
                else:
                    data, ctype = exporters.to_json(con, tasks), 'application/json'
                return self._send(200, data, ctype, {'Content-Disposition': f'attachment; filename="devtasks-{stamp}.{fmt}"'})
            if r == 'import' and method == 'POST':
                b = self._body()
                return self._send(200, exporters.import_file(con, b['filename'], base64.b64decode(b['content'])))
            return self._send(404, {'error': 'not found'})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {'error': str(e)})

    def _static(self, path):
        path = 'index.html' if path in ('', '/') else path.lstrip('/')
        full = os.path.realpath(os.path.join(WEB, path))
        if not full.startswith(os.path.realpath(WEB)) or not os.path.isfile(full):
            full = os.path.join(WEB, 'index.html')
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        with open(full, 'rb') as f:
            self._send(200, f.read(), ctype)


def serve(host, port):
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f'devtasks running at http://{host}:{port}/  (Ctrl+C to stop)')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
