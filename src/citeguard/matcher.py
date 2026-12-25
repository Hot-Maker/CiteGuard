"""Fuzzy citation matching, CJK detection, classification, and field diffing."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import List, Optional, Set, Tuple

from .models import (
    CandidateRecord,
    CitationEntry,
    FieldDiff,
    VerificationResult,
    VerificationStatus,
)

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
PREPRINT_HINT_RE = re.compile(r"\b(arxiv|biorxiv|medrxiv|preprint|corr)\b", re.IGNORECASE)
_LATIN_FOLDS = str.maketrans(
    {
        "ø": "o",
        "Ø": "o",
        "ð": "d",
        "Ð": "d",
        "þ": "th",
        "Þ": "th",
        "ß": "ss",
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "ł": "l",
        "Ł": "l",
        "đ": "d",
        "Đ": "d",
        "ı": "i",
        "İ": "i",
    }
)
_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "phd", "md"}
_SURNAME_PARTICLES = {
    "van",
    "von",
    "de",
    "del",
    "della",
    "der",
    "den",
    "da",
    "di",
    "du",
    "la",
    "le",
    "el",
    "al",
    "st",
    "san",
    "santa",
    "dos",
    "das",
    "ter",
    "ten",
    "te",
}
_SUPPLEMENTAL_FIELDS = (
    "doi",
    "volume",
    "number",
    "pages",
    "article_number",
    "publisher",
    "publisher_place",
    "event_name",
    "event_location",
    "event_date",
    "arxiv_id",
    "url",
)
_SOURCE_MERGE_PRIORITY = {"crossref": 0, "openalex": 1, "dblp": 2, "arxiv": 3}


def contains_cjk(text: str) -> bool:
    """Return True if text contains CJK characters (e.g., Chinese titles)."""
    if not text:
        return False
    cjk_chars = len(CJK_RE.findall(text))
    return cjk_chars >= 2


def normalize_for_match(text: str) -> str:
    """Normalize text for accent-insensitive, punctuation-free similarity matching."""
    if not text:
        return ""
    folded = text.translate(_LATIN_FOLDS)
    decomposed = unicodedata.normalize("NFKD", folded)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_only.lower()
    alnum = re.sub(r"[\W_]", " ", lowered)
    return re.sub(r"\s+", " ", alnum).strip()


def title_similarity(a: str, b: str) -> float:
    """Blend SequenceMatcher ratio and token Jaccard similarity for robust title matching."""
    na = normalize_for_match(a)
    nb = normalize_for_match(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    ta = set(na.split())
    tb = set(nb.split())
    jaccard = len(ta & tb) / max(1, len(ta | tb))
    return round(0.65 * seq + 0.35 * jaccard, 4)


def _surname_core(normalized_surname: str) -> str:
    """Strip leading nobiliary particles from multi-word surnames for fallback matching."""
    words = normalized_surname.split()
    while len(words) > 1 and words[0] in _SURNAME_PARTICLES:
        words.pop(0)
    return " ".join(words)


def extract_surname(author: str) -> str:
    """Extract normalized author surname from 'Last, First' or 'First Last'."""
    cleaned = author.strip()
    if not cleaned:
        return ""
    if "," in cleaned:
        surname = cleaned.split(",", 1)[0].strip()
        tokens = surname.split()
        while len(tokens) > 1 and normalize_for_match(tokens[-1]) in _NAME_SUFFIXES:
            tokens.pop()
        return normalize_for_match(" ".join(tokens))

    tokens = cleaned.split()
    while len(tokens) > 1 and normalize_for_match(tokens[-1]) in _NAME_SUFFIXES:
        tokens.pop()
    if not tokens:
        return ""
    start = len(tokens) - 1
    while start > 1 and normalize_for_match(tokens[start - 1]) in _SURNAME_PARTICLES:
        start -= 1
    return normalize_for_match(" ".join(tokens[start:]))


def _surnames_match(a: str, b: str) -> bool:
    sa = extract_surname(a)
    sb = extract_surname(b)
    if not sa or not sb:
        return False
    return sa == sb or _surname_core(sa) == _surname_core(sb)


def author_similarity(orig_authors: List[str], cand_authors: List[str]) -> float:
    """Compute overlap ratio of normalized author surnames (particle-tolerant)."""
    if not orig_authors or not cand_authors:
        return 0.0
    s_orig: Set[str] = {_surname_core(extract_surname(a)) for a in orig_authors if extract_surname(a)}
    s_cand: Set[str] = {_surname_core(extract_surname(a)) for a in cand_authors if extract_surname(a)}
    if not s_orig or not s_cand:
        return 0.0
    overlap = len(s_orig & s_cand)
    return round(overlap / min(len(s_orig), len(s_cand)), 4)


def is_entry_preprint(entry: CitationEntry) -> bool:
    if entry.arxiv_id and not entry.venue:
        return True
    if entry.venue and PREPRINT_HINT_RE.search(entry.venue):
        return True
    if entry.doi and "10.48550/arxiv" in entry.doi.lower():
        return True
    return False


def _is_short_venue_acronym(venue: str) -> bool:
    """Detect conference/journal abbreviations like CVPR, NeurIPS, ICLR, CoRL, SIGGRAPH."""
    v = venue.strip()
    if not v or " " in v or len(v) > 12:
        return False
    upper_count = sum(1 for ch in v if ch.isupper())
    return upper_count >= 2


def _anchor_reference(
    entry: CitationEntry, candidates: List[CandidateRecord]
) -> Tuple[str, List[str]]:
    """Derive reference title/authors from an identifier-matched anchor when input omits title."""
    if entry.title:
        return entry.title, entry.authors
    for cand in candidates:
        exact_id = (entry.doi and cand.doi and entry.doi.lower() == cand.doi.lower()) or (
            entry.arxiv_id and cand.arxiv_id and entry.arxiv_id == cand.arxiv_id
        )
        if exact_id and cand.title:
            return cand.title, entry.authors or cand.authors
    return entry.title, entry.authors


def _score_candidate(
    entry: CitationEntry,
    cand: CandidateRecord,
    ref_title: str = "",
    ref_authors: Optional[List[str]] = None,
) -> Tuple[float, float, float]:
    exact_id = (entry.doi and cand.doi and entry.doi.lower() == cand.doi.lower()) or (
        entry.arxiv_id and entry.arxiv_id == cand.arxiv_id
    )
    query_title = ref_title or entry.title
    query_authors = ref_authors if ref_authors is not None else entry.authors
    t_sim = 1.0 if not query_title and exact_id and cand.title else title_similarity(query_title, cand.title)
    a_sim = author_similarity(query_authors, cand.authors) if (query_authors and cand.authors) else 0.5
    pub_bonus = 0.04 if (not cand.is_preprint and cand.venue) else 0.0
    doi_bonus = 0.03 if (entry.doi and cand.doi and entry.doi.lower() == cand.doi.lower()) else 0.0
    combined = 0.72 * t_sim + 0.25 * a_sim + pub_bonus + doi_bonus
    return min(1.0, round(combined, 4)), t_sim, a_sim


def pick_best_candidate(
    entry: CitationEntry, candidates: List[CandidateRecord]
) -> Tuple[Optional[CandidateRecord], float, float, float]:
    """Select the highest-scoring candidate, preferring formally published versions when equivalent."""
    if not candidates:
        return None, 0.0, 0.0, 0.0

    ref_title, ref_authors = _anchor_reference(entry, candidates)
    scored = [(_score_candidate(entry, c, ref_title, ref_authors), c) for c in candidates]
    scored.sort(
        key=lambda item: (
            bool(
                entry.doi
                and item[1].doi
                and entry.doi.lower() == item[1].doi.lower()
                and item[0][1] >= 0.9
                and not is_entry_preprint(entry)
            ),
            item[0][0],
            not item[1].is_preprint,
            bool(item[1].doi),
            bool(item[1].event_date),
            item[1].source == "crossref",
        ),
        reverse=True,
    )
    (score, t_sim, a_sim), best = scored[0]
    return best, score, t_sim, a_sim


def _merge_equivalent_candidates(
    best: CandidateRecord, candidates: List[CandidateRecord]
) -> CandidateRecord:
    """Fill missing supplemental fields on `best` from other candidates of the same publication."""
    others = [c for c in candidates if c is not best and c.is_preprint == best.is_preprint]
    if not others:
        return best

    others.sort(key=lambda c: _SOURCE_MERGE_PRIORITY.get(c.source, 99))
    updates = {}
    for cand in others:
        same_doi = bool(best.doi and cand.doi and best.doi.lower() == cand.doi.lower())
        same_work = same_doi or (
            title_similarity(best.title, cand.title) >= 0.96
            and (not best.authors or not cand.authors or author_similarity(best.authors, cand.authors) >= 0.8)
            and (not best.year or not cand.year or best.year == cand.year)
        )
        if not same_work:
            continue
        for field_name in _SUPPLEMENTAL_FIELDS:
            if getattr(best, field_name) or field_name in updates:
                continue
            val = getattr(cand, field_name)
            if val:
                updates[field_name] = val

    return best.model_copy(update=updates) if updates else best


def _detect_candidate_conflict(
    entry: CitationEntry,
    best: CandidateRecord,
    candidates: List[CandidateRecord],
    t_sim: float,
    a_sim: float,
    same_doi: bool,
) -> Optional[str]:
    """Return a conflict explanation if `best` should not automatically update `entry`."""
    if (
        entry.doi
        and best.doi
        and not same_doi
        and not is_entry_preprint(entry)
        and any(
            c.doi and c.doi.lower() == entry.doi.lower() and title_similarity(c.title, entry.title) < 0.85
            for c in candidates
        )
    ):
        return "原文 DOI 指向另一篇文献，与候选标题存在冲突。请对照来源人工确认，已保留原文。"

    if same_doi and t_sim < 0.85:
        if contains_cjk(entry.title):
            return "该 DOI 在海外库中登记为外文标题，请对照原文人工确认，已保留原文。"
        return "原文 DOI 对应的权威记录与所填标题不一致。请对照来源人工确认，已保留原文。"

    if best.is_preprint and entry.venue and not is_entry_preprint(entry) and t_sim >= 0.90:
        return "仅检索到预印本记录，而原文标注了正式发表出处。请对照来源人工确认，已保留原文。"

    if (
        t_sim >= 0.90
        and entry.authors
        and best.authors
        and not same_doi
        and (a_sim < 0.65 or not _surnames_match(entry.authors[0], best.authors[0]))
    ):
        return "候选记录与原文的首位作者或作者列表存在冲突。请对照来源人工确认，已保留原文。"

    if entry.authors and best.authors and a_sim == 0 and t_sim >= 0.72:
        return "候选记录与原文的作者列表完全不匹配。请对照来源人工确认，已保留原文。"

    if 0.72 <= t_sim < 0.90 and (not same_doi or not entry.authors or not best.authors or a_sim < 0.5):
        return "候选记录与原文的标题、作者或版本存在冲突。请对照来源人工确认，已保留原文。"

    if (
        t_sim >= 0.90
        and not same_doi
        and not entry.authors
        and not entry.arxiv_id
        and len(normalize_for_match(entry.title).split()) <= 2
        and not entry.year
        and not entry.venue
    ):
        return "标题过短且缺少作者或年份信息，无法唯一确认文献，已保留原文。"

    return None


def _format_authors_preview(authors: List[str], limit: int = 4) -> str:
    if not authors:
        return ""
    if len(authors) <= limit:
        return "; ".join(authors)
    return "; ".join(authors[:limit]) + f" et al. ({len(authors)} authors)"


def evaluate_entry(
    index: int,
    entry: CitationEntry,
    candidates: List[CandidateRecord],
    sources_checked: List[str],
) -> VerificationResult:
    """Compare a CitationEntry against retrieved candidates and produce a VerificationResult."""
    if contains_cjk(entry.title) and not entry.doi:
        return VerificationResult(
            index=index,
            original=entry,
            status=VerificationStatus.SKIPPED_CJK,
            confidence=0.0,
            summary="检测到中文文献标题：海外开源学术库覆盖有限，已自动跳过以防误判为幻觉。",
            diffs=[],
            cleaned=entry.model_copy(deep=True),
            sources_checked=[],
        )

    best, score, t_sim, a_sim = pick_best_candidate(entry, candidates)

    same_doi = bool(best and best.doi and entry.doi and entry.doi.lower() == best.doi.lower())
    conflict_reason = (
        _detect_candidate_conflict(entry, best, candidates, t_sim, a_sim, same_doi) if best else None
    )
    if best and conflict_reason:
        return VerificationResult(
            index=index,
            original=entry,
            cleaned=entry.model_copy(deep=True),
            status=VerificationStatus.UNVERIFIED,
            matched_source=best.source,
            matched_url=best.url,
            title_similarity=t_sim,
            author_similarity=a_sim,
            sources_checked=sources_checked,
            summary=conflict_reason,
        )

    if best is None or t_sim < 0.72:
        return VerificationResult(
            index=index,
            original=entry,
            status=VerificationStatus.SUSPECTED_HALLUCINATION,
            confidence=0.0,
            title_similarity=t_sim,
            author_similarity=a_sim,
            summary="未检索到可靠匹配。可能未收录、标题有误或引用不存在，请查阅原文。",
            diffs=[],
            cleaned=entry.model_copy(deep=True),
            sources_checked=sources_checked,
        )

    best = _merge_equivalent_candidates(best, candidates)
    cleaned = entry.model_copy(deep=True)
    diffs: List[FieldDiff] = []
    has_material_mismatch = False

    # 1. Title check
    if best.title and normalize_for_match(entry.title) != normalize_for_match(best.title):
        has_material_mismatch = bool(entry.title)
        diffs.append(
            FieldDiff(
                field="title",
                original=entry.title,
                suggested=best.title,
                reason="请核对标题" if entry.title else "根据标识符补全标题",
                severity="warning" if entry.title else "info",
            )
        )
        cleaned.title = best.title

    # 2. Authors check
    if best.authors:
        if entry.authors and (a_sim < 0.65 or not _surnames_match(entry.authors[0], best.authors[0])):
            has_material_mismatch = True
            diffs.append(
                FieldDiff(
                    field="authors",
                    original=_format_authors_preview(entry.authors),
                    suggested=_format_authors_preview(best.authors),
                    reason=f"首位作者或作者列表不一致，姓氏重合度 ({int(a_sim * 100)}%)，请核对作者列表",
                    severity="error",
                )
            )
            cleaned.authors = best.authors
            cleaned.truncated_authors = False
        elif (
            not entry.authors
            or (
                (same_doi or (t_sim >= 0.98 and best.doi and not entry.doi))
                and best.source == "crossref"
                and best.authors != entry.authors
                and (
                    entry.truncated_authors
                    or (
                        len(entry.authors) == len(best.authors)
                        and all(_surnames_match(a, b) for a, b in zip(entry.authors, best.authors))
                        and sum(map(len, best.authors)) > sum(map(len, entry.authors))
                    )
                )
            )
            or (
                len(best.authors) > len(entry.authors)
                and all(_surnames_match(a, b) for a, b in zip(entry.authors, best.authors))
            )
        ):
            diffs.append(
                FieldDiff(
                    field="authors",
                    original=_format_authors_preview(entry.authors),
                    suggested=_format_authors_preview(best.authors),
                    reason="补全缺失的作者信息",
                    severity="info",
                )
            )
            cleaned.authors = best.authors
            cleaned.truncated_authors = False

    # 3. Year check
    if best.year:
        if entry.year and entry.year != best.year:
            has_material_mismatch = True
            diffs.append(
                FieldDiff(
                    field="year",
                    original=entry.year,
                    suggested=best.year,
                    reason=f"发表年份不一致（原文 {entry.year}，权威库 {best.year}）",
                    severity="error",
                )
            )
            cleaned.year = best.year
        elif not entry.year:
            diffs.append(
                FieldDiff(
                    field="year",
                    original=None,
                    suggested=best.year,
                    reason="补全缺失的发表年份",
                    severity="info",
                )
            )
            cleaned.year = best.year

    # 4. Preprint upgraded to formally published venue
    preprint_upgraded = is_entry_preprint(entry) and (not best.is_preprint) and bool(best.venue)
    if preprint_upgraded:
        if entry.doi and not best.doi and entry.doi.lower().startswith("10.48550/arxiv"):
            cleaned.doi = None
            diffs.append(FieldDiff(field="doi", original=entry.doi, reason="预印本 DOI 不属于正式版"))
        diffs.append(
            FieldDiff(
                field="venue",
                original=entry.venue or f"arXiv:{entry.arxiv_id}",
                suggested=best.venue,
                reason="该预印本已被正式期刊/会议录用发表，建议升级为正式版本",
                severity="warning",
            )
        )
        cleaned.venue = best.venue
        if best.entry_type:
            cleaned.entry_type = best.entry_type
    elif best.venue:
        if not entry.venue:
            diffs.append(
                FieldDiff(
                    field="venue",
                    original=None,
                    suggested=best.venue,
                    reason="补全缺失的期刊/会议名称",
                    severity="info",
                )
            )
            cleaned.venue = best.venue
        elif (
            entry.venue != best.venue
            and _is_short_venue_acronym(entry.venue)
            and (
                entry.venue.lower() in best.venue.lower()
                and entry.venue.lower() != best.venue.lower()
                or (
                    entry.venue.lower() in {"neurips", "nips"}
                    and "neural information processing systems" in best.venue.lower()
                )
                or entry.venue.lower()
                == "".join(w[0] for w in best.venue.lower().split() if w not in {"of", "on", "and", "the"})
            )
        ):
            diffs.append(
                FieldDiff(
                    field="venue",
                    original=entry.venue,
                    suggested=best.venue,
                    reason="可将简称展开为权威会议/期刊全称",
                    severity="info",
                )
            )
            cleaned.venue = best.venue
        else:
            v_sim = title_similarity(entry.venue, best.venue)
            if v_sim < 0.45:
                has_material_mismatch = True
                diffs.append(
                    FieldDiff(
                        field="venue",
                        original=entry.venue,
                        suggested=best.venue,
                        reason="期刊/会议名称与权威记录差异较大",
                        severity="warning",
                    )
                )
                cleaned.venue = best.venue

    # 5. DOI check / enrichment
    if best.doi:
        if entry.doi and entry.doi.lower() != best.doi.lower():
            has_material_mismatch = True
            diffs.append(
                FieldDiff(
                    field="doi",
                    original=entry.doi,
                    suggested=best.doi,
                    reason="DOI 与权威库不匹配",
                    severity="error",
                )
            )
            cleaned.doi = best.doi
        elif not entry.doi:
            diffs.append(
                FieldDiff(
                    field="doi",
                    original=None,
                    suggested=best.doi,
                    reason="自动补全权威 DOI",
                    severity="info",
                )
            )
            cleaned.doi = best.doi

    # 6. Volume / Number / Pages enrichment
    for field_name, label in (("volume", "卷号"), ("number", "期号"), ("pages", "页码")):
        cand_val = getattr(best, field_name)
        orig_val = getattr(entry, field_name)
        if cand_val and orig_val and re.sub("[-–—]+", "-", cand_val) != re.sub("[-–—]+", "-", orig_val):
            has_material_mismatch = True
            diffs.append(
                FieldDiff(
                    field=field_name, original=orig_val, suggested=cand_val, reason=f"{label}与来源记录不一致"
                )
            )
            setattr(cleaned, field_name, cand_val)
        elif cand_val and not orig_val:
            diffs.append(
                FieldDiff(
                    field=field_name,
                    original=None,
                    suggested=cand_val,
                    reason=f"自动补全缺失的{label}",
                    severity="info",
                )
            )
            setattr(cleaned, field_name, cand_val)

    if best.article_number:
        cleaned.article_number = best.article_number
    if (
        (same_doi or (t_sim >= 0.98 and not entry.doi and best.doi))
        and best.entry_type == "incollection"
        and best.venue
    ):
        cleaned.venue = best.venue
        cleaned.entry_type = best.entry_type
    if best.entry_type and (
        not entry.title
        or (
            entry.entry_type in {"article", "misc"}
            and best.entry_type in {"book", "incollection", "inproceedings"}
        )
        or (
            same_doi
            and best.source == "crossref"
            and best.entry_type == "article"
            and entry.entry_type in {"conference", "inproceedings"}
            and not best.is_preprint
        )
    ):
        cleaned.entry_type = best.entry_type
    for field, label in (
        ("publisher", "出版者"),
        ("publisher_place", "出版地"),
        ("event_name", "会议名称"),
        ("event_date", "会议日期"),
        ("event_location", "会议地点"),
    ):
        value = getattr(best, field)
        if value and not getattr(cleaned, field):
            setattr(cleaned, field, value)
            diffs.append(FieldDiff(field=field, suggested=value, reason=f"补全{label}", severity="info"))
    if (
        cleaned.entry_type in {"conference", "inproceedings"}
        and best.venue
        and best.event_location
        and entry.venue
    ):
        if normalize_for_match(entry.venue) == normalize_for_match(best.venue + " " + best.event_location):
            cleaned.venue = best.venue
    if cleaned.entry_type != entry.entry_type:
        type_provided = bool(entry.title and entry.publication_type != "类型待核实")
        diffs.append(
            FieldDiff(
                field="entry_type",
                original=entry.publication_type if type_provided else None,
                suggested=cleaned.publication_type,
                severity="warning" if type_provided else "info",
                reason="根据来源记录更新出版类型",
            )
        )
        has_material_mismatch = has_material_mismatch or type_provided
    if cleaned.doi and entry.url and entry.doi and entry.doi != cleaned.doi and entry.doi in entry.url:
        cleaned.url = "https://doi.org/" + cleaned.doi
        diffs.append(
            FieldDiff(field="url", original=entry.url, suggested=cleaned.url, reason="原链接指向不同的 DOI")
        )
    if best.url and not cleaned.url and not cleaned.doi:
        cleaned.url = best.url
        diffs.append(
            FieldDiff(field="url", original=None, suggested=best.url, reason="补全来源链接", severity="info")
        )

    if preprint_upgraded:
        status = VerificationStatus.PREPRINT_PUBLISHED
        summary = (
            f"检测到该 arXiv 预印本已在《{best.venue}》({best.year or 'N/A'}) 正式发表，已使用正式版信息。"
        )
    elif has_material_mismatch:
        status = VerificationStatus.MISMATCH
        summary = f"找到相近记录（来源：{best.source}），但存在 {sum(1 for d in diffs if d.severity in {'error', 'warning'})} 处关键信息偏差，已按匹配记录更新。"
    else:
        status = VerificationStatus.VERIFIED
        enrich_cnt = len(diffs)
        if enrich_cnt > 0:
            summary = f"找到匹配记录（来源：{best.source}），已更新 {enrich_cnt} 项信息。"
        else:
            summary = f"可比对字段一致（来源：{best.source}）。"

    return VerificationResult(
        index=index,
        original=entry,
        status=status,
        confidence=score,
        matched_source=best.source,
        matched_url=best.url,
        title_similarity=t_sim,
        author_similarity=a_sim,
        summary=summary,
        diffs=diffs,
        cleaned=cleaned,
        sources_checked=sources_checked,
    )
