import io
import json
import zipfile

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import storage
from app.models import (
    Application, AutomationLog, AutomationTask, Base, CandidateJobMatch, CoverLetter, CustomizedResume, Job,
    JobSource, Recommendation, Resume, SourceKind,
)

URL = "/api/candidates"


def payload(name="asha", **extra):
    return {"full_name": name.title(), "email": f"{name}@example.com", **extra}


def create(client, name="asha", **extra) -> dict:
    response = client.post(URL, json=payload(name, **extra))
    assert response.status_code == 201, response.text
    return response.json()


def bulk(client, action, *ids) -> dict:
    return client.post(f"{URL}/bulk", json={"candidate_ids": ids, "action": action}).json()


def seed_job(db) -> Job:
    source = JobSource(kind=SourceKind.GREENHOUSE, name="Acme", identifier="acme")
    db.add(source)
    db.flush()
    job = Job(source_id=source.id, external_id="1", company="Acme", title="Dev", description="d",
              description_hash="h", dedupe_key="k", source_url="https://acme.example/1")
    db.add(job)
    db.flush()
    return job


def add_resume(db, cid, name, **kw) -> Resume:
    resume = Resume(candidate_id=cid, original_filename="cv.pdf", storage_key=storage.save(cid, ".pdf", name.encode()),
                    content_type="application/pdf", size_bytes=1, sha256=name, **kw)
    db.add(resume)
    db.flush()
    return resume


def seed_everything(db, cid, job):
    resume = add_resume(db, cid, f"r{cid}", is_default=True)
    custom = CustomizedResume(candidate_id=cid, job_id=job.id, base_resume_id=resume.id,
                              storage_key=f"c{cid}", content={"owner": cid})
    letter = CoverLetter(candidate_id=cid, job_id=job.id, body=f"letter {cid}")
    task = AutomationTask(candidate_id=cid, kind="DISCOVER")
    db.add_all([custom, letter, task, CandidateJobMatch(
        candidate_id=cid, job_id=job.id, profile_version=1, description_hash="h", match_score=80,
        recommendation=Recommendation.APPLY)])
    db.flush()
    db.add_all([
        AutomationLog(candidate_id=cid, task_id=task.id, message="ok"),
        Application(candidate_id=cid, job_id=job.id, resume_id=resume.id, customized_resume_id=custom.id,
                    cover_letter_id=letter.id, source_url="https://acme.example/1"),
    ])
    db.commit()


def test_round_trip_and_normalisation(admin):
    created = create(admin, phone="  ", technical_skills=["Python", " python ", "SQL"],
                     linkedin_url="https://linkedin.com/in/asha", excluded_companies=["Acme", "ACME", "Globex"],
                     preferences={"preferred_locations": ["Pune", "Remote"], "min_experience": 3})
    assert created["phone"] is None
    assert created["technical_skills"] == ["Python", "SQL"]
    assert created["excluded_companies"] == ["Acme", "Globex"]
    assert created["preferences"]["preferred_locations"] == ["Pune", "Remote"]
    assert admin.get(f"{URL}/{created['id']}").json() == created


@pytest.mark.parametrize("extra", [
    {"linkedin_url": "javascript:alert(1)"}, {"full_name": " "}, {"email": "nope"}, {"current_salary": -1},
    {"preferences": {"min_experience": 9, "max_experience": 2}}, {"preferences": {"min_match_score": 101}},
])
def test_invalid_input_is_rejected(admin, extra):
    assert admin.post(URL, json=payload() | extra).status_code == 422


def test_duplicate_email_is_rejected(admin):
    create(admin)
    other = create(admin, "ravi")
    assert admin.post(URL, json=payload() | {"email": "ASHA@example.com"}).status_code == 409
    assert admin.put(f"{URL}/{other['id']}", json=payload("asha")).status_code == 409


def test_update_touches_only_that_candidate(admin):
    a = create(admin, technical_skills=["Python"], excluded_companies=["Acme"])
    b = create(admin, "ravi", technical_skills=["Java"], excluded_companies=["Acme"])
    updated = admin.put(f"{URL}/{a['id']}", json=payload(technical_skills=["Go"], excluded_companies=["Initech"]))
    assert updated.json()["technical_skills"] == ["Go"]
    assert updated.json()["excluded_companies"] == ["Initech"]
    assert admin.get(f"{URL}/{b['id']}").json() == b


def test_profile_version_changes_only_when_matching_is_affected(admin):
    cid = create(admin)["id"]

    def version(**extra):
        return admin.put(f"{URL}/{cid}", json=payload(**extra)).json()["profile_version"]

    assert version() == 1
    assert version(phone="123", preferences={"daily_application_limit": 5}) == 1
    assert version(technical_skills=["Go"]) == 2
    assert version(technical_skills=["Go"], preferences={"preferred_titles": ["SRE"]}) == 3


def test_automation_requires_consent_and_active_candidate(admin):
    a, b = create(admin)["id"], create(admin, "ravi")["id"]
    assert admin.put(f"{URL}/{a}/consent", json={"note": "Signed form"}).json()["consent_at"]

    result = bulk(admin, "ENABLE_AUTOMATION", a, b, 9999)
    assert result["updated"] == [a]
    assert {s["candidate_id"]: s["reason"] for s in result["skipped"]} == {
        b: "Consent has not been recorded", 9999: "Candidate not found"}

    bulk(admin, "DEACTIVATE", a)
    assert admin.get(f"{URL}/{a}").json()["automation_enabled"] is False
    assert bulk(admin, "ENABLE_AUTOMATION", a)["skipped"][0]["reason"] == "Candidate is inactive"

    bulk(admin, "ACTIVATE", a)
    bulk(admin, "ENABLE_AUTOMATION", a)
    revoked = admin.delete(f"{URL}/{a}/consent").json()
    assert (revoked["automation_enabled"], revoked["consent_at"]) == (False, None)


def test_export_and_delete_cover_one_candidate_only(admin, db):
    a, b = create(admin, excluded_companies=["X"])["id"], create(admin, "ravi", excluded_companies=["Y"])["id"]
    job = seed_job(db)
    seed_everything(db, a, job)
    seed_everything(db, b, job)
    owned = [t for t in Base.metadata.sorted_tables if "candidate_id" in t.c]
    assert len(owned) == 9

    export = admin.get(f"{URL}/{a}/export")
    archive = zipfile.ZipFile(io.BytesIO(export.content))
    text = archive.read("data.json").decode()
    body = json.loads(text)
    resume_id = body["resumes"][0]["id"]
    assert archive.namelist() == ["data.json", f"resumes/{resume_id}-cv.pdf"]
    assert archive.read(archive.namelist()[1]) == f"r{a}".encode()
    assert body["candidates"][0]["email"] == "asha@example.com"
    for table in owned:
        assert [row["candidate_id"] for row in body[table.name]] == [a], table.name
    assert "ravi" not in text and "storage_key" not in text

    assert admin.delete(f"{URL}/{a}").status_code == 204
    assert admin.get(f"{URL}/{a}").status_code == 404
    for table in owned:
        assert db.scalars(select(table.c.candidate_id)).all() == [b], table.name
    assert db.scalar(select(func.count()).select_from(Job)) == 1
    assert not storage.path(str(a)).exists() and len(list(storage.path(str(b)).iterdir())) == 1


def test_database_blocks_cross_candidate_references(admin, db):
    a, b = create(admin)["id"], create(admin, "ravi")["id"]
    job = seed_job(db)
    resume_of_b = add_resume(db, b, "b")
    db.add(Application(candidate_id=a, job_id=job.id, resume_id=resume_of_b.id, source_url="https://x.example"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_database_blocks_duplicate_applications_and_defaults(admin, db):
    cid = create(admin)["id"]
    job_id = seed_job(db).id
    db.add(Application(candidate_id=cid, job_id=job_id, source_url="https://x.example"))
    add_resume(db, cid, "one", is_default=True)
    db.commit()
    db.add(Application(candidate_id=cid, job_id=job_id, source_url="https://x.example"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    with pytest.raises(IntegrityError):
        add_resume(db, cid, "two", is_default=True)
    db.rollback()
    add_resume(db, cid, "three")
    db.commit()


def test_migrations_match_models(alembic_config):
    from alembic import command
    command.check(alembic_config)
