"""Async academic metadata clients (Crossref, OpenAlex, arXiv, DBLP) with caching and polite rate limits."""

from __future__ import annotations

import asyncio
import random
import re
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

from . import __version__
from .cache import LocalCache
from .models import CandidateRecord
from .parser import normalize_doi

DEFAULT_USER_AGENT = f"CiteGuard/{__version__}"
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
_SOURCE_MIN_INTERVALS: Dict[str, float] = {
    "crossref": 0.0,
    "openalex": 0.0,
    "dblp": 0.4,
    "arxiv": 0.6,
}

PREPRINT_VENUES = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "ssrn",
    "preprint",
    "corr",
    "openreview",
)


def _is_preprint_venue(venue: Optional[str], doi: Optional[str] = None) -> bool:
    v = (venue or "").lower()
    d = (doi or "").lower()
    if any(re.search(rf"\b{tok}\b", v) for tok in PREPRINT_VENUES):
        return True
    if "10.48550/arxiv" in d or "10.1101/" in d:
        return True
    return False


def _reconstruct_openalex_venue(item: Dict[str, Any]) -> Optional[str]:
    primary = item.get("primary_location") or {}
    source = primary.get("source") or {}
    name = source.get("display_name")
    if name:
        return str(name).strip()
    return None


def _event_dates(event):
    dates = []
    for key in ("start", "end"):
        parts = (event.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and all(isinstance(n, int) for n in parts[0]):
            value = "-".join(f"{n:02d}" for n in parts[0])
            if value not in dates:
                dates.append(value)
    return "/".join(dates) or None


def _parse_crossref_item(item: Dict[str, Any]) -> CandidateRecord:
    titles = item.get("title") or []
    title = titles[0].strip() if titles else ""
    authors: List[str] = []
    for a in item.get("author") or []:
        given = (a.get("given") or "").strip()
        family = (a.get("family") or "").strip()
        if family and given:
            authors.append(f"{family}, {given}")
        elif family:
            authors.append(family)
        elif a.get("name"):
            authors.append(str(a["name"]).strip())

    year: Optional[str] = None
    for date_key in ("published-print", "published-online", "issued", "created"):
        parts = ((item.get(date_key) or {}).get("date-parts") or [[]])[0]
        if parts and parts[0]:
            year = str(parts[0])
            break

    containers = item.get("container-title") or []
    venue = containers[0].strip() if containers else None
    doi = normalize_doi(item.get("DOI"))
    cr_type = (item.get("type") or "").lower()
    entry_type = "inproceedings" if "proceedings" in cr_type else "article"
    if cr_type in {"book", "monograph"}:
        entry_type = "book"

    event = item.get("event") or {}
    if cr_type == "book-chapter":
        entry_type = "incollection"
        if len(containers) > 1:
            venue = containers[-1].strip()
    if venue and re.match(r"^Proceedings of (?:the )?.*\bConference\b", venue, re.I):
        entry_type = "inproceedings"
    if cr_type == "posted-content":
        entry_type = "misc"
    if event.get("name") and not venue and entry_type == "inproceedings":
        venue = event["name"]
    return CandidateRecord(
        source="crossref",
        event_name=event.get("name"),
        event_location=event.get("location"),
        event_date=_event_dates(event),
        publisher_place=item.get("publisher-location"),
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        entry_type=entry_type,
        volume=str(item["volume"]).strip() if item.get("volume") else None,
        number=str(item["issue"]).strip() if item.get("issue") else None,
        pages=str(item.get("page") or item.get("article-number") or "").strip() or None,
        article_number=str(item.get("article-number") or "").strip() or None,
        publisher=str(item["publisher"]).strip() if item.get("publisher") else None,
        doi=doi,
        url=f"https://doi.org/{doi}" if doi else item.get("URL"),
        is_preprint=_is_preprint_venue(venue, doi) or cr_type == "posted-content",
    )


def _parse_openalex_item(item: Dict[str, Any]) -> CandidateRecord:
    title = (item.get("display_name") or item.get("title") or "").strip()
    authors: List[str] = []
    for auth in item.get("authorships") or []:
        author_obj = auth.get("author") or {}
        name = (author_obj.get("display_name") or "").strip()
        if name:
            authors.append(name)

    year = str(item["publication_year"]) if item.get("publication_year") else None
    venue = _reconstruct_openalex_venue(item)
    doi = normalize_doi(item.get("doi"))
    biblio = item.get("biblio") or {}
    first_page = biblio.get("first_page")
    last_page = biblio.get("last_page")
    pages = None
    if first_page and last_page and first_page != last_page:
        pages = f"{first_page}-{last_page}"
    elif first_page:
        pages = str(first_page)

    oa_type = (item.get("type") or "").lower()
    source_type = ((item.get("primary_location") or {}).get("source") or {}).get("type")
    entry_type = (
        "inproceedings"
        if source_type == "conference"
        or "proceedings" in oa_type
        or (venue and "conference" in venue.lower())
        else "article"
    )
    is_preprint = oa_type == "preprint" or _is_preprint_venue(venue, doi)

    return CandidateRecord(
        source="openalex",
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        entry_type=entry_type,
        volume=str(biblio["volume"]).strip() if biblio.get("volume") else None,
        number=str(biblio["issue"]).strip() if biblio.get("issue") else None,
        pages=pages,
        doi=doi,
        url=f"https://doi.org/{doi}" if doi else item.get("id"),
        is_preprint=is_preprint,
    )


def _parse_arxiv_xml(xml_text: str) -> List[CandidateRecord]:
    records: List[CandidateRecord] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError("Invalid arXiv response") from exc
    if root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("Unexpected arXiv response")

    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "arxiv": "http://arxiv.org/schemas/atom",
    }
    for entry in root.findall("atom:entry", ns):
        title_el = entry.find("atom:title", ns)
        title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
        if title.lower() == "error":
            raise ValueError("arXiv query failed")
        if not title:
            continue

        authors: List[str] = []
        for a_el in entry.findall("atom:author/atom:name", ns):
            if a_el.text and a_el.text.strip():
                authors.append(a_el.text.strip())

        pub_el = entry.find("atom:published", ns)
        year = pub_el.text[:4] if (pub_el is not None and pub_el.text and len(pub_el.text) >= 4) else None

        id_el = entry.find("atom:id", ns)
        entry_url = (id_el.text or "").strip() if id_el is not None else None
        arxiv_id = None
        if entry_url and "/abs/" in entry_url:
            arxiv_id = re.sub(r"v\d+$", "", entry_url.split("/abs/", 1)[1].strip())

        doi_el = entry.find("arxiv:doi", ns)
        doi = normalize_doi(doi_el.text) if (doi_el is not None and doi_el.text) else None

        jref_el = entry.find("arxiv:journal_ref", ns)
        jref = jref_el.text.strip() if (jref_el is not None and jref_el.text) else None

        venue = jref or (f"arXiv preprint arXiv:{arxiv_id}" if arxiv_id else "arXiv preprint")
        is_preprint = not bool(jref or (doi and "10.48550/arxiv" not in doi.lower()))

        records.append(
            CandidateRecord(
                source="arxiv",
                title=title,
                authors=authors,
                year=year,
                venue=venue,
                entry_type="article",
                doi=doi,
                arxiv_id=arxiv_id,
                url=f"https://doi.org/{doi}" if doi else entry_url,
                is_preprint=is_preprint,
            )
        )
    return records


def _parse_dblp_hits(data: Dict[str, Any]) -> List[CandidateRecord]:
    records: List[CandidateRecord] = []
    hits = (((data.get("result") or {}).get("hits") or {}).get("hit")) or []
    for hit in hits:
        info = hit.get("info") or {}
        title = (info.get("title") or "").strip().rstrip(".")
        if not title:
            continue

        raw_authors = (info.get("authors") or {}).get("author") or []
        if isinstance(raw_authors, dict):
            raw_authors = [raw_authors]
        authors: List[str] = []
        for a in raw_authors:
            if isinstance(a, dict) and a.get("text"):
                authors.append(re.sub(r"\s+\d{4}$", "", str(a["text"]).strip()))
            elif isinstance(a, str):
                authors.append(re.sub(r"\s+\d{4}$", "", a.strip()))

        venue = str(info.get("venue") or "").strip() or None
        year = str(info.get("year")).strip() if info.get("year") else None
        doi = normalize_doi(info.get("doi"))
        dblp_type = (info.get("type") or "").lower()
        entry_type = "inproceedings" if "conference" in dblp_type else "article"
        is_preprint = _is_preprint_venue(venue, doi) or "informal" in dblp_type

        records.append(
            CandidateRecord(
                source="dblp",
                title=title,
                authors=authors,
                year=year,
                venue=venue,
                entry_type=entry_type,
                volume=str(info["volume"]).strip() if info.get("volume") else None,
                number=str(info["number"]).strip() if info.get("number") else None,
                pages=str(info["pages"]).strip() if info.get("pages") else None,
                doi=doi,
                url=f"https://doi.org/{doi}" if doi else info.get("url"),
                is_preprint=is_preprint,
            )
        )
    return records


class AcademicAPIClient:
    """Async multi-source academic metadata client with per-source rate-limiting & SQLite caching."""

    def __init__(
        self,
        cache: Optional[LocalCache] = None,
        mailto: Optional[str] = None,
        concurrency: int = 5,
        timeout: float = 7.0,
        max_retries: int = 2,
        source_intervals: Optional[Dict[str, float]] = None,
    ):
        self.cache = cache or LocalCache()
        self.mailto = mailto
        limit = max(1, concurrency)
        self.semaphore = asyncio.Semaphore(limit)
        self._source_semaphores: Dict[str, asyncio.Semaphore] = {
            "crossref": asyncio.Semaphore(limit),
            "openalex": asyncio.Semaphore(limit),
            "dblp": asyncio.Semaphore(1),
            "arxiv": asyncio.Semaphore(1),
        }
        self._source_intervals: Dict[str, float] = dict(_SOURCE_MIN_INTERVALS)
        if source_intervals:
            self._source_intervals.update(source_intervals)
        self._last_request_at: Dict[str, float] = {}
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        ua = f"CiteGuard/{__version__} (mailto:{mailto})" if mailto else DEFAULT_USER_AGENT
        self.headers = {"User-Agent": ua, "Accept": "application/json"}

    @staticmethod
    def _source_for_url(url: str) -> str:
        if "api.crossref.org" in url:
            return "crossref"
        if "api.openalex.org" in url:
            return "openalex"
        if "dblp.org" in url:
            return "dblp"
        if "arxiv.org" in url:
            return "arxiv"
        return "other"

    @staticmethod
    def _retry_delay(resp: Optional[httpx.Response], attempt: int) -> float:
        if resp is not None:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    seconds = float(retry_after.strip())
                    if seconds > 0:
                        return min(5.0, max(0.2, seconds))
                except ValueError:
                    pass
        return min(4.0, 0.5 * (2**attempt) + random.uniform(0.0, 0.25))

    async def _request_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: Optional[Dict[str, Any]],
        headers: Dict[str, str],
        *,
        allow_404: bool = False,
    ) -> Optional[httpx.Response]:
        source = self._source_for_url(url)
        src_sem = self._source_semaphores.get(source)
        interval = self._source_intervals.get(source, 0.0)

        for attempt in range(self.max_retries + 1):
            try:
                if src_sem is not None:
                    async with src_sem:
                        if interval > 0:
                            elapsed = time.monotonic() - self._last_request_at.get(source, 0.0)
                            if elapsed < interval:
                                await asyncio.sleep(interval - elapsed)
                        async with self.semaphore:
                            self._last_request_at[source] = time.monotonic()
                            resp = await client.get(
                                url, params=params, headers=headers, timeout=self.timeout
                            )
                else:
                    async with self.semaphore:
                        resp = await client.get(url, params=params, headers=headers, timeout=self.timeout)

                if resp.status_code == 200:
                    return resp
                if resp.status_code == 404 and allow_404:
                    return None
                if resp.status_code in _RETRYABLE_STATUSES and attempt < self.max_retries:
                    await asyncio.sleep(self._retry_delay(resp, attempt))
                    continue
                raise ConnectionError("Academic service unavailable")
            except httpx.HTTPError:
                if attempt < self.max_retries:
                    await asyncio.sleep(self._retry_delay(None, attempt))
                    continue
                raise ConnectionError("Academic service unavailable")
        raise ConnectionError("Academic service unavailable")

    async def _request_json(
        self, client: httpx.AsyncClient, url: str, params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        headers = self.headers if "dblp.org" not in url else {"User-Agent": DEFAULT_USER_AGENT}
        allow_404 = url.startswith(
            ("https://api.crossref.org/works/", "https://api.openalex.org/works/")
        )
        resp = await self._request_with_retry(client, url, params, headers, allow_404=allow_404)
        if resp is None:
            return {"message": None}
        try:
            return resp.json()
        except ValueError as exc:
            raise ConnectionError("Academic service unavailable") from exc

    async def _request_text(
        self, client: httpx.AsyncClient, url: str, params: Optional[Dict[str, Any]] = None
    ) -> str:
        headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/atom+xml"}
        resp = await self._request_with_retry(client, url, params, headers, allow_404=False)
        assert resp is not None
        return resp.text

    async def lookup_crossref_doi(self, client: httpx.AsyncClient, doi: str) -> Optional[CandidateRecord]:
        cached = self.cache.get("v4:crossref_doi", doi)
        if cached is not None:
            return CandidateRecord(**cached) if cached else None

        url = f"https://api.crossref.org/works/{quote(doi, safe='')}"
        data = await self._request_json(client, url)
        if not data or "message" not in data:
            raise ValueError("Invalid Crossref response")
        if data["message"] is None:
            return None

        record = _parse_crossref_item(data["message"])
        self.cache.set("v4:crossref_doi", doi, record.model_dump())
        return record

    async def lookup_openalex_doi(self, client: httpx.AsyncClient, doi: str) -> Optional[CandidateRecord]:
        cached = self.cache.get("v4:openalex_doi", doi)
        if cached is not None:
            return CandidateRecord(**cached) if cached else None

        url = f"https://api.openalex.org/works/https://doi.org/{quote(doi, safe='/')}"
        params: Dict[str, Any] = {"mailto": self.mailto} if self.mailto else {}
        data = await self._request_json(client, url, params=params or None)
        if not data or data == {"message": None}:
            return None

        record = _parse_openalex_item(data)
        self.cache.set("v4:openalex_doi", doi, record.model_dump())
        return record

    async def search_crossref_title(self, client: httpx.AsyncClient, title: str) -> List[CandidateRecord]:
        cached = self.cache.get("v4:crossref_title", title)
        if cached is not None:
            return [CandidateRecord(**r) for r in cached]

        params: Dict[str, Any] = {"query.title": title, "rows": 5}
        if self.mailto:
            params["mailto"] = self.mailto
        data = await self._request_json(client, "https://api.crossref.org/works", params=params)
        items = data["message"]["items"]
        records = [_parse_crossref_item(it) for it in items]
        self.cache.set("v4:crossref_title", title, [r.model_dump() for r in records])
        return records

    async def search_openalex_title(self, client: httpx.AsyncClient, title: str) -> List[CandidateRecord]:
        cached = self.cache.get("v4:openalex_title", title)
        if cached is not None:
            return [CandidateRecord(**r) for r in cached]

        params: Dict[str, Any] = {"search": title, "per-page": 5}
        if self.mailto:
            params["mailto"] = self.mailto
        data = await self._request_json(client, "https://api.openalex.org/works", params=params)
        items = data["results"]
        records = [_parse_openalex_item(it) for it in items]
        self.cache.set("v4:openalex_title", title, [r.model_dump() for r in records])
        return records

    async def lookup_arxiv_id(self, client: httpx.AsyncClient, arxiv_id: str) -> List[CandidateRecord]:
        cached = self.cache.get("v4:arxiv_id", arxiv_id)
        if cached is not None:
            return [CandidateRecord(**r) for r in cached]

        text = await self._request_text(
            client, "https://export.arxiv.org/api/query", params={"id_list": arxiv_id}
        )
        records = _parse_arxiv_xml(text or "")
        self.cache.set("v4:arxiv_id", arxiv_id, [r.model_dump() for r in records])
        return records

    async def search_arxiv_title(self, client: httpx.AsyncClient, title: str) -> List[CandidateRecord]:
        cached = self.cache.get("v4:arxiv_title", title)
        if cached is not None:
            return [CandidateRecord(**r) for r in cached]

        clean_q = re.sub(r'["\\]', " ", title).strip()
        text = await self._request_text(
            client,
            "https://export.arxiv.org/api/query",
            params={"search_query": f'ti:"{clean_q}"', "max_results": 3},
        )
        records = _parse_arxiv_xml(text or "")
        self.cache.set("v4:arxiv_title", title, [r.model_dump() for r in records])
        return records

    async def search_dblp_title(self, client: httpx.AsyncClient, title: str) -> List[CandidateRecord]:
        cached = self.cache.get("v4:dblp_title", title)
        if cached is not None:
            return [CandidateRecord(**r) for r in cached]

        data = await self._request_json(
            client,
            "https://dblp.org/search/publ/api",
            params={"q": title, "format": "json", "h": 5},
        )
        if "hits" not in data["result"]:
            raise ValueError("Invalid DBLP response")
        records = _parse_dblp_hits(data)
        self.cache.set("v4:dblp_title", title, [r.model_dump() for r in records])
        return records
