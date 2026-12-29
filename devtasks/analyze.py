"""Headless Claude calls that turn raw activity into tasks."""
import json, os, re, subprocess, time
from . import config

SKIP_ENV = {'DEVTASKS_SKIP': '1', 'VAULT_LOG_SKIP': '1'}  # stop session hooks from logging these runs


def ask(cfg, prompt, stdin_text, timeout=900):
    env = dict(os.environ, **SKIP_ENV)
    env['PATH'] = os.pathsep.join([os.path.dirname(config.claude_bin(cfg)), '/opt/homebrew/bin', '/usr/local/bin',
                                   env.get('PATH', '/usr/bin:/bin')])
    err = ''
    for attempt in range(3):  # retry: right after wake-up the network may not be ready
        r = subprocess.run([config.claude_bin(cfg), '-p', prompt, '--model', cfg['claude']['model'],
                            '--permission-mode', 'dontAsk', '--no-session-persistence'],
                           input=stdin_text, capture_output=True, text=True, timeout=timeout,
                           cwd=config.DATA_DIR, env=env)
        if r.returncode == 0:
            return r.stdout.strip()
        err = (r.stderr or r.stdout)[-400:]
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f'claude failed: {err}')


def _json(answer, kind='['):
    close = ']' if kind == '[' else '}'
    m = re.search(re.escape(kind) + r'.*' + re.escape(close), answer, flags=re.S)
    return json.loads(m.group(0)) if m else ([] if kind == '[' else {})


def _clean(tasks, cfg):
    names = [p['name'] for p in cfg['projects']]
    out = []
    for t in tasks if isinstance(tasks, list) else []:
        if not isinstance(t, dict) or not str(t.get('task', '')).strip():
            continue
        t = {k: str(t.get(k, '') or '').strip() for k in
             ('project', 'module', 'task', 'category', 'status', 'details', 'refs', 'source')}
        if t['category'] not in config.CATEGORIES:
            t['category'] = 'Other'
        if t['status'] not in config.STATUSES:
            t['status'] = 'Done'
        if names and t['project'] not in names:
            t['project'] = next((n for n in names if n.lower() == t['project'].lower()), t['project'] or 'Other')
        out.append(t)
    return out


CHAT_PROMPT = """Stdin is one day of a Claude Code chat (USER = the developer, CLAUDE = assistant).
List the distinct work tasks the developer worked on. Return ONLY a JSON array, no prose:
[{"project": "<repo or product name>", "module": "<module/component if clear>", "task": "<imperative, max 12 words>",
  "category": "<one of: %s>", "status": "<one of: %s> at the end of this text",
  "details": "<1-2 sentences, concrete outcome>", "refs": "<PR/issue numbers, commits; empty if none>"}]
Merge tiny steps. Ignore chit-chat. Never include passwords, tokens or secrets. No real work -> []."""


def chat_tasks(cfg, text):
    if len(text) > 90000:
        text = text[:45000] + '\n\n[... middle trimmed ...]\n\n' + text[-45000:]
    prompt = CHAT_PROMPT % (', '.join(config.CATEGORIES), ', '.join(config.STATUSES))
    return _clean(_json(ask(cfg, prompt, text, timeout=600)), cfg)


DAY_PROMPT = """You build a developer's task list for one working day: %(day)s.
Stdin is JSON with "chat_tasks" (tasks seen in the developer's Claude Code chats that day) and "commits"
(their git commits that day: repo, project, short hash, time, subject, top-level folders = modules).

Allowed projects (use the exact name; commits keep their repo's project):
%(projects)s

Rules:
- One task = one meaningful piece of work. Group commits that belong to the same work into ONE task;
  do not list commits one by one. Merge a chat task with the commits that implement it (source "chat+git").
- module = the module / component name when clear (e.g. from the commit's folders).
- Commit-only work is usually "Done"; use the chat's status where the chat says it is unfinished.
- details: 1-2 concrete sentences (what changed and why). refs: short commit hashes and PR/issue numbers.
- Never include passwords, tokens or secrets.
Return ONLY a JSON array:
[{"project","module","task" (imperative, max 12 words),"category" (one of: %(cats)s),
  "status" (one of: %(stats)s),"details","refs","source" ("chat"|"git"|"chat+git")}]"""


def day_tasks(cfg, day, chat, commits):
    projects = '\n'.join(f"- {p['name']}: {p.get('description', '')}" for p in cfg['projects'])
    payload = {'chat_tasks': chat, 'commits': [
        {'repo': c['repo'], 'project': c['project'], 'hash': c['hash'][:8], 'time': c['ts'][11:16],
         'subject': c['subject'], 'modules': c['modules']} for c in commits[:200]]}
    if not chat and not commits:
        return []
    prompt = DAY_PROMPT % {'day': day, 'projects': projects, 'cats': ', '.join(config.CATEGORIES),
                           'stats': ', '.join(config.STATUSES)}
    tasks = _clean(_json(ask(cfg, prompt, json.dumps(payload, ensure_ascii=False))), cfg)
    for t in tasks:
        if t['source'] not in ('chat', 'git', 'chat+git'):
            t['source'] = 'git' if commits and not chat else 'chat'
    return tasks
