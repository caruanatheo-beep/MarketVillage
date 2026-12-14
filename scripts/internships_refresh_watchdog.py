"""Recover missed GitHub schedules using the existing Windows Git credential.

It also emails the owner, from this PC and independently of GitHub, when the
public site has not been updated for 3 hours of an open collection window.
"""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from scripts.internships_refresh_window import collection_window_open

REPOSITORY = 'caruanatheo-beep/Internships-Offres'
SNAPSHOT = 'https://caruanatheo-beep.github.io/Internships-Offres/offers.json'
WORKFLOW = f'/repos/{REPOSITORY}/actions/workflows/pages.yml'
STALE_ALERT = timedelta(hours=3)
ALERT_REPEAT = timedelta(hours=6)


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
        return parsed if parsed.tzinfo is not None else None
    except (ValueError,TypeError,AttributeError):
        return None


def recovery_status(now, updated, runs):
    if not collection_window_open(now):
        return 'outside_collection_window'
    published = timestamp(updated)
    if published and 0 <= (now-published).total_seconds() < 60*60:
        return 'fresh'
    active = {'queued','in_progress','waiting','pending','requested'}
    if any(run.get('status') in active for run in runs):
        return 'workflow_active'
    for run in runs:
        created = timestamp(run.get('created_at'))
        if created and (now-created).total_seconds() < 15*60:
            return 'retry_cooldown'
    return 'recovery_needed'


def github_credential():
    result = subprocess.run(['git','-c','credential.interactive=never','credential','fill'],
        input='protocol=https\nhost=github.com\n\n',text=True,capture_output=True,
        timeout=20,cwd=ROOT,
        env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'Never'},
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    values = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if result.returncode or not values.get('password'):
        raise RuntimeError('Existing Windows GitHub credential unavailable')
    return values['password']


def github_request(path, token, *, payload=None, method=None):
    # Fixed host and no redirects: the credential never reaches the public site.
    connection = http.client.HTTPSConnection('api.github.com',timeout=20)
    headers = {'Accept':'application/vnd.github+json','User-Agent':'MarketDesk-refresh-watchdog',
               'Authorization':'Bearer '+token,'X-GitHub-Api-Version':'2022-11-28'}
    data = None if payload is None else json.dumps(payload).encode()
    if data is not None:
        headers['Content-Type'] = 'application/json'
    try:
        connection.request(method or ('GET' if payload is None else 'POST'),path,body=data,headers=headers)
        response = connection.getresponse()
        body = response.read()
        if not 200 <= response.status < 300:
            error = RuntimeError(f'GitHub API failed (HTTP {response.status})')
            error.status = response.status
            raise error
        return json.loads(body) if body else {}
    finally:
        connection.close()


def published_updated(now):
    try:
        request = Request(SNAPSHOT+'?watchdog='+str(int(now.timestamp())),
                          headers={'Cache-Control':'no-cache','User-Agent':'MarketDesk-refresh-watchdog'})
        with urlopen(request,timeout=15) as response:
            return json.load(response).get('updated','')
    except (OSError,ValueError,AttributeError):
        return ''  # Still inspect GitHub before deciding whether recovery is needed.


def stale_alert(now, updated, last_alert):
    """Return 'alert', 'recovered' or None for the owner's email."""
    published = timestamp(updated)
    fresh = published is not None and timedelta(0) <= now-published < timedelta(hours=1)
    if fresh:
        return 'recovered' if last_alert else None
    # The window must have been open for 3 hours: each morning starts from last night's snapshot.
    if not (collection_window_open(now) and collection_window_open(now-STALE_ALERT)):
        return None
    if published is not None and now-published < STALE_ALERT:
        return None
    previous = timestamp(last_alert)
    return None if previous and now-previous < ALERT_REPEAT else 'alert'


def stale_message(now, updated, action, config):
    mail = EmailMessage()
    mail['From'] = config.sender
    mail['To'] = config.recipient
    published = timestamp(updated)
    if action == 'recovered':
        mail['Subject'] = 'Site des offres de nouveau à jour'
        mail.set_content('Le site public des offres est de nouveau mis à jour.')
        return mail
    since = (f'depuis {(now-published).total_seconds()/3600:.0f} h' if published
             else '(site injoignable ou sans date de mise à jour)')
    mail['Subject'] = 'Alerte : site des offres non mis à jour'
    mail.set_content(f'Le site public des offres n\'est plus mis à jour {since}, en pleine fenêtre de collecte.\n\n'
                     'Ce PC relance la collecte automatiquement ; si ce mail arrive, la relance ne suffit pas.\n'
                     f'Vérifier GitHub Actions : https://github.com/{REPOSITORY}/actions')
    return mail


def notify_owner(now, updated, *, mailer=None):
    state = ROOT/'artifacts/internships-refresh-watchdog-alert.json'
    try:
        last_alert = json.loads(state.read_text(encoding='utf-8')).get('alerted_at','')
    except (OSError,ValueError,AttributeError):
        last_alert = ''
    action = stale_alert(now,updated,last_alert)
    if action is None:
        return None
    if mailer is None:
        try:
            from dotenv import load_dotenv
            load_dotenv(ROOT/'.env')
        except ImportError:
            pass
        from internships_project import email_alerts
        config = email_alerts._configuration()
        if config is None:
            return 'email_not_configured'
        mailer = (config, email_alerts._send_message)
    config, send = mailer
    send(config,stale_message(now,updated,action,config))
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({'alerted_at':now.isoformat()} if action == 'alert' else {}),encoding='utf-8')
    return f'{action}_sent'


def check(now, *, recover=False, updated=None):
    if not collection_window_open(now):
        return {'status':'outside_collection_window'}
    if updated is None:
        updated = published_updated(now)
    status = recovery_status(now,updated,[])
    if status == 'fresh':
        return {'status':status,'published_updated':updated}
    token = github_credential()
    data = github_request(WORKFLOW+'/runs?per_page=10',token)
    runs = data.get('workflow_runs')
    if not isinstance(runs,list):
        raise RuntimeError('GitHub workflow state unavailable')
    status = recovery_status(now,updated,runs)
    if status == 'recovery_needed' and recover:
        github_request(WORKFLOW+'/dispatches',token,
                       payload={'ref':'main','inputs':{'recovery':True}})
        status = 'recovery_dispatched'
    return {'status':status,'published_updated':updated}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recover',action='store_true',help='Dispatch only if stale, open and idle')
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    updated = published_updated(now)
    try:
        result = check(now,recover=args.recover,updated=updated)
        exit_code = 0
    except Exception as error:
        # HTTP/provider/credential output can contain private details.
        result = {'status':'check_failed','error_type':type(error).__name__}
        exit_code = 1
    try:
        alert = notify_owner(now,updated)
        if alert:
            result['owner_email'] = alert
    except Exception as error:
        # SMTP errors can contain addresses or credentials.
        result['owner_email'] = 'failed_'+type(error).__name__
        exit_code = 1
    result['checked_at'] = now.isoformat()
    report = ROOT/'artifacts/internships-refresh-watchdog.json'
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps(result,indent=2),encoding='utf-8')
    history_path = report.with_name('internships-refresh-watchdog-history.json')
    try:
        history = json.loads(history_path.read_text(encoding='utf-8'))
        if not isinstance(history,list):
            history = []
    except (OSError,ValueError):
        history = []
    history_path.write_text(json.dumps([*history[-95:],result],indent=2),encoding='utf-8')
    print(json.dumps(result))
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
