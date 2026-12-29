"""Reads text from PDF and Word resumes and extracts profile facts with deterministic rules.

Everything returned appears in the document (total experience may be computed from its dates).
"""
import io
import re
import unicodedata
import zipfile
from datetime import date
from threading import Lock

import docx
import pymupdf
from docx.table import Table

from .schemas import ExtractedProfile, unique

MAX_PAGES = 30
MAX_TEXT = 200_000
MAX_DOCX_UNPACKED = 50 * 1024 * 1024
PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

pymupdf.TOOLS.mupdf_display_errors(False)  # messages can quote document content
_LIGATURE = re.compile("[\ufb00-\ufb06]")  # PDFs often store "fl" as one character
_SYMBOL_BULLET = re.compile(r"^\s*[\uf0a7\uf0b7\uf0d8\uf0fc]")  # Word's Symbol and Wingdings bullets
_pdf_lock = Lock()  # MuPDF is not thread-safe


class ResumeError(ValueError):
    """The message is safe to show to the user."""


def detect_type(data: bytes) -> tuple[str, str]:
    """Goes by content, never by the file name or the browser's claimed type."""
    if data.startswith(b"%PDF-"):
        return PDF_TYPE, ".pdf"
    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNPACKED:
                        raise ResumeError("This Word file is too large to process")
                    return DOCX_TYPE, ".docx"
        except zipfile.BadZipFile:
            pass
    raise ResumeError("Upload a PDF or Word (.docx) file")


def _read_pdf(data: bytes) -> tuple[list[str], list[str]]:
    with _pdf_lock, pymupdf.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass:
            raise ResumeError("This PDF is password protected. Upload an unlocked copy.")
        if pdf.page_count > MAX_PAGES:
            raise ResumeError(f"Resumes can be at most {MAX_PAGES} pages")
        lines, links = [], []
        for page in pdf:
            lines += page.get_text().splitlines()
            links += [link["uri"] for link in page.get_links() if link.get("uri")]
        return lines, links


def _docx_lines(container) -> list[str]:
    lines = []
    for block in container.iter_inner_content():
        if isinstance(block, Table):
            seen = set()
            for row in block.rows:
                for cell in row.cells:
                    if cell._tc not in seen:  # merged cells repeat
                        seen.add(cell._tc)
                        lines += _docx_lines(cell)
        else:
            style = block.style.name if block.style is not None else ""
            lines += [("• " if style.startswith("List") else "") + t for t in block.text.splitlines()]
    return lines


def _read_docx(data: bytes) -> tuple[list[str], list[str]]:
    document = docx.Document(io.BytesIO(data))
    links = [r.target_ref for r in document.part.rels.values() if r.is_external and "hyperlink" in r.reltype]
    section = document.sections[0] if len(document.sections) else None
    header = _docx_lines(section.header) if section else []  # contact details are often here
    return header + _docx_lines(document), links


def _clean_line(line: str) -> str:
    line = _LIGATURE.sub(lambda m: unicodedata.normalize("NFKC", m[0]), _SYMBOL_BULLET.sub("• ", line))
    # Icon fonts and layout tools leave invisible control and private-use characters behind.
    line = "".join(c for c in line if c == "\t" or unicodedata.category(c) not in ("Cc", "Cf", "Co"))
    return re.sub(r"[^\S\t]+", " ", line).strip()


def read_resume(data: bytes, content_type: str) -> tuple[str, ExtractedProfile | None]:
    """Returns the text and extracted profile. The profile is None when there is no readable text (a scan)."""
    try:
        lines, links = (_read_pdf if content_type == PDF_TYPE else _read_docx)(data)
    except ResumeError:
        raise
    except Exception as e:
        raise ResumeError("This file is damaged or could not be read") from e
    lines = [_clean_line(line) for line in lines]
    text = "\n".join(lines).strip()[:MAX_TEXT]
    if len(re.findall(r"\w", text)) < 30:
        return "", None
    return text, extract_profile(text, links)


# --- Extraction ---

HEADINGS = {
    "skills": "skills|technical skills|key skills|core skills|core competencies|skills & tools|skills and tools|"
              "technologies|tech stack|technical expertise|technical proficiency",
    "experience": "experience|work experience|professional experience|employment|employment history|work history|"
                  "career history|relevant experience",
    "education": "education|academic background|qualifications|educational qualifications|academic qualifications|"
                 "education & qualifications",
    "certifications": "certifications|certificates|licenses & certifications|licenses and certifications|"
                      "professional certifications|certifications & licenses",
    "other": "summary|professional summary|profile|objective|career objective|about|about me|projects|"
             "personal projects|key projects|achievements|awards|honors & awards|publications|languages|interests|"
             "hobbies|references|personal details|personal information|declaration|volunteering|activities|contact|"
             "training|courses|coding profile|coding profiles",
}
_HEADING = {name: section for section, names in HEADINGS.items() for name in names.split("|")}

# Recognised anywhere in the text. Ambiguous words (Go, R, C, Spark...) count only in a skills section.
KNOWN_SKILLS = """Python|Java|JavaScript|TypeScript|C++|C#|Kotlin|Golang|PHP|Ruby on Rails|Scala|MATLAB|HTML|CSS|SQL|
PostgreSQL|MySQL|SQLite|MongoDB|Redis|Cassandra|DynamoDB|Elasticsearch|Snowflake|BigQuery|Redshift|SQL Server|
React Native|React|Angular|Vue.js|Next.js|Node.js|Express.js|jQuery|Tailwind CSS|Redux|Django REST Framework|Django|Flask|FastAPI|
Spring Boot|Hibernate|.NET|ASP.NET|Laravel|GraphQL|REST API|gRPC|Microservices|Docker|Kubernetes|Terraform|Ansible|
Jenkins|GitHub Actions|GitLab|CI/CD|AWS|Azure|GCP|Google Cloud|Linux|Git|Kafka|RabbitMQ|Airflow|Apache Spark|PySpark|
Hadoop|Databricks|dbt|Pandas|NumPy|scikit-learn|TensorFlow|PyTorch|Machine Learning|Deep Learning|NLP|
Computer Vision|Tableau|Power BI|Looker|Microsoft Excel|Selenium|Playwright|Cypress|JUnit|pytest|Postman|Jira|Figma|
Salesforce|ServiceNow|SAP|Android|iOS|Flutter|SwiftUI""".replace("\n", "").split("|")
_SKILL_PATTERNS = [(s, re.compile(rf"(?<![\w.+#-]){re.escape(s)}(?![\w+#]|\.\w)", re.I)) for s in KNOWN_SKILLS]

_TITLE = re.compile(
    r"\b(engineer|developer|programmer|manager|analyst|architect|consultant|designer|administrator|lead|director|"
    r"scientist|specialist|intern|trainee|associate|executive|officer|head|tester|coordinator|accountant|recruiter|"
    r"attendant|assistant|representative|technician|teacher|professor|lecturer|researcher|fellow|apprentice|"
    r"president|founder|cto|ceo|sde|devops|sre)\b", re.I)
_ORG = re.compile(
    r"\b(institute|university|college|school|ltd|limited|llp|llc|inc|corp|corporation|gmbh|plc|technologies|solutions|"
    r"systems|services|labs|bank|hospital|foundation|consultancy|consulting|group|company)\b", re.I)
_DURATION = re.compile(r"^duration\s*[:–-]\s*\d", re.I)
_SKILL_LEVEL = re.compile(r"(basic|beginner|intermediate|advanced|expert|proficient|familiar|working knowledge)s?", re.I)
_ALIASES = {"excel": "Microsoft Excel", "ms excel": "Microsoft Excel", "rest apis": "REST API", "drf": "Django REST Framework"}
_BULLET = re.compile(r"^\s*[•●▪◦‣∙·■➢✓*\uf0b7–-]\s*")
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_POINT = r"(?:(?P<{0}m>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*'?|(?P<{0}n>0?[1-9]|1[0-2])\s*/\s*)?(?P<{0}y>(?:19|20)\d\d)"
_RANGE = re.compile(r"\(?\b" + _POINT.format("a") + r"\s*(?:-|–|—|to|until)\s*(?:" + _POINT.format("b")
                    + r"|(?P<now>present|current|now|till date|till now|today|ongoing))\b\)?", re.I)
_YEAR_ONLY = re.compile(r"\(?(?:19|20)\d\d(?:\s*[-–—]\s*(?:(?:19|20)?\d\d|present))?\)?", re.I)
_STATED_YEARS = re.compile(
    r"\b(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years|yrs)\b\.?(?:\s+of)?(?:\s+[\w-]+){0,4}?\s+experience\b", re.I)


def _sections(text: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    current = "top"
    for line in text.splitlines():
        heading = _HEADING.get(re.sub(r"\s+", " ", line).strip(" :-–—_•|").lower())
        if heading:
            current = heading
        elif line.strip():
            result.setdefault(current, []).append(line)
    return result


def _join_wrapped(lines: list[str]) -> list[str]:
    """Rejoins list lines split by the page width, so "REST" + "APIs, HTML" stays one skill."""
    full = max([60, *(len(line) * 0.75 for line in lines)])
    joined: list[str] = []
    previous_length = 0
    for line in lines:
        if previous_length >= full and not _BULLET.match(line) and not re.match(r"[^:,]{1,40}:", line):
            joined[-1] += " " + line
        else:
            joined.append(line)
        previous_length = len(line)
    return joined


def _skills(text: str, section: list[str]) -> list[str]:
    found = []
    for line in _join_wrapped(section):
        line = _BULLET.sub("", line)
        if re.match(r"[^:,]*\bsoft\b[^:,]*:", line, re.I):
            continue
        line = re.sub(r"^[^:,]{1,40}:\s*", "", line)  # "Databases: MySQL, Redis"
        for item in re.split(r"[,;|•·\t]|\s/\s", re.sub(r"\(([^)]*)\)", r", \1", line)):
            item = item.strip(" .-–")
            words = [w for w in item.split() if w not in ("&", "and")]
            if (len(item) <= 40 and len(words) <= 4 and re.search(r"[A-Za-z]", item)
                    and not _SKILL_LEVEL.fullmatch(item)):
                found.append(_ALIASES.get(item.casefold(), item))
    known = {s.casefold(): s for s in KNOWN_SKILLS}
    found = [known.get(i.casefold(), i) for i in found]
    return unique(found + [s for s, pattern in _SKILL_PATTERNS if pattern.search(text)])[:100]


def _months(match: re.Match, today: date) -> tuple[int, int] | None:
    """Range as [start, end) month numbers. A bare year counts from January, and to the start of the end year."""
    def point(p: str, end: bool) -> int:
        name, number = match[p + "m"], match[p + "n"]
        month = _MONTHS.index(name.lower()) if name else int(number) - 1 if number else 0
        return int(match[p + "y"]) * 12 + month + (1 if end and (name or number) else 0)

    now = today.year * 12 + today.month
    start, end = point("a", False), now if match["now"] else min(point("b", True), now)
    return (start, end) if start < end else None


def _years_worked(spans: list[tuple[int, int]]) -> float | None:
    total, covered_to = 0, 0
    for start, end in sorted(spans):  # overlapping jobs count once
        total += max(0, end - max(start, covered_to))
        covered_to = max(covered_to, end)
    return round(total / 12, 1) if total else None


def _trim(part: str) -> str:
    part = part.strip(" ,")
    if part.count("(") != part.count(")"):  # a leftover from removing the dates
        part = part.strip(" ,()")
    return part


def _parts(line: str) -> list[str]:
    if _BULLET.match(line) or len(line) > 120 or line.endswith("."):
        return []
    parts = [_trim(p) for p in re.split(r"\s*[|•\t]\s*|\s+[-–—@]\s+|\s+at\s+|,\s+", line)]
    parts = [p for p in parts if p]
    ok = all(len(p) <= 60 and len(p.split()) <= 7 and (p[0].isupper() or p[0].isdigit()) for p in parts)
    return parts if ok else []


def _jobs(section: list[str], today: date) -> list[dict]:
    jobs = []
    for i, line in enumerate(section):
        if _DURATION.match(line) and i and not _BULLET.match(section[i - 1]) and not _RANGE.search(section[i - 1]):
            # An undated placement. Its length is not added to the total, because it may overlap another job.
            companies = [p for p in _parts(section[i - 1]) if not _TITLE.search(p)]
            jobs.append({"title": None, "company": companies[0] if companies else None, "current": False, "span": None})
            continue
        match = _RANGE.search(line)
        if not match or _BULLET.match(line):
            continue
        near = [_RANGE.sub("", line)]
        near += [section[j] for j in (i - 1, i + 1, i - 2) if 0 <= j < len(section) and not _RANGE.search(section[j])]
        title = company = None
        for candidate_line in near:
            parts = _parts(candidate_line.strip(" |,-–—\t"))
            titles = [p for p in parts if _TITLE.search(p)]
            others = [p for p in parts if not _TITLE.search(p)]
            if not title and titles:
                title = titles[0]
                company = company or (others[0] if others else None)
            elif not company and others and not titles:
                company = others[0]
            if title and company:
                break
        if not title:  # an unfamiliar job title is still recognisable next to a clear organisation name
            nearby = [parts[0] for n in near[:3] if (parts := _parts(n.strip(" |,-–—\t")))]
            company = next((p for p in nearby if _ORG.search(p)), None)
            title = next((p for p in nearby if not _ORG.search(p)), None) if company else None
        jobs.append({"title": title, "company": company if title else None, "current": bool(match["now"]),
                     "span": _months(match, today)})
    return jobs


def _entries(section: list[str]) -> list[str]:
    items: list[str] = []
    for line in section:
        line = _BULLET.sub("", line).replace("\t", " ").strip()
        if items and _YEAR_ONLY.fullmatch(line):
            items[-1] += f", {line}"
        else:
            items.append(line)
    return unique(i for i in items if 3 < len(i) <= 300 and re.search(r"[A-Za-z]{3}", _RANGE.sub("", i)))[:20]


def _profile_url(site: str, haystack: str) -> str | None:
    match = re.search(rf"(?<![\w.-])(?:www\.|[a-z]{{2}}\.)?{site}([\w%-]+)", haystack, re.I)
    return f"https://{site}{match[1]}" if match else None


def extract_profile(text: str, links: list[str] = (), today: date | None = None) -> ExtractedProfile:
    today = today or date.today()
    sections = _sections(text)
    haystack = "\n".join([text, *links])
    top = "\n".join(text.splitlines()[:40])
    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", haystack)
    phone = next((m[0].strip() for m in re.finditer(r"(?<![\w/])\+?\(?\d[\d ().-]{7,17}\d(?!\w)", top)
                  if 10 <= len(re.sub(r"\D", "", m[0])) <= 15 and not _RANGE.search(m[0])), None)
    jobs = _jobs(sections.get("experience", []), today)
    current = next((j for j in jobs if j["current"]), None)
    stated = _STATED_YEARS.search("\n".join(sections.get("top", []) + sections.get("other", [])))
    companies = unique(j["company"] for j in jobs if j["company"] and not j["current"])
    current_company = current["company"] if current else None
    return ExtractedProfile(
        email=email[0].lower() if email else None,
        phone=phone,
        linkedin_url=_profile_url("linkedin.com/in/", haystack),
        github_url=_profile_url("github.com/", haystack),
        current_designation=current["title"] if current else None,
        current_company=current_company,
        total_experience=float(stated[1]) if stated else _years_worked([j["span"] for j in jobs if j["span"]]),
        previous_companies=[c for c in companies if c != current_company],
        technical_skills=_skills(text, sections.get("skills", [])),
        education=_entries(sections.get("education", [])),
        certifications=_entries(sections.get("certifications", [])),
    )
