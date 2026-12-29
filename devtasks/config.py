"""Configuration: ~/.devtasks/config.json (override the folder with DEVTASKS_HOME)."""
import copy, glob, json, os, shutil, subprocess

HOME = os.path.expanduser('~')
DATA_DIR = os.environ.get('DEVTASKS_HOME', os.path.join(HOME, '.devtasks'))
CONFIG_PATH = os.path.join(DATA_DIR, 'config.json')
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CATEGORIES = ['Feature', 'Bug fix', 'Code review', 'Deployment / ops', 'Data fix', 'Analysis',
              'Documentation', 'Planning', 'Setup / tooling', 'Support', 'Refactor', 'Other']
STATUSES = ['Done', 'In progress', 'Blocked']
WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

DEFAULTS = {
    'developer': '',
    'timezone': 'Asia/Dhaka',
    'shift_end': '18:00',
    'workdays': ['Sat', 'Sun', 'Mon', 'Tue', 'Wed', 'Thu'],
    'author_emails': [],
    'repos_roots': [],
    'repos': [],          # [{"path", "name", "project", "enabled"}]
    'projects': [],       # [{"name", "description"}]
    'sources': {
        'git': True,
        'chats': True,
        'transcripts_glob': '~/.claude/projects/*/*.jsonl',
        'git_since': '2025-01-01',
    },
    'claude': {'bin': '', 'model': 'sonnet', 'parallel': 4},
    'vault': {'path': '', 'write_daily_notes': True, 'recent_days': 3, 'section': 'Tasks'},
    'export': {'auto_xlsx': True, 'xlsx_path': ''},
    'server': {'host': '127.0.0.1', 'port': 8765},
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            return _merge(DEFAULTS, json.load(f))
    return copy.deepcopy(DEFAULTS)


def save(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = CONFIG_PATH + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)


def claude_bin(cfg):
    return (cfg['claude'].get('bin') or shutil.which('claude')
            or os.path.join(HOME, '.local', 'bin', 'claude'))


def _git(path, *args):
    r = subprocess.run(['git', '-C', path] + list(args), capture_output=True, text=True)
    return r.stdout.strip()


def discover_repos(roots, depth=3):
    """Find git repos under the given folders. Repos sharing a remote are kept once (first found)."""
    found, remotes = [], set()
    for root in roots:
        root = os.path.expanduser(root)
        for d in range(1, depth + 1):
            for g in sorted(glob.glob(os.path.join(root, *(['*'] * d), '.git'))):
                path = os.path.dirname(g)
                remote = _git(path, 'remote', 'get-url', 'origin')
                if remote and remote in remotes:
                    continue
                remotes.add(remote)
                found.append({'path': path, 'name': os.path.basename(path), 'remote': remote})
    return found


def init(roots, emails=None, vault=None):
    """Create or refresh config.json: discover repos, one project per repo, author emails from git."""
    cfg = load()
    cfg['repos_roots'] = roots
    known = {r['path']: r for r in cfg['repos']}
    projects = {p['name']: p for p in cfg['projects']}
    for r in discover_repos(roots):
        if r['path'] in known:
            continue
        cfg['repos'].append({'path': r['path'], 'name': r['name'], 'project': r['name'], 'enabled': True})
        projects.setdefault(r['name'], {'name': r['name'], 'description': f"git repo {r['remote'] or r['path']}"})
        email = _git(r['path'], 'config', 'user.email')
        if email and email not in cfg['author_emails']:
            cfg['author_emails'].append(email)
    for extra in ('Servers & ops', 'Personal & tooling'):
        projects.setdefault(extra, {'name': extra, 'description': {
            'Servers & ops': 'server administration, deployments, backups, incidents not tied to one repo',
            'Personal & tooling': 'learning, career, editor/AI tooling, local machine setup'}[extra]})
    cfg['projects'] = list(projects.values())
    for e in emails or []:
        if e not in cfg['author_emails']:
            cfg['author_emails'].append(e)
    if vault:
        cfg['vault']['path'] = vault
    if not cfg['export']['xlsx_path']:
        base = cfg['vault']['path'] or DATA_DIR
        cfg['export']['xlsx_path'] = os.path.join(base, 'reports', 'Daily Task Report.xlsx')
    if not cfg['developer']:
        cfg['developer'] = _git(roots[0], 'config', 'user.name') if roots else ''
    save(cfg)
    return cfg
