import pytest


@pytest.fixture(autouse=True)
def skip_employer_pacing_for_offline_tests(request, monkeypatch):
    name = request.node.path.name
    if name.startswith("test_internships_") or name == "test_workday_pagination.py":
        if request.node.get_closest_marker("live") is None:
            from internships_project import internships

            monkeypatch.setattr(internships._RequestPacer, "wait", lambda self: None)
            # One test's simulated Workday 429 must not pause the next test's boards.
            monkeypatch.setitem(internships._workday_global_pause, "until", 0.0)
            monkeypatch.setitem(internships._workday_global_pause, "error", None)
