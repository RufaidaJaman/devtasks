"""SQLite storage (~/.devtasks/devtasks.db)."""
import datetime as dt, os, sqlite3
from . import config

DB_PATH = os.path.join(config.DATA_DIR, 'devtasks.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_segments(key TEXT PRIMARY KEY, session TEXT, day TEXT, chars INT,
    active REAL, first_ts TEXT, tasks TEXT);
CREATE TABLE IF NOT EXISTS commits(hash TEXT PRIMARY KEY, repo TEXT, project TEXT, day TEXT, ts TEXT,
    author TEXT, subject TEXT, modules TEXT);
CREATE INDEX IF NOT EXISTS commits_day ON commits(day);
CREATE TABLE IF NOT EXISTS days(day TEXT PRIMARY KEY, input_hash TEXT, active_hours REAL DEFAULT 0,
    commits INT DEFAULT 0, sessions INT DEFAULT 0, analysed_at TEXT, notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, project TEXT, module TEXT,
    task TEXT, category TEXT, status TEXT, details TEXT, refs TEXT, source TEXT, origin TEXT DEFAULT 'auto',
    edited INT DEFAULT 0, hidden INT DEFAULT 0, hours REAL, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS tasks_day ON tasks(day);
CREATE TABLE IF NOT EXISTS sync_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT,
    mode TEXT, status TEXT, message TEXT);
"""
TASK_FIELDS = ['day', 'project', 'module', 'task', 'category', 'status', 'details', 'refs', 'source',
               'origin', 'edited', 'hidden', 'hours']


def now():
    return dt.datetime.now().isoformat(timespec='seconds')


def connect():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA journal_mode=WAL')
    con.executescript(SCHEMA)
    return con


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def add_task(con, t):
    t = dict(t)
    t.setdefault('origin', 'manual')
    vals = [t.get(f) for f in TASK_FIELDS]
    vals[TASK_FIELDS.index('edited')] = int(t.get('edited') or 0)
    vals[TASK_FIELDS.index('hidden')] = int(t.get('hidden') or 0)
    cur = con.execute(f"INSERT INTO tasks({','.join(TASK_FIELDS)},created_at,updated_at) "
                      f"VALUES({','.join('?' * len(TASK_FIELDS))},?,?)", vals + [now(), now()])
    return cur.lastrowid


def update_task(con, tid, changes):
    allowed = {k: v for k, v in changes.items() if k in TASK_FIELDS and k not in ('origin',)}
    if not allowed:
        return
    allowed['edited'] = 1  # an edited auto task is kept when its day is re-analysed
    sets = ','.join(f'{k}=?' for k in allowed)
    con.execute(f'UPDATE tasks SET {sets}, updated_at=? WHERE id=?', list(allowed.values()) + [now(), tid])


def delete_task(con, tid):
    row = con.execute('SELECT origin FROM tasks WHERE id=?', (tid,)).fetchone()
    if row and row['origin'] == 'auto':
        # hide rather than delete, so re-analysing the day does not bring it back
        con.execute('UPDATE tasks SET hidden=1, updated_at=? WHERE id=?', (now(), tid))
    else:
        con.execute('DELETE FROM tasks WHERE id=?', (tid,))
