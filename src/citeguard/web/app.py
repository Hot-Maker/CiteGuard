"""FastAPI local web server for CiteGuard."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from contextlib import suppress
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..engine import CitationEngine
from ..formatter import export_bibtex, export_formatted_text, export_html_report
from ..formatter import IEEEOptions, export_latex
from ..parser import parse_references
from ..layout import Layout
from ..word import export_docx, rich_text
from ..models import CitationEntry, VerificationReport

STATIC_DIR = Path(__file__).parent / "static"
MAX_INPUT_CHARS = 500_000
MAX_EXPORT_ENTRIES = 2000
_STATIC_VERSION_RE = re.compile(r'(/static/(?:style\.css|app\.js))\?v=[^"]+')


def _asset_version() -> str:
    digest = hashlib.sha256(__version__.encode("utf-8"))
    for name in ("style.css", "app.js"):
        asset = STATIC_DIR / name
        if asset.exists():
            digest.update(asset.read_bytes())
    return digest.hexdigest()[:10]


app = FastAPI(
    title="CiteGuard Local API",
    version=__version__,
    description="Free, open-source citation hallucination verifier and format cleaner.",
)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class VerifyRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=MAX_INPUT_CHARS,
        description="Raw BibTeX or plain-text references",
    )
    mailto: Optional[str] = Field(
        default=None, description="Optional email for Crossref/OpenAlex polite pool"
    )
    use_cache: bool = True
    concurrency: int = Field(default=5, ge=1, le=12)


class ExportRequest(BaseModel):
    entries: List[CitationEntry] = Field(..., max_length=MAX_EXPORT_ENTRIES)
    format: str = Field(default="bibtex", description="bibtex | gbt7714 | ieee | apa")
    style: Literal["gbt7714", "apa", "ieee"] = "gbt7714"
    font_size: float = Field(12, ge=8, le=22)
    normalize_keys: bool = False
    show_event_location: bool = False
    show_event_date: bool = False
    show_issue: bool = True
    layout: Layout = Field(default_factory=Layout)


class HtmlReportRequest(BaseModel):
    report: VerificationReport


@app.get("/", response_class=HTMLResponse)
async def serve_index() -> HTMLResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Web UI static index.html not found.")
    html_text = index_path.read_text(encoding="utf-8")
    version_tag = _asset_version()
    html_text = _STATIC_VERSION_RE.sub(rf"\1?v={version_tag}", html_text)
    return HTMLResponse(html_text)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.post("/api/verify", response_model=VerificationReport)
async def api_verify(req: VerifyRequest) -> VerificationReport:
    engine = CitationEngine(
        use_cache=req.use_cache,
        mailto=req.mailto,
        concurrency=req.concurrency,
    )
    try:
        report = await engine.check_text(req.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if report.summary.total == 0:
        raise HTTPException(status_code=400, detail="未能从输入内容中解析出有效的参考文献条目，请检查格式。")
    return report


@app.post("/api/parse")
def api_parse(req: VerifyRequest) -> dict:
    try:
        entries, fmt = parse_references(req.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not entries:
        raise HTTPException(400, "未识别到参考文献，请检查输入。")
    return {"entries": entries, "format": fmt}


@app.post("/api/verify/stream")
async def stream_verify(req: VerifyRequest):
    data = api_parse(req)
    engine = CitationEngine(use_cache=req.use_cache, mailto=req.mailto, concurrency=req.concurrency)

    async def stream():
        queue = asyncio.Queue()

        def progress(done, total, result):
            queue.put_nowait({"done": done, "total": total})

        task = asyncio.create_task(engine.check_entries(data["entries"], on_progress=progress))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield json.dumps(event) + "\n"
            report = await task
            report.metadata["input_format"] = data["format"]
            yield report.model_dump_json() + "\n"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            yield json.dumps({"error": f"核查过程中发生错误：{exc}"}, ensure_ascii=False) + "\n"
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/export")
def api_export(req: ExportRequest) -> Response:
    fmt = req.format.lower().strip()
    ieee = IEEEOptions(req.show_event_location, req.show_event_date, req.show_issue)
    try:
        if fmt == "bibtex":
            content = export_bibtex(req.entries, normalize_keys=req.normalize_keys)
        elif fmt == "latex":
            content = export_latex(req.entries, req.style, req.normalize_keys, ieee, req.layout)
        elif fmt == "docx":
            return Response(
                export_docx(req.entries, req.style, req.font_size, ieee, req.layout),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": 'attachment; filename="references.docx"'},
            )
        elif fmt == "rich":
            return HTMLResponse(rich_text(req.entries, req.style, req.font_size, ieee, req.layout))
        elif fmt in {"gbt7714", "ieee", "apa"}:
            content = export_formatted_text(req.entries, style=fmt, ieee=ieee, layout=req.layout)
        else:
            raise ValueError(f"不支持的导出格式 {req.format}")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return PlainTextResponse(content)


@app.post("/api/report/html", response_class=HTMLResponse)
async def api_report_html(req: HtmlReportRequest) -> HTMLResponse:
    return HTMLResponse(export_html_report(req.report))
