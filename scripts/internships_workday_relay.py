"""Read the Workday boards on this PC and hand the offers to the public site's collection.

Cloudflare answers HTTP 429 to GitHub runners (datacenter addresses) on many
Workday tenants, while this PC's home connection is served normally. This script
reads every Workday board here, at the same pace as the collection, and writes
the offers to relay/workday.json in the Offres repository. The GitHub collection
still reads Workday itself and uses this file (INTERNSHIPS_WORKDAY_RELAY) only for
the boards that refused it. The commit carries [skip ci].
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from scripts.internships_bnp_relay import publish
from scripts.internships_refresh_watchdog import REPOSITORY, github_credential
from scripts.internships_refresh_window import collection_window_open

RELAY_PATH = 'relay/workday.json'
CONTENTS = f'/repos/{REPOSITORY}/contents/{RELAY_PATH}'
MESSAGE = 'Relay Workday offers read on the owner PC [skip ci]'


def collect(jobs_module):
    """Read every Workday board; return {company: rows} for boards read in full."""
    read, errors = {}, {}
    for company, board in jobs_module.WORKDAY.items():
        try:
            found = jobs_module._workday_live_jobs(company, board)
        except Exception as error:  # A throttled or partial board must not stop the others.
            errors[company] = type(error).__name__
            continue
        read[company] = [jobs_module.asdict(job) for job in found]
    return read, errors


def main():
    now = datetime.now(timezone.utc)
    report = ROOT / 'artifacts/internships-workday-relay.json'
    report.parent.mkdir(exist_ok=True)
    if not collection_window_open(now) and '--force' not in sys.argv:
        result = {'status': 'outside_collection_window'}
    else:
        try:
            from internships_project import internships
            read, errors = collect(internships)
            if read:
                body = publish({'read': read, 'now': now}, github_credential(),
                               contents=CONTENTS, message=MESSAGE)
                result = {'status': 'published', 'boards': {name: len(rows) for name, rows in read.items()},
                          'kept': len(body['listings'])}
            else:
                result = {'status': 'nothing_read'}
            if errors:
                result['errors'] = errors
        except Exception as error:
            # Credential and HTTP output can contain private details.
            result = {'status': 'failed', 'error_type': type(error).__name__}
    result['checked_at'] = now.isoformat()
    report.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['status'] in ('published', 'outside_collection_window') else 1


if __name__ == '__main__':
    raise SystemExit(main())
