"""End-of-shift schedule: launchd on macOS, crontab on Linux."""
import os, plistlib, subprocess, sys, time
from . import config

LABEL = 'com.devtasks.sync'
PLIST = os.path.expanduser(f'~/Library/LaunchAgents/{LABEL}.plist')
CRON_TAG = '# devtasks-sync'
DOW = {'Sun': 0, 'Mon': 1, 'Tue': 2, 'Wed': 3, 'Thu': 4, 'Fri': 5, 'Sat': 6}


def _cmd():
    return [sys.executable, os.path.join(config.APP_DIR, 'bin', 'devtasks.py'), 'sync', '--recent']


def _bootstrap(plist):
    """launchctl bootout is asynchronous: retry bootstrap until the old job is gone."""
    for _ in range(10):
        r = subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', plist], capture_output=True, text=True)
        if r.returncode == 0:
            return
        time.sleep(0.5)
    raise RuntimeError(r.stderr.strip() or 'launchctl bootstrap failed')


def install(cfg=None):
    cfg = cfg or config.load()
    hh, mm = (int(x) for x in cfg['shift_end'].split(':'))
    days = [DOW[d] for d in cfg['workdays'] if d in DOW]
    if not days:
        return remove()
    log = os.path.join(config.DATA_DIR, 'schedule.log')
    if sys.platform == 'darwin':
        remove()
        plist = {'Label': LABEL, 'ProgramArguments': _cmd(),
                 'StartCalendarInterval': [{'Weekday': d, 'Hour': hh, 'Minute': mm} for d in days],
                 'StandardOutPath': log, 'StandardErrorPath': log,
                 'EnvironmentVariables': {'DEVTASKS_HOME': config.DATA_DIR}}
        os.makedirs(os.path.dirname(PLIST), exist_ok=True)
        with open(PLIST, 'wb') as f:
            plistlib.dump(plist, f)
        _bootstrap(PLIST)
    else:
        line = (f"{mm} {hh} * * {','.join(map(str, days))} DEVTASKS_HOME='{config.DATA_DIR}' "
                f"{' '.join(_cmd())} >> '{log}' 2>&1 {CRON_TAG}")
        _set_cron(line)
    return status(cfg)


def remove():
    if sys.platform == 'darwin':
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{LABEL}'], capture_output=True)
        if os.path.exists(PLIST):
            os.remove(PLIST)
    else:
        _set_cron(None)
    return {'installed': False}


def _set_cron(line):
    cur = subprocess.run(['crontab', '-l'], capture_output=True, text=True).stdout
    keep = [l for l in cur.splitlines() if CRON_TAG not in l]
    if line:
        keep.append(line)
    subprocess.run(['crontab', '-'], input='\n'.join(keep) + '\n', text=True)


def status(cfg=None):
    cfg = cfg or config.load()
    if sys.platform == 'darwin':
        installed = subprocess.run(['launchctl', 'print', f'gui/{os.getuid()}/{LABEL}'],
                                   capture_output=True).returncode == 0
    else:
        installed = CRON_TAG in subprocess.run(['crontab', '-l'], capture_output=True, text=True).stdout
    return {'installed': installed, 'time': cfg['shift_end'], 'workdays': cfg['workdays'],
            'command': ' '.join(_cmd())}


# --- keep the web app running (macOS launchd agent; on Linux use a systemd user unit) -----------
SERVER_LABEL = 'com.devtasks.server'
SERVER_PLIST = os.path.expanduser(f'~/Library/LaunchAgents/{SERVER_LABEL}.plist')


def service(action):
    if sys.platform != 'darwin':
        return {'error': 'automatic service is macOS-only; run "devtasks serve" from a systemd user unit'}
    subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{SERVER_LABEL}'], capture_output=True)
    if action == 'remove':
        if os.path.exists(SERVER_PLIST):
            os.remove(SERVER_PLIST)
        return {'running': False}
    if action == 'install':
        log = os.path.join(config.DATA_DIR, 'server.log')
        plist = {'Label': SERVER_LABEL, 'RunAtLoad': True, 'KeepAlive': True,
                 'ProgramArguments': [sys.executable, os.path.join(config.APP_DIR, 'bin', 'devtasks.py'), 'serve'],
                 'StandardOutPath': log, 'StandardErrorPath': log,
                 'EnvironmentVariables': {'DEVTASKS_HOME': config.DATA_DIR}}
        with open(SERVER_PLIST, 'wb') as f:
            plistlib.dump(plist, f)
        _bootstrap(SERVER_PLIST)
    cfg = config.load()
    running = subprocess.run(['launchctl', 'print', f'gui/{os.getuid()}/{SERVER_LABEL}'], capture_output=True).returncode == 0
    return {'running': running, 'url': f"http://{cfg['server']['host']}:{cfg['server']['port']}/"}
