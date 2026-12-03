"""Lasting collection problems are emailed once per period; short blips are not."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


health = load("alert_internships_health")
build = load("build_internships_pages")
NOW = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)


def test_source_failure_streak_starts_once_and_resets_on_success(tmp_path):
    path = tmp_path / "source_failures.json"
    failing = {"A": {"status": "error"}, "B": {"status": "stale"}, "C": {"status": "ok"}}
    assert build.record_source_failures(failing, NOW, path) == []
    assert build.record_source_failures(failing, NOW + timedelta(hours=23), path) == []
    assert build.record_source_failures(failing, NOW + timedelta(days=1), path) == ["A", "B"]
    assert build.record_source_failures({"A": {"status": "ok"}, "B": {"status": "error"}},
                                        NOW + timedelta(days=2), path) == ["B"]
    assert set(json.loads(path.read_text())) == {"B"}
    assert build.record_source_failures({"A": {"status": "error"}}, NOW + timedelta(days=2), path) == []


def test_corrupt_failure_file_restarts_tracking(tmp_path):
    path = tmp_path / "source_failures.json"
    path.write_text("not json")
    assert build.record_source_failures({"A": {"status": "error"}}, NOW, path) == []


@pytest.mark.parametrize("failed,age,expected", [
    (True, timedelta(hours=3), {"collection"}),
    (True, None, {"collection"}),
    (True, timedelta(minutes=50), set()),
    (False, timedelta(hours=9), set())])
def test_collection_alert_only_after_two_stale_hours(failed, age, expected):
    found = health.problems(collection_failed=failed, age=age, failing_sources=[], fixtures_expiring=False)
    assert set(found) == expected


def test_sources_and_fixtures_are_reported():
    found = health.problems(collection_failed=False, age=None, failing_sources=["CACEIS"], fixtures_expiring=True)
    assert set(found) == {"sources", "fixtures"} and "CACEIS" in found["sources"]


def test_source_left_out_after_failed_tests_is_reported():
    found = health.problems(collection_failed=False, age=None, failing_sources=[], fixtures_expiring=False,
                            skipped_sources=["PIMCO"])
    assert set(found) == {"skipped"} and "PIMCO" in found["skipped"]


def test_alerts_repeat_only_after_their_period():
    found = {"collection": "x", "sources": "y"}
    sent = {"collection": (NOW - timedelta(hours=5)).isoformat(), "sources": (NOW - timedelta(days=1)).isoformat()}
    assert health.due(found, sent, NOW) == ["sources"]
    assert health.due(found, {"collection": "garbage"}, NOW) == ["collection", "sources"]


class State:
    def __init__(self, sent):
        self.sent, self.written = sent, None

    def read(self):
        return dict(self.sent)

    def write(self, sent):
        self.written = sent


@pytest.fixture
def run(monkeypatch):
    def go(results, sent, age=timedelta(hours=3)):
        state, mails = State(sent), []
        monkeypatch.setenv("JOB_RESULTS", results)
        monkeypatch.setenv("PUBLIC_OFFERS_URL", "https://example.invalid/offers.json")
        monkeypatch.setenv("GITHUB_TOKEN", "t")
        monkeypatch.setattr(health, "snapshot_age", lambda now, url: age)
        monkeypatch.setattr(health, "AlertState", lambda token: state)
        monkeypatch.setattr(health.email_alerts, "_configuration",
                            lambda: type("C", (), {"sender": "a@example.invalid", "recipient": "b@example.invalid"}))
        monkeypatch.setattr(health.email_alerts, "_send_message", lambda config, mail: mails.append(mail["Subject"]))
        assert health.main(NOW) == 0
        return mails, state.written
    return go


def test_failure_mails_once_then_recovery_clears_it(run):
    mails, written = run("success failure skipped", {})
    assert mails == ["Alerte : collecte des offres à vérifier"] and set(written) == {"collection"}
    assert run("success failure skipped", written) == ([], None)
    assert run("success skipped skipped", written) == ([], None)  # A closed window proves nothing.
    mails, written = run("success success success", written, age=timedelta(minutes=1))
    assert mails == ["Collecte des offres rétablie"] and written == {}
