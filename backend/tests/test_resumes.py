import io
from datetime import date

import docx
import pymupdf
import pytest
from sqlalchemy import select
from test_candidates import create, seed_job

from app import storage
from app.models import CustomizedResume, Resume
from app.resume_parser import DOCX_TYPE, PDF_TYPE, _clean_line, extract_profile, read_resume

RESUME = """Asha Verma
Pune, India | +91 98765 43210 | asha@example.com | linkedin.com/in/asha-verma
SUMMARY
Backend engineer who cares about reliable systems.
EXPERIENCE
Senior Software Engineer, Acme Corp
Jan 2021 - Present
• Built billing APIs with FastAPI and PostgreSQL
Software Engineer | Globex
Mar 2018 - Dec 2020
• Led a team that moved to Kubernetes
SKILLS
Languages: Python, Go, SQL
Tools: Docker, Terraform
EDUCATION
B.Tech in Computer Science, Pune University, 2017
CERTIFICATIONS
AWS Certified Developer
"""


def pdf(text=RESUME, **save) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    y = 50
    for line in text.splitlines():
        page.insert_text((50, y), line, fontsize=10, fontname="helv")
        y += 16
    return document.tobytes(**save)


def word(text=RESUME) -> bytes:
    document = docx.Document()
    for line in text.splitlines():
        if line.startswith("• "):
            document.add_paragraph(line[2:], style="List Bullet")
        else:
            document.add_paragraph(line)
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Certified Kubernetes Administrator"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload(client, cid, data, name="cv.pdf"):
    return client.post(f"/api/candidates/{cid}/resumes", files={"file": (name, data)})


@pytest.mark.parametrize("make, name", [(pdf, "cv.pdf"), (word, "cv.docx")])
def test_upload_parses_and_stores_the_original(admin, db, make, name):
    cid = create(admin)["id"]
    data = make()
    response = upload(admin, cid, data, name)
    assert response.status_code == 201, response.text
    body = response.json()
    profile = body["structured_profile"]
    assert body["is_default"] and body["original_filename"] == name
    assert profile["email"] == "asha@example.com" and profile["phone"] == "+91 98765 43210"
    assert profile["linkedin_url"] == "https://linkedin.com/in/asha-verma"
    assert (profile["current_designation"], profile["current_company"]) == ("Senior Software Engineer", "Acme Corp")
    assert profile["previous_companies"] == ["Globex"]
    assert {"Python", "Go", "Docker", "FastAPI", "Kubernetes"} <= set(profile["technical_skills"])
    assert profile["education"] == ["B.Tech in Computer Science, Pune University, 2017"]
    assert "AWS Certified Developer" in profile["certifications"]
    assert ("Certified Kubernetes Administrator" in profile["certifications"]) == (make is word)

    download = admin.get(f"/api/candidates/{cid}/resumes/{body['id']}/file")
    assert download.content == data and "attachment" in download.headers["content-disposition"]
    stored = storage.path(db.scalar(select(Resume.storage_key)))
    assert stored.stat().st_mode & 0o077 == 0 and stored.parent.stat().st_mode & 0o077 == 0
    # Extraction only suggests; the profile is untouched.
    assert admin.get(f"/api/candidates/{cid}").json()["technical_skills"] == []


def test_default_follows_versions(admin, db):
    cid = create(admin)["id"]
    ids = [upload(admin, cid, pdf(RESUME + f"Version {i}")).json()["id"] for i in range(3)]
    url = f"/api/candidates/{cid}/resumes"

    def default():
        return [r["id"] for r in admin.get(url).json() if r["is_default"]]

    assert default() == [ids[0]]
    assert admin.put(f"{url}/{ids[1]}/default").json()["is_default"]
    assert default() == [ids[1]]
    key = db.get(Resume, ids[1]).storage_key
    assert admin.delete(f"{url}/{ids[1]}").status_code == 204
    assert default() == [ids[2]] and not storage.path(key).exists()


def test_resumes_cannot_be_reached_through_another_candidate(admin):
    a, b = create(admin)["id"], create(admin, "ravi")["id"]
    rid = upload(admin, a, pdf()).json()["id"]
    wrong = f"/api/candidates/{b}/resumes/{rid}"
    assert admin.get(f"{wrong}/file").status_code == 404
    assert admin.put(f"{wrong}/default").status_code == 404
    assert admin.delete(wrong).status_code == 404
    assert admin.get(f"/api/candidates/{b}/resumes").json() == []
    assert upload(admin, b, pdf()).status_code == 201  # the same file may belong to two candidates


def test_unusable_files_are_rejected_and_not_stored(admin):
    cid = create(admin)["id"]
    locked = pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    for data, status, message in [
        (b"MZ fake", 422, "PDF or Word"), (b"", 422, "PDF or Word"), (b"PK\x03\x04junk", 422, "PDF or Word"),
        (b"%PDF-1.7 broken", 422, "damaged"), (locked, 422, "password"), (b"%PDF-" + b"0" * 5 * 1024 * 1024, 413, "5 MB"),
        (b"%PDF-" + b"0" * 6 * 1024 * 1024, 413, "5 MB"),
    ]:
        response = upload(admin, cid, data)
        assert response.status_code == status and message in response.json()["detail"], response.text
    assert admin.get(f"/api/candidates/{cid}/resumes").json() == []
    assert not storage.path(str(cid)).exists() or not any(storage.path(str(cid)).iterdir())


def test_duplicate_upload_is_rejected(admin):
    cid, data = create(admin)["id"], pdf()
    assert upload(admin, cid, data).status_code == 201
    assert upload(admin, cid, data).status_code == 409


def test_scan_without_text_is_stored_without_a_profile(admin):
    body = upload(admin, create(admin)["id"], pdf("")).json()
    assert body["structured_profile"] is None


def test_file_name_is_cleaned(admin):
    body = upload(admin, create(admin)["id"], pdf(), "../../etc/pass\nwd.exe").json()
    assert "/" not in body["original_filename"] and body["original_filename"].endswith(".pdf")


def test_resume_in_use_cannot_be_deleted(admin, db):
    cid = create(admin)["id"]
    rid = upload(admin, cid, pdf()).json()["id"]
    db.add(CustomizedResume(candidate_id=cid, job_id=seed_job(db).id, base_resume_id=rid, storage_key="x", content={}))
    db.commit()
    assert admin.delete(f"/api/candidates/{cid}/resumes/{rid}").status_code == 409
    assert admin.get(f"/api/candidates/{cid}/resumes/{rid}/file").status_code == 200


def jobs(*lines):
    return extract_profile("EXPERIENCE\n" + "\n".join(lines), today=date(2026, 12, 29))


@pytest.mark.parametrize("lines", [
    ["Senior Engineer at Acme Corp (Jan 2020 - Present)"],
    ["Acme Corp\tJan 2020 – Present", "Senior Engineer\tPune, India"],
    ["Acme Corp", "Senior Engineer", "01/2020 - Present"],
    ["Acme Corp | Senior Engineer | Jan 2020 to till date"],
])
def test_common_job_layouts(lines):
    profile = jobs(*lines, "• Did things")
    assert (profile.current_designation, profile.current_company) == ("Senior Engineer", "Acme Corp")
    assert profile.total_experience == 7.0


def test_experience_counts_overlaps_once_and_ignores_gaps():
    profile = jobs("Engineer, A Ltd", "Jan 2018 - Dec 2019", "Engineer, B Ltd", "Jan 2019 - Dec 2020",
                   "Engineer, C Ltd", "Jan 2022 - Dec 2022")
    assert profile.total_experience == 4.0
    assert profile.current_company is None and profile.previous_companies == ["A Ltd", "B Ltd", "C Ltd"]


def test_stated_experience_wins():
    text = "SUMMARY\nEngineer with 6.5+ years of professional experience\nEXPERIENCE\nEngineer, A Ltd\n2024 - 2025"
    assert extract_profile(text).total_experience == 6.5


def test_nothing_is_invented():
    text = "Notes\nWe go to R and C street. Pythonic excellent javascripting. Reacted at once.\nEducation matters to us."
    assert extract_profile(text).model_dump(exclude_defaults=True) == {}


def test_skill_order_is_kept_and_ligatures_are_read():
    text = "SUMMARY\nBuilt pipelines on Snow\ufb02ake and Air\ufb02ow with Python for many teams\nSKILLS\nSQL, Python, Snow\ufb02ake"
    document = docx.Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    _, profile = read_resume(buffer.getvalue(), DOCX_TYPE)
    assert profile.technical_skills == ["SQL", "Python", "Snowflake", "Airflow"]


def test_embedded_pdf_links_are_read():
    document = pymupdf.open(stream=pdf(RESUME.replace("linkedin.com/in/asha-verma", "LinkedIn")))
    document[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 50, 90, 60),
                             "uri": "https://www.linkedin.com/in/asha-v/"})
    _, profile = read_resume(document.tobytes(), PDF_TYPE)
    assert profile.linkedin_url == "https://linkedin.com/in/asha-v"


def test_invisible_characters_do_not_hide_the_current_job():
    text = ("EXPERIENCE\nField Survey Attendant\n\x07\n\ue000\nJan 2026 - Present\nIndian Institute of Testing (IIT) Pune\n"
            "\uf0b7 Checked reports for the team")
    profile = extract_profile("\n".join(_clean_line(line) for line in text.splitlines()), today=date(2026, 12, 29))
    assert (profile.current_designation, profile.current_company) == (
        "Field Survey Attendant", "Indian Institute of Testing (IIT) Pune")


def test_title_keeps_its_brackets_and_unknown_titles_need_a_clear_company():
    assert jobs("Software Engineer (Backend/QA)", "Feb 2024 - Present", "Acme Limited").current_designation \
        == "Software Engineer (Backend/QA)"
    odd = jobs("Barista", "Feb 2024 - Present", "Acme Limited")
    assert (odd.current_designation, odd.current_company) == ("Barista", "Acme Limited")
    unclear = jobs("Barista", "Feb 2024 - Present", "Blue Door")
    assert (unclear.current_designation, unclear.current_company) == (None, None)


def test_undated_placement_is_listed_without_adding_experience():
    profile = jobs("Engineer, A Ltd", "Jan 2024 - Dec 2024", "• Built things", "NORTH CAMPUS", "Duration: 2 months")
    assert profile.previous_companies == ["A Ltd", "NORTH CAMPUS"] and profile.total_experience == 1.0


def test_skills_section_cleanup():
    text = """SKILLS
Technical Skills: Microsoft Excel (Advanced), Python (Pandas), Statistical Modelling, Flask, REST
APIs, HTML
Business & Soft Skills: Analytical Thinking, Teamwork
Testing: Test Case Design & Execution, Excel, Jira
Coding Profile
200+ problems solved (SomeSite, OtherSite)"""
    assert extract_profile(text).technical_skills == [
        "Microsoft Excel", "Python", "Pandas", "Statistical Modelling", "Flask", "REST API", "HTML",
        "Test Case Design & Execution", "Jira"]


def test_education_keeps_years_from_the_next_line():
    text = "EDUCATION\nMBA, North University\n2027\nB.Tech, South College\n2020 - 2024"
    assert extract_profile(text).education == ["MBA, North University, 2027", "B.Tech, South College, 2020 - 2024"]
