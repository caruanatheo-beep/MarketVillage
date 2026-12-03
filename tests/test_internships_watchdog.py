"""Missed schedules recover once; fresh snapshots, active work and night stay quiet."""
from datetime import datetime,timedelta,timezone
import io
import json

import pytest

from scripts import internships_refresh_watchdog as watchdog
from scripts import internships_refresh_window as window

NOW=datetime(2026,11,16,18,30,tzinfo=timezone.utc)


@pytest.mark.parametrize('minutes,expected',[(0,'fresh'),(59,'fresh'),(60,'recovery_needed'),(120,'recovery_needed')])
def test_freshness_threshold(minutes,expected):
    assert watchdog.recovery_status(NOW,(NOW-timedelta(minutes=minutes)).isoformat(),[]) == expected


def test_closed_window_never_recovers():
    assert watchdog.recovery_status(NOW.replace(hour=5),'',[]) == 'outside_collection_window'


@pytest.mark.parametrize('status',['queued','in_progress','waiting','pending','requested'])
def test_existing_work_prevents_duplicate_dispatch(status):
    assert watchdog.recovery_status(NOW,'',[{'status':status}]) == 'workflow_active'


def test_recent_failed_run_gets_a_cooldown():
    run={'status':'completed','conclusion':'failure','created_at':(NOW-timedelta(minutes=5)).isoformat()}
    assert watchdog.recovery_status(NOW,'',[run]) == 'retry_cooldown'
    run['created_at']=(NOW-timedelta(minutes=20)).isoformat()
    assert watchdog.recovery_status(NOW,'',[run]) == 'recovery_needed'


@pytest.mark.parametrize('recover,active,expected',[(False,False,'recovery_needed'),(True,False,'recovery_dispatched'),(True,True,'workflow_active')])
def test_dispatch_uses_recovery_mode_only_when_requested_and_idle(monkeypatch,recover,active,expected):
    monkeypatch.setattr(watchdog,'urlopen',lambda *a,**k:io.BytesIO(b'{"updated":"2026-11-16T12:00:00+00:00"}'))
    monkeypatch.setattr(watchdog,'github_credential',lambda:'test credential')
    dispatched=[]
    def request(path,token,*,payload=None):
        if payload is not None:
            dispatched.append((path,payload))
            return {}
        return {'workflow_runs':[{'status':'in_progress'}] if active else []}
    monkeypatch.setattr(watchdog,'github_request',request)
    assert watchdog.check(NOW,recover=recover)['status'] == expected
    assert bool(dispatched) is (recover and not active)
    if dispatched:
        assert dispatched[0] == (watchdog.WORKFLOW+'/dispatches',{'ref':'main','inputs':{'recovery':True}})


def test_fresh_publication_needs_no_credential_or_api_request(monkeypatch):
    payload=json.dumps({'updated':NOW.isoformat()}).encode()
    monkeypatch.setattr(watchdog,'urlopen',lambda *a,**k:io.BytesIO(payload))
    monkeypatch.setattr(watchdog,'github_credential',lambda:pytest.fail('No credential needed'))
    assert watchdog.check(NOW,recover=True)['status'] == 'fresh'


def test_watchdog_keeps_a_bounded_history_of_recovery_checks(tmp_path,monkeypatch):
    monkeypatch.setattr(watchdog,'ROOT',tmp_path)
    monkeypatch.setattr(watchdog.sys,'argv',['watchdog'])
    monkeypatch.setattr(watchdog,'check',lambda *a,**k:{'status':'fresh'})
    monkeypatch.setattr(watchdog,'published_updated',lambda now:'')
    monkeypatch.setattr(watchdog,'notify_owner',lambda *a,**k:None)
    directory=tmp_path/'artifacts';directory.mkdir()
    path=directory/'internships-refresh-watchdog-history.json'
    path.write_text(json.dumps([{'status':'old','number':i} for i in range(100)]))
    assert watchdog.main()==0
    history=json.loads(path.read_text())
    assert len(history)==96 and history[0]['number']==5
    assert history[-1]['status']=='fresh' and history[-1]['checked_at']


@pytest.mark.parametrize('now,updated,active',[(NOW,NOW.isoformat(),False),(NOW,'2026-11-16T12:00:00+00:00',True),(NOW.replace(hour=5),'',False)])
def test_recovery_dispatch_rechecks_window_and_freshness_on_github(tmp_path,monkeypatch,now,updated,active):
    monkeypatch.setenv('GITHUB_EVENT_NAME','workflow_dispatch')
    monkeypatch.setenv('INTERNSHIPS_RECOVERY','true')
    monkeypatch.setenv('PUBLIC_OFFERS_URL','https://example.invalid/offers.json')
    output=tmp_path/'output'
    monkeypatch.setenv('GITHUB_OUTPUT',str(output))
    monkeypatch.setattr(window,'urlopen',lambda *a,**k:io.BytesIO(json.dumps({'updated':updated}).encode()))
    window.main(now)
    assert output.read_text().strip() == f'active={str(active).lower()}'


# NOW is 19:30 in Paris: the collection window has been open for over 3 hours.
@pytest.mark.parametrize('age,last,expected',[
    (timedelta(minutes=30),'',None),
    (timedelta(hours=2),'',None),
    (timedelta(hours=3),'','alert'),
    (None,'','alert'),
    (timedelta(hours=4),(NOW-timedelta(hours=5)).isoformat(),None),
    (timedelta(hours=8),(NOW-timedelta(hours=6)).isoformat(),'alert'),
    (timedelta(minutes=10),(NOW-timedelta(hours=1)).isoformat(),'recovered'),
])
def test_owner_is_alerted_after_three_stale_hours_then_on_recovery(age,last,expected):
    updated='' if age is None else (NOW-age).isoformat()
    assert watchdog.stale_alert(NOW,updated,last) == expected


def test_morning_starts_from_last_night_snapshot_without_alert():
    morning=datetime(2026,11,16,8,30,tzinfo=timezone.utc)  # 09:30 Paris
    assert watchdog.stale_alert(morning,(morning-timedelta(hours=10)).isoformat(),'') is None
    assert watchdog.stale_alert(NOW.replace(hour=4),'','') is None


def test_owner_email_is_sent_once_then_recovery_clears_state(tmp_path,monkeypatch):
    monkeypatch.setattr(watchdog,'ROOT',tmp_path)
    sent=[]
    config=type('Config',(),{'sender':'from@example.invalid','recipient':'to@example.invalid'})()
    mailer=(config,lambda cfg,message:sent.append(message['Subject']))
    stale=(NOW-timedelta(hours=5)).isoformat()
    assert watchdog.notify_owner(NOW,stale,mailer=mailer) == 'alert_sent'
    assert watchdog.notify_owner(NOW+timedelta(minutes=15),stale,mailer=mailer) is None
    assert watchdog.notify_owner(NOW+timedelta(hours=1),(NOW+timedelta(minutes=50)).isoformat(),mailer=mailer) == 'recovered_sent'
    assert watchdog.notify_owner(NOW+timedelta(hours=1),(NOW+timedelta(minutes=50)).isoformat(),mailer=mailer) is None
    assert sent == ['Alerte : site des offres non mis à jour','Site des offres de nouveau à jour']
