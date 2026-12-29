"""Rule-based check of a job against one candidate's preferences. Runs before any AI matching.

Missing information never rules a job out; it is reported as unknown.
"""
import re
from dataclasses import dataclass, field

from .models import Candidate, Job, RemotePreference
from .places import country, place_matches, split_location

_PHRASES = [(re.compile(p, re.I), r) for p, r in [
    (r"\bfront[\s-]?end\b", "frontend"), (r"\bback[\s-]?end\b", "backend"), (r"\bfull[\s-]?stack\b", "fullstack"),
    (r"\bquality (assurance|analyst)\b", "qa"), (r"\bdev[\s-]?ops\b", "devops"), (r"\bsde\b", "software engineer"),
    (r"\bmachine learning\b", "ml"), (r"\bhuman resources?\b", "hr"), (r"\btest(ing|er)?\b", "qa")]]
_SAME = {"developer": "engineer", "programmer": "engineer", "engineering": "engineer", "engineers": "engineer",
         "developers": "engineer", "analysts": "analyst", "managers": "manager"}
_IGNORED = set("senior sr junior jr lead staff principal associate entry level mid i ii iii iv v 1 2 3 4 5 of and the a "
               "an for in to at".split())


def title_words(title: str) -> set[str]:
    for pattern, replacement in _PHRASES:
        title = pattern.sub(replacement, title)
    words = re.findall(r"[^\W_]+[+#]*", title.lower())
    return {_SAME.get(w, w) for w in words if w not in _IGNORED}


_SUFFIX = re.compile(r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|corp|corporation|gmbh|plc|co|company)\b")


def company_key(name: str) -> str:
    key = re.sub(r"[\W_]+", " ", name.casefold()).strip()
    return _SUFFIX.sub("", key).strip() or key


@dataclass
class Fit:
    mismatches: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return not self.mismatches


class Criteria:
    """One candidate's preferences, prepared once and applied to many jobs."""

    def __init__(self, candidate: Candidate):
        p = candidate.preferences
        self.titles = [w for t in p.preferred_titles if (w := title_words(t))]
        self.places = [place for loc in p.preferred_locations for place in split_location(loc)]
        self.remote = p.remote_preference
        self.min_experience = p.min_experience
        self.max_experience = p.max_experience if p.max_experience is not None else candidate.total_experience
        self.min_salary, self.currency = p.min_salary, candidate.salary_currency
        self.excluded = {company_key(c.name) for c in candidate.excluded_companies}

    def check(self, job: Job) -> Fit:
        fit = Fit()
        if company_key(job.company) in self.excluded:
            fit.mismatches.append("Excluded company")
        if self.titles:
            words = title_words(job.title)
            if not any(title <= words for title in self.titles):
                fit.mismatches.append("Job title")
        self._location(job, fit)
        self._experience(job, fit)
        self._salary(job, fit)
        return fit

    def _location(self, job: Job, fit: Fit) -> None:
        if self.remote is RemotePreference.REMOTE and job.is_remote is False:
            fit.mismatches.append("Not remote")
            return
        if self.remote in (RemotePreference.ONSITE, RemotePreference.HYBRID) and job.is_remote:
            fit.mismatches.append("Remote role")
            return
        offered = split_location(job.location or "")
        if not self.places or (job.is_remote and not offered):
            if self.remote is RemotePreference.REMOTE and job.is_remote is None:
                fit.unknown.append("Remote")
            return
        if not offered:
            fit.unknown.append("Location")
            return
        results = [place_matches(w, o) for w in self.places for o in offered]
        if job.is_remote:  # a remote role is limited by country, not by city
            results += [place_matches(w, o) for w in self._countries() for o in offered]
        if True not in results:
            (fit.unknown if None in results else fit.mismatches).append("Location")

    def _countries(self) -> list[list[str]]:
        return [[c] for c in {country(p) for p in self.places} if c]

    def _experience(self, job: Job, fit: Fit) -> None:
        if job.min_experience is None and job.max_experience is None:
            fit.unknown.append("Experience")
        elif ((self.max_experience is not None and (job.min_experience or 0) > self.max_experience)
              or (self.min_experience is not None and job.max_experience is not None
                  and job.max_experience < self.min_experience)):
            fit.mismatches.append("Experience")

    def _salary(self, job: Job, fit: Fit) -> None:
        if self.min_salary is None:
            return
        offer = job.salary_max or job.salary_min
        if offer is None or job.salary_currency != self.currency:
            fit.unknown.append("Salary")
        elif offer < self.min_salary:
            fit.mismatches.append("Salary")
