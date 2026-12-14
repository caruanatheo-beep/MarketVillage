import base64
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json

import pytest

from internships_project import internships as jobs
from scripts import internships_bnp_relay as relay

NOW = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
LISTING = "https://group.bnpparibas/emploi-carriere/toutes-offres-emploi/stage"


def _job(title="Global Markets Intern"):
    return jobs.Opportunity(company="BNP Paribas", title=title, location="Paris", kind="Internship",
                            url="https://group.bnpparibas/emploi-carriere/offre-emploi/1", published="2026-12-10",
                            score=80, source="BNP Paribas")


def _relay_file(tmp_path, collected, rows):
    path = tmp_path / "bnp.json"
    path.write_text(json.dumps({"listings": {LISTING: {"collected_at": collected.isoformat(), "jobs": rows}}}),
                    encoding="utf-8")
    return path


def test_runner_uses_recent_relay_instead_of_blocked_browser(tmp_path, monkeypatch):
    row = {**asdict(_job()), "field_from_newer_version": 1}
    monkeypatch.setenv("INTERNSHIPS_BNP_RELAY", str(_relay_file(tmp_path, NOW - timedelta(hours=3), [row])))
    found = jobs._bnp_relay_jobs(LISTING, now=NOW)
    assert [job.title for job in found] == ["Global Markets Intern"]
    assert jobs._bnp_relay_jobs(LISTING + "/autre", now=NOW) is None


def test_empty_recent_listing_is_a_successful_empty_collection(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERNSHIPS_BNP_RELAY", str(_relay_file(tmp_path, NOW - timedelta(hours=1), [])))
    assert jobs._bnp_relay_jobs(LISTING, now=NOW) == []


@pytest.mark.parametrize("collected", [NOW - timedelta(hours=31), NOW + timedelta(hours=1)])
def test_stale_or_future_relay_falls_back_to_browser(tmp_path, monkeypatch, collected):
    monkeypatch.setenv("INTERNSHIPS_BNP_RELAY", str(_relay_file(tmp_path, collected, [asdict(_job())])))
    assert jobs._bnp_relay_jobs(LISTING, now=NOW) is None


def test_missing_or_broken_relay_is_ignored(tmp_path, monkeypatch):
    monkeypatch.delenv("INTERNSHIPS_BNP_RELAY", raising=False)
    assert jobs._bnp_relay_jobs(LISTING, now=NOW) is None
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    monkeypatch.setenv("INTERNSHIPS_BNP_RELAY", str(broken))
    assert jobs._bnp_relay_jobs(LISTING, now=NOW) is None


def test_collect_records_only_listings_read_in_full(monkeypatch):
    def fake_group(company, listing_url):
        if listing_url.endswith("/vie"):
            raise ValueError("liste BNP en HTTP 403")
        return [_job()]

    monkeypatch.setattr(jobs, "_bnp_group_jobs", fake_group)
    monkeypatch.setattr(jobs, "_opportunity_source_tasks", lambda: [
        ("BNP Paribas", lambda *_: jobs._bnp_group_jobs("BNP Paribas", LISTING), ()),
        ("BNP Paribas VIE", lambda *_: jobs._bnp_group_jobs("BNP Paribas", LISTING + "/vie"), ()),
        ("Natixis", lambda *_: pytest.fail("non-BNP source must not run"), ()),
    ])
    read, errors = relay.collect(jobs)
    assert list(read) == [LISTING] and read[LISTING][0]["title"] == "Global Markets Intern"
    assert errors == {"BNP Paribas VIE": "ValueError"}
    assert jobs._bnp_group_jobs is fake_group


def test_merge_keeps_unread_listings_for_a_week_only():
    previous = {"listings": {
        "a": {"collected_at": (NOW - timedelta(days=2)).isoformat(), "jobs": [1]},
        "old": {"collected_at": (NOW - timedelta(days=8)).isoformat(), "jobs": [2]},
        "bad": {"jobs": []},
    }}
    body = relay.merge(previous, {"b": []}, NOW)
    assert set(body["listings"]) == {"a", "b"}
    assert body["listings"]["b"] == {"collected_at": NOW.isoformat(), "jobs": []}


def test_publish_retries_once_when_the_site_was_redeployed_meanwhile():
    calls = []
    existing = {"content": base64.b64encode(json.dumps({"listings": {}}).encode()).decode(), "sha": "s1"}

    def request(path, token, *, payload=None, method=None):
        calls.append((method, payload and payload.get("sha")))
        if method == "PUT" and len(calls) == 2:
            error = RuntimeError("GitHub API failed (HTTP 409)")
            error.status = 409
            raise error
        return existing if method is None else {}

    body = relay.publish({"read": {LISTING: []}, "now": NOW}, "token", request=request)
    assert [method for method, _ in calls] == [None, "PUT", None, "PUT"]
    assert calls[-1][1] == "s1" and LISTING in body["listings"]


def test_first_publish_creates_the_file():
    def request(path, token, *, payload=None, method=None):
        if method is None:
            error = RuntimeError("GitHub API failed (HTTP 404)")
            error.status = 404
            raise error
        assert "sha" not in payload and "[skip ci]" in payload["message"]
        return {}

    assert LISTING in relay.publish({"read": {LISTING: []}, "now": NOW}, "token", request=request)["listings"]


def _runner(monkeypatch, relayed, browser):
    monkeypatch.setattr(jobs.os, "name", "posix")
    monkeypatch.setattr(jobs, "_bnp_relay_jobs", lambda _url: relayed)
    monkeypatch.setattr(jobs, "_bnp_group_jobs_browser", browser)


def _other(title="Summer Analyst"):
    return jobs.replace(_job(title), url="https://group.bnpparibas/emploi-carriere/offre-emploi/2")


def test_runner_still_reads_bnp_itself_and_adds_relay_offers(monkeypatch):
    _runner(monkeypatch, [_job("Relayed copy"), _other()], lambda *_a, **_k: [_job()])
    found = jobs._bnp_group_jobs("BNP Paribas", LISTING)
    assert [job.title for job in found] == ["Global Markets Intern", "Summer Analyst"]


def test_runner_reading_alone_works_when_owner_pc_is_off(monkeypatch):
    _runner(monkeypatch, None, lambda *_a, **_k: [_job()])
    assert [job.title for job in jobs._bnp_group_jobs("BNP Paribas", LISTING)] == ["Global Markets Intern"]


def test_refused_runner_falls_back_on_relay_or_reports_failure(monkeypatch):
    def refused(*_a, **_k):
        raise ValueError("HTTP 403")

    _runner(monkeypatch, [_other()], refused)
    assert [job.title for job in jobs._bnp_group_jobs("BNP Paribas", LISTING)] == ["Summer Analyst"]
    _runner(monkeypatch, None, refused)
    with pytest.raises(ValueError):
        jobs._bnp_group_jobs("BNP Paribas", LISTING)


def test_partial_runner_reading_is_completed_by_relay(monkeypatch):
    def partial(*_a, **_k):
        raise jobs._PartialSourceError([_job()], ["https://group.bnpparibas/x"])

    _runner(monkeypatch, [_other()], partial)
    assert len(jobs._bnp_group_jobs("BNP Paribas", LISTING)) == 2
    _runner(monkeypatch, None, partial)
    with pytest.raises(jobs._PartialSourceError):
        jobs._bnp_group_jobs("BNP Paribas", LISTING)
