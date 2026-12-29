from collections.abc import Iterable
from datetime import datetime
from enum import Enum
from typing import Annotated

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, HttpUrl, StringConstraints,
    TypeAdapter, model_validator,
)

from .models import RemotePreference, Role, SourceKind

_http_url = TypeAdapter(HttpUrl)


def _blank_to_none(v):
    return None if isinstance(v, str) and not v.strip() else v


def _check_url(v: str | None) -> str | None:
    return str(_http_url.validate_python(v)) if v else None


def unique(items: Iterable[str]) -> list[str]:
    """Removes case-insensitive duplicates, keeping the first spelling and position."""
    seen: dict[str, str] = {}
    for item in items:
        seen.setdefault(item.casefold(), item)
    return list(seen.values())


def Text(max_length: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]


def OptText(max_length: int):
    return Annotated[Text(max_length) | None, BeforeValidator(_blank_to_none)]


Url = Annotated[OptText(500), AfterValidator(_check_url)]
Items = Annotated[list[Text(300)], Field(max_length=200), AfterValidator(unique)]
Companies = Annotated[list[Text(200)], Field(max_length=500), AfterValidator(unique)]
Years = Annotated[float, Field(ge=0, le=70)]
Money = Annotated[int, Field(ge=0, le=2_000_000_000)]
Email = Annotated[EmailStr, AfterValidator(str.lower)]


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=256)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: Role


class PreferencesBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    preferred_titles: Items = []
    preferred_locations: Items = []
    remote_preference: RemotePreference = RemotePreference.ANY
    min_experience: Years | None = None
    max_experience: Years | None = None
    min_salary: Money | None = None
    min_match_score: Annotated[int, Field(ge=0, le=100)] = 70
    daily_application_limit: Annotated[int, Field(ge=0, le=200)] = 10


class PreferencesIn(PreferencesBase):
    @model_validator(mode="after")
    def _range(self):
        if None not in (self.min_experience, self.max_experience) and self.min_experience > self.max_experience:
            raise ValueError("Minimum experience cannot exceed maximum experience")
        return self


class CandidateBase(BaseModel):
    full_name: Text(200)
    email: Email
    phone: OptText(40) = None
    current_designation: OptText(200) = None
    current_company: OptText(200) = None
    total_experience: Years | None = None
    previous_companies: Items = []
    technical_skills: Items = []
    education: Items = []
    certifications: Items = []
    salary_currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "INR"
    current_salary: Money | None = None
    expected_salary: Money | None = None
    notice_period_days: Annotated[int, Field(ge=0, le=365)] | None = None
    portfolio_url: Url = None
    linkedin_url: Url = None
    github_url: Url = None


class CandidateIn(CandidateBase):
    preferences: PreferencesIn = PreferencesIn()
    excluded_companies: Companies = []


class CandidateSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: str
    current_designation: str | None
    total_experience: float | None
    is_active: bool
    automation_enabled: bool
    consent_at: datetime | None


class CandidateOut(CandidateBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    is_active: bool
    automation_enabled: bool
    consent_at: datetime | None
    consent_note: str | None
    profile_version: int
    created_at: datetime
    updated_at: datetime
    preferences: PreferencesBase
    excluded_companies: Annotated[
        list[str], BeforeValidator(lambda rows: [getattr(r, "name", r) for r in rows])]


class ExtractedProfile(BaseModel):
    """What was found in a resume. Suggestions only: nothing is written to the candidate until it is reviewed."""
    email: str | None = None
    phone: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    current_designation: str | None = None
    current_company: str | None = None
    total_experience: float | None = None
    previous_companies: list[str] = []
    technical_skills: list[str] = []
    education: list[str] = []
    certifications: list[str] = []


class ResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    original_filename: str
    size_bytes: int
    is_default: bool
    created_at: datetime
    structured_profile: ExtractedProfile | None


class ConsentIn(BaseModel):
    note: Text(500)


class BulkAction(str, Enum):
    ACTIVATE = "ACTIVATE"
    DEACTIVATE = "DEACTIVATE"
    ENABLE_AUTOMATION = "ENABLE_AUTOMATION"
    DISABLE_AUTOMATION = "DISABLE_AUTOMATION"


class BulkIn(BaseModel):
    candidate_ids: Annotated[list[int], Field(min_length=1, max_length=500)]
    action: BulkAction


class BulkSkip(BaseModel):
    candidate_id: int
    reason: str


class BulkOut(BaseModel):
    updated: list[int]
    skipped: list[BulkSkip]


class SourceIn(BaseModel):
    url: Text(500)
    name: OptText(200) = None


class SourcePatch(BaseModel):
    enabled: bool


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: SourceKind
    name: str
    identifier: str
    enabled: bool
    last_synced_at: datetime | None
    syncing_since: datetime | None
    last_error: str | None
    open_jobs: int = 0


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    company: str
    title: str
    location: str | None
    is_remote: bool | None
    min_experience: float | None
    max_experience: float | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    source_url: str
    posted_at: datetime | None
    discovered_at: datetime
    # Only when jobs are checked against a candidate.
    mismatches: list[str] | None = None
    unknown: list[str] | None = None


class JobPage(BaseModel):
    total: int
    items: list[JobSummary]


class JobOut(JobSummary):
    description: str
    closed_at: datetime | None
    duplicate_of_id: int | None
    other_listings: list[str] = []
