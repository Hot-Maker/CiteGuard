"""Validated formatting overrides shared by preview, clipboard and file exports."""

from __future__ import annotations

from typing import Annotated, Dict, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


AuthorLimit = Union[Literal["auto", "all"], Annotated[int, Field(strict=True, ge=1, le=9999)]]
DisplayField = Literal[
    "authors",
    "year",
    "venue",
    "event_location",
    "event_date",
    "volume",
    "number",
    "pages",
    "article_number",
    "doi",
    "url",
    "publisher",
    "publisher_place",
]


class Layout(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Positions are 1-based input indices. Citation keys can be duplicated or renamed.
    fields: Dict[DisplayField, bool] = Field(default_factory=dict)
    overrides: Dict[int, Dict[DisplayField, bool]] = Field(default_factory=dict)
    author_limit: AuthorLimit = "auto"
    author_overrides: Dict[Annotated[int, Field(ge=1)], AuthorLimit] = Field(default_factory=dict)

    def fields_for(self, index):
        return {**self.fields, **self.overrides.get(index, {})}

    numbering: Literal["auto", "brackets", "parentheses", "dot", "none"] = "auto"
    start: int = Field(1, ge=1, le=9999)
    doi: Literal["auto", "url", "label", "hidden"] = "auto"
    venue_style: Literal["auto", "italic", "normal"] = "auto"
    latin_font: Literal["Times New Roman", "Arial", "Calibri", "Cambria", "Georgia"] = "Times New Roman"
    east_asia_font: Literal["宋体", "黑体", "楷体", "仿宋", "微软雅黑"] = "宋体"
    line_spacing: Optional[float] = Field(None, ge=1, le=3)
    space_after: Optional[float] = Field(None, ge=0, le=36)
    indent_cm: Optional[float] = Field(None, ge=0, le=5)
    alignment: Literal["left", "justify"] = "left"

    def label(self, index: int, style: str) -> str:
        mode = self.numbering
        if mode == "auto":
            mode = "none" if style == "apa" else "brackets"
        n = index + self.start - 1
        return {"none": "", "brackets": f"[{n}]", "parentheses": f"({n})", "dot": f"{n}."}[mode]

    def italic_venue(self, style: str) -> bool:
        return style in ("apa", "ieee") if self.venue_style == "auto" else self.venue_style == "italic"

    def reference_link(self, entry, style: str) -> str:
        if not entry.doi:
            return entry.url or ""
        if self.doi == "hidden":
            return ""
        if self.doi == "url" or (self.doi == "auto" and style == "apa"):
            return f"https://doi.org/{entry.doi}"
        prefix = "doi" if style == "ieee" else "DOI"
        return f"{prefix}: {entry.doi}."
