"""Command line: devtasks <command> --help"""
import argparse, datetime as dt, json, os, sys, webbrowser
from . import config, db, exporters, scheduler, sources, sync


def main(argv=None):
    ap = argparse.ArgumentParser(prog='devtasks', description='Developer task tracker from git + Claude Code chats')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('init', help='create/refresh the config (discover repos, author emails)')
    p.add_argument('--roots', nargs='+', required=True, help='folders that contain your git repos')
    p.add_argument('--email', nargs='*', default=[], help='extra git author emails that are you')
    p.add_argument('--vault', help='Obsidian vault folder (optional)')
    p.add_argument('--import-cache', help='seed chat analysis from an older tasks_cache.json')

    p = sub.add_parser('sync', help='update the task list now')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--today', action='store_true', help='only today')
    g.add_argument('--recent', action='store_true', help='last 2 days (default; what the schedule runs)')
    g.add_argument('--since', metavar='YYYY-MM-DD', help='from a date')
    g.add_argument('--full', action='store_true', help='all history (first run / backfill)')
    p.add_argument('--force', action='store_true', help='re-analyse days even if nothing changed')

    p = sub.add_parser('serve', help='run the web app')
    p.add_argument('--port', type=int)
    p.add_argument('--open', action='store_true', help='open the browser')

    p = sub.add_parser('export', help='export tasks')
    p.add_argument('--format', choices=['xlsx', 'csv', 'json', 'md'], default='xlsx')
    p.add_argument('--from', dest='frm')
    p.add_argument('--to')
    p.add_argument('-o', '--output', required=True)

    p = sub.add_parser('import', help='import tasks from .json/.csv/.xlsx')
    p.add_argument('file')

    p = sub.add_parser('standup', help='print a standup (done / today / blockers)')
    p.add_argument('--date')

    p = sub.add_parser('report', help='print a work report for a period')
    p.add_argument('--from', dest='frm', required=True)
    p.add_argument('--to', required=True)

    p = sub.add_parser('schedule', help='end-of-shift automatic sync')
    p.add_argument('action', choices=['install', 'remove', 'status'])

    p = sub.add_parser('service', help='keep the web app running in the background (macOS)')
    p.add_argument('action', choices=['install', 'remove', 'status'])

    a = ap.parse_args(argv)
    cfg = config.load()

    if a.cmd == 'init':
        cfg = config.init(a.roots, a.email, a.vault)
        if a.import_cache:
            con = db.connect()
            cache = json.load(open(os.path.expanduser(a.import_cache)))
            for key, v in cache.items():
                con.execute('INSERT OR IGNORE INTO chat_segments VALUES(?,?,?,?,?,?,?)',
                            (key, v['session'], v['day'], v['chars'], v.get('active', 0), v.get('first', ''),
                             json.dumps(v.get('tasks', []), ensure_ascii=False)))
            con.commit()
            print(f'imported {len(cache)} analysed chat-days')
        print(f"config: {config.CONFIG_PATH}\n{len(cfg['repos'])} repos, emails: {', '.join(cfg['author_emails'])}")
    elif a.cmd == 'sync':
        mode = 'today' if a.today else 'since' if a.since else 'full' if a.full else 'recent'
        try:
            sync.run(mode, since=a.since, force=a.force)
        except sync.Busy as e:
            print(e)
            return 1
    elif a.cmd == 'serve':
        from . import server
        port = a.port or cfg['server']['port']
        if a.open:
            webbrowser.open(f'http://{cfg["server"]["host"]}:{port}/')
        server.serve(cfg['server']['host'], port)
    elif a.cmd == 'export':
        con = db.connect()
        tasks = exporters.query_tasks(con, a.frm, a.to)
        if a.format == 'xlsx':
            exporters.xlsx(con, cfg, os.path.abspath(a.output), {'frm': a.frm, 'to': a.to})
        else:
            data = {'csv': lambda: exporters.to_csv(tasks), 'json': lambda: exporters.to_json(con, tasks),
                    'md': lambda: exporters.to_markdown(con, tasks)}[a.format]()
            open(a.output, 'wb').write(data)
        print(a.output)
    elif a.cmd == 'import':
        print(exporters.import_file(db.connect(), a.file, open(a.file, 'rb').read()))
    elif a.cmd == 'standup':
        print(exporters.standup(db.connect(), cfg, a.date or str(sources.today(cfg))))
    elif a.cmd == 'report':
        print(exporters.period_report(db.connect(), a.frm, a.to))
    elif a.cmd == 'schedule':
        print(json.dumps(getattr(scheduler, a.action)(*([cfg] if a.action != 'remove' else [])), indent=1))
    elif a.cmd == 'service':
        print(json.dumps(scheduler.service(a.action), indent=1))
    return 0
