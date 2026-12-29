#!/usr/bin/env python3
"""Fill an empty DEVTASKS_HOME with made-up tasks, so the app can be tried without real data."""
import datetime as dt
import os
import random
import sys

if not os.environ.get('DEVTASKS_HOME'):
    sys.exit('Set DEVTASKS_HOME to a separate folder first, e.g. export DEVTASKS_HOME=/tmp/devtasks-demo')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from devtasks import config, db  # noqa: E402

WORK = [
    ('Shop API', 'checkout', 'Add idempotency keys to order creation', 'Feature'),
    ('Shop API', 'payments', 'Fix rounding on partial refunds', 'Bug fix'),
    ('Shop API', 'auth', 'Review the session expiry change', 'Code review'),
    ('Shop API', 'orders', 'Split the order service into smaller functions', 'Refactor'),
    ('Mobile App', 'cart', 'Keep the cart when the app goes offline', 'Feature'),
    ('Mobile App', 'login', 'Fix the crash on expired tokens', 'Bug fix'),
    ('Mobile App', 'release', 'Publish the beta build to testers', 'Deployment / ops'),
    ('Reports', 'sales', 'Add a monthly sales summary export', 'Feature'),
    ('Reports', 'inventory', 'Find why stock totals differ between reports', 'Analysis'),
    ('Reports', 'docs', 'Write the report setup guide', 'Documentation'),
]


def main():
    con = db.connect()
    if con.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]:
        sys.exit(f'{config.DATA_DIR} already has tasks; use an empty folder')
    cfg = config.load()
    cfg.update(developer='Demo Developer',
               projects=[{'name': n, 'description': ''} for n in ('Shop API', 'Mobile App', 'Reports')])
    config.save(cfg)
    rnd = random.Random(7)
    today = dt.date.today()
    for back in range(180, -1, -1):
        day = today - dt.timedelta(days=back)
        if day.strftime('%a') not in cfg['workdays'] or (back > 7 and rnd.random() < 0.15):
            continue
        picks = rnd.sample(WORK, rnd.randint(1, 4))
        for i, (project, module, task, category) in enumerate(picks):
            sha = f'{rnd.getrandbits(160):040x}'
            status = rnd.choice(['Done', 'In progress', 'Blocked']) if back < 5 else 'Done'
            db.add_task(con, dict(day=str(day), project=project, module=module, task=task, category=category,
                                  status=status, details='Demo entry.', refs=sha[:8], source='git', origin='auto'))
            con.execute('INSERT INTO commits(hash,repo,project,day,ts,author,subject,modules) VALUES(?,?,?,?,?,?,?,?)',
                        (sha, project.lower().replace(' ', '-'), project, str(day), f'{day}T{10 + i}:15:00',
                         'demo@example.com', task, module))
        con.execute('INSERT INTO days(day, active_hours, commits, sessions) VALUES(?,?,?,?)',
                    (str(day), round(rnd.uniform(1, 5), 1), len(picks), rnd.randint(1, 3)))
    con.commit()
    print(f"{con.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]} demo tasks in {config.DATA_DIR}")


if __name__ == '__main__':
    main()
