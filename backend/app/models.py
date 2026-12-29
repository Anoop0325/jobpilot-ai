import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, Enum, ForeignKey, ForeignKeyConstraint, Index, MetaData,
    String, Text, TypeDecorator, UniqueConstraint, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC on every backend (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc) if value else value

    def process_result_value(self, value, dialect):
        if not value:
            return value
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s",
        "pk": "pk_%(table_name)s",
    })
    type_annotation_map = {datetime: UTCDateTime, list: JSON, dict: JSON}


class Role(str, enum.Enum):
    ADMIN = "ADMIN"
    VIEWER = "VIEWER"


class RemotePreference(str, enum.Enum):
    ANY = "ANY"
    REMOTE = "REMOTE"
    HYBRID = "HYBRID"
    ONSITE = "ONSITE"


class SourceKind(str, enum.Enum):
    GREENHOUSE = "GREENHOUSE"
    LEVER = "LEVER"
    CAREER_PAGE = "CAREER_PAGE"
    SEARCH = "SEARCH"
    API = "API"


class Recommendation(str, enum.Enum):
    APPLY = "APPLY"
    REVIEW = "REVIEW"
    SKIP = "SKIP"


class ApplicationStatus(str, enum.Enum):
    DISCOVERED = "DISCOVERED"
    MATCHED = "MATCHED"
    RESUME_READY = "RESUME_READY"
    APPLICATION_READY = "APPLICATION_READY"
    SUBMITTED = "SUBMITTED"
    MANUAL_ACTION_REQUIRED = "MANUAL_ACTION_REQUIRED"
    INTERVIEW = "INTERVIEW"
    REJECTED = "REJECTED"
    OFFER = "OFFER"
    WITHDRAWN = "WITHDRAWN"
    FAILED = "FAILED"


class TaskState(str, enum.Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


def enum_col(cls: type[enum.Enum], name: str) -> Enum:
    return Enum(cls, name=name, native_enum=False, create_constraint=True, length=32)


def candidate_fk(**kw) -> Mapped[int]:
    return mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), **kw)


def owned_fk(column: str, table: str) -> ForeignKeyConstraint:
    """FK that also pins candidate_id, so a row can never reference another candidate's data."""
    return ForeignKeyConstraint([column, "candidate_id"], [f"{table}.id", f"{table}.candidate_id"])


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(enum_col(Role, "role"))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)
    user: Mapped[User] = relationship()


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint("NOT automation_enabled OR (is_active AND consent_at IS NOT NULL)",
                        name="automation_needs_consent"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    current_designation: Mapped[str | None] = mapped_column(String(200))
    current_company: Mapped[str | None] = mapped_column(String(200))
    total_experience: Mapped[float | None]
    previous_companies: Mapped[list] = mapped_column(default=list)
    technical_skills: Mapped[list] = mapped_column(default=list)
    education: Mapped[list] = mapped_column(default=list)
    certifications: Mapped[list] = mapped_column(default=list)
    salary_currency: Mapped[str] = mapped_column(String(3), default="INR")
    current_salary: Mapped[int | None]
    expected_salary: Mapped[int | None]
    notice_period_days: Mapped[int | None]
    portfolio_url: Mapped[str | None] = mapped_column(String(500))
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    github_url: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(default=True)
    automation_enabled: Mapped[bool] = mapped_column(default=False)
    consent_at: Mapped[datetime | None]
    consent_note: Mapped[str | None] = mapped_column(String(500))
    consent_recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Bumped when a field that affects matching changes; part of the match cache key.
    profile_version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    preferences: Mapped["CandidatePreferences"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="joined", innerjoin=True)
    excluded_companies: Mapped[list["ExcludedCompany"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="ExcludedCompany.name")


class CandidatePreferences(Base):
    __tablename__ = "candidate_preferences"
    __table_args__ = (
        CheckConstraint("min_match_score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("daily_application_limit >= 0", name="limit_positive"),
    )
    candidate_id: Mapped[int] = candidate_fk(primary_key=True)
    preferred_titles: Mapped[list] = mapped_column(default=list)
    preferred_locations: Mapped[list] = mapped_column(default=list)
    remote_preference: Mapped[RemotePreference] = mapped_column(
        enum_col(RemotePreference, "remote_preference"), default=RemotePreference.ANY)
    min_experience: Mapped[float | None]
    max_experience: Mapped[float | None]
    min_salary: Mapped[int | None]
    min_match_score: Mapped[int] = mapped_column(default=70)
    daily_application_limit: Mapped[int] = mapped_column(default=10)


class ExcludedCompany(Base):
    __tablename__ = "excluded_companies"
    __table_args__ = (UniqueConstraint("candidate_id", "normalized_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    name: Mapped[str] = mapped_column(String(200))
    normalized_name: Mapped[str] = mapped_column(String(200))


class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("id", "candidate_id"),
        UniqueConstraint("candidate_id", "sha256"),
        Index("uq_resumes_default", "candidate_id", unique=True,
              sqlite_where=text("is_default"), postgresql_where=text("is_default")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    is_default: Mapped[bool] = mapped_column(default=False)
    parsed_text: Mapped[str | None] = mapped_column(Text)
    structured_profile: Mapped[dict | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("kind", "identifier"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[SourceKind] = mapped_column(enum_col(SourceKind, "kind"))
    name: Mapped[str] = mapped_column(String(200))
    identifier: Mapped[str] = mapped_column(String(500))
    enabled: Mapped[bool] = mapped_column(default=True)
    last_synced_at: Mapped[datetime | None]
    last_attempt_at: Mapped[datetime | None]
    syncing_since: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("source_id", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("job_sources.id"))
    external_id: Mapped[str] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(300))
    location: Mapped[str | None] = mapped_column(Text)  # several are joined with " | "
    is_remote: Mapped[bool | None]
    min_experience: Mapped[float | None]
    max_experience: Mapped[float | None]
    salary_min: Mapped[int | None]
    salary_max: Mapped[int | None]
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    description: Mapped[str] = mapped_column(Text)
    description_hash: Mapped[str] = mapped_column(String(64))
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)
    source_url: Mapped[str] = mapped_column(String(1000))
    discovered_at: Mapped[datetime] = mapped_column(default=utcnow)
    posted_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    # Set when this is another listing of a job already known. Points to the listing to use.
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)


class CandidateJobMatch(Base):
    __tablename__ = "candidate_job_matches"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_id"),
        CheckConstraint("match_score BETWEEN 0 AND 100", name="score_range"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    profile_version: Mapped[int]
    description_hash: Mapped[str] = mapped_column(String(64))
    match_score: Mapped[int]
    matched_skills: Mapped[list] = mapped_column(default=list)
    missing_skills: Mapped[list] = mapped_column(default=list)
    experience_match: Mapped[bool | None]
    location_match: Mapped[bool | None]
    salary_match: Mapped[bool | None]
    recommendation: Mapped[Recommendation] = mapped_column(enum_col(Recommendation, "recommendation"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CustomizedResume(Base):
    __tablename__ = "customized_resumes"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_id"),
        UniqueConstraint("id", "candidate_id"),
        owned_fk("base_resume_id", "resumes"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    base_resume_id: Mapped[int]
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    content: Mapped[dict]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CoverLetter(Base):
    __tablename__ = "cover_letters"
    __table_args__ = (UniqueConstraint("candidate_id", "job_id"), UniqueConstraint("id", "candidate_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_id"),
        Index("ix_applications_candidate_id_status", "candidate_id", "status"),
        owned_fk("resume_id", "resumes"),
        owned_fk("customized_resume_id", "customized_resumes"),
        owned_fk("cover_letter_id", "cover_letters"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        enum_col(ApplicationStatus, "status"), default=ApplicationStatus.DISCOVERED)
    resume_id: Mapped[int | None]
    customized_resume_id: Mapped[int | None]
    cover_letter_id: Mapped[int | None]
    source_url: Mapped[str] = mapped_column(String(1000))
    applied_at: Mapped[datetime | None]
    submission_confirmation: Mapped[str | None] = mapped_column(Text)
    error_log: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class AutomationTask(Base):
    __tablename__ = "automation_tasks"
    __table_args__ = (
        UniqueConstraint("id", "candidate_id"),
        Index("ix_automation_tasks_candidate_id_state", "candidate_id", "state"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    kind: Mapped[str] = mapped_column(String(50))
    state: Mapped[TaskState] = mapped_column(enum_col(TaskState, "state"), default=TaskState.QUEUED)
    progress: Mapped[dict] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class AutomationLog(Base):
    __tablename__ = "automation_logs"
    __table_args__ = (
        Index("ix_automation_logs_candidate_id_created_at", "candidate_id", "created_at"),
        owned_fk("task_id", "automation_tasks"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = candidate_fk()
    task_id: Mapped[int | None] = mapped_column(index=True)
    level: Mapped[str] = mapped_column(String(10), default="INFO")
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
