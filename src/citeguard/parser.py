"""Robust zero-dependency BibTeX and plain-text reference list parser."""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from .models import CitationEntry

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9+]+)", re.IGNORECASE)
ARXIV_RE = re.compile(
    r"(?:arXiv[:\s/]+|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")

STANDARD_FIELDS = {
    "title",
    "author",
    "year",
    "journal",
    "booktitle",
    "volume",
    "number",
    "pages",
    "publisher",
    "doi",
    "eprint",
    "url",
}

_DEFAULT_BIBTEX_STRINGS = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "may": "May",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}

# Combining marks used by LaTeX accent commands (\", \', \^, \c, ...).
_ACCENT_MARKS = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    ".": "\u0307",
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "r": "\u030a",
    "c": "\u0327",
    "k": "\u0328",
    "d": "\u0323",
    "b": "\u0331",
}

# LaTeX control words that stand for non-ASCII letters.
_LATEX_LETTERS = {
    "ss": "ß",
    "SS": "SS",
    "ae": "æ",
    "AE": "Æ",
    "oe": "œ",
    "OE": "Œ",
    "aa": "å",
    "AA": "Å",
    "o": "ø",
    "O": "Ø",
    "l": "ł",
    "L": "Ł",
    "i": "ı",
    "j": "ȷ",
    "dh": "ð",
    "DH": "Ð",
    "th": "þ",
    "TH": "Þ",
    "ng": "ŋ",
    "NG": "Ŋ",
}
_LATEX_LETTER_RE = re.compile(
    r"\\("
    + "|".join(sorted((re.escape(k) for k in _LATEX_LETTERS), key=len, reverse=True))
    + r")(?![A-Za-z])(?:\{\})?"
)
_ACCENT_BASE = r"(?:\\[ij]|[A-Za-z])"
_SYMBOL_ACCENT_RE = re.compile(
    r"\\([`'\"^~=.])\s*\{?\s*(" + _ACCENT_BASE + r")\s*\}?"
)
_LETTER_ACCENT_RE = re.compile(r"\\([uvHrckdb])\s*\{\s*(" + _ACCENT_BASE + r")\s*\}")
_SPACE_ACCENT_RE = re.compile(r"\\([uvHrckdb])\s+(" + _ACCENT_BASE + r")")


def _combine_accent(match: "re.Match[str]") -> str:
    # \i and \j are dotless bases for accented i/j.
    base = match.group(2)[-1]
    return unicodedata.normalize("NFC", base + _ACCENT_MARKS[match.group(1)])


def _decode_latex_accents(text: str) -> str:
    """Turn BibTeX/LaTeX accent commands such as {\\"o} or \\'e into Unicode."""
    text = _SYMBOL_ACCENT_RE.sub(_combine_accent, text)
    text = _LETTER_ACCENT_RE.sub(_combine_accent, text)
    text = _SPACE_ACCENT_RE.sub(_combine_accent, text)
    return _LATEX_LETTER_RE.sub(lambda m: _LATEX_LETTERS[m.group(1)], text)


def clean_latex_text(value: str) -> str:
    """Strip outer braces/quotes and decode common LaTeX escapes for matching."""
    text = value.strip()
    # Collapse whitespace/newlines
    text = re.sub(r"\s+", " ", text)
    # Turn TeX accents into real characters before grouping braces are removed.
    text = _decode_latex_accents(text)
    # Remove LaTeX commands like \emph{...}, \textbf{...}
    text = re.sub(r"\\(?:emph|textbf|textit|textrm|texttt|text)\{([^{}]*)\}", r"\1", text)
    # Common escaped punctuation
    replacements = {
        r"\&": "&",
        r"\%": "%",
        r"\_": "_",
        r"\#": "#",
        r"\$": "$",
        "``": '"',
        "''": '"',
        "--": "-",
        "---": "-",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    # Remove remaining grouping braces used for capitalization protection
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", text).strip()


def normalize_doi(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    m = DOI_RE.search(raw.strip())
    if not m:
        return None
    value = m.group(1).rstrip(".,;")
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    return value


def extract_arxiv_id(*texts: Optional[str]) -> Optional[str]:
    for t in texts:
        if not t:
            continue
        m = ARXIV_RE.search(t)
        if m:
            return re.sub(r"v\d+$", "", m.group(1), flags=re.IGNORECASE)
    return None


def split_bibtex_authors(raw_author: str) -> List[str]:
    """Split a BibTeX author field on top-level 'and'."""
    if not raw_author:
        return []
    parts = []
    start = depth = 0
    for match in re.finditer(r"\\.|[{}]|\s+and\s+", raw_author, re.I):
        token = match.group()
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        elif depth == 0 and token.strip().lower() == "and":
            parts.append(raw_author[start : match.start()])
            start = match.end()
    parts.append(raw_author[start:])
    authors: List[str] = []
    for part in parts:
        cleaned = clean_latex_text(part).strip(" ,;")
        if cleaned and cleaned.lower() != "others":
            authors.append(cleaned)
    return authors


def _find_matching_delimiter(text: str, start: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _parse_bibtex_fields(body: str, strings: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Parse key = value pairs inside a BibTeX entry body."""
    fields: Dict[str, str] = {}
    i = 0
    n = len(body)

    while i < n:
        # Skip whitespace and commas
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break

        # Read field name
        name_start = i
        while i < n and (body[i].isalnum() or body[i] in "_-"):
            i += 1
        field_name = body[name_start:i].strip().lower()
        if not field_name:
            i += 1
            continue

        # Skip whitespace to '='
        while i < n and body[i] in " \t\r\n":
            i += 1
        if i >= n or body[i] != "=":
            # Skip to next comma
            while i < n and body[i] != ",":
                i += 1
            continue
        i += 1  # consume '='

        # Parse concatenated values separated by '#'
        value_parts: List[str] = []
        while i < n:
            while i < n and body[i] in " \t\r\n":
                i += 1
            if i >= n:
                break

            if body[i] == "{":
                end = _find_matching_delimiter(body, i, "{", "}")
                if end == -1:
                    value_parts.append(body[i + 1 :].strip())
                    i = n
                    break
                value_parts.append(body[i + 1 : end])
                i = end + 1
            elif body[i] == '"':
                end = i + 1
                depth = 0
                while end < n:
                    if body[end] == "\\" and end + 1 < n:
                        end += 2
                        continue
                    if body[end] == "{":
                        depth += 1
                    elif body[end] == "}":
                        depth = max(0, depth - 1)
                    elif body[end] == '"' and depth == 0:
                        break
                    end += 1
                value_parts.append(body[i + 1 : end])
                i = end + 1
            else:
                val_start = i
                while i < n and body[i] not in ",#\r\n":
                    i += 1
                token = body[val_start:i].strip()
                if strings and token.lower() in strings:
                    value_parts.append(strings[token.lower()])
                else:
                    value_parts.append(token)

            while i < n and body[i] in " \t\r\n":
                i += 1
            if i < n and body[i] == "#":
                i += 1
                continue
            break

        fields[field_name] = "".join(value_parts).strip()

    return fields


def parse_bibtex(text: str) -> List[CitationEntry]:
    """Parse all BibTeX entries from text, expanding @string macros and ignoring @comment/@preamble."""
    entries: List[CitationEntry] = []
    strings: Dict[str, str] = dict(_DEFAULT_BIBTEX_STRINGS)
    i = 0
    n = len(text)

    while i < n:
        at_idx = text.find("@", i)
        if at_idx == -1:
            break

        # Read entry type
        j = at_idx + 1
        while j < n and text[j].isalpha():
            j += 1
        entry_type = text[at_idx + 1 : j].strip().lower()

        while j < n and text[j] in " \t\r\n":
            j += 1
        if j >= n or text[j] not in "{(":
            i = at_idx + 1
            continue

        open_ch = text[j]
        close_ch = "}" if open_ch == "{" else ")"
        end_idx = _find_matching_delimiter(text, j, open_ch, close_ch)
        if end_idx == -1:
            raise ValueError(f"第 {text.count(chr(10), 0, at_idx)+1} 行附近的 BibTeX 括号未闭合。")

        raw_entry = text[at_idx : end_idx + 1]
        inner = text[j + 1 : end_idx].strip()
        i = end_idx + 1

        if entry_type == "string":
            strings.update(_parse_bibtex_fields(inner, strings))
            continue

        if entry_type in {"comment", "preamble", ""}:
            continue

        # Split citation key from field body
        comma_idx = inner.find(",")
        if comma_idx == -1:
            raise ValueError("BibTeX 条目缺少引用键后的逗号。")
        key = inner[:comma_idx].strip()
        body = inner[comma_idx + 1 :]
        fields = _parse_bibtex_fields(body, strings)

        title = clean_latex_text(fields.get("title", ""))
        authors = split_bibtex_authors(fields.get("author", ""))
        year_raw = clean_latex_text(fields.get("year") or fields.get("date", ""))
        year_match = YEAR_RE.search(year_raw)
        year = year_match.group(1) if year_match else (year_raw or None)

        venue_raw = fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle") or ""
        venue = clean_latex_text(venue_raw) or None

        doi = normalize_doi(clean_latex_text(fields.get("doi") or fields.get("url", "")))
        arxiv_id = extract_arxiv_id(
            fields.get("eprint"),
            fields.get("journal"),
            fields.get("url"),
            fields.get("note"),
        )
        if (
            not arxiv_id
            and fields.get("archiveprefix", "").strip().lower() == "arxiv"
            and fields.get("eprint")
        ):
            arxiv_id = extract_arxiv_id("arXiv:" + fields["eprint"])

        extra = {k: v for k, v in fields.items() if k not in STANDARD_FIELDS}
        if "eventlocation" in extra:
            extra.pop("eventlocation", None)

        if entry_type in {"phdthesis", "mastersthesis"}:
            publisher_raw = fields.get("school") or fields.get("publisher")
            if fields.get("school"):
                extra.pop("school", None)
        elif entry_type == "techreport":
            publisher_raw = fields.get("institution") or fields.get("publisher")
            if fields.get("institution"):
                extra.pop("institution", None)
        else:
            publisher_raw = fields.get("publisher")

        event_loc_raw = fields.get("venue") or fields.get("eventlocation")
        event_name_raw = fields.get("eventtitle")
        event_date_raw = fields.get("eventdate")
        pub_place_raw = fields.get("location") or fields.get("address")

        entries.append(
            CitationEntry(
                key=key or f"ref_{len(entries) + 1}",
                entry_type=entry_type,
                title=title,
                authors=authors,
                year=year,
                venue=venue,
                volume=clean_latex_text(fields["volume"]) if "volume" in fields else None,
                number=clean_latex_text(fields["number"]) if "number" in fields else None,
                pages=clean_latex_text(fields["pages"]).replace("--", "-") if "pages" in fields else None,
                event_location=clean_latex_text(event_loc_raw) if event_loc_raw else None,
                event_name=clean_latex_text(event_name_raw) if event_name_raw else None,
                event_date=clean_latex_text(event_date_raw) if event_date_raw else None,
                publisher_place=clean_latex_text(pub_place_raw) if pub_place_raw else None,
                truncated_authors=bool(re.search(r"\band\s+others$", fields.get("author", ""), re.I)),
                publisher=clean_latex_text(publisher_raw) if publisher_raw else None,
                doi=doi,
                arxiv_id=arxiv_id,
                url=fields.get("url", "").strip() or None,
                extra_fields=extra,
                raw_text=raw_entry,
            )
        )

    return entries


def _journal_parts(text):
    """Separate journal names from trailing volume(issue), pages or article IDs."""
    match = re.fullmatch(
        r"(.+?)(?:[,，]\s*|\s+)(?:vol\.\s*)?(\d+[A-Za-z]?)"
        r"(?:\s*\(([^)]+)\))?(?:\s*[,，:：]\s*(?:pp?\.\s*)?([\w.]+(?:\s*[-–—]+\s*[\w.]+)?))?",
        text.strip(" ."),
        re.I,
    )
    if match and (match[3] or match[4] or not YEAR_RE.fullmatch(match[2])):
        return match.groups()
    return None


def _reference_authors(value):
    """Recognize semicolon-separated surname, initials lists and broken IEEE exports."""
    value = (
        re.sub(r"\s+(?:and|&)\s+", " ", value.strip(" .,"))
        if re.search(r",\s+and\s+[A-Z](?:\.[A-Z])*\.?$", value)
        else value
    )
    if ";" in value:
        return [part.strip(" .,") for part in value.split(";") if part.strip(" .,")]
    pairs = re.fullmatch(r"(?:[^,]+,\s*(?:[A-ZÀ-Þ]\.?\s*){1,4},\s*)+[^,]+,\s*(?:[A-ZÀ-Þ]\.?\s*){1,4}", value)
    if pairs:
        tokens = [part.strip() for part in value.split(",")]
        return [f"{a}, {b}" for a, b in zip(tokens[::2], tokens[1::2])]
    parts = [a.strip() for a in re.split(r",|\band\b|&", value) if a.strip()]
    # A previous export shifted each initial onto the next family name.
    if (
        len(parts) >= 2
        and re.fullmatch(r"[A-Z](?:\.[A-Z])*\.?", parts[-1])
        and not re.search(r"\.", parts[0])
    ):
        names = [parts[0]]
        for piece in parts[1:-1]:
            match = re.fullmatch(r"((?:[A-ZÀ-Þ]\.\s*)+)(.+)", piece)
            if not match:
                break
            names[-1] += ", " + match[1].strip()
            names.append(match[2])
        else:
            names[-1] += ", " + parts[-1]
            return names
    return parts


_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_DATES = re.compile(
    rf",\s*((?:\d{{1,2}}(?:\s+{_MONTH})?\s*[-–—]\s*)?\d{{1,2}}\s+{_MONTH}\s+\d{{4}}"
    rf"|{_MONTH}(?:\s+\d{{1,2}}(?:\s*[-–—]\s*(?:{_MONTH}\s+)?\d{{1,2}})?)?(?:,?\s+\d{{4}})?"
    r"|\d{4}-\d{2}-\d{2}(?:/\d{4}-\d{2}-\d{2})?)$",
    re.I,
)


def split_proceedings(value, year):
    value = re.sub(r"^(?:in\s+)+", "", value.strip(" .,"), flags=re.I)
    value = re.sub(r"\s*;\s*pp?\.?\s*$", "", value, flags=re.I)
    match = _DATES.search(value)
    event_date = None
    if match:
        event_date = match[1]
        if year and not YEAR_RE.search(event_date):
            event_date += ", " + year
        value = value[: match.start()]
    # Keep commas within a conference title, e.g. "Data, Systems and AI (DSAI)".
    boundary = value.rfind("), ")
    start = boundary + 1 if boundary != -1 else value.find(", ")
    if start != -1:
        return value[:start], value[start + 2 :], event_date
    return value, None, event_date


def _publisher_reference(text):
    """Parse publisher lists of the form 'Last, A.; Last, B. Title. Venue ...'."""
    author = r"[^,;]{1,80},\s*(?:[A-ZÀ-Þ]\.(?:-|\s(?=[A-ZÀ-Þ]\.))?){1,6}"
    match = re.match(rf"^({author}(?:;\s*{author})*(?:;?\s+et al\.)?)\s+(.+)$", text)
    if not match:
        return None
    names, rest = match.groups()
    if re.match(r"^\((?:\d{4}|n\.d\.)\)", rest):
        return None
    parts = re.split(r"\.\s+(?=In\s+)", rest, maxsplit=1, flags=re.I)
    if len(parts) == 2:
        title, tail = parts
        info = re.split(r";\s*pp?\.\s*", tail, maxsplit=1, flags=re.I)
        return names, title, info[0], None, info[1].rstrip(" .") if len(info) > 1 else None
    journal = re.match(r"(.+?)\.\s+(.+?)\s+((?:19|20)\d{2}),\s*(\d+),\s*([\w–—-]+)(?:\.|$)", rest)
    if journal:
        title, venue, yr, volume, pages = journal.groups()
        return names, title, venue + " " + yr, volume, pages
    return None


_APA_ABBREV_RE = re.compile(
    r"(?:^|[\s(\[/])(?:"
    r"e\.g|i\.e|vs|cf|al|etc|dr|mr|mrs|ms|prof|st|no|vol|fig|eq|inc|ltd|corp|dept|univ|ed|eds|pp|ch|sec|"
    r"approx|est|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|u\.s|u\.k|u\.s\.a|ph\.d|"
    r"(?:[A-Z]\.)+[A-Z]"
    r")$",
    re.I,
)


def _split_apa_title_and_rest(text: str) -> Optional[Tuple[str, str]]:
    """Split an APA title from trailing venue/publisher while preserving abbreviations and ?/!."""
    for match in re.finditer(r"([.?!])(?:\s+|$)", text):
        punct = match.group(1)
        before = text[: match.start()]
        after = text[match.end() :].strip()
        if punct in {"?", "!"}:
            return text[: match.start() + 1].strip(), after
        if not after:
            return before.strip(" .,"), ""
        if _APA_ABBREV_RE.search(before):
            continue
        return before.strip(" .,"), after
    return None


def _parse_single_plaintext_line(line: str, idx: int) -> Optional[CitationEntry]:
    """Heuristically parse one plain-text reference line (IEEE, APA, GB/T 7714, etc.)."""
    raw = line.strip()
    if not raw or re.fullmatch(r"(?:references|bibliography|参考文献)[:：]?", raw, re.I):
        return None

    # Strip leading numbering like [1], 1., (1)
    cleaned = re.sub(r"^\s*(?:\[\d+\]|\(\d+\)|\d+\.(?!\d))\s*", "", raw).strip()
    cleaned = re.sub(r"\s*\[(?:CrossRef|PubMed|Google Scholar|PMC)\]", "", cleaned, flags=re.I)
    doi = normalize_doi(cleaned)
    arxiv_id = extract_arxiv_id(cleaned)

    if doi:
        cleaned = re.sub(
            r"(?:https?://(?:dx\.)?doi\.org/|doi\s*[:：]?\s*)?10\.\d{4,9}/\S+", "", cleaned, flags=re.I
        ).strip()
    cleaned = cleaned.strip(" ;")
    if not cleaned and not doi:
        return None
    if (doi and not cleaned.strip(" .,;")) or (
        arxiv_id
        and re.fullmatch(r"(?:https?://)?(?:www\.)?" + ARXIV_RE.pattern + r"(?:\.pdf)?", cleaned, re.I)
    ):
        return CitationEntry(key=f"ref_{idx}", doi=doi, arxiv_id=arxiv_id, raw_text=raw)
    url_match = re.search(r"https?://[^\s]+", cleaned)
    url = url_match.group().rstrip(".,;") if url_match else None
    if url:
        cleaned = cleaned.replace(url_match.group(), "").strip()
    year_matches = YEAR_RE.findall(ARXIV_RE.sub("", cleaned))
    year = year_matches[-1] if year_matches else None

    title = ""
    authors: List[str] = []
    venue: Optional[str] = None

    entry_type = "article"
    publisher = publisher_place = event_location = event_date = None
    truncated = False
    volume = number = pages = None
    # Pattern 1: Quoted title (IEEE style: Authors, "Title," Venue, Year.)
    quote_match = re.search(r'[“"]([^”"]+)[”"]', cleaned)
    publisher_ref = _publisher_reference(cleaned) if not quote_match else None
    if publisher_ref:
        names, title, venue, volume, pages = publisher_ref
        truncated = bool(re.search(r"\bet al\.$", names, re.I))
        names = re.sub(r";?\s+et al\.$", "", names, flags=re.I)
        authors = _reference_authors(names)
        date_match = YEAR_RE.findall(venue)
        if date_match:
            year = date_match[-1]
    elif quote_match:
        title = quote_match.group(1).strip(" .,")
        before = cleaned[: quote_match.start()].strip(" .,")
        after = cleaned[quote_match.end() :].strip(" .,")
        if before:
            truncated = bool(re.search(r"\bet al\.?$", before, re.I))
            before = re.sub(r",?\s+et al\.?$", "", before, flags=re.I)
            authors = _reference_authors(before)
        if after:
            venue_part = re.split(
                r",\s*(?:vol\.|no\.|pp?\.|Art\. no\.|(?:19|20)\d{2}(?!-))",
                after,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            venue = venue_part.strip(" ,") or None
            if re.match(r"^(vol\.|pp?\.|no\.|(?:19|20)\d{2}(?:,|$))", after, re.I):
                venue = None
            without_pages = re.sub(r"\bpp?\.\s*[\w–—-]+", "", after, flags=re.I)
            dates = YEAR_RE.findall(without_pages)
            if dates:
                year = dates[-1]
            vol = re.search(r"\bvol\.\s*([\w-]+)", after, re.I)
            issue = re.search(r"(?:^|[,;]\s*)no\.\s*([\w-]+)", after, re.I)
            page = re.search(r"\b(?:pp?\.|Art\. no\.)\s*([\w–—-]+)", after, re.I)
            volume, number, pages = [m[1] if m else None for m in (vol, issue, page)]
    else:
        # Pattern 2: GB/T 7714 style: Authors. Title[J]. Journal, Year...
        gbt_match = re.search(
            r"^(.+?)\.\s*([^.\[]+?)\s*\[([JCMDRP]/[A-Z]+|[JCMDRP])\](?:\.|//)\s*(.*)$", cleaned
        )
        if gbt_match:
            author_str, title_str, _doc_type, rest = gbt_match.groups()
            entry_type = {"C": "inproceedings", "M": "book", "D": "phdthesis", "R": "techreport"}.get(
                _doc_type[0], "article"
            )
            truncated = bool(re.search(r"(?:等|et al\.?)$", author_str, re.I))
            pub_match = None
            if entry_type == "inproceedings":
                pub_match = re.search(r"(?:[,，]|\.)\s*((?:19|20)\d{2})(?:\s*[:：]\s*([\w–—-]+))?\.?$", rest)
            if entry_type == "inproceedings" and pub_match:
                year, pages = pub_match.groups()
                rest = rest[: pub_match.start()]
                if ". " in rest and pub_match[0].lstrip().startswith(","):
                    rest, publisher = rest.rsplit(". ", 1)
                    if ": " in publisher:
                        publisher_place, publisher = publisher.split(": ", 1)
            published = YEAR_RE.search(ARXIV_RE.sub("", rest)) if entry_type != "inproceedings" else None
            if published:
                year = published.group()
            details = re.search(
                r"\b(?:19|20)\d{2}\s*[,，]\s*([\w-]+)(?:\(([^)]+)\))?(?:\s*[:：]\s*([\w–—-]+))?", rest
            )
            if details and entry_type != "inproceedings":
                year = details[0][:4]
                volume, number, pages = details.groups()
            title = title_str.strip(" .,")
            authors = [a.strip() for a in re.split(r",|，|、|\band\b", author_str) if a.strip()]
            # GB/T puts the family name before the initials.
            authors = [
                re.sub(r"^([A-ZÀ-ÖØ-Þ'-]{2,})\s+([A-Z](?:\s?[A-Z])*)$", r"\1, \2", a)
                for a in authors
                if a.lower() not in {"等", "et al"}
            ]
            venue = (
                rest if entry_type == "inproceedings" else re.split(r"[,，]", rest, maxsplit=1)[0]
            ).strip(" .") or None
            if not pages:
                page = re.search(r"[:：]\s*(\d+\s*[-–—]\s*\d+)", rest)
                pages = page[1] if page else None
        else:
            # Pattern 3: APA / generic period-separated: Authors (Year). Title. Venue.
            apa_head = re.match(r"^(.+?)\s*\((\d{4}[a-z]?|n\.d\.)\)\.\s*(.+)$", cleaned, re.I)
            apa_split = _split_apa_title_and_rest(apa_head.group(3)) if apa_head else None
            if apa_head and apa_split:
                author_str, apa_year_raw, _ = apa_head.groups()
                title_str, rest = apa_split
                year_digits = re.match(r"(\d{4})", apa_year_raw)
                year = year_digits.group(1) if year_digits else None
                title = title_str.strip(" ,") if title_str.endswith(("?", "!")) else title_str.strip(" .,")
                authors = [
                    a.strip()
                    for a in re.split(r",?\s*&\s*|\s+and\s+|,\s+(?=[^,]+,\s*[A-Z]\.)", author_str)
                    if a.strip()
                ]
                rest = rest.strip(" .")
                if rest.startswith("In "):
                    entry_type = "inproceedings"
                    details = re.match(r"In (.+?)(?: \(pp?\.\s*([\w–—-]+)\))?(?:\.\s+(.+))?$", rest)
                    if details:
                        venue, pages, publisher = details.groups()
                else:
                    details = _journal_parts(rest)
                    if details:
                        venue, volume, number, pages = details
                    else:
                        venue = rest or None
            else:
                # Fallback: split by periods and take the longest middle segment as title
                segments = [s.strip() for s in re.split(r"\.\s+", cleaned) if s.strip()]
                if len(segments) >= 2:
                    authors = _reference_authors(segments[0].replace("，", ","))
                    title = segments[1].strip(" .,")
                    if len(segments) >= 3:
                        venue = segments[2].strip(" .,")
                else:
                    title = cleaned

    if venue and venue.lower().startswith("in ") and ";" in venue:
        # A book title may be followed by "Publisher: City" in publisher exports.
        book = re.fullmatch(r"in\s+(.+?);\s*([^:;]+):\s*([^;]+)", venue, re.I)
        if book:
            entry_type = "incollection"
            venue, publisher, publisher_place = book.groups()
            if year:
                publisher_place = publisher_place.removesuffix(", " + year)
            if year:
                venue = venue.removesuffix(" " + year)
    if venue and venue.lower().startswith("in "):
        entry_type = "inproceedings"
        venue, event_location, event_date = split_proceedings(venue, year)
    if venue and year and entry_type == "article" and venue.endswith(" " + year):
        venue = venue[: -(len(year) + 1)].strip()
    if venue and entry_type == "article":
        details = _journal_parts(venue)
        if details:
            venue, v, n, pp = details
            volume, number, pages = volume or v, number or n, pages or pp
    if not title:
        title = cleaned
    if not title.strip(" .,-") and not (doi or arxiv_id):
        return None

    return CitationEntry(
        key=f"ref_{idx}",
        entry_type=entry_type,
        publisher=publisher,
        publisher_place=publisher_place,
        event_location=event_location,
        event_date=event_date,
        url=url,
        truncated_authors=truncated,
        volume=volume,
        number=number,
        pages=pages,
        article_number=pages if re.search(r"\bArt\. no\.", cleaned, re.I) else None,
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        doi=doi,
        arxiv_id=arxiv_id,
        raw_text=raw,
    )


def parse_plaintext_references(text: str) -> List[CitationEntry]:
    """Parse a multi-line plain-text reference list into CitationEntry items."""
    entries: List[CitationEntry] = []
    raw_lines = text.splitlines()
    marker = r"(?:\[\d+\]|\(\d+\)|\d+\.\s)"

    idx = 0
    while idx < len(raw_lines) and not raw_lines[idx].strip():
        idx += 1
    if idx < len(raw_lines) and re.fullmatch(
        r"(?:references|bibliography|参考文献)[:：]?", raw_lines[idx].strip(), re.I
    ):
        idx += 1
        while idx < len(raw_lines) and not raw_lines[idx].strip():
            idx += 1

    remaining = raw_lines[idx:]
    non_empty = [ln.strip() for ln in remaining if ln.strip()]
    if not non_empty:
        return []

    if re.match(marker, non_empty[0]):
        joined = []
        for line in non_empty:
            if re.match(marker, line):
                joined.append(line)
            else:
                joined[-1] += " " + line
        lines = joined
    else:
        blocks: List[List[str]] = []
        current: List[str] = []
        for ln in remaining:
            stripped = ln.strip()
            if stripped:
                current.append(stripped)
            elif current:
                blocks.append(current)
                current = []
        if current:
            blocks.append(current)
        if len(blocks) >= 2 and any(len(b) > 1 for b in blocks):
            lines = [" ".join(b) for b in blocks]
        else:
            lines = non_empty

    for line in lines:
        entry = _parse_single_plaintext_line(line, len(entries) + 1)
        if entry:
            entries.append(entry)
    return entries


def parse_references(text: str) -> Tuple[List[CitationEntry], str]:
    """Auto-detect BibTeX vs plain-text references and parse them.

    Returns (entries, detected_format) where detected_format is 'bibtex' or 'plaintext'.
    """
    text = text.lstrip("\ufeff")
    if re.search(r"@\w+\s*[\{\(]", text):
        bib_entries = parse_bibtex(text)
        return bib_entries, "bibtex"
    return parse_plaintext_references(text), "plaintext"
