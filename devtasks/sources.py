"""Collect raw activity: git commits by the developer, and Claude Code chat transcripts split by day."""
import datetime as dt, glob, json, os, re, subprocess

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

IDLE_CAP = 15 * 60  # gaps over 15 min between chat messages count as a break
NOISE = re.compile(r'<(system-reminder|local-command-stdout|command-[a-z]+|ide_[a-z_]+)[^>]*>.*?</\1>', re.S)


def tz(cfg):
    try:
        return ZoneInfo(cfg['timezone'])
    except Exception:
        return dt.timezone(dt.timedelta(hours=6))


def today(cfg):
    return dt.datetime.now(tz(cfg)).date()


# --- git ---------------------------------------------------------------------------------------
def git_commits(cfg, since=None):
    """Yield commit dicts for every enabled repo, authored by one of cfg['author_emails']."""
    emails = cfg.get('author_emails') or []
    if not emails:
        return
    zone = tz(cfg)
    since = since or cfg['sources'].get('git_since') or '2000-01-01'
    seen_subjects = set()
    for repo in cfg['repos']:
        if not repo.get('enabled', True) or not os.path.isdir(repo['path']):
            continue
        args = ['git', '-C', repo['path'], 'log', '--all', '--no-merges', f'--since={since}',
                '--format=%x1e%H%x1f%aI%x1f%ae%x1f%s', '--name-only']
        args += [f'--author={re.escape(e)}' for e in emails]
        out = subprocess.run(args, capture_output=True, text=True, errors='replace').stdout
        for rec in out.split('\x1e')[1:]:
            head, _, files = rec.partition('\n')
            parts = head.split('\x1f')
            if len(parts) < 4:
                continue
            h, iso, email, subject = parts[:4]
            when = dt.datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone(zone)
            key = (repo['name'], when.date(), subject)
            if key in seen_subjects:  # same commit rebased / cherry-picked onto another branch
                continue
            seen_subjects.add(key)
            mods = []
            for f in files.split('\n'):
                f = f.strip()
                if f:
                    top = f.split('/')[0]
                    if top not in mods:
                        mods.append(top)
            yield {'hash': h, 'repo': repo['name'], 'project': repo.get('project') or repo['name'],
                   'day': str(when.date()), 'ts': when.isoformat(), 'author': email,
                   'subject': subject.strip(), 'modules': ','.join(mods[:8])}


# --- Claude Code chats -------------------------------------------------------------------------
def blocks_text(content):
    if isinstance(content, str):
        return content
    return '\n'.join(b.get('text', '') for b in content or [] if isinstance(b, dict) and b.get('type') == 'text')


def chat_segments(cfg):
    """Yield one dict per (session, local day): text, active seconds, first timestamp."""
    zone = tz(cfg)
    for path in glob.glob(os.path.expanduser(cfg['sources']['transcripts_glob'])):
        sid = os.path.basename(path).rsplit('.', 1)[0]
        days = {}
        with open(path, encoding='utf-8', errors='replace') as fh:
            for raw in fh:
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if d.get('type') not in ('user', 'assistant') or d.get('isSidechain') or d.get('isMeta'):
                    continue
                ts = d.get('timestamp')
                if not ts:
                    continue
                t = dt.datetime.fromisoformat(ts.replace('Z', '+00:00')).astimezone(zone)
                text = NOISE.sub('', blocks_text((d.get('message') or {}).get('content'))).strip()
                seg = days.setdefault(t.date(), {'lines': [], 'times': []})
                seg['times'].append(t)
                if text and not text.startswith('[Request interrupted'):
                    seg['lines'].append(f"{'USER' if d['type'] == 'user' else 'CLAUDE'}: {text}")
        for day, seg in days.items():
            times = sorted(seg['times'])
            active = sum(min((b - a).total_seconds(), IDLE_CAP) for a, b in zip(times, times[1:]))
            yield {'key': f'{sid}|{day}', 'session': sid, 'day': str(day), 'text': '\n\n'.join(seg['lines']),
                   'active': active, 'first_ts': times[0].isoformat()}
