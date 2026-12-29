"""Keeps stored jobs in step with their sources and links duplicate listings."""
import hashlib
import logging
import re
from datetime import timedelta
from threading import Lock

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session, defer

from .config import settings
from .db import SessionLocal
from .eligibility import company_key
from .fetcher import Fetcher, FetchError
from .job_text import experience_range
from .models import Job, JobSource, utcnow
from .places import split_location
from .sources import ADAPTERS, Listing, Result

log = logging.getLogger(__name__)
STALE_SYNC = timedelta(minutes=30)
_write_lock = Lock()  # one writer at a time keeps duplicate links consistent and suits SQLite


def _hash(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def dedupe_key(company: str, title: str, location: str | None) -> str:
    places = sorted({p[0] for p in split_location(location or "")})
    title = " ".join(re.findall(r"[^\W_]+[+#]*", title.casefold()))
    return _hash(company_key(company), title, "|".join(places))


def _values(source: JobSource, item: Listing) -> dict:
    company = (item.company or source.name).strip()[:200]
    low, high = experience_range(item.description)
    return {
        "company": company, "title": item.title[:300],
        # Placeholders such as "N/A" are stored as no location.
        "location": item.location if item.is_remote or split_location(item.location or "") else None, "is_remote": item.is_remote,
        "min_experience": low, "max_experience": high, "salary_min": item.salary_min, "salary_max": item.salary_max,
        "salary_currency": item.salary_currency, "description_hash": _hash(item.description),
        "dedupe_key": dedupe_key(company, item.title, item.location), "source_url": item.url[:1000],
        "posted_at": item.posted_at, "closed_at": None,
    }


def _chunks(items, size=500):
    items = list(items)
    return (items[i:i + size] for i in range(0, len(items), size))


def link_duplicates(db: Session, keys: set[str]) -> None:
    """Within each group the oldest open listing is the one to use.

    Two listings from one source are duplicates only if their text is identical, since a company can have
    several openings with the same title. Across sources the same company, title and place is enough.
    """
    db.flush()
    groups: dict[str, list[Job]] = {}
    for chunk in _chunks(keys):
        query = (select(Job).options(defer(Job.description)).order_by(Job.id)
                 .where(Job.dedupe_key.in_(chunk), Job.closed_at.is_(None)))
        for job in db.scalars(query):
            groups.setdefault(job.dedupe_key, []).append(job)
    for group in groups.values():
        originals: list[tuple[Job, dict[int, str]]] = []  # each with the listing already matched per source
        for job in group:
            for original, matched in originals:
                if matched.setdefault(job.source_id, job.description_hash) == job.description_hash:
                    job.duplicate_of_id = original.id
                    break
            else:
                job.duplicate_of_id = None
                originals.append((job, {job.source_id: job.description_hash}))


def store(db: Session, source: JobSource, result: Result) -> None:
    existing = {j.external_id: j for j in db.scalars(
        select(Job).options(defer(Job.description)).where(Job.source_id == source.id))}
    touched: set[str] = set()
    seen: set[str] = set()
    for item in result.listings:
        if item.external_id in seen or not item.url.startswith(("https://", "http://")):
            continue
        seen.add(item.external_id)
        values = _values(source, item)
        job = existing.get(item.external_id)
        if not job:
            db.add(Job(source_id=source.id, external_id=item.external_id, description=item.description, **values))
            touched.add(values["dedupe_key"])
            continue
        changed = {k: v for k, v in values.items() if getattr(job, k) != v}
        if changed:
            touched |= {job.dedupe_key, values["dedupe_key"]}
            if "description_hash" in changed:
                job.description = item.description
            for key, value in changed.items():
                setattr(job, key, value)
    if result.complete:
        now = utcnow()
        for external_id, job in existing.items():
            if external_id not in seen and job.closed_at is None:
                job.closed_at = now
                touched.add(job.dedupe_key)
    link_duplicates(db, touched)


def claim(db: Session, source_id: int) -> bool:
    """Marks a source as syncing unless another sync is already running."""
    now = utcnow()
    result = db.execute(update(JobSource).where(
        JobSource.id == source_id,
        or_(JobSource.syncing_since.is_(None), JobSource.syncing_since < now - STALE_SYNC),
    ).values(syncing_since=now, last_attempt_at=now))
    db.commit()
    return result.rowcount == 1


def run_sync(source_id: int, fetcher: Fetcher | None = None) -> None:
    """Syncs a source that has been claimed. A failure is recorded on that source and affects nothing else."""
    error = None
    try:
        with SessionLocal() as db:
            source = db.get(JobSource, source_id)
        if not source:
            return
        with fetcher or Fetcher() as client:
            result = ADAPTERS[source.kind](source.identifier, client)
        with _write_lock, SessionLocal() as db:
            source = db.get(JobSource, source_id)
            if source:
                store(db, source, result)
                source.last_synced_at = utcnow()
                db.commit()
    except FetchError as e:
        error = str(e)
    except Exception as e:
        log.error("Sync of source %s failed: %s", source_id, type(e).__name__)
        error = "The jobs could not be processed. It will be tried again later."
    finally:
        with SessionLocal() as db:
            db.execute(update(JobSource).where(JobSource.id == source_id).values(syncing_since=None, last_error=error))
            db.commit()


# --- Background work ---

scheduler = BackgroundScheduler(executors={"default": ThreadPoolExecutor(3)}, timezone="UTC",
                                job_defaults={"misfire_grace_time": None})


def request_sync(db: Session, source_id: int) -> bool:
    if not claim(db, source_id):
        return False
    scheduler.add_job(run_sync, args=[source_id])
    return True


def sync_due() -> None:
    with SessionLocal() as db:
        cutoff = utcnow() - timedelta(hours=settings.sync_hours)
        due = db.scalars(select(JobSource.id).where(
            JobSource.enabled, or_(JobSource.last_attempt_at.is_(None), JobSource.last_attempt_at < cutoff))).all()
        for source_id in due:
            request_sync(db, source_id)


def start_scheduler() -> None:
    with SessionLocal() as db:  # nothing survives a restart, so clear interrupted syncs
        db.execute(update(JobSource).values(syncing_since=None))
        db.commit()
    if settings.sync_hours:
        scheduler.add_job(sync_due, "interval", minutes=15, id="sync_due", replace_existing=True, next_run_time=utcnow())
    scheduler.start()


def stop_scheduler() -> None:
    scheduler.shutdown(wait=False)
