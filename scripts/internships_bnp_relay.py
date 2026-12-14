"""Read BNP's public offers on this PC and hand them to the public site's collection.

BNP answers HTTP 403 to the browsers of GitHub runners (datacenter addresses),
but serves the normal browser this PC opens on an invisible Windows desktop
(internships_project/background_desktop.py). This script runs the BNP listings
here and writes the result to relay/bnp.json in the Offres repository; the
GitHub collection reads that file (INTERNSHIPS_BNP_RELAY) instead of calling
BNP. The commit carries [skip ci] so it does not start a collection by itself.
"""
import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from scripts.internships_refresh_watchdog import REPOSITORY, github_credential, github_request
from scripts.internships_refresh_window import collection_window_open

RELAY_PATH = 'relay/bnp.json'
CONTENTS = f'/repos/{REPOSITORY}/contents/{RELAY_PATH}'
# Only the sources that read group.bnpparibas listings (CIB and APAC use other boards).
SOURCES = ('BNP Paribas', 'BNP Paribas VIE', 'BNP Paribas Asset Management', 'BNP Paribas Graduate')
KEEP = timedelta(days=7)


def collect(jobs_module, sources=SOURCES):
    """Run the BNP sources and return {listing_url: rows} for listings read in full."""
    read = {}
    original = jobs_module._bnp_group_jobs

    def recording(company, listing_url):
        found = original(company, listing_url)
        read[listing_url] = [jobs_module.asdict(job) for job in found]
        return found

    errors = {}
    jobs_module._bnp_group_jobs = recording
    try:
        for name, loader, args in jobs_module._opportunity_source_tasks():
            if name not in sources:
                continue
            try:
                loader(*args)
            except Exception as error:  # A failing listing must not stop the others.
                errors[name] = type(error).__name__
    finally:
        jobs_module._bnp_group_jobs = original
    return read, errors


def merge(previous, read, now):
    """Replace the listings read now and drop those not refreshed for a week."""
    listings = {}
    for url, entry in (previous.get('listings') or {}).items():
        try:
            if now - datetime.fromisoformat(entry['collected_at']) <= KEEP:
                listings[url] = entry
        except (KeyError, TypeError, ValueError):
            continue
    for url, rows in read.items():
        listings[url] = {'collected_at': now.isoformat(), 'jobs': rows}
    return {'updated': now.isoformat(), 'listings': dict(sorted(listings.items()))}


def publish(document, token, request=github_request, contents=CONTENTS,
            message='Relay BNP offers read on the owner PC [skip ci]'):
    for attempt in range(2):
        try:
            current = request(contents + '?ref=main', token)
        except RuntimeError as error:
            if getattr(error, 'status', None) != 404:
                raise
            current = {}
        previous = {}
        if current.get('content'):
            try:
                previous = json.loads(base64.b64decode(current['content']))
            except ValueError:
                previous = {}
        body = merge(previous, document['read'], document['now'])
        payload = {'message': message, 'branch': 'main',
                   'content': base64.b64encode(json.dumps(body, ensure_ascii=False, indent=1).encode()).decode()}
        if current.get('sha'):
            payload['sha'] = current['sha']
        try:
            request(contents, token, payload=payload, method='PUT')
            return body
        except RuntimeError as error:
            # 409: the site was redeployed meanwhile; read the new version once more.
            if getattr(error, 'status', None) not in (409, 422) or attempt:
                raise


def main():
    now = datetime.now(timezone.utc)
    report = ROOT / 'artifacts/internships-bnp-relay.json'
    report.parent.mkdir(exist_ok=True)
    if not collection_window_open(now) and '--force' not in sys.argv:
        result = {'status': 'outside_collection_window'}
    else:
        try:
            from internships_project import internships
            read, errors = collect(internships)
            if read:
                body = publish({'read': read, 'now': now}, github_credential())
                result = {'status': 'published', 'listings': {url: len(rows) for url, rows in read.items()},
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
