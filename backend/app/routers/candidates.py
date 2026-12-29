import io
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import storage
from ..db import get_db
from ..models import Base, Candidate, CandidatePreferences, ExcludedCompany, Resume, User, utcnow
from ..schemas import (
    BulkAction, BulkIn, BulkOut, BulkSkip, CandidateIn, CandidateOut, CandidateSummary, ConsentIn,
)
from ..security import current_user, require_admin

router = APIRouter(prefix="/api/candidates", tags=["candidates"], dependencies=[Depends(current_user)])

# Changes to these do not affect matching, so cached matches stay valid.
NON_MATCHING_FIELDS = {
    "full_name", "email", "phone", "portfolio_url", "linkedin_url", "github_url", "notice_period_days",
    "min_match_score", "daily_application_limit",
}


def get_candidate(candidate_id: int, db: Session = Depends(get_db)) -> Candidate:
    candidate = db.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(404, "Candidate not found")
    return candidate


def _apply(target, values: dict) -> bool:
    """Sets changed values; returns True if any of them affects matching."""
    changed = {k for k, v in values.items() if getattr(target, k) != v}
    for key in changed:
        setattr(target, key, values[key])
    return bool(changed - NON_MATCHING_FIELDS)


def _save(db: Session, candidate: Candidate, body: CandidateIn) -> Candidate:
    if db.scalar(select(Candidate.id).where(Candidate.email == body.email, Candidate.id != (candidate.id or 0))):
        raise HTTPException(409, "Another candidate already uses this email")

    affects_matching = _apply(candidate, body.model_dump(exclude={"preferences", "excluded_companies"}))
    affects_matching |= _apply(candidate.preferences, body.preferences.model_dump())
    if candidate.id and affects_matching:
        candidate.profile_version += 1

    wanted = {name.casefold(): name for name in body.excluded_companies}
    kept = [row for row in candidate.excluded_companies if row.normalized_name in wanted]
    for row in kept:
        row.name = wanted.pop(row.normalized_name)
    candidate.excluded_companies = kept + [
        ExcludedCompany(name=name, normalized_name=key) for key, name in wanted.items()]

    db.add(candidate)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Conflicts with a change made at the same time. Reload and try again.")
    db.refresh(candidate)
    return candidate


@router.get("", response_model=list[CandidateSummary])
def list_candidates(db: Session = Depends(get_db)):
    return db.scalars(select(Candidate).order_by(Candidate.full_name, Candidate.id)).all()


@router.post("", response_model=CandidateOut, status_code=201, dependencies=[Depends(require_admin)])
def create_candidate(body: CandidateIn, db: Session = Depends(get_db)):
    return _save(db, Candidate(preferences=CandidatePreferences()), body)


@router.post("/bulk", response_model=BulkOut, dependencies=[Depends(require_admin)])
def bulk_action(body: BulkIn, db: Session = Depends(get_db)):
    found = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(body.candidate_ids)))}
    result = BulkOut(updated=[], skipped=[])
    for cid in dict.fromkeys(body.candidate_ids):
        candidate = found.get(cid)
        reason = None
        if not candidate:
            reason = "Candidate not found"
        elif body.action is BulkAction.ENABLE_AUTOMATION:
            if not candidate.is_active:
                reason = "Candidate is inactive"
            elif not candidate.consent_at:
                reason = "Consent has not been recorded"
            else:
                candidate.automation_enabled = True
        elif body.action is BulkAction.DISABLE_AUTOMATION:
            candidate.automation_enabled = False
        else:
            candidate.is_active = body.action is BulkAction.ACTIVATE
            if not candidate.is_active:
                candidate.automation_enabled = False
        if reason:
            result.skipped.append(BulkSkip(candidate_id=cid, reason=reason))
        else:
            result.updated.append(cid)
    db.commit()
    return result


@router.get("/{candidate_id}", response_model=CandidateOut)
def read_candidate(candidate: Candidate = Depends(get_candidate)):
    return candidate


@router.put("/{candidate_id}", response_model=CandidateOut, dependencies=[Depends(require_admin)])
def update_candidate(body: CandidateIn, candidate: Candidate = Depends(get_candidate),
                     db: Session = Depends(get_db)):
    return _save(db, candidate, body)


@router.delete("/{candidate_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_candidate(candidate: Candidate = Depends(get_candidate), db: Session = Depends(get_db)):
    db.delete(candidate)
    db.commit()
    storage.delete_candidate(candidate.id)


@router.put("/{candidate_id}/consent", response_model=CandidateOut)
def record_consent(body: ConsentIn, candidate: Candidate = Depends(get_candidate),
                   user: User = Depends(require_admin), db: Session = Depends(get_db)):
    candidate.consent_at, candidate.consent_note, candidate.consent_recorded_by = utcnow(), body.note, user.id
    db.commit()
    return candidate


@router.delete("/{candidate_id}/consent", response_model=CandidateOut, dependencies=[Depends(require_admin)])
def revoke_consent(candidate: Candidate = Depends(get_candidate), db: Session = Depends(get_db)):
    candidate.automation_enabled = False
    candidate.consent_at = candidate.consent_note = candidate.consent_recorded_by = None
    db.commit()
    return candidate


@router.get("/{candidate_id}/export", dependencies=[Depends(require_admin)])
def export_candidate(candidate: Candidate = Depends(get_candidate), db: Session = Depends(get_db)):
    """ZIP of every stored record and resume file for one candidate. New candidate tables are included automatically."""
    export: dict = {"exported_at": utcnow()}
    for table in Base.metadata.sorted_tables:
        key = table.c.id if table.name == "candidates" else table.c.get("candidate_id")
        if key is None:
            continue
        columns = [c for c in table.c if c.name != "storage_key"]
        export[table.name] = [dict(r) for r in db.execute(select(*columns).where(key == candidate.id)).mappings()]

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.json", JSONResponse(jsonable_encoder(export)).body)
        for resume in db.scalars(select(Resume).where(Resume.candidate_id == candidate.id)):
            z.write(storage.path(resume.storage_key), f"resumes/{resume.id}-{resume.original_filename}")
    return Response(archive.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="candidate-{candidate.id}.zip"'})
