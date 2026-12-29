"""Write a day's tasks into the Obsidian daily note (section configurable, default '## Tasks')."""
import datetime as dt, os, re
from . import db


def _note_path(vault, day):
    d = dt.date.fromisoformat(day)
    return os.path.join(vault, '50-daily', f'{d:%Y}', f'{d:%m}', f'{day}.md')


def _new_note(vault, day):
    d = dt.date.fromisoformat(day)
    tpl_path = os.path.join(vault, 'templates', 'daily.md')
    if os.path.exists(tpl_path):
        tpl = open(tpl_path).read()
        tpl = tpl.replace('{{date:YYYY-MM-DD}}', day)
        return tpl.replace('{{date:dddd, D MMMM YYYY}}', f'{d:%A}, {d.day} {d:%B %Y}')
    return f'---\ntype: daily\ndate: {day}\ntags: [daily]\nstatus: active\n---\n# {d:%A}, {d.day} {d:%B %Y}\n'


def write_day(cfg, con, day):
    vault = os.path.expanduser(cfg['vault']['path'])
    if not os.path.isdir(vault):
        return
    tasks = db.rows(con, 'SELECT * FROM tasks WHERE day=? AND hidden=0 ORDER BY project, id', (day,))
    p = _note_path(vault, day)
    if not tasks and not os.path.exists(p):
        return
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.exists(p):
        with open(p) as f:
            text = f.read()
    else:
        text = _new_note(vault, day)
    lines, proj = [], None
    for t in tasks:
        if t['project'] != proj:
            proj = t['project']
            lines.append(f'- **{proj}**')
        box = 'x' if t['status'] == 'Done' else ' '
        mod = f" `{t['module']}`" if t['module'] else ''
        extra = '' if t['status'] == 'Done' else f" _({t['status']})_"
        lines.append(f"  - [{box}] {t['task']}{mod}{extra}")
    body = '\n'.join(lines) or '- '
    head = cfg['vault'].get('section') or 'Tasks'
    block = f'## {head}\n<!-- devtasks: generated, edit tasks in the tracker -->\n{body}\n\n'
    pat = rf'^## {re.escape(head)}\n.*?(?=^## |\Z)'
    if re.search(pat, text, flags=re.M | re.S):
        text = re.sub(pat, lambda _: block, text, count=1, flags=re.M | re.S)
    else:
        m = re.search(r'^## (Work log|Meetings)\n', text, flags=re.M)
        text = text[:m.start()] + block + text[m.start():] if m else text.rstrip() + '\n\n' + block
    with open(p, 'w') as f:
        f.write(text)
