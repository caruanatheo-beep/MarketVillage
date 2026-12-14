from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json

import requests

from internships_project import internships as jobs
from scripts import internships_workday_relay as relay

BOARD = ("db.wd3.myworkdayjobs.com", "db", "DBWebSite")


def _job(title, url):
    return jobs.Opportunity(company="Deutsche Bank", title=title, location="London", kind="Internship",
                            url=url, published="2026-12-10", score=80, source="Workday Deutsche Bank")


RELAYED = _job("Markets Summer Analyst", "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/1")


def _relay(tmp_path, monkeypatch, collected=None):
    collected = collected or datetime.now(timezone.utc) - timedelta(hours=2)
    path = tmp_path / "workday.json"
    path.write_text(json.dumps({"listings": {"Deutsche Bank": {
        "collected_at": collected.isoformat(), "jobs": [asdict(RELAYED)]}}}), encoding="utf-8")
    monkeypatch.setenv("INTERNSHIPS_WORKDAY_RELAY", str(path))


def test_throttled_runner_uses_the_relay(tmp_path, monkeypatch):
    _relay(tmp_path, monkeypatch)

    def throttled(*_args, **_kwargs):
        raise jobs._PartialSourceError([], [], search_failures=1)

    monkeypatch.setattr(jobs, "_workday_live_jobs", throttled)
    assert [job.url for job in jobs._workday_jobs("Deutsche Bank", BOARD)] == [RELAYED.url]


def test_failed_runner_read_falls_back_on_the_relay(tmp_path, monkeypatch):
    _relay(tmp_path, monkeypatch)

    def blocked(*_args, **_kwargs):
        raise requests.HTTPError("429")

    monkeypatch.setattr(jobs, "_workday_live_jobs", blocked)
    assert [job.title for job in jobs._workday_jobs("Deutsche Bank", BOARD)] == ["Markets Summer Analyst"]


def test_partial_runner_read_is_completed_by_the_relay(tmp_path, monkeypatch):
    _relay(tmp_path, monkeypatch)
    live = _job("Rates Intern", "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/2")

    def partial(*_args, **_kwargs):
        raise jobs._PartialSourceError([live], [], search_failures=1)

    monkeypatch.setattr(jobs, "_workday_live_jobs", partial)
    assert {job.url for job in jobs._workday_jobs("Deutsche Bank", BOARD)} == {live.url, RELAYED.url}


def test_complete_runner_read_wins_over_the_relay(tmp_path, monkeypatch):
    _relay(tmp_path, monkeypatch)
    live = _job("Rates Intern", "https://db.wd3.myworkdayjobs.com/en-US/DBWebSite/job/2")
    monkeypatch.setattr(jobs, "_workday_live_jobs", lambda *_a, **_k: [live])
    # An offer closed since the PC read it must not come back.
    assert jobs._workday_jobs("Deutsche Bank", BOARD) == [live]


def test_stale_relay_is_ignored(tmp_path, monkeypatch):
    _relay(tmp_path, monkeypatch, collected=datetime.now(timezone.utc) - timedelta(hours=31))

    def blocked(*_args, **_kwargs):
        raise requests.HTTPError("429")

    monkeypatch.setattr(jobs, "_workday_live_jobs", blocked)
    try:
        jobs._workday_jobs("Deutsche Bank", BOARD)
    except requests.HTTPError:
        return
    raise AssertionError("a stale relay must not hide the failure")


def test_pc_collect_keeps_full_reads_and_reports_failed_boards(monkeypatch):
    def read(company, _board):
        if company == "Deutsche Bank":
            return [RELAYED]
        raise requests.HTTPError("429")

    monkeypatch.setattr(jobs, "WORKDAY", {"Deutsche Bank": BOARD, "ING": ("ing.wd3.myworkdayjobs.com", "ing", "ICSGBLCOR")})
    monkeypatch.setattr(jobs, "_workday_live_jobs", read)
    found, errors = relay.collect(jobs)
    assert list(found) == ["Deutsche Bank"] and found["Deutsche Bank"][0]["url"] == RELAYED.url
    assert errors == {"ING": "HTTPError"}
