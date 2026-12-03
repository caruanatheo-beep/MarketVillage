"""A failing source-specific test leaves that source out; it never stops the others."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

from internships_project import internships

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load("run_internships_gate")
build = load("build_internships_pages")


def test_every_gate_file_exists_and_maps_to_real_sources():
    for path in gate.BLOCKING + list(gate.PER_SOURCE):
        assert (ROOT / path).is_file(), path
    names = {task[0] for task in internships._opportunity_source_tasks()}
    for sources in gate.PER_SOURCE.values():
        assert set(sources) <= names


def test_shared_failure_blocks_and_source_failure_only_skips():
    assert gate.gate(lambda files: files != gate.BLOCKING) is None
    failing = {"tests/test_internships_rbc.py", "tests/test_internships_candriam_bny.py"}
    assert gate.gate(lambda files: files[0] not in failing) == ["RBC Capital Markets", "Candriam", "BNY"]
    assert gate.gate(lambda files: True) == []


def test_skipped_sources_reach_later_steps(tmp_path, monkeypatch):
    env, output = tmp_path / "env", tmp_path / "output"
    monkeypatch.setenv("GITHUB_ENV", str(env))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    gate.publish(["PIMCO"])
    assert env.read_text() == 'INTERNSHIPS_SKIP_SOURCES=["PIMCO"]\n'
    assert output.read_text() == 'skipped_sources=["PIMCO"]\n'


def test_collection_runs_without_skipped_sources(tmp_path, monkeypatch):
    offer = internships.Opportunity("Stage - Analyste Sales", "Banque publique", "Paris", "Stage",
                                    "https://careers.example.com/offre/123", "2026-11-11", 10,
                                    start_period="avril 2027", family="Sales")
    tasks = [("Nomura", None, ()), ("PIMCO", None, ()), ("Murex", None, ())]
    seen = []
    def refresh(**_):
        seen.extend(task[0] for task in internships._opportunity_source_tasks())
        return [offer], [], datetime.now(timezone.utc)
    original = lambda: tasks
    monkeypatch.setattr(internships, "_opportunity_source_tasks", original)
    monkeypatch.setattr(internships, "refresh_opportunities", refresh)
    monkeypatch.setattr(internships, "source_checks", Mock(return_value={}))
    monkeypatch.setattr(internships, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setenv("INTERNSHIPS_SKIP_SOURCES", json.dumps(["PIMCO"]))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    build.build_site(tmp_path / "site", collect=True)
    assert seen == ["Nomura", "Murex"]
    assert internships._opportunity_source_tasks is original
