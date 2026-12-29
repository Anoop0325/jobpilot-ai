"""Turns job listings into plain text and structured requirements, using rules only."""
import re
from html import unescape
from html.parser import HTMLParser

_BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in _BLOCKS:
            self.out.append("\n• " if tag == "li" else "\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    text = re.sub(r"[ \u00a0]+", " ", "".join(parser.out).replace("\x00", ""))
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"•\s*\n+", "• ", re.sub(r"\n{2,}", "\n", text)).strip()


_YEARS = re.compile(
    r"(?<![\d.$])(\d{1,2})(?:\.\d)?\s*(?:\+\s*)?(?:(?:-|–|—|to)\s*(\d{1,2})(?:\.\d)?\s*)?\+?\s*(?:years?|yrs?)\b", re.I)
_BOAST = re.compile(r"\b(we|our|us)\b[^.\n]{0,40}$|\bover (the )?(last|past)\b[^.\n]{0,10}$|\b(last|past)\s*$", re.I)


def experience_range(text: str) -> tuple[float | None, float | None]:
    """The overall requirement: of all "N years ... experience" mentions, the one asking for the most."""
    best: tuple[float, float | None] | None = None
    for m in _YEARS.finditer(text):
        before, after = text[max(0, m.start() - 60):m.start()], text[m.end():m.end() + 80]
        line_start = before.split("\n")[-1]
        requirement = re.fullmatch(r"\s*[•*-]\s*(at least|minimum( of)?|min\.?)?\s*", line_start, re.I) \
            and re.match(r"\s*(in|of|as|at|working|with)\b", after, re.I)  # "• 6+ years in marketing"
        if not requirement and not re.search(r"\bexp(erience|\.|\b)", line_start + " " + after.split("\n")[0], re.I):
            continue
        if _BOAST.search(before):
            continue
        low, high = float(m[1]), float(m[2]) if m[2] else None
        if re.search(r"\b(up ?to|less than|under|max(imum)?)\s*$", before, re.I) and high is None:
            low, high = 0.0, low
        if low > 20 or (high is not None and high < low):
            continue
        if best is None or low > best[0]:
            best = (low, high)
    return best or (None, None)


_PAY = re.compile(r'class="pay-range"[^>]*>(.*?)</div>', re.S)


def greenhouse_salary(html: str) -> tuple[int | None, int | None, str | None]:
    """Reads Greenhouse's pay block. Used only when there is one yearly range with a currency code."""
    blocks = _PAY.findall(html)
    if len(blocks) != 1:
        return None, None, None
    text = unescape(re.sub(r"<[^>]+>", " ", blocks[0]))
    amounts = [int(a.replace(",", "")) for a in re.findall(r"\d[\d,]*", re.sub(r"\.\d\d\b", "", text))]
    currency = re.search(r"\b[A-Z]{3}\b", text)
    if len(amounts) != 2 or not currency or not 1000 <= amounts[0] <= amounts[1]:
        return None, None, None
    return amounts[0], amounts[1], currency[0]
