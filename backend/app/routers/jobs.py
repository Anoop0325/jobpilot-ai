from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from .. import discovery
from ..db import get_db
from ..eligibility import Criteria
from ..models import Candidate, Job, JobSource
from ..schemas import JobOut, JobPage, JobSummary, SourceIn, SourceOut, SourcePatch
from ..security import current_user, require_admin
from ..sources import detect_source

router = APIRouter(prefix="/api", tags=["jobs"], dependencies=[Depends(current_user)])
ADMIN = [Depends(require_admin)]


def get_source(source_id: int, db: Session = Depends(get_db)) -> JobSource:
    source = db.get(JobSource, source_id)
    if not source:
        raise HTTPException(404, "Source not found")
    return source


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Job.source_id, func.count()).where(Job.closed_at.is_(None))
                             .group_by(Job.source_id)).tuples().all())
    sources = [SourceOut.model_validate(s) for s in db.scalars(select(JobSource).order_by(JobSource.name))]
    return [s.model_copy(update={"open_jobs": counts.get(s.id, 0)}) for s in sources]


@router.post("/sources", response_model=SourceOut, status_code=201, dependencies=ADMIN)
def add_source(body: SourceIn, db: Session = Depends(get_db)):
    try:
        kind, identifier = detect_source(body.url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    default = identifier.split("://")[-1].split("/")[0].removeprefix("www.").removeprefix("eu:")
    source = JobSource(kind=kind, identifier=identifier, name=body.name or default[:1].upper() + default[1:])
    db.add(source)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This source has already been added")
    discovery.request_sync(db, source.id)
    db.refresh(source)
    return source


@router.post("/sources/sync", dependencies=ADMIN)
def sync_all(db: Session = Depends(get_db)) -> dict:
    ids = db.scalars(select(JobSource.id).where(JobSource.enabled)).all()
    return {"started": sum(discovery.request_sync(db, i) for i in ids)}


@router.patch("/sources/{source_id}", response_model=SourceOut, dependencies=ADMIN)
def update_source(body: SourcePatch, source: JobSource = Depends(get_source), db: Session = Depends(get_db)):
    source.enabled = body.enabled
    db.commit()
    return source


@router.delete("/sources/{source_id}", status_code=204, dependencies=ADMIN)
def delete_source(source: JobSource = Depends(get_source), db: Session = Depends(get_db)):
    if source.syncing_since:
        raise HTTPException(409, "This source is being refreshed. Try again when it finishes.")
    keys = set(db.scalars(select(Job.dedupe_key).where(Job.source_id == source.id)))
    try:
        db.execute(delete(Job).where(Job.source_id == source.id))
        db.delete(source)
        db.flush()
        db.expire_all()
        discovery.link_duplicates(db, keys)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Some of these jobs are used by candidates. Turn the source off instead.")


@router.get("/jobs", response_model=JobPage)
def list_jobs(
    db: Session = Depends(get_db), candidate_id: int | None = None, source_id: int | None = None,
    q: Annotated[str, Query(max_length=100)] = "", show_all: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Open jobs without duplicates. With a candidate, only those that fit unless show_all is set."""
    query = select(Job).options(defer(Job.description)).where(Job.closed_at.is_(None), Job.duplicate_of_id.is_(None))
    if source_id:
        query = query.where(Job.source_id == source_id)
    for word in q.split():
        query = query.where(or_(*(c.icontains(word, autoescape=True) for c in (Job.title, Job.company, Job.location))))
    newest = func.coalesce(Job.posted_at, Job.discovered_at).desc()
    if candidate_id is None:
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(query.order_by(newest, Job.id.desc()).offset(offset).limit(limit))
        return JobPage(total=total, items=[JobSummary.model_validate(job) for job in rows])

    candidate = db.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(404, "Candidate not found")
    criteria = Criteria(candidate)
    checked = [(job, criteria.check(job)) for job in db.scalars(query.order_by(newest, Job.id.desc()))]
    if not show_all:
        checked = [(job, fit) for job, fit in checked if fit.eligible]
    return JobPage(total=len(checked), items=[
        JobSummary.model_validate(job).model_copy(update={"mismatches": fit.mismatches, "unknown": fit.unknown})
        for job, fit in checked[offset:offset + limit]])


@router.get("/jobs/{job_id}", response_model=JobOut)
def read_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    others = db.scalars(select(Job.source_url).where(Job.duplicate_of_id == job.id, Job.closed_at.is_(None)))
    return JobOut.model_validate(job).model_copy(update={"other_listings": list(others)})
