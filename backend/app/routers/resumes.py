import hashlib
import re

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import storage
from ..config import settings
from ..db import get_db
from ..models import Candidate, Resume
from ..resume_parser import ResumeError, detect_type, read_resume
from ..schemas import ResumeOut
from ..security import current_user, require_admin
from .candidates import get_candidate

router = APIRouter(prefix="/api/candidates/{candidate_id}/resumes", tags=["resumes"],
                   dependencies=[Depends(current_user)])


def get_resume(candidate_id: int, resume_id: int, db: Session = Depends(get_db)) -> Resume:
    resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.candidate_id == candidate_id))
    if not resume:
        raise HTTPException(404, "Resume not found")
    return resume


def _clean_name(name: str | None, extension: str) -> str:
    stem = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "", re.split(r"[\\/]", name or "")[-1]).strip(" .")
    stem = re.sub(r"\.(pdf|docx)$", "", stem, flags=re.I)[:200]
    return (stem or "resume") + extension


@router.get("", response_model=list[ResumeOut])
def list_resumes(candidate: Candidate = Depends(get_candidate), db: Session = Depends(get_db)):
    return db.scalars(select(Resume).where(Resume.candidate_id == candidate.id).order_by(Resume.id.desc())).all()


@router.post("", response_model=ResumeOut, status_code=201, dependencies=[Depends(require_admin)])
def upload_resume(file: UploadFile, candidate: Candidate = Depends(get_candidate), db: Session = Depends(get_db)):
    limit = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Files can be at most {settings.max_upload_mb} MB")
    sha256 = hashlib.sha256(data).hexdigest()
    existing = db.execute(select(Resume.sha256, Resume.is_default).where(Resume.candidate_id == candidate.id)).all()
    if any(row.sha256 == sha256 for row in existing):
        raise HTTPException(409, "This file has already been uploaded for this candidate")
    try:
        content_type, extension = detect_type(data)
        text, profile = read_resume(data, content_type)
    except ResumeError as e:
        raise HTTPException(422, str(e))

    key = storage.save(candidate.id, extension, data)
    resume = Resume(
        candidate_id=candidate.id, original_filename=_clean_name(file.filename, extension), storage_key=key,
        content_type=content_type, size_bytes=len(data), sha256=sha256, parsed_text=text,
        structured_profile=profile.model_dump() if profile else None,
        is_default=not any(row.is_default for row in existing))
    db.add(resume)
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        storage.delete(key)
        if isinstance(e, IntegrityError):
            raise HTTPException(409, "Conflicts with a change made at the same time. Reload and try again.")
        raise
    return resume


@router.get("/{resume_id}/file")
def download_resume(resume: Resume = Depends(get_resume)):
    path = storage.path(resume.storage_key)
    if not path.exists():
        raise HTTPException(404, "The stored file is missing")
    return FileResponse(path, media_type=resume.content_type, filename=resume.original_filename)


@router.put("/{resume_id}/default", response_model=ResumeOut, dependencies=[Depends(require_admin)])
def set_default(resume: Resume = Depends(get_resume), db: Session = Depends(get_db)):
    db.execute(update(Resume).where(Resume.candidate_id == resume.candidate_id, Resume.id != resume.id)
               .values(is_default=False))
    resume.is_default = True
    db.commit()
    return resume


@router.delete("/{resume_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_resume(resume: Resume = Depends(get_resume), db: Session = Depends(get_db)):
    try:
        db.delete(resume)
        db.flush()
        if resume.is_default:  # the newest remaining version takes over
            newest = db.scalar(select(Resume).where(Resume.candidate_id == resume.candidate_id)
                               .order_by(Resume.id.desc()).limit(1))
            if newest:
                newest.is_default = True
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This resume is used by an application or a customized resume")
    storage.delete(resume.storage_key)
