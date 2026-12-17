"""Core Pydantic data models for CiteGuard."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, computed_field
from urllib.parse import quote
import re


class VerificationStatus(str, Enum):
    """Citation verification outcome."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    PREPRINT_PUBLISHED = "preprint_published"
    SUSPECTED_HALLUCINATION = "suspected_hallucination"
    SKIPPED_CJK = "skipped_cjk"


class CitationEntry(BaseModel):
    """Normalized representation of a single bibliographic reference."""

    key: str = Field(..., description="BibTeX citation key or generated identifier")
    entry_type: str = Field(default="article", description="BibTeX entry type (article, inproceedings, etc.)")
    title: str = Field(default="", description="Paper or book title")
    authors: List[str] = Field(default_factory=list, description="List of author names")
    year: Optional[str] = Field(default=None, description="Publication year (4 digits)")
    venue: Optional[str] = Field(default=None, description="Journal or conference/booktitle name")
    volume: Optional[str] = Field(default=None)
    number: Optional[str] = Field(default=None)
    pages: Optional[str] = Field(default=None)
    article_number: Optional[str] = None
    event_name: Optional[str] = None
    event_location: Optional[str] = None
    event_date: Optional[str] = None
    publisher_place: Optional[str] = None
    publisher: Optional[str] = Field(default=None)
    doi: Optional[str] = Field(default=None)
    arxiv_id: Optional[str] = Field(default=None)
    url: Optional[str] = Field(default=None)
    extra_fields: Dict[str, str] = Field(default_factory=dict, description="Preserved custom BibTeX fields")
    truncated_authors: bool = False
    raw_text: Optional[str] = Field(default=None, description="Original raw entry string")

    @computed_field
    @property
    def publication_type(self) -> str:
        if self.entry_type in {"conference", "inproceedings"}:
            return "会议论文"
        if (
            re.search(r"\b(arxiv|biorxiv|medrxiv|preprint|corr)\b", self.venue or "", re.I)
            or (self.arxiv_id and not self.venue)
            or (self.doi or "").lower().startswith("10.48550/arxiv")
        ):
            return "预印本"
        if (
            self.entry_type == "article"
            and not self.venue
            and not (self.raw_text or "").lstrip().lower().startswith("@article")
        ):
            return "类型待核实"
        return {
            "article": "期刊论文",
            "book": "专著",
            "incollection": "书中章节",
            "proceedings": "论文集",
            "phdthesis": "学位论文",
            "mastersthesis": "学位论文",
            "techreport": "研究报告",
            "unpublished": "未出版文献",
            "online": "在线资源",
        }.get(self.entry_type, "类型待核实")

    @computed_field
    @property
    def paper_url(self) -> Optional[str]:
        if self.doi and re.fullmatch(r"10\.\d{4,9}/\S+", self.doi):
            return "https://doi.org/" + quote(self.doi, safe="/:;()")
        if self.url and re.match(r"^https?://[^\s/]+", self.url, re.I):
            return self.url
        if self.arxiv_id:
            return "https://arxiv.org/abs/" + quote(self.arxiv_id)
        return None


class CandidateRecord(BaseModel):
    """Authoritative metadata record fetched from Crossref, OpenAlex, arXiv, or DBLP."""

    source: str = Field(..., description="crossref | openalex | arxiv | dblp")
    title: str = ""
    authors: List[str] = Field(default_factory=list)
    year: Optional[str] = None
    venue: Optional[str] = None
    entry_type: Optional[str] = None
    volume: Optional[str] = None
    number: Optional[str] = None
    pages: Optional[str] = None
    article_number: Optional[str] = None
    event_name: Optional[str] = None
    event_location: Optional[str] = None
    event_date: Optional[str] = None
    publisher_place: Optional[str] = None
    publisher: Optional[str] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    url: Optional[str] = None
    is_preprint: bool = False


class FieldDiff(BaseModel):
    """Single field discrepancy or enrichment suggestion."""

    field: str = Field(
        ..., description="Field name (title, authors, year, venue, doi, volume, number, pages)"
    )
    original: Optional[str] = None
    suggested: Optional[str] = None
    reason: str = ""
    severity: str = Field(default="warning", description="error | warning | info")


class VerificationResult(BaseModel):
    """Verification outcome for a single citation entry."""

    index: int
    original: CitationEntry
    status: VerificationStatus
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    matched_source: Optional[str] = None
    matched_url: Optional[str] = None
    title_similarity: float = 0.0
    author_similarity: float = 0.0
    summary: str = ""
    diffs: List[FieldDiff] = Field(default_factory=list)
    cleaned: CitationEntry
    failed_sources: List[str] = Field(default_factory=list)
    duplicate_of: Optional[int] = None
    sources_checked: List[str] = Field(default_factory=list)


class VerificationSummary(BaseModel):
    """Aggregate statistics across a verification run."""

    total: int = 0
    unverified: int = 0
    verified: int = 0
    mismatch: int = 0
    preprint_published: int = 0
    suspected_hallucination: int = 0
    skipped_cjk: int = 0


class VerificationReport(BaseModel):
    """Complete output of verifying a set of references."""

    summary: VerificationSummary
    results: List[VerificationResult]
    metadata: Dict[str, Any] = Field(default_factory=dict)
