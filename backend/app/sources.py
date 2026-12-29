"""Job source adapters. Each reads a public feed or page and yields listings in one shape."""
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit

from .fetcher import Fetcher, FetchError
from .job_text import greenhouse_salary, html_to_text
from .models import SourceKind
from .places import ISO_COUNTRIES, is_remote

MAX_JOB_PAGES = 30
LEVER_PAGE = 25  # large pages time out on boards with long descriptions


@dataclass
class Listing:
    external_id: str
    title: str
    url: str
    description: str
    company: str | None = None
    location: str | None = None
    is_remote: bool | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str | None = None
    posted_at: datetime | None = None


@dataclass
class Result:
    listings: list[Listing]
    complete: bool = True  # False when some jobs may be missing, so absent ones must not be closed


# Sites whose terms prohibit automated collection.
BLOCKED = ("linkedin.", "indeed.", "naukri.", "glassdoor.", "monster.", "foundit.", "ziprecruiter.", "google.")


def detect_source(url: str) -> tuple[SourceKind, str]:
    """Works out the source type and identifier from an address a person pasted."""
    url = url.strip()
    parts = urlsplit(url if "://" in url else f"https://{url}")
    host = (parts.hostname or "").lower()
    first = parts.path.strip("/").split("/")[0]
    if parts.scheme not in ("http", "https") or "." not in host:
        raise ValueError("Enter a full web address, such as https://jobs.lever.co/company")
    if host.endswith(".greenhouse.io") or host == "greenhouse.io":
        token = parse_qs(parts.query).get("for", [""])[0] or (first if first not in ("embed", "v1") else "")
        if re.fullmatch(r"[\w-]+", token):
            return SourceKind.GREENHOUSE, token.lower()
        raise ValueError("Could not find the company in this Greenhouse address")
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        if re.fullmatch(r"[\w.-]+", first):
            return SourceKind.LEVER, ("eu:" if ".eu." in host else "") + first
        raise ValueError("Could not find the company in this Lever address")
    if any(label in f"{host}." and (host.startswith(label) or f".{label}" in host) for label in BLOCKED):
        raise ValueError("This site does not permit automated job collection. "
                         "Add the company’s own careers page instead.")
    return SourceKind.CAREER_PAGE, urldefrag(parts.geturl())[0][:500]


def _date(value) -> datetime | None:
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, timezone.utc)
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _json(body: bytes):
    try:
        return json.loads(body)
    except ValueError:
        raise FetchError("The job feed could not be read")


def _join(places) -> str | None:
    return " | ".join(dict.fromkeys(p.strip() for p in places if isinstance(p, str) and p.strip())) or None


def fetch_greenhouse(token: str, fetcher: Fetcher) -> Result:
    data = _json(fetcher.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"))
    listings = []
    for job in data["jobs"]:
        html = unescape(job.get("content") or "")
        location = _join([(job.get("location") or {}).get("name")])
        low, high, currency = greenhouse_salary(html)
        listings.append(Listing(
            external_id=str(job["id"]), title=job["title"].strip(), url=job["absolute_url"],
            description=html_to_text(html), company=job.get("company_name"), location=location,
            is_remote=is_remote(location, job["title"]), salary_min=low, salary_max=high, salary_currency=currency,
            posted_at=_date(job.get("first_published"))))
    return Result(listings)


def fetch_lever(identifier: str, fetcher: Fetcher) -> Result:
    region, _, site = identifier.rpartition(":")
    base = f"https://api.{'eu.' if region == 'eu' else ''}lever.co/v0/postings/{site}?mode=json&limit={LEVER_PAGE}"
    jobs, page = [], None
    while page is None or len(page) == LEVER_PAGE:
        page = _json(fetcher.get(f"{base}&skip={len(jobs)}"))
        jobs += page
    listings = []
    for job in jobs:
        categories = job.get("categories") or {}
        location = _join(categories.get("allLocations") or [categories.get("location")])
        workplace = job.get("workplaceType")
        text = [job.get("descriptionPlain") or html_to_text(job.get("description") or "")]
        text += [f"{part.get('text', '')}\n{html_to_text(part.get('content') or '')}" for part in job.get("lists") or []]
        text.append(job.get("additionalPlain") or "")
        salary = job.get("salaryRange") or {}
        yearly = salary.get("interval") == "per-year-salary"
        listings.append(Listing(
            external_id=job["id"], title=job["text"].strip(), url=job["hostedUrl"],
            description="\n".join(t.strip() for t in text if t.strip()), location=location,
            is_remote=workplace == "remote" if workplace in ("remote", "onsite", "hybrid")
            else is_remote(location, job["text"]),
            salary_min=_int(salary.get("min")) if yearly else None,
            salary_max=_int(salary.get("max")) if yearly else None,
            salary_currency=salary.get("currency") if yearly else None, posted_at=_date(job.get("createdAt"))))
    return Result(listings)


# --- Career pages: only the schema.org JobPosting data that sites publish for search engines ---

class _Page(HTMLParser):
    def __init__(self, base: str):
        super().__init__()
        self.base, self.links, self.blocks, self._in_data = base, [], [], False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and (attributes.get("type") or "").lower() == "application/ld+json":
            self._in_data = True
            self.blocks.append("")
        elif tag == "a" and attributes.get("href"):
            try:
                self.links.append(urldefrag(urljoin(self.base, attributes["href"].strip()))[0])
            except ValueError:
                pass

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_data = False

    def handle_data(self, data):
        if self._in_data:
            self.blocks[-1] += data


def _walk(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        kinds = node.get("@type")
        if "JobPosting" in (kinds if isinstance(kinds, list) else [kinds]):
            yield node
        else:
            for value in node.values():
                yield from _walk(value)


def _as_list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _name(value) -> str | None:
    value = value.get("name") if isinstance(value, dict) else value
    return value if isinstance(value, str) else None


def _int(value) -> int | None:
    try:
        number = int(float(str(value).replace(",", "")))
        return number if 0 < number <= 2_000_000_000 else None
    except ValueError:
        return None


def _posting(data: dict, page_url: str) -> Listing | None:
    title, description = data.get("title"), data.get("description")
    expires = _date(data.get("validThrough")) if data.get("validThrough") else None
    if not isinstance(title, str) or not isinstance(description, str) or (expires and expires < datetime.now(timezone.utc)):
        return None
    places = []
    for place in _as_list(data.get("jobLocation")):
        address = place.get("address") if isinstance(place, dict) else None
        if isinstance(address, dict):
            nation = _name(address.get("addressCountry"))
            fields = [address.get("addressLocality"), address.get("addressRegion"), ISO_COUNTRIES.get(nation, nation)]
            places.append(", ".join(f for f in fields if isinstance(f, str) and f))
        elif isinstance(address, str):
            places.append(address)
    remote = "TELECOMMUTE" in _as_list(data.get("jobLocationType"))
    if remote and not places:
        places = [_name(a) for a in _as_list(data.get("applicantLocationRequirements"))]
    location = _join(places)
    salary = data.get("baseSalary") if isinstance(data.get("baseSalary"), dict) else {}
    value = salary.get("value") if isinstance(salary.get("value"), dict) else {}
    months = {"YEAR": 1, "MONTH": 12}.get(str(value.get("unitText") or salary.get("unitText")).upper())
    low, high = (_int(value.get(k) or value.get("value")) for k in ("minValue", "maxValue"))
    currency = salary.get("currency")
    paid = bool(months and re.fullmatch(r"[A-Z]{3}", str(currency)))
    identifier = data.get("identifier")
    identifier = identifier.get("value") if isinstance(identifier, dict) else identifier
    url = data.get("url") if isinstance(data.get("url"), str) else page_url
    url = urljoin(page_url, url)
    url = url if urlsplit(url).scheme in ("http", "https") else page_url
    return Listing(
        external_id=str(identifier or url)[:200], title=unescape(title).strip()[:300], url=url,
        description=html_to_text(unescape(description) if "&lt;" in description else description),
        company=_name(data.get("hiringOrganization")), location=location,
        is_remote=True if remote else is_remote(location, title),
        salary_min=low * months if paid and low else None, salary_max=high * months if paid and high else None,
        salary_currency=currency if paid and (low or high) else None, posted_at=_date(data.get("datePosted")))


_JOB_LINK = re.compile(r"/(jobs?|careers?|positions?|openings?|vacanc(y|ies)|opportunit(y|ies)|roles?)/[^/?]+", re.I)


def fetch_career_page(url: str, fetcher: Fetcher) -> Result:
    def read(address: str) -> tuple[_Page, list[Listing]]:
        html, final = fetcher.get_page(address)
        page = _Page(final)
        page.feed(html)
        found = []
        for block in page.blocks:
            try:
                found += [p for d in _walk(json.loads(block, strict=False)) if (p := _posting(d, final))]
            except ValueError:
                continue
        return page, found

    page, listings = read(url)
    complete = True
    if not listings:
        host = urlsplit(page.base).netloc
        links = [link for link in dict.fromkeys(page.links)
                 if urlsplit(link).netloc == host and _JOB_LINK.search(urlsplit(link).path) and link != page.base]
        complete = len(links) <= MAX_JOB_PAGES
        for link in links[:MAX_JOB_PAGES]:
            try:
                listings += read(link)[1]
            except FetchError:
                complete = False
    if not listings:
        raise FetchError("No job listings could be read from this page. If the company uses Greenhouse or Lever, "
                         "add that address instead.")
    return Result(list({item.external_id: item for item in listings}.values()), complete)


ADAPTERS: dict[SourceKind, Callable[[str, Fetcher], Result]] = {
    SourceKind.GREENHOUSE: fetch_greenhouse,
    SourceKind.LEVER: fetch_lever,
    SourceKind.CAREER_PAGE: fetch_career_page,
}
