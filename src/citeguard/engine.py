"""Async batch citation check orchestrator combining Crossref, OpenAlex, arXiv, and DBLP."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Callable, List, Optional

import httpx

from .cache import LocalCache
from .clients import AcademicAPIClient
from .matcher import contains_cjk, evaluate_entry, title_similarity, is_entry_preprint, normalize_for_match
from .models import (
    CandidateRecord,
    CitationEntry,
    VerificationReport,
    VerificationResult,
    VerificationStatus,
    VerificationSummary,
)
from .parser import parse_references


class CitationEngine:
    """High-level async engine that orchestrates multi-source lookups for citations."""

    def __init__(
        self,
        api_client: Optional[AcademicAPIClient] = None,
        use_cache: bool = True,
        mailto: Optional[str] = None,
        concurrency: int = 5,
    ):
        self.api_client = api_client or AcademicAPIClient(
            cache=LocalCache(enabled=use_cache),
            mailto=mailto,
            concurrency=concurrency,
        )

    async def check_entry(
        self, client: httpx.AsyncClient, index: int, entry: CitationEntry
    ) -> VerificationResult:
        if contains_cjk(entry.title) and not entry.doi:
            return evaluate_entry(index, entry, [], [])

        candidates: List[CandidateRecord] = []
        sources_checked: List[str] = []

        failed = []

        async def query(source, request):
            try:
                records = await request
                if isinstance(records, CandidateRecord):
                    candidates.append(records)
                elif records:
                    candidates.extend(records)
                sources_checked.append(source)
            except (
                httpx.HTTPError,
                OSError,
                asyncio.TimeoutError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                AttributeError,
            ):
                failed.append(source)

        api = self.api_client
        anchors = []
        if entry.doi:
            anchors.append(query("crossref(doi)", api.lookup_crossref_doi(client, entry.doi)))
        if entry.arxiv_id:
            anchors.append(query("arxiv(id)", api.lookup_arxiv_id(client, entry.arxiv_id)))
        await asyncio.gather(*anchors)

        def found_match():
            return any(
                title_similarity(entry.title, c.title) >= 0.90
                and (not is_entry_preprint(entry) or (not c.is_preprint and c.venue))
                for c in candidates
            )

        if entry.title and not contains_cjk(entry.title) and not found_match():
            await asyncio.gather(
                query("openalex", api.search_openalex_title(client, entry.title)),
                query("crossref", api.search_crossref_title(client, entry.title)),
            )
            if not found_match():
                await asyncio.gather(
                    query("dblp", api.search_dblp_title(client, entry.title)),
                    query("arxiv", api.search_arxiv_title(client, entry.title)),
                )

        result = evaluate_entry(index, entry, candidates, sorted(sources_checked))
        result.failed_sources = sorted(failed)
        if result.status == VerificationStatus.SUSPECTED_HALLUCINATION and (
            failed or not entry.title or contains_cjk(entry.title) or not sources_checked
        ):
            result.status = VerificationStatus.UNVERIFIED
            result.summary = (
                "部分数据源不可用，未能完成核查。请稍后重试。"
                if failed
                else "信息不足或索引覆盖有限，请补充标题或核对 DOI。"
            )
        return result

    async def check_entries(
        self,
        entries: List[CitationEntry],
        on_progress: Optional[Callable[[int, int, VerificationResult], None]] = None,
    ) -> VerificationReport:
        total = len(entries)
        results: List[Optional[VerificationResult]] = [None] * total
        completed = 0
        seen = {}
        duplicates = {}
        for i, entry in enumerate(entries, 1):
            keys = []
            if entry.doi:
                keys.append("doi:" + entry.doi.lower())
            if entry.title:
                keys.append("title:" + normalize_for_match(entry.title))
            for key in keys:
                first = seen.setdefault(key, i)
                if first != i:
                    duplicates[i] = first
                    break
        pending = {}

        async with httpx.AsyncClient(follow_redirects=True) as client:

            async def _run_one(idx: int, entry: CitationEntry) -> None:
                nonlocal completed
                # Share network work only for identical metadata, preserving each original key.
                key = entry.model_dump_json(exclude={"raw_text", "key"})
                if key not in pending:
                    pending[key] = asyncio.create_task(self.check_entry(client, idx + 1, entry))
                res = await pending[key]
                if res.index != idx + 1:
                    res = res.model_copy(deep=True)
                    res.index = idx + 1
                    res.original = entry
                    res.cleaned.key, res.cleaned.raw_text = entry.key, entry.raw_text
                res.duplicate_of = duplicates.get(idx + 1)
                results[idx] = res
                completed += 1
                if on_progress:
                    on_progress(completed, total, res)

            await asyncio.gather(*(_run_one(i, e) for i, e in enumerate(entries)))

        final_results = [r for r in results if r is not None]
        summary = VerificationSummary(
            total=len(final_results),
            unverified=sum(r.status == VerificationStatus.UNVERIFIED for r in final_results),
            verified=sum(1 for r in final_results if r.status == VerificationStatus.VERIFIED),
            mismatch=sum(1 for r in final_results if r.status == VerificationStatus.MISMATCH),
            preprint_published=sum(
                1 for r in final_results if r.status == VerificationStatus.PREPRINT_PUBLISHED
            ),
            suspected_hallucination=sum(
                1 for r in final_results if r.status == VerificationStatus.SUSPECTED_HALLUCINATION
            ),
            skipped_cjk=sum(1 for r in final_results if r.status == VerificationStatus.SKIPPED_CJK),
        )
        return VerificationReport(
            summary=summary,
            results=final_results,
            metadata={
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "tool": "CiteGuard 1.0.0",
            },
        )

    async def check_text(
        self,
        raw_text: str,
        on_progress: Optional[Callable[[int, int, VerificationResult], None]] = None,
    ) -> VerificationReport:
        entries, detected_format = parse_references(raw_text)
        report = await self.check_entries(entries, on_progress=on_progress)
        report.metadata["input_format"] = detected_format
        return report
