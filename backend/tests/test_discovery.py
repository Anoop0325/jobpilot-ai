import json
import socket

import httpx
import pytest
from alembic import command
from sqlalchemy import select, text
from test_candidates import create

from app import discovery, fetcher
from app.db import engine
from app.eligibility import Criteria
from app.fetcher import Fetcher, FetchError, check_url
from app.job_text import experience_range, greenhouse_salary, html_to_text
from app.models import Candidate, CandidatePreferences, ExcludedCompany, Job, JobSource, RemotePreference, SourceKind
from app.places import is_remote
from app.sources import detect_source

GH = "boards-api.greenhouse.io/v1/boards/acme/jobs"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    monkeypatch.setattr(fetcher, "PAGE_DELAY", 0)
    monkeypatch.setattr(discovery.scheduler, "add_job", lambda *a, **k: None)


def web(pages: dict, seen: list | None = None) -> Fetcher:
    """A fake internet: address without scheme -> text, JSON data, status code or response."""
    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("://")[1]
        if seen is not None:
            seen.append(url)
        page = pages.get(url, pages.get(url.split("?")[0], 404))
        if isinstance(page, httpx.Response):
            return page
        if isinstance(page, int):
            return httpx.Response(page)
        return httpx.Response(200, text=page if isinstance(page, str) else json.dumps(page))
    return Fetcher(httpx.MockTransport(handle))


def gh_job(id=1, title="Backend Engineer", location="Pune, India", content="<p>Build APIs</p>", **kw):
    return {"id": id, "title": title, "location": {"name": location}, "content": content.replace("<", "&lt;"),
            "absolute_url": f"https://acme.example/jobs/{id}", "company_name": "Acme", **kw}


def add_source(db, kind=SourceKind.GREENHOUSE, identifier="acme", name="Acme") -> int:
    source = JobSource(kind=kind, identifier=identifier, name=name)
    db.add(source)
    db.commit()
    return source.id


def sync(db, source_id, pages, **kw) -> JobSource:
    assert discovery.claim(db, source_id)
    discovery.run_sync(source_id, web(pages, **kw))
    db.expire_all()
    return db.get(JobSource, source_id)


def all_jobs(db) -> list[Job]:
    return list(db.scalars(select(Job).order_by(Job.id)))


# --- Sources ---

@pytest.mark.parametrize("url, expected", [
    ("https://boards.greenhouse.io/acme/jobs/12", (SourceKind.GREENHOUSE, "acme")),
    ("job-boards.eu.greenhouse.io/Acme", (SourceKind.GREENHOUSE, "acme")),
    ("https://boards.greenhouse.io/embed/job_board?for=acme", (SourceKind.GREENHOUSE, "acme")),
    ("https://jobs.lever.co/acme/abc-123/apply", (SourceKind.LEVER, "acme")),
    ("https://jobs.eu.lever.co/acme", (SourceKind.LEVER, "eu:acme")),
    ("https://acme.example/careers#open", (SourceKind.CAREER_PAGE, "https://acme.example/careers")),
])
def test_source_is_detected_from_address(url, expected):
    assert detect_source(url) == expected


@pytest.mark.parametrize("url", ["https://www.linkedin.com/jobs", "https://in.indeed.com/x", "https://www.naukri.com",
                                 "https://www.google.com/search?q=jobs", "ftp://acme.example", "nonsense",
                                 "https://boards.greenhouse.io/"])
def test_unsupported_addresses_are_refused(url):
    with pytest.raises(ValueError):
        detect_source(url)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "192.168.1.1"])
def test_private_addresses_are_blocked(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (address, 80))])
    with pytest.raises(FetchError):
        check_url("https://looks-public.example")


def test_redirects_are_checked_too(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [
        (2, 1, 6, "", ("10.0.0.1" if host == "internal.example" else "93.184.216.34", 80))])
    seen = []
    client = web({"acme.example/": httpx.Response(302, headers={"location": "http://internal.example/admin"})}, seen)
    with pytest.raises(FetchError, match="private"):
        client.get("https://acme.example/")
    assert seen == ["acme.example/"]


def test_greenhouse_feed(db):
    pay = '<div class="pay-range"><span>$120,000</span><span>—</span><span>$150,000 USD</span></div>'
    sid = add_source(db)
    source = sync(db, sid, {GH: {"jobs": [gh_job(content=f"<p>Needs 3-5 years of experience</p><ul><li>APIs</li></ul>{pay}",
                                                first_published="2026-11-06T10:32:55-05:00")]}})
    assert source.last_error is None and source.last_synced_at and source.syncing_since is None
    [job] = all_jobs(db)
    assert job.description.startswith("Needs 3-5 years of experience\n• APIs")
    assert (job.min_experience, job.max_experience) == (3, 5)
    assert (job.salary_min, job.salary_max, job.salary_currency) == (120000, 150000, "USD")
    assert job.posted_at.isoformat() == "2026-11-06T15:32:55+00:00" and job.is_remote is False


def test_lever_feed_reads_every_page(db):
    def posting(i):
        return {"id": f"id-{i}", "text": f"Engineer {i}", "hostedUrl": f"https://jobs.lever.co/acme/{i}",
                "descriptionPlain": "Intro", "lists": [{"text": "You need", "content": "<li>4+ years experience</li>"}],
                "categories": {"location": "multiple", "allLocations": ["Pune", "Mumbai"]}, "workplaceType": "hybrid",
                "createdAt": 1795675777902,
                "salaryRange": {"min": 10, "max": 20, "currency": "USD", "interval": "per-hour-wage"}}
    base = "api.lever.co/v0/postings/acme?mode=json&limit=25&skip="
    sid = add_source(db, SourceKind.LEVER)
    sync(db, sid, {f"{base}0": [posting(i) for i in range(25)], f"{base}25": [posting(25)]})
    found = all_jobs(db)
    assert len(found) == 26
    assert found[0].location == "Pune | Mumbai" and found[0].is_remote is False
    assert found[0].min_experience == 4 and found[0].salary_min is None and "You need\n• 4+" in found[0].description


def career_html(**extra):
    data = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Data Analyst", "description": "<p>SQL</p>",
            "hiringOrganization": {"@type": "Organization", "name": "Globex Ltd"}, "datePosted": "2026-12-01",
            "jobLocation": {"address": {"addressLocality": "Pune", "addressCountry": "IN"}},
            "baseSalary": {"currency": "INR", "value": {"minValue": 50000, "maxValue": 80000, "unitText": "MONTH"}}, **extra}
    return f'<html><script type="application/ld+json">{json.dumps({"@graph": [data]})}</script></html>'


def test_career_page_follows_job_links_and_reads_structured_data(db):
    sid = add_source(db, SourceKind.CAREER_PAGE, "https://globex.example/careers", "Globex")
    index = '<a href="/careers/analyst">A</a><a href="/careers/old">B</a><a href="https://other.example/jobs/1">C</a><a href="/about">D</a>'
    seen = []
    source = sync(db, sid, {"globex.example/careers": index, "globex.example/careers/analyst": career_html(),
                            "globex.example/careers/old": career_html(validThrough="2020-01-01")}, seen=seen)
    assert source.last_error is None
    [job] = all_jobs(db)
    assert (job.company, job.title, job.location) == ("Globex Ltd", "Data Analyst", "Pune, India")
    assert (job.salary_min, job.salary_max, job.salary_currency) == (600000, 960000, "INR")
    assert not any("other.example" in s or "about" in s for s in seen)


@pytest.mark.parametrize("robots", ["User-agent: *\nDisallow: /careers", 503, 403])
def test_robots_rules_are_respected(db, robots):
    sid = add_source(db, SourceKind.CAREER_PAGE, "https://globex.example/careers")
    seen = []
    source = sync(db, sid, {"globex.example/robots.txt": robots, "globex.example/careers": career_html()}, seen=seen)
    assert "does not allow" in source.last_error and seen == ["globex.example/robots.txt"]


# --- Sync ---

def test_sync_updates_closes_and_reopens(db):
    sid = add_source(db)
    sync(db, sid, {GH: {"jobs": [gh_job(1), gh_job(2, "Designer")]}})
    first = [j.id for j in all_jobs(db)]
    sync(db, sid, {GH: {"jobs": [gh_job(1, content="<p>New text, 7+ years experience</p>")]}})
    a, b = all_jobs(db)
    assert "New text" in a.description and a.min_experience == 7 and a.closed_at is None and b.closed_at
    sync(db, sid, {GH: {"jobs": [gh_job(1), gh_job(2, "Designer")]}})
    assert [j.id for j in all_jobs(db)] == first and all(j.closed_at is None for j in all_jobs(db))


@pytest.mark.parametrize("bad", [500, 429, 404, "not json", {"unexpected": 1}])
def test_failed_sync_keeps_jobs_and_other_sources_work(db, bad):
    one, two = add_source(db), add_source(db, identifier="other", name="Other")
    sync(db, one, {GH: {"jobs": [gh_job()]}})
    source = sync(db, one, {GH: bad})
    assert source.last_error and source.syncing_since is None
    assert all_jobs(db)[0].closed_at is None
    sync(db, two, {GH.replace("acme", "other"): {"jobs": [gh_job(9, "Chef")]}})
    assert len(all_jobs(db)) == 2


def test_only_one_sync_per_source(db):
    sid = add_source(db)
    assert discovery.claim(db, sid) and not discovery.claim(db, sid)


# --- Duplicates ---

def test_duplicates_across_sources_and_promotion(db):
    a, b = add_source(db), add_source(db, SourceKind.CAREER_PAGE, "https://acme.example/careers")
    sync(db, a, {GH: {"jobs": [gh_job(1, "Data Analyst", "Pune, Maharashtra")]}})
    page = {"acme.example/careers": career_html(hiringOrganization={"name": "ACME Pvt. Ltd."}, description="Other words")}
    sync(db, b, page)
    original, copy = all_jobs(db)
    assert copy.duplicate_of_id == original.id and original.duplicate_of_id is None
    sync(db, a, {GH: {"jobs": []}})
    original, copy = all_jobs(db)
    assert original.closed_at and copy.duplicate_of_id is None  # the remaining listing takes over


def test_same_title_openings_in_one_source_stay_separate_unless_identical(db):
    sid = add_source(db)
    sync(db, sid, {GH: {"jobs": [gh_job(1, content="Team A"), gh_job(2, content="Team B"), gh_job(3, content="Team A"),
                                 gh_job(4, content="Team A", location="Mumbai")]}})
    one, two, three, four = all_jobs(db)
    assert [j.duplicate_of_id for j in (one, two, three, four)] == [None, None, one.id, None]


def test_two_openings_are_not_both_hidden_by_one_listing_elsewhere(db):
    a, b = add_source(db), add_source(db, identifier="mirror")
    sync(db, a, {GH: {"jobs": [gh_job(1, content="Mirror")]}})
    sync(db, b, {GH.replace("acme", "mirror"): {"jobs": [gh_job(5, content="Team A"), gh_job(6, content="Team B")]}})
    assert [j.duplicate_of_id is None for j in all_jobs(db)] == [True, False, True]


# --- Text rules ---

@pytest.mark.parametrize("text, expected", [
    ("3-5 years of experience", (3, 5)), ("Minimum 4+ years' experience in Java", (4, None)),
    ("Experience: 2 to 4 yrs", (2, 4)), ("5+ years of software experience. 2+ years experience with Kafka", (5, None)),
    ("up to 2 years of experience", (0, 2)), ("We have over 25 years of experience", (None, None)),
    ("Our team has 10 years of experience", (None, None)), ("Founded 12 years ago", (None, None)),
    ("manage 3-6 agencies", (None, None)), ("Needs\n• 6+ years in marketing", (6, None)),
    ("• 2–4 years at a startup", (2, 4)), ("• 5 years warranty", (None, None)), ("", (None, None)),
])
def test_experience_rules(text, expected):
    assert experience_range(text) == expected


def test_html_and_ambiguous_pay():
    assert html_to_text("<h2>Hi&amp;</h2><script>x()</script><ul><li><p>One</p></li><li>Two</li></ul>") == "Hi&\n• One\n• Two"
    block = '<div class="pay-range">$1,000 - $2,000 USD</div>'
    assert greenhouse_salary(block + block) == (None, None, None)
    assert greenhouse_salary('<div class="pay-range">$30.50 - $40.00 USD</div>') == (None, None, None)


# --- Eligibility ---

def check(job: dict, excluded=(), total_experience=None, **preferences):
    candidate = Candidate(salary_currency="INR", total_experience=total_experience,
                          excluded_companies=[ExcludedCompany(name=n, normalized_name=n) for n in excluded],
                          preferences=CandidatePreferences(**{"preferred_titles": [], "preferred_locations": [],
                                                              "remote_preference": RemotePreference.ANY, **preferences}))
    job = {"company": "Acme", "title": "Engineer", "location": None, **job}
    job.setdefault("is_remote", is_remote(job["location"], job["title"]))
    fit = Criteria(candidate).check(Job(**job))
    return fit.mismatches, [u for u in fit.unknown if u != "Experience" or "min_experience" in job]


@pytest.mark.parametrize("wanted, title, ok", [
    ("Backend Engineer", "Senior Software Engineer, Back-End", True), ("Backend Developer", "Backend Engineer II", True),
    ("Senior Data Analyst", "Data Analyst", True), ("Software Engineer", "SDE 2", True),
    ("Backend Engineer", "Frontend Engineer", False), ("Data Analyst", "Data Engineer", False),
    ("C++ Developer", "C Developer", False), ("QA Engineer", "Test Engineer", True),
])
def test_title_rule(wanted, title, ok):
    assert check({"title": title}, preferred_titles=["Chef", wanted])[0] == ([] if ok else ["Job title"])


@pytest.mark.parametrize("wanted, location, result", [
    ("Pune, India", "Pune", "ok"), ("Bangalore", "Bengaluru-VTP, India", "ok"), ("Pune", "Mumbai | Pune", "ok"),
    ("Pune, India", "India", "ok"), ("India", "Hyderabad", "ok"), ("Pune", "Mumbai", "no"), ("India", "Austin, TX", "no"),
    ("Pune", "N/A", "unknown"), ("Pune", None, "unknown"), ("India", "Springfield", "unknown"),
    ("Pune", "Remote", "ok"), ("Pune", "Remote - India", "ok"), ("Pune", "Remote - US", "no"),
    ("London, UK", "London, United Kingdom", "ok"), ("Chicago", "Seattle, New York, Chicago", "ok"),
    ("India", "Seattle, New York, Remote in the US", "no"), ("India", "US-NYC", "no"), ("Pune, India", "Pune, IN", "ok"), ("India", "Gary, IN", "no"), ("Pune", "LOCATION", "unknown"),
    ("Pune", "Mumbai OR Pune", "ok"), ("India", "Mumbai, Pune", "ok"), ("India", "Remote in the US", "no"), ("Goa", "Remote", "ok"),
])
def test_location_rule(wanted, location, result):
    expected = {"ok": ([], []), "no": (["Location"], []), "unknown": ([], ["Location"])}[result]
    assert check({"location": location}, preferred_locations=[wanted]) == expected


def test_remote_experience_salary_and_exclusions():
    remote, onsite = {"location": "Remote"}, {"location": "Pune"}
    assert check(onsite, remote_preference=RemotePreference.REMOTE)[0] == ["Not remote"]
    assert check(remote, remote_preference=RemotePreference.ONSITE)[0] == ["Remote role"]
    assert check({"min_experience": 8}, total_experience=3)[0] == ["Experience"]
    assert check({"min_experience": 8}, total_experience=3, max_experience=9)[0] == []
    assert check({"min_experience": 0, "max_experience": 1}, min_experience=3)[0] == ["Experience"]
    pay = {"salary_min": 1, "salary_max": 900, "salary_currency": "INR"}
    assert check(pay, min_salary=1000)[0] == ["Salary"] and check(pay, min_salary=900)[0] == []
    assert check({**pay, "salary_currency": "USD"}, min_salary=1000) == ([], ["Salary"])
    assert check({"company": "ACME Pvt. Ltd."}, excluded=["Acme"])[0] == ["Excluded company"]


# --- API ---

def test_jobs_are_filtered_per_candidate(admin, db):
    a = create(admin, preferences={"preferred_titles": ["Backend Engineer"], "preferred_locations": ["Pune"]})["id"]
    b = create(admin, "ravi", excluded_companies=["Acme"])["id"]
    sid = add_source(db)
    sync(db, sid, {GH: {"jobs": [gh_job(1), gh_job(2), gh_job(3, "Chef"), gh_job(4, location="London")]}})

    def titles(**params):
        page = admin.get("/api/jobs", params=params).json()
        assert page["total"] >= len(page["items"])
        return sorted((j["title"], j["location"]) for j in page["items"])

    assert len(titles()) == 3  # the identical second listing is hidden
    assert titles(candidate_id=a) == [("Backend Engineer", "Pune, India")]
    assert titles(candidate_id=b) == []
    everything = admin.get("/api/jobs", params={"candidate_id": a, "show_all": True}).json()
    assert {j["title"]: j["mismatches"] for j in everything["items"] if j["title"] == "Chef"} == {"Chef": ["Job title"]}
    assert titles(q="chef pune") == [("Chef", "Pune, India")] and titles(q="100%") == []
    assert len(titles(limit=2)) == 2 and len(titles(limit=2, offset=2)) == 1

    detail = admin.get(f"/api/jobs/{all_jobs(db)[0].id}").json()
    assert detail["description"] == "Build APIs" and detail["other_listings"] == ["https://acme.example/jobs/2"]
    assert admin.get("/api/jobs", params={"candidate_id": 9999}).status_code == 404


def test_source_management(admin, db):
    added = admin.post("/api/sources", json={"url": "https://boards.greenhouse.io/acme"})
    assert added.status_code == 201 and added.json()["name"] == "Acme" and added.json()["syncing_since"]
    sid = added.json()["id"]
    assert admin.post("/api/sources", json={"url": "https://job-boards.greenhouse.io/ACME/jobs/1"}).status_code == 409
    assert "does not permit" in admin.post("/api/sources", json={"url": "https://linkedin.com/jobs"}).json()["detail"]
    assert admin.delete(f"/api/sources/{sid}").status_code == 409  # still syncing
    discovery.run_sync(sid, web({GH: {"jobs": [gh_job()]}}))
    assert admin.get("/api/sources").json()[0]["open_jobs"] == 1
    assert admin.post("/api/sources/sync").json() == {"started": 1}
    discovery.run_sync(sid, web({GH: {"jobs": [gh_job()]}}))
    assert admin.patch(f"/api/sources/{sid}", json={"enabled": False}).json()["enabled"] is False
    assert admin.post("/api/sources/sync").json() == {"started": 0}

    cid, job_id = create(admin)["id"], all_jobs(db)[0].id
    db.execute(text("INSERT INTO cover_letters (candidate_id, job_id, body, created_at) "
                    f"VALUES ({cid}, {job_id}, 'x', '2026-01-01 00:00:00')"))
    db.commit()
    assert admin.delete(f"/api/sources/{sid}").status_code == 409
    admin.delete(f"/api/candidates/{cid}")
    assert admin.delete(f"/api/sources/{sid}").status_code == 204 and all_jobs(db) == []


def test_upgrade_keeps_existing_data(admin, alembic_config):
    cid = create(admin)["id"]
    command.downgrade(alembic_config, "0001")
    try:
        with engine.begin() as c:
            c.execute(text("INSERT INTO job_sources (id, kind, name, identifier, enabled) VALUES (1, 'LEVER', 'A', 'a', true)"))
            c.execute(text("INSERT INTO jobs (id, source_id, external_id, company, title, description, description_hash, "
                           "dedupe_key, source_url, discovered_at) VALUES (1, 1, 'x', 'A', 'T', 'd', 'h', 'k', 'u', '2026-01-01')"))
            c.execute(text("INSERT INTO cover_letters (id, candidate_id, job_id, body, created_at) "
                           f"VALUES (1, {cid}, 1, 'b', '2026-01-01')"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.begin() as c:
        assert c.execute(text("SELECT count(*) FROM cover_letters")).scalar() == 1
        assert c.execute(text("SELECT title FROM jobs")).scalar() == "T"
        if engine.dialect.name == "sqlite":
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
