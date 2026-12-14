"""Offers the December 2026 audit found missing, and the Workday shared pause."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import requests

from internships_project import internships as m

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("title", [
    "Latam GEM Credit Flow Corporate Intern",
    "Global Markets Intern - Corporate & Investment Banking",
    "Prime Brokerage Summer Analyst",
    "Stage - Économiste Marchés",
    "Stage Gérant Actions Européennes",
    "Stage Analyste Marchés Financiers",
    "Becario Tesorería Mercados",
    "Investment Management Intern",
])
def test_audit_market_titles_are_relevant(title):
    assert m._market_relevant(title)


@pytest.mark.parametrize("title", [
    "Investment Banking Summer Analyst - M&A",
    "Corporate & Investment Banking Intern - Coverage",
    "Stage Analyste Risque de Crédit",
    "Real Estate Asset Management Intern",
])
def test_audit_non_market_titles_stay_out(title):
    assert not m._market_relevant(title)


@pytest.mark.parametrize("title, kind", [
    ("2027 Insurance, Summer Sales Support (4-16 months)", "Stage"),
    ("2027 Summer Capital Markets QTS, Software Developer", "Stage"),
    ("Meewerkstage Financial Markets", "Stage"),
    ("Praktikum Sales & Trading", "Stage"),
    ("Werkstudent Treasury", "Stage"),
    ("Becario Mercados de Capitales", "Stage"),
    ("Industrial Placement - Global Markets", "Stage"),
    ("Summer Analyst Programme 2027", "Stage"),
    ("Apprenticeship Markets 2027", None),
    ("Sales Trader", None),
])
def test_audit_kind_wordings(title, kind):
    assert m._kind(title) == kind


class _Response:
    def __init__(self, status):
        self.status_code = status
        self.headers = {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)


def test_workday_429_pauses_only_its_board():
    sent = []

    def send(url, **_):
        sent.append(url)
        return _Response(429)

    with pytest.raises(requests.HTTPError):
        m._workday_request(send, "https://a.wd1.myworkdayjobs.com/x", [])
    with pytest.raises(requests.HTTPError):
        m._workday_request(send, "https://a.wd1.myworkdayjobs.com/x", [])
    assert sent == ["https://a.wd1.myworkdayjobs.com/x"]


def test_workday_429_leaves_other_boards_running():
    sent = []

    def send(url, **_):
        sent.append(url)
        return _Response(429 if "/cxs/a/" in url else 200)

    with pytest.raises(requests.HTTPError):
        m._workday_request(send, "https://x.wd3.myworkdayjobs.com/wday/cxs/a/Site/jobs", [])
    with pytest.raises(requests.HTTPError):
        m._workday_request(send, "https://x.wd3.myworkdayjobs.com/wday/cxs/a/Site/job/1", [])
    assert m._workday_request(send, "https://x.wd3.myworkdayjobs.com/wday/cxs/b/Site/jobs", []).status_code == 200
    assert len(sent) == 2


def test_workday_403_stays_per_tenant():
    sent = []

    def send(url, **_):
        sent.append(url)
        return _Response(403 if url.endswith("/x") else 200)

    with pytest.raises(requests.HTTPError):
        m._workday_request(send, "https://a.wd1.myworkdayjobs.com/x", [])
    assert m._workday_request(send, "https://b.wd3.myworkdayjobs.com/y", []).status_code == 200


def _build_module():
    spec = importlib.util.spec_from_file_location("build_pages_audit", ROOT / "scripts/build_internships_pages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_flapping_sources_are_reported(tmp_path):
    build = _build_module()
    path = tmp_path / "runs.json"
    for status in ("error", "ok", "stale", "ok", "error"):
        flapping = build.record_source_flapping({"A": {"status": status}, "B": {"status": "ok"}}, path)
    assert flapping == ["A"]
    assert json.loads(path.read_text())["B"] == [False] * 5
