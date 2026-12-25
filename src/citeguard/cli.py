"""Rich-powered CLI for CiteGuard."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

import click
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.markup import escape
from rich.text import Text
from rich.table import Table

from . import __version__
from .cache import LocalCache
from .engine import CitationEngine
from .formatter import export_bibtex, export_formatted_text, export_html_report
from .formatter import IEEEOptions, export_latex
from .word import export_docx
from .parser import parse_references
from .models import VerificationReport, VerificationStatus

console = Console()

STATUS_STYLE = {
    VerificationStatus.UNVERIFIED: ("未能核实", "yellow"),
    VerificationStatus.VERIFIED: ("✅ 已验证", "green"),
    VerificationStatus.MISMATCH: ("⚠️ 信息偏差", "yellow"),
    VerificationStatus.PREPRINT_PUBLISHED: ("🔄 预印本已发表", "cyan"),
    VerificationStatus.SUSPECTED_HALLUCINATION: ("🚨 疑似幻觉", "bold red"),
    VerificationStatus.SKIPPED_CJK: ("🇨🇳 中文跳过", "dim"),
}


def _render_report_table(report: VerificationReport) -> None:
    s = report.summary
    summary_text = (
        f"[bold]共核查 {s.total} 条[/bold]  |  "
        f"[green]✅ 已验证: {s.verified}[/green]  "
        f"[yellow]⚠️ 偏差: {s.mismatch}[/yellow]  "
        f"[cyan]🔄 预印本升级: {s.preprint_published}[/cyan]  "
        f"[bold red]🚨 疑似幻觉: {s.suspected_hallucination}[/bold red]  "
        f"[yellow]未能核实 {s.unverified}  [/yellow]"
        f"[dim]🇨🇳 中文跳过: {s.skipped_cjk}[/dim]"
    )
    console.print(Panel(summary_text, title="CiteGuard 核查总览", border_style="blue"))

    table = Table(show_header=True, header_style="bold", expand=True)
    table.add_column("#", width=4, justify="right")
    table.add_column("状态", width=16)
    table.add_column("Key", width=22, overflow="fold")
    table.add_column("标题与核查说明", ratio=1)

    for r in report.results:
        label, style = STATUS_STYLE[r.status]
        detail_lines = [
            f"[bold]{escape(r.original.title or r.original.doi or r.original.arxiv_id or '(无标题)')}[/bold]",
            f"[dim]{escape(r.summary)}[/dim]",
        ]
        if r.failed_sources:
            detail_lines.append("不可用 · " + ", ".join(r.failed_sources))
        if r.duplicate_of:
            detail_lines.append(f"与第 {r.duplicate_of} 条可能重复")
        for d in r.diffs:
            detail_lines.append(
                f"  • [cyan]{d.field}[/cyan]: [red]{escape(d.original or '(缺失)')}[/red] → [green]{escape(d.suggested or '')}[/green]"
            )
        table.add_row(
            str(r.index), f"[{style}]{label}[/{style}]", escape(r.original.key), "\n".join(detail_lines)
        )

    console.print(table)


def _ensure_parent(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@click.group()
@click.version_option(__version__, prog_name="citeguard")
def main() -> None:
    """CiteGuard: 免费开源的论文参考文献防幻觉核查与格式清洗工具。"""


@main.command()
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--output-bib", "-o", type=click.Path(dir_okay=False, path_type=Path), help="导出清洗后的 .bib 文件路径"
)
@click.option(
    "--normalize-keys", is_flag=True, default=False, help="统一重命名 BibTeX Key（如 vaswani2017attention）"
)
@click.option(
    "--format",
    "export_style",
    type=click.Choice(["gbt7714", "ieee", "apa"], case_sensitive=False),
    default=None,
    help="同时导出指定格式的纯文本参考文献（GB/T 7714 / IEEE / APA）",
)
@click.option("--offline", is_flag=True, help="只做本地转换，不联网核查")
@click.option("--output-docx", type=click.Path(dir_okay=False, path_type=Path), help="导出 Word 文档")
@click.option(
    "--output-tex", type=click.Path(dir_okay=False, path_type=Path), help="导出 thebibliography 片段"
)
@click.option("--font-size", type=click.FloatRange(8, 22), default=12, help="Word 字号（磅）")
@click.option("--output-text", type=click.Path(dir_okay=False, path_type=Path), help="纯文本参考文献导出路径")
@click.option("--report-html", type=click.Path(dir_okay=False, path_type=Path), help="导出独立 HTML 核查报告")
@click.option("--report-json", type=click.Path(dir_okay=False, path_type=Path), help="导出 JSON 核查报告")
@click.option("--mailto", type=str, default=None, help="可选邮箱，用于进入 Crossref/OpenAlex 礼貌通道提速")
@click.option("--concurrency", type=int, default=5, show_default=True, help="并发请求数")
@click.option("--no-cache", is_flag=True, default=False, help="禁用本地 SQLite 缓存，强制联网查询")
@click.option(
    "--fail-on-hallucination", is_flag=True, default=False, help="发现疑似幻觉时返回非零退出码（适合 CI）"
)
@click.option("--show-event-location", is_flag=True, help="IEEE 会议论文显示举办地")
@click.option("--show-event-date", is_flag=True, help="IEEE 会议论文显示会议日期")
@click.option("--show-issue/--hide-issue", default=True, help="IEEE 有期号时显示 no.，文章编号不受影响")
def check(
    input_file: Path,
    output_bib: Optional[Path],
    normalize_keys: bool,
    export_style: Optional[str],
    offline: bool,
    output_docx: Optional[Path],
    output_tex: Optional[Path],
    font_size: float,
    show_event_location: bool,
    show_event_date: bool,
    show_issue: bool,
    output_text: Optional[Path],
    report_html: Optional[Path],
    report_json: Optional[Path],
    mailto: Optional[str],
    concurrency: int,
    no_cache: bool,
    fail_on_hallucination: bool,
) -> None:
    """核查 .bib 或纯文本参考文献文件，并按需导出清洗结果与报告。"""
    if offline and (report_html or report_json or fail_on_hallucination):
        raise click.UsageError("离线转换不生成核查报告，也不支持核查退出码。")
    outputs = [
        p.resolve() for p in (output_text, output_bib, output_docx, output_tex, report_html, report_json) if p
    ]
    if input_file.resolve() in outputs or len(set(outputs)) != len(outputs):
        raise click.UsageError("请为输入文件和每个导出文件使用不同路径。")
    try:
        raw_text = input_file.read_text(encoding="utf-8-sig")
        entries, input_format = parse_references(raw_text)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    if not entries:
        raise click.ClickException("未识别到有效参考文献。")

    async def _run() -> VerificationReport:
        engine = CitationEngine(use_cache=not no_cache, mailto=mailto, concurrency=concurrency)
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=console,
        ) as progress:
            task_id = progress.add_task("正在联网核查参考文献...", total=None)

            def _cb(done: int, total: int, _res) -> None:
                progress.update(task_id, total=total, completed=done)

            result = await engine.check_entries(entries, on_progress=_cb)
            result.metadata["input_format"] = input_format
            return result

    if offline:
        cleaned_entries = entries
    else:
        report = asyncio.run(_run())
        _render_report_table(report)
        cleaned_entries = [r.cleaned for r in report.results]

    style = export_style or "gbt7714"
    ieee = IEEEOptions(show_event_location, show_event_date, show_issue)
    try:
        if output_bib:
            _ensure_parent(output_bib).write_text(
                export_bibtex(cleaned_entries, normalize_keys), encoding="utf-8"
            )
            console.print("已导出 BibTeX", output_bib)
        if output_tex:
            _ensure_parent(output_tex).write_text(
                export_latex(cleaned_entries, style, normalize_keys, ieee), encoding="utf-8"
            )
            console.print("已导出 LaTeX", output_tex)
        if output_docx:
            _ensure_parent(output_docx).write_bytes(export_docx(cleaned_entries, style, font_size, ieee))
            console.print("已导出 Word", output_docx)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    if output_text or (not (output_docx or output_tex) and (export_style or (offline and not output_bib))):
        export_style = style
        formatted = export_formatted_text(cleaned_entries, style=export_style, ieee=ieee)
        if output_text:
            _ensure_parent(output_text).write_text(formatted, encoding="utf-8")
            console.print(f"[green]已导出 {export_style.upper()} 参考文献:[/green] {output_text}")
        else:
            console.print(
                Panel(Text(formatted.strip()), title=f"{export_style.upper()} 格式输出", border_style="green")
            )

    if report_html:
        _ensure_parent(report_html).write_text(export_html_report(report), encoding="utf-8")
        console.print(f"[green]已导出 HTML 核查报告:[/green] {report_html}")

    if report_json:
        _ensure_parent(report_json).write_text(
            json.dumps(report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        console.print(f"[green]已导出 JSON 核查报告:[/green] {report_json}")

    if fail_on_hallucination and report.summary.suspected_hallucination > 0:
        sys.exit(2)


@main.command()
@click.option("--host", default="127.0.0.1", show_default=True, help="监听地址")
@click.option("--port", default=8765, show_default=True, help="监听端口")
@click.option("--no-browser", is_flag=True, default=False, help="不自动打开浏览器")
def web(host: str, port: int, no_browser: bool) -> None:
    """启动本地可视化 Web 界面（纯本地运行，拖拽 .bib 或粘贴文本即可核查）。"""
    url = f"http://{host}:{port}"
    console.print(
        Panel(
            f"本地 Web 服务已启动: [bold cyan]{url}[/bold cyan]\n按 [bold]Ctrl+C[/bold] 停止服务。",
            title="CiteGuard Web UI",
            border_style="green",
        )
    )
    if not no_browser:

        def _open() -> None:
            time.sleep(0.9)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run("citeguard.web.app:app", host=host, port=port, log_level="warning")


@main.command("clear-cache")
def clear_cache() -> None:
    """清空本地 SQLite 学术接口缓存。"""
    cache = LocalCache()
    removed = cache.clear()
    console.print(f"[green]已清空本地缓存[/green]（删除 {removed} 条记录，路径：{cache.db_path}）")


if __name__ == "__main__":
    main()
