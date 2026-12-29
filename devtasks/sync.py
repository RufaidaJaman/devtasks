"""Sync: collect activity -> analyse new/changed days with Claude -> store tasks -> vault note + Excel."""
import concurrent.futures as cf, datetime as dt, hashlib, json, os, re, time
from . import analyze, config, db, sources


class Busy(Exception):
    pass


class Lock:
    path = os.path.join(config.DATA_DIR, 'sync.lock')

    def __enter__(self):
        os.makedirs(config.DATA_DIR, exist_ok=True)
        try:
            os.mkdir(self.path)
        except FileExistsError:
            if time.time() - os.path.getmtime(self.path) < 3 * 3600:
                raise Busy('another sync is running')
            os.rmdir(self.path)  # stale lock from a crashed run
            os.mkdir(self.path)
        return self

    def __exit__(self, *a):
        os.rmdir(self.path)


def _norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', (s or '').lower()).strip()


def run(mode='recent', since=None, log=print, force=False):
    """mode: 'recent' (last 2 days), 'today', 'since' (needs since=YYYY-MM-DD), 'full'."""
    cfg = config.load()
    with Lock():
        con = db.connect()
        run_id = con.execute('INSERT INTO sync_runs(started, mode, status) VALUES(?,?,?)',
                             (db.now(), mode, 'running')).lastrowid
        con.commit()
        try:
            msg = _run(cfg, con, mode, since, log, force)
            con.execute('UPDATE sync_runs SET finished=?, status=?, message=? WHERE id=?',
                        (db.now(), 'ok', msg, run_id))
            con.commit()
            log(msg)
            return msg
        except Exception as e:
            con.execute('UPDATE sync_runs SET finished=?, status=?, message=? WHERE id=?',
                        (db.now(), 'error', repr(e)[:500], run_id))
            con.commit()
            raise


def _range(cfg, mode, since):
    today = sources.today(cfg)
    if mode == 'today':
        return str(today)
    if mode == 'recent':
        return str(today - dt.timedelta(days=2))
    if mode == 'since':
        return since
    return '0000-00-00'


def _run(cfg, con, mode, since, log, force):
    start = _range(cfg, mode, since)
    par = int(cfg['claude'].get('parallel') or 4)

    # 1. git commits
    if cfg['sources'].get('git'):
        git_since = cfg['sources'].get('git_since') if mode == 'full' else start
        n = 0
        for c in sources.git_commits(cfg, since=git_since):
            con.execute('INSERT OR REPLACE INTO commits(hash,repo,project,day,ts,author,subject,modules) '
                        'VALUES(:hash,:repo,:project,:day,:ts,:author,:subject,:modules)', c)
            n += 1
        con.commit()
        log(f'git: {n} commits scanned since {git_since}')

    # 2. chat segments -> raw chat tasks (each piece analysed once; again only if it grew)
    if cfg['sources'].get('chats'):
        todo = []
        for s in sources.chat_segments(cfg):
            if s['day'] < start:
                continue
            old = con.execute('SELECT chars FROM chat_segments WHERE key=?', (s['key'],)).fetchone()
            if len(s['text']) < 800:
                con.execute('INSERT OR REPLACE INTO chat_segments VALUES(?,?,?,?,?,?,?)',
                            (s['key'], s['session'], s['day'], len(s['text']), s['active'], s['first_ts'], '[]'))
            elif old and old['chars'] >= len(s['text']) * 0.9:
                con.execute('UPDATE chat_segments SET active=?, first_ts=? WHERE key=?',
                            (s['active'], s['first_ts'], s['key']))
            else:
                todo.append(s)
        con.commit()
        log(f'chats: {len(todo)} chat-days to read')
        with cf.ThreadPoolExecutor(par) as pool:
            futs = {pool.submit(analyze.chat_tasks, cfg, s['text']): s for s in todo}
            for i, f in enumerate(cf.as_completed(futs), 1):
                s = futs[f]
                try:
                    tasks = f.result()
                except Exception as e:
                    log(f'  chat {s["key"]}: failed {e!r}')
                    continue
                con.execute('INSERT OR REPLACE INTO chat_segments VALUES(?,?,?,?,?,?,?)',
                            (s['key'], s['session'], s['day'], len(s['text']), s['active'], s['first_ts'],
                             json.dumps(tasks, ensure_ascii=False)))
                con.commit()
                log(f'  chat {i}/{len(todo)} {s["day"]}: {len(tasks)} tasks')

    # 3. per day: merge chat tasks + commits into the final task list (only days whose input changed)
    days = sorted({r['day'] for r in db.rows(con, 'SELECT day FROM commits WHERE day>=?', (start,))} |
                  {r['day'] for r in db.rows(con, 'SELECT day FROM chat_segments WHERE day>=?', (start,))})
    jobs = []
    for day in days:
        segs = db.rows(con, 'SELECT tasks, active FROM chat_segments WHERE day=? ORDER BY first_ts', (day,))
        chat = [t for s in segs for t in json.loads(s['tasks'] or '[]')]
        commits = db.rows(con, 'SELECT * FROM commits WHERE day=? ORDER BY ts', (day,))
        h = hashlib.sha1(json.dumps([chat, [c['hash'] for c in commits],
                                     [p['name'] for p in cfg['projects']]]).encode()).hexdigest()
        active = round(sum(s['active'] for s in segs) / 3600, 2)
        row = con.execute('SELECT input_hash FROM days WHERE day=?', (day,)).fetchone()
        con.execute('INSERT INTO days(day, active_hours, commits, sessions) VALUES(?,?,?,?) '
                    'ON CONFLICT(day) DO UPDATE SET active_hours=excluded.active_hours, '
                    'commits=excluded.commits, sessions=excluded.sessions',
                    (day, active, len(commits), sum(1 for s in segs if s['tasks'] not in ('[]', None))))
        if force or not row or row['input_hash'] != h:
            if chat or commits:
                jobs.append((day, chat, commits, h))
    con.commit()
    log(f'days: {len(jobs)} of {len(days)} need (re)analysis')
    changed = []
    with cf.ThreadPoolExecutor(par) as pool:
        futs = {pool.submit(analyze.day_tasks, cfg, d, ch, co): (d, h) for d, ch, co, h in jobs}
        for i, f in enumerate(cf.as_completed(futs), 1):
            day, h = futs[f]
            try:
                tasks = f.result()
            except Exception as e:
                log(f'  day {day}: failed {e!r}')
                continue
            _store_day(con, day, tasks, h)
            changed.append(day)
            log(f'  day {i}/{len(jobs)} {day}: {len(tasks)} tasks')

    # 4. Obsidian daily notes for recent days, 5. Excel export
    if cfg['vault'].get('path') and cfg['vault'].get('write_daily_notes'):
        from . import vault
        recent = str(sources.today(cfg) - dt.timedelta(days=int(cfg['vault'].get('recent_days') or 3)))
        for day in sorted(set(changed) | {str(sources.today(cfg))}):
            if day >= recent:
                vault.write_day(cfg, con, day)
    if cfg['export'].get('auto_xlsx') and cfg['export'].get('xlsx_path'):
        from . import exporters
        try:
            exporters.xlsx(con, cfg, cfg['export']['xlsx_path'])
            log(f"excel: {cfg['export']['xlsx_path']}")
        except Exception as e:
            log(f'excel export failed: {e!r}')
    n = con.execute('SELECT COUNT(*) FROM tasks WHERE hidden=0').fetchone()[0]
    return f'sync done: {len(changed)} days updated, {n} tasks in total'


def _store_day(con, day, tasks, input_hash):
    hidden = {_norm(r['task']) for r in db.rows(con, 'SELECT task FROM tasks WHERE day=? AND hidden=1', (day,))}
    kept = {_norm(r['task']) for r in db.rows(
        con, "SELECT task FROM tasks WHERE day=? AND hidden=0 AND (origin!='auto' OR edited=1)", (day,))}
    con.execute("DELETE FROM tasks WHERE day=? AND origin='auto' AND edited=0 AND hidden=0", (day,))
    for t in tasks:
        n = _norm(t['task'])
        if n in kept:
            continue
        db.add_task(con, dict(t, day=day, origin='auto', hidden=1 if n in hidden else 0))
    con.execute('UPDATE days SET input_hash=?, analysed_at=? WHERE day=?', (input_hash, db.now(), day))
    con.commit()
