"""Export cleaned BibTeX, GB/T 7714, IEEE, APA citations and standalone HTML/Markdown reports."""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import date
import re
from typing import Iterable, List, Optional, Set

from .layout import AuthorLimit, Layout
from .matcher import contains_cjk, extract_surname
from .models import CitationEntry, VerificationReport, VerificationStatus

STOPWORDS = {
    "a",
    "an",
    "the",
    "of",
    "for",
    "in",
    "on",
    "to",
    "with",
    "and",
    "via",
    "towards",
    "toward",
    "using",
}


def generate_clean_key(entry: CitationEntry, used_keys: Set[str]) -> str:
    """Generate a standardized BibTeX key like 'vaswani2017attention'."""
    surname = extract_surname(entry.authors[0]) if entry.authors else "ref"
    surname = re.sub(r"[^a-z0-9]", "", surname) or "ref"
    year = re.sub(r"[^a-z0-9]", "", (entry.year or "nd").lower()) or "nd"
    words = re.findall(r"[A-Za-z0-9]+", entry.title.lower())
    keyword = next((w for w in words if w not in STOPWORDS and len(w) >= 3), "paper")
    base = f"{surname}{year}{keyword}"
    key = base
    suffix = 2
    while key in used_keys:
        key = f"{base}_{suffix}"
        suffix += 1
    used_keys.add(key)
    return key


def latex_escape(text: str) -> str:
    """Escape literal text once, including data returned by external services."""
    chars = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(chars.get(c, "\\" + c if c in "#$%&_{}" else c) for c in text)


def _tex_quotes(text: str) -> str:
    """Use TeX's paired quote glyphs instead of a literal ASCII double quote."""
    parts = []
    opening = True
    for char in text:
        if char == '"':
            parts.append("``" if opening else "''")
            opening = not opening
        else:
            parts.append(char)
    return "".join(parts)


def format_bibtex_entry(entry: CitationEntry, key_override: Optional[str] = None) -> str:
    """Keep original TeX grouping, accents and extra fields when the data hasn't changed."""
    from .parser import normalize_doi, _parse_bibtex_fields, clean_latex_text, split_bibtex_authors

    key = key_override or entry.key
    if re.search(r'[\s,{}"\\%#()]', key) or not key:
        raise ValueError(f"引用键 {key!r} 含不支持的字符，请修改或启用统一命名。")
    raw = (entry.raw_text or "").strip()
    original = _parse_bibtex_fields(raw.partition(",")[2][:-1]) if raw.startswith("@") else {}

    def field(name, value):
        if not value:
            return None
        old = original.get(name)
        if old and clean_latex_text(old) == value:
            return re.sub(r"(?<!\\)([&%#_])", r"\\\1", old) if "$" not in old else old
        return latex_escape(value)

    authors = original.get("author", "")
    if not authors or split_bibtex_authors(authors) != entry.authors:
        authors = " and ".join(latex_escape(a) for a in entry.authors)
    elif "$" not in authors:
        authors = re.sub(r"(?<!\\)([&%#_])", r"\\\1", authors)
    if entry.truncated_authors and authors and not authors.lower().endswith(" and others"):
        authors += " and others"
    venue = "booktitle" if entry.entry_type in {"inproceedings", "incollection", "conference"} else "journal"
    if entry.entry_type in {"phdthesis", "mastersthesis"}:
        publisher_field = "school"
    elif entry.entry_type == "techreport":
        publisher_field = "institution"
    else:
        publisher_field = "publisher"
    # Keep an unusual but pre-existing publisher field name on these entry types.
    if (
        publisher_field != "publisher"
        and original.get("publisher")
        and not original.get(publisher_field)
    ):
        publisher_field = "publisher"
    fields = {
        "title": field("title", entry.title),
        "author": authors,
        venue: field(venue, entry.venue),
        "year": entry.year,
        "volume": entry.volume,
        "number": entry.number,
        "pages": re.sub(r"[-–—]+", "--", entry.pages or ""),
        publisher_field: field(publisher_field, entry.publisher),
        "doi": entry.doi or original.get("doi"),
        "eprint": original.get("eprint") or entry.arxiv_id,
        "url": None if entry.doi and normalize_doi(entry.url) == entry.doi else entry.url,
        "eventdate": entry.event_date,
        "eventtitle": field("eventtitle", entry.event_name) if entry.event_name != entry.venue else None,
        "venue": field("venue", entry.event_location),
        "address": field("address", entry.publisher_place) if "location" not in entry.extra_fields else None,
    }
    for name, value in entry.extra_fields.items():
        if name == "journaltitle" and venue == "booktitle":
            continue
        if name == "journaltitle" and venue == "journal" and entry.venue:
            fields.pop("journal", None)
            value = field(name, entry.venue)
        if name == "date" and entry.year and re.match(r"^\d{4}", value):
            value = entry.year + value[4:]
        if name not in fields or (not fields[name] and name in {"eventtitle", publisher_field}):
            fields[name] = value
    body = ",\n".join(f"  {k:<10} = {{{v}}}" for k, v in fields.items() if v)
    return f"@{entry.entry_type}{{{key},\n{body}\n}}"


def export_bibtex(entries: Iterable[CitationEntry], normalize_keys: bool = False) -> str:
    entries = list(entries)
    used: Set[str] = set()
    keys = [generate_clean_key(e, used) if normalize_keys else e.key for e in entries]
    if len(set(keys)) != len(keys):
        raise ValueError("存在重复引用键，请修改原键或启用统一命名并同步更新正文。")
    mapping = dict(zip((e.key for e in entries), keys))
    blocks = []
    for e, key in zip(entries, keys):
        if normalize_keys and e.extra_fields.get("crossref") in mapping:
            e = e.model_copy(deep=True)
            e.extra_fields["crossref"] = mapping[e.extra_fields["crossref"]]
        blocks.append(format_bibtex_entry(e, key))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _split_name_parts(name: str) -> tuple[str, List[str]]:
    """Return (surname, given_parts) for Western names."""
    name = name.strip()
    if not name:
        return "", []
    if "," in name:
        last, rest = [p.strip() for p in name.split(",", 1)]
        given = [p for p in re.split(r"\s+", rest) if p]
        return last, given
    parts = [p for p in re.split(r"\s+", name) if p]
    if len(parts) == 1:
        return parts[0], []
    return parts[-1], parts[:-1]


def _given_initials(given: List[str], *, periods: bool = True) -> str:
    """Initials for Western given names, preserving hyphenated names.

    ``Mei-Ling`` becomes ``M.-L.`` and ``Hans Jürgen`` becomes ``H. J.``.
    With ``periods=False`` (GB/T 7714) the same names become ``M-L`` and ``H J``.
    """
    rendered_parts: List[str] = []
    for part in given:
        hyphen_parts: List[str] = []
        for segment in part.split("-"):
            tokens = [t for t in re.split(r"[.\s]+", segment) if t]
            if tokens:
                initials = " ".join(t[0].upper() + ("." if periods else "") for t in tokens)
                hyphen_parts.append(initials)
        if hyphen_parts:
            rendered_parts.append("-".join(hyphen_parts))
    return " ".join(rendered_parts)


def _format_authors(entry: CitationEntry, style: str, limit: AuthorLimit) -> str:
    names = entry.authors
    if not names:
        return ""
    abbreviated = entry.truncated_authors
    apa_ellipsis = False
    if limit == "auto":
        if style == "gbt7714":
            limit = 3
        elif style == "ieee" and (len(names) > 6 or abbreviated):
            limit = 1
        elif style == "apa":
            # APA 7 keeps the last author after an ellipsis.
            abbreviated = False
            if len(names) > 20:
                names = names[:19] + names[-1:]
                apa_ellipsis = True
    if isinstance(limit, int) and len(names) > limit:
        names = names[:limit]
        abbreviated = True

    chinese = style == "gbt7714" and contains_cjk(entry.title)
    formatted = []
    for name in names:
        if chinese or contains_cjk(name):
            formatted.append(name.strip())
            continue
        last, given = _split_name_parts(name)
        initials = _given_initials(given, periods=style != "gbt7714")
        if style == "gbt7714":
            formatted.append(f"{last.upper()} {initials}".strip())
        elif style == "ieee":
            formatted.append(f"{initials} {last}".strip())
        else:
            formatted.append(f"{last}, {initials}".strip(", "))

    if style == "gbt7714":
        if abbreviated:
            formatted.append("等" if chinese else "et al")
        return ", ".join(formatted)
    if abbreviated:
        return ", ".join(formatted) + (" et al." if style == "ieee" else ", et al.")
    if len(formatted) == 1:
        return formatted[0]
    if apa_ellipsis:
        return ", ".join(formatted[:-1]) + ", … " + formatted[-1]
    if style == "ieee" and len(formatted) == 2:
        return " and ".join(formatted)
    conjunction = ", and " if style == "ieee" else ", & "
    return ", ".join(formatted[:-1]) + conjunction + formatted[-1]


def _gbt_spans(entry: CitationEntry, layout: Layout, authors: str) -> List[Span]:
    """Format a citation according to GB/T 7714-2015."""
    doc_code = "[C]" if entry.entry_type in {"inproceedings", "conference"} else "[J]"
    if entry.entry_type in {"book", "incollection"}:
        doc_code = "[M]"

    doc_code = {
        "phdthesis": "[D]",
        "mastersthesis": "[D]",
        "techreport": "[R]",
        "misc": "[EB/OL]",
        "online": "[EB/OL]",
    }.get(entry.entry_type, doc_code)
    parts = [f"{authors}."] if authors else []
    title = entry.title.rstrip(" .")
    runs = []
    italic = layout.italic_venue("gbt7714")
    host_in_venue = (doc_code == "[C]" or entry.entry_type == "incollection") and bool(entry.venue)
    if host_in_venue:
        parts.append(f"{title}{doc_code}//")
        runs.append((" ".join(parts), False))
        runs.append((entry.venue.rstrip(" ."), italic))
        runs.append((".", False))
    else:
        parts.append(f"{title}{doc_code}.")
        runs.append((" ".join(parts), False))
        if entry.venue:
            runs.extend([(" ", False), (entry.venue, italic)])

    publication = ": ".join(x for x in (entry.publisher_place, entry.publisher) if x)
    event = ", ".join(x for x in (entry.event_location, entry.event_date) if x)
    issue = f"({entry.number})" if entry.number else ""
    vol = (entry.volume or "") + issue
    date = (
        entry.year if not entry.event_date or not entry.year or entry.year not in entry.event_date else None
    )
    main = ", ".join(x for x in (event, publication, date, vol) if x)
    pages = ", ".join(x for x in (entry.pages, entry.article_number) if x)
    details = ": ".join(x for x in (main, pages) if x)
    if details:
        separator = ", " if entry.venue and not host_in_venue else " "
        runs.append((separator + details + ".", False))
    elif entry.venue and not host_in_venue and not entry.venue.endswith("."):
        runs.append((".", False))
    return runs


def format_gbt7714(entry: CitationEntry, index: int) -> str:
    return _plain(citation_spans(entry, index, "gbt7714"))


# Each span stores literal text and its italic flag. Never locate a venue by
# searching the final string: the same words may also occur in the title.
Span = tuple[str, bool]


@dataclass(frozen=True)
class IEEEOptions:
    show_location: bool = False
    show_date: bool = False
    show_issue: bool = True


def _meeting_date(value, year):
    if not value or value == year:
        return year
    months = ("Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.", "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec.")

    def render(part):
        if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", part):
            d = date.fromisoformat(part if len(part) == 10 else part + "-01")
            day = f" {d.day}," if len(part) == 10 else ""
            return f"{months[d.month-1]}{day} {d.year}"
        return part

    try:
        start, _, end = value.partition("/")
        if end and start[:7] == end[:7] and len(start) == len(end) == 10:
            a, b = date.fromisoformat(start), date.fromisoformat(end)
            result = f"{months[a.month-1]} {a.day}–{b.day}, {a.year}"
        else:
            result = render(start) + ("–" + render(end) if end and end != start else "")
    except ValueError:
        return year
    if year and year not in result:
        return f"{result}, {year}"
    return result


def _visible_entry(e, style, ieee, fields):
    """Project onto output fields without altering the record used for verification."""
    visible = fields.get
    proceedings = e.entry_type in {"conference", "inproceedings"}
    chapter = e.entry_type == "incollection"
    book = e.entry_type == "book"
    publisher_default = (
        book
        or (proceedings and style != "ieee")
        or (chapter and style in {"apa", "gbt7714"})
        or e.entry_type in {"phdthesis", "mastersthesis", "techreport"}
    )
    venue = e.venue
    url = e.url
    # arXiv's standard BibTeX export has eprint/archivePrefix but no journal or url.
    arxiv_doi = (e.doi or "").lower().startswith("10.48550/arxiv")
    if not venue and e.arxiv_id and (not e.doi or arxiv_doi):
        venue = f"arXiv preprint arXiv:{e.arxiv_id}"
        if not url and not e.doi:
            url = f"https://arxiv.org/abs/{e.arxiv_id}"
    if venue and e.year and (style == "ieee" or not visible("year", True)):
        if proceedings or chapter:
            venue = venue.removeprefix(e.year + " ")
        venue = venue.removesuffix(" " + e.year).strip() or None
    article = e.article_number
    pages = e.pages
    if (
        not article
        and pages
        and (
            re.fullmatch(r"e\d+", pages, re.I)
            or ((e.doi or "").lower().startswith("10.3390/") and pages.isdigit())
        )
    ):
        article = pages
    if pages and article and pages.casefold() == article.casefold():
        pages = None
    location = (
        e.event_location
        if proceedings and visible("event_location", style == "ieee" and ieee.show_location)
        else None
    )
    date = e.event_date if proceedings and visible("event_date", style == "ieee" and ieee.show_date) else None
    if location and visible("venue", True) and venue and location.casefold() in venue.casefold():
        location = None
    return e.model_copy(
        update={
            "authors": e.authors if visible("authors", True) else [],
            "year": e.year if visible("year", True) else None,
            "venue": venue if visible("venue", True) else None,
            "volume": e.volume if visible("volume", True) else None,
            "number": e.number if visible("number", style != "ieee" or ieee.show_issue) else None,
            "event_location": location,
            "event_date": date,
            "pages": pages if visible("pages", True) else None,
            "article_number": article if visible("article_number", True) else None,
            "publisher": e.publisher if visible("publisher", publisher_default) else None,
            "url": url,
            "publisher_place": (
                e.publisher_place
                if visible("publisher_place", style == "gbt7714" and (book or proceedings or chapter))
                else None
            ),
        }
    )


def _ieee_pages(e):
    pages = re.sub(r"^pp?\.\s*", "", e.pages or "", flags=re.I)
    parts = []
    if pages:
        pages = re.sub(r"(?<=\d)\s*[-–—]+\s*(?=\d)", "–", pages)
        parts.append(("pp. " if "–" in pages or "," in pages else "p. ") + pages)
    if e.article_number:
        parts.append("Art. no. " + e.article_number)
    return ", ".join(parts)


def citation_spans(
    e: CitationEntry, index: int, style: str, ieee=IEEEOptions(), layout=Layout()
) -> List[Span]:
    style = style.lower().strip()
    if style in {"gb", "gb/t7714"}:
        style = "gbt7714"
    label = layout.label(index, style)
    prefix = [(label + " ", False)] if label else []
    fields = layout.fields_for(index)
    show_link = fields.get("doi", layout.doi != "hidden") if e.doi else fields.get("url", True)
    if not e.title:
        identifier = e.paper_url if show_link else None
        return prefix + [(identifier or e.key, False)]
    e = _visible_entry(e, style, ieee, fields)
    authors = _format_authors(e, style, layout.author_overrides.get(index, layout.author_limit))
    if style == "gbt7714":
        runs = _gbt_spans(e, layout, authors)
    else:
        runs = _article_spans(e, style, layout, fields, authors)
    link = layout.reference_link(e, style) if show_link else ""
    if link:
        runs.append((" " + link, False))
    return prefix + runs


def _article_spans(e, style, layout, fields, authors):
    book = e.entry_type == "book"
    proceedings = e.entry_type in {"inproceedings", "conference", "incollection"}
    runs: List[Span] = []

    def add(text, italic=False):
        if text:
            runs.append((text, italic))

    if style == "ieee":
        if authors:
            add(authors + ", ")
        details = [
            f"vol. {e.volume}" if e.volume else "",
            f"no. {e.number}" if e.number else "",
            _ieee_pages(e),
            e.year,
        ]
        publication = ": ".join(x for x in (e.publisher_place, e.publisher) if x)
        if proceedings:
            when = _meeting_date(e.event_date, e.year)
            details = [e.event_location, publication, when, *details[:-1]]
        elif publication and not book:
            details.insert(0, publication)
        more = any(details) or e.venue or (book and publication)
        if book:
            add(e.title, True)
            if publication:
                add(". " + publication)
        else:
            title = e.title.rstrip(" .,")
            # IEEE does not add a comma/period after titles ending in ? or !.
            ending = "" if title.endswith(("?", "!")) else ("," if more else ".")
            add(f'"{title}{ending}"')
        if e.venue:
            add(" in " if proceedings else " ")
            venue = e.venue.rstrip(" ,")
            if proceedings:
                venue = re.sub(r"^(?:in\s+)+", "", venue, flags=re.I)
                venue = re.sub(r"^proceedings of (?:the )?", "Proc. ", venue, flags=re.I)
            add(venue, layout.italic_venue(style))
        if any(details):
            add(", " if e.venue or book else " ")
            add(", ".join(d for d in details if d))
        if (more or book) and not runs[-1][0].endswith("."):
            add(".")
    elif style == "apa":
        year = f"({e.year or 'n.d.'})." if fields.get("year", True) else ""
        if authors:
            add(authors if authors.endswith(".") else authors + ".")
            if year:
                add(" " + year)
            add(" ")
        add(e.title, book)
        if not e.title.endswith((".", "?", "!")):
            add(".")
        if not authors and year:
            add(" " + year)
        if e.venue:
            add(" In " if proceedings else " ")
            add(e.venue, layout.italic_venue(style))
        source = bool(e.venue)
        if e.volume:
            add(", " if source else " ")
            add(e.volume, True)
            source = True
        if e.number:
            add(("" if e.volume else (", " if source else " ")) + f"({e.number})")
            source = True
        if e.pages:
            pages = e.pages.replace("-", "–")
            if proceedings:
                add(f" (pp. {pages})")
            else:
                add((", " if source else " ") + pages)
            source = True
        if e.article_number:
            add((", " if source else " ") + "Article " + e.article_number)
            source = True
        for value in (e.event_location, e.event_date):
            if value:
                add((", " if source else " ") + value)
                source = True
        if source and not runs[-1][0].endswith("."):
            add(".")
        publication = ": ".join(x for x in (e.publisher_place, e.publisher) if x)
        if publication:
            add(" " + publication.rstrip(".") + ".")
    else:
        raise ValueError(f"Unsupported citation style: {style}")
    return runs


def _plain(spans):
    return "".join(value for value, _ in spans)


def format_ieee(entry: CitationEntry, index: int, ieee=IEEEOptions()) -> str:
    return _plain(citation_spans(entry, index, "ieee", ieee))


def format_apa(entry: CitationEntry) -> str:
    return _plain(citation_spans(entry, 1, "apa"))


def export_formatted_text(
    entries: Iterable[CitationEntry], style: str = "gbt7714", ieee=IEEEOptions(), layout=Layout()
) -> str:
    return "".join(_plain(citation_spans(e, i, style, ieee, layout)) + "\n" for i, e in enumerate(entries, 1))


def export_latex(
    entries: Iterable[CitationEntry],
    style="gbt7714",
    normalize_keys=False,
    ieee=IEEEOptions(),
    layout=Layout(),
) -> str:
    """Numbered bibliography for pasting directly into a LaTeX document."""
    entries = list(entries)
    used: Set[str] = set()
    lines = [r"\begin{thebibliography}{" + str(len(entries)) + "}"]
    # LaTeX supplies the list labels through the document class.
    body_layout = layout.model_copy(update={"numbering": "none"})
    for i, e in enumerate(entries, 1):
        key = generate_clean_key(e, used) if normalize_keys else e.key
        if not re.fullmatch(r"[\w.:+/-]+", key) or (not normalize_keys and key in used):
            raise ValueError("引用键重复或含特殊字符，请修改或启用统一命名。")
        used.add(key)
        spans = citation_spans(e, i, style, ieee, body_layout)
        parts = []
        for value, italic in spans:
            literal = _tex_quotes(latex_escape(value))
            parts.append(r"\textit{" + literal + "}" if italic else literal)
        lines.append(r"\bibitem{" + key + "} " + "".join(parts))
    return "\n".join(lines + [r"\end{thebibliography}", ""])


STATUS_LABELS = {
    VerificationStatus.UNVERIFIED: ("未能核实", "#475569", "#e2e8f0"),
    VerificationStatus.VERIFIED: ("已验证", "#15803d", "#dcfce7"),
    VerificationStatus.MISMATCH: ("信息偏差", "#b45309", "#fef3c7"),
    VerificationStatus.PREPRINT_PUBLISHED: ("预印本已正式发表", "#1d4ed8", "#dbeafe"),
    VerificationStatus.SUSPECTED_HALLUCINATION: ("疑似幻觉 / 未收录", "#b91c1c", "#fee2e2"),
    VerificationStatus.SKIPPED_CJK: ("中文文献（已跳过）", "#475569", "#f1f5f9"),
}


def _report_details(entry: CitationEntry) -> str:
    fields = [
        ("类型", entry.publication_type),
        ("DOI", entry.doi or "未提供"),
        ("作者", "、".join(entry.authors)),
        ("来源", entry.venue),
        ("出版年", entry.year),
        ("卷", entry.volume),
        ("期", entry.number),
        ("页码", entry.pages),
        ("会议", entry.event_name if entry.event_name != entry.venue else None),
        ("会议日期", entry.event_date),
        ("举办地", entry.event_location),
        ("出版者", entry.publisher),
        ("出版地", entry.publisher_place),
    ]
    body = "".join(f"<div><b>{label}</b> {html.escape(value)}</div>" for label, value in fields if value)
    if entry.paper_url:
        body += f'<a class="paper" href="{html.escape(entry.paper_url)}" target="_blank" rel="noopener noreferrer">打开文献 ↗</a>'
    else:
        body += "<div>未提供文献链接</div>"
    return f'<div class="metadata">{body}</div>'


def export_html_report(report: VerificationReport) -> str:
    """Render a clean, self-contained HTML verification report."""
    s = report.summary
    cards_html: List[str] = []
    for r in report.results:
        label, fg, bg = STATUS_LABELS[r.status]
        if r.duplicate_of:
            label += f" · 与第 {r.duplicate_of} 条可能重复"
        diffs_html = ""
        if r.diffs:
            rows = []
            for d in r.diffs:
                rows.append(
                    f"<tr><td><code>{html.escape(d.field)}</code></td>"
                    f"<td class='old'>{html.escape(d.original or '(缺失)')}</td>"
                    f"<td class='new'>{html.escape(d.suggested or '')}</td>"
                    f"<td>{html.escape(d.reason)}</td></tr>"
                )
            diffs_html = (
                "<table class='diff-table'><thead><tr>"
                "<th>字段</th><th>原文</th><th>更新后</th><th>说明</th>"
                "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
            )
        link_html = (
            f" · <a href='{html.escape(r.matched_url)}' target='_blank' rel='noopener'>查看候选记录</a>"
            if r.matched_url
            and r.matched_url != r.cleaned.paper_url
            and re.match(r"^https?://", r.matched_url, re.I)
            else ""
        )
        cards_html.append(
            f"<div class='card'>"
            f"<div class='card-head'>"
            f"<span class='badge' style='color:{fg};background:{bg}'>{label}</span>"
            f"<span class='key'>[{r.index}] {html.escape(r.original.key)}</span>"
            f"</div>"
            f"<h3>{html.escape(r.cleaned.title or r.cleaned.doi or r.cleaned.arxiv_id or '(无标题)')}</h3>"
            f"{_report_details(r.cleaned)}"
            f"<p class='summary'>{html.escape(r.summary)}{link_html}</p>"
            f"<small>{html.escape('不可用 · ' + ', '.join(r.failed_sources) if r.failed_sources else '')}</small>"
            f"{diffs_html}"
            f"</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>CiteGuard 参考文献核查报告</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 32px 16px; }}
  .wrap {{ max-width: 960px; margin: 0 auto; }}
  h1 {{ margin: 0 0 8px; font-size: 24px; }}
  .meta {{ color: #64748b; font-size: 13px; margin-bottom: 24px; }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 24px; }}
  .stat {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }}
  .stat .num {{ font-size: 24px; font-weight: 700; }}
  .stat .lbl {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
  .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px 20px; margin-bottom: 14px; }}
  .card-head {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }}
  .badge {{ font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; }}
  .key {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; color: #64748b; }}
  .card h3 {{ margin: 0 0 8px; font-size: 16px; line-height: 1.4; }}
  .metadata {{ display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;margin:12px 0;font-size:14px;overflow-wrap:anywhere }}
  .metadata b {{color:#516473}}
  .paper {{background:#096a5e;color:white;padding:7px 12px;border-radius:6px;text-decoration:none}}
  .summary {{ margin: 0 0 10px; font-size: 14px; color: #334155; }}
  .summary a {{ color: #2563eb; text-decoration: none; }}
  .diff-table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 10px; }}
  .diff-table th, .diff-table td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; vertical-align: top; }}
  .diff-table th {{ background: #f8fafc; font-weight: 600; }}
  .old {{ color: #b91c1c; }}
  .new {{ color: #15803d; font-weight: 500; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>CiteGuard 参考文献核查报告</h1>
  <div class="meta">生成时间：{html.escape(str(report.metadata.get("generated_at", "")))} · 共核查 {s.total} 条文献</div>
  <div class="stats">
    <div class="stat"><div class="num" style="color:#15803d">{s.verified}</div><div class="lbl">已验证</div></div>
    <div class="stat"><div class="num" style="color:#b45309">{s.mismatch}</div><div class="lbl">信息偏差</div></div>
    <div class="stat"><div class="num" style="color:#1d4ed8">{s.preprint_published}</div><div class="lbl">预印本已发表</div></div>
    <div class="stat"><div class="num" style="color:#b91c1c">{s.suspected_hallucination}</div><div class="lbl">疑似幻觉/未收录</div></div>
    <div class="stat"><div class="num" style="color:#475569">{s.skipped_cjk}</div><div class="lbl">中文跳过</div></div>
    <div class="stat"><div class="num">{s.unverified}</div><div class="lbl">未能核实</div></div>
  </div>
  {"".join(cards_html)}
</div>
</body>
</html>"""
