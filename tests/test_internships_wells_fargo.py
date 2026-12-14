"""Wells Fargo uses the Workday connector through paced keyword searches."""
import pytest
from PIL import Image

from internships_project import internships as jobs
from internships_project.source_catalog import public_source_catalog
from internships_project.source_coverage import SOURCE_COVERAGE
from tests.test_internships_tp_icap import Response, detail, row


COMPANY = "Wells Fargo"
BOARD = ("wf.wd1.myworkdayjobs.com", "wf", "WellsFargoJobs")
TITLE = "2027 Markets Summer Analyst Program - London"


@pytest.fixture
def board(monkeypatch):
    calls, sleeps = [], []

    def setup(results):
        def post(url, **kwargs):
            body = kwargs["json"]
            calls.append(body)
            pages = results.get(body["searchText"], {0: {"total": 0, "jobPostings": []}})
            return Response(pages[body["offset"]])
        def get(url, **kwargs):
            return Response(detail(title=TITLE, location="London",
                jobDescription="<p>Markets sales and trading summer internship in London, "
                "June - August 2027.</p>"))
        monkeypatch.setattr(jobs.requests, "post", post)
        monkeypatch.setattr(jobs.requests, "get", get)
        monkeypatch.setattr(jobs, "_cached_detail", lambda job: None)
        monkeypatch.setattr(jobs.time, "sleep", sleeps.append)
        return calls, sleeps
    return setup


def collect():
    return jobs._workday_jobs(COMPANY, BOARD)


def test_registry_catalogue_coverage_and_official_logo():
    assert jobs.WORKDAY[COMPANY] == BOARD
    tasks = [(fn, args) for name, fn, args in jobs._opportunity_source_tasks() if name == COMPANY]
    assert tasks == [(jobs._workday_jobs, (COMPANY, BOARD))]
    source, = [s for s in public_source_catalog() if s["name"] == COMPANY]
    assert source["added_on"] == "2026-12-14"
    assert source["url"] == "https://wf.wd1.myworkdayjobs.com/en-US/WellsFargoJobs"
    assert SOURCE_COVERAGE[COMPANY].status == "connected"
    with Image.open(jobs.COMPANY_LOGO_DIR / "www.wellsfargo.com.png") as logo:
        assert logo.format == "PNG" and max(logo.size) <= 96
        logo.verify()


def test_reads_each_keyword_search_and_merges_duplicates(board):
    one = {0: {"total": 1, "jobPostings": [row("R1", TITLE)]}}
    calls, _ = board({"Internship": one, "Summer": one})
    job, = collect()
    assert job.company == COMPANY and job.kind == "Stage"
    assert job.url == "https://wf.wd1.myworkdayjobs.com/en-US/WellsFargoJobs/job/New-York/Sales_R1"
    assert [c["searchText"] for c in calls] == ["Internship", "Summer", "Graduate"]
    assert all(c["appliedFacets"] == {} and c["offset"] == 0 for c in calls)


def test_pauses_between_pages_of_a_throttling_board(board):
    rows = [row(f"R{i}", f"Unrelated role {i}") for i in range(20)]
    calls, sleeps = board({"Internship": {0: {"total": 21, "jobPostings": rows},
                                          20: {"total": 21, "jobPostings": [row("R99", TITLE)]}}})
    job, = collect()
    assert job.url.endswith("_R99")
    assert [c["offset"] for c in calls if c["searchText"] == "Internship"] == [0, 20]
    assert sleeps == [jobs.WORKDAY_PAGE_PAUSE[COMPANY]]


def test_capped_keyword_search_is_reported_as_partial(board):
    board({"Internship": {0: {"total": 544, "jobPostings": [row("R1", TITLE)]}}})
    with pytest.raises(jobs._PartialSourceError) as failure:
        collect()
    assert [job.url[-2:] for job in failure.value.jobs] == ["R1"]
    assert "plafonnée" in str(failure.value)


def test_other_workday_boards_keep_one_complete_scan(monkeypatch):
    calls = []
    def post(url, **kwargs):
        calls.append(kwargs["json"]["searchText"])
        return Response({"total": 0, "jobPostings": []})
    monkeypatch.setattr(jobs.requests, "post", post)
    jobs._workday_jobs("TD Securities", jobs.WORKDAY["TD Securities"])
    assert calls == [""]
