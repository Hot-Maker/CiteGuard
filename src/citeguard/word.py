"""Word export and HTML clipboard representation of the same references."""

from __future__ import annotations

import html
from io import BytesIO
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

from .layout import Layout
from .formatter import IEEEOptions, citation_spans


def _paragraph_settings(count, style, size, layout):
    label = layout.label(max(1, count), style)
    if label:
        # Reserve at least the widest label plus a gap for every reference.
        factor = 0.5 if layout.latin_font == "Times New Roman" else 0.65
        minimum = (1.25 + factor * (len(label.rstrip(".")) if label.endswith(".") else len(label) - 2)) * size
    else:
        minimum = 0
    indent = minimum or (36 if style == "apa" else 0)
    if layout.indent_cm is not None:
        indent = max(minimum, layout.indent_cm * 72 / 2.54)
    spacing = layout.line_spacing or (2.0 if style == "apa" else 1.2)
    after = layout.space_after if layout.space_after is not None else (0 if style == "apa" else 6)
    return round(indent * 20) / 20, spacing, after


def _parts(entry, index, style, ieee, layout):
    spans = citation_spans(entry, index, style, ieee, layout)
    label = layout.label(index, style)
    return label, spans[1:] if label else spans


def rich_text(entries, style, font_size=12, ieee=IEEEOptions(), layout=Layout()):
    entries = list(entries)
    indent, spacing, margin = _paragraph_settings(len(entries), style, font_size, layout)
    css = (
        f"font-family:'{layout.latin_font}','{layout.east_asia_font}',serif;font-size:{font_size}pt;"
        f"margin:0 0 {margin}pt {indent}pt;text-indent:-{indent}pt;line-height:{spacing*100:g}%;"
        f"text-align:{layout.alignment}"
    )
    if layout.label(1, style):
        css += f";tab-stops:{indent}pt"
    paragraphs = []
    for i, entry in enumerate(entries, 1):
        label, spans = _parts(entry, i, style, ieee, layout)
        prefix = ""
        if label:
            prefix = (
                f'<span style="display:inline-block;width:{indent}pt;text-indent:0;white-space:nowrap">'
                f'{label}<span style="mso-tab-count:1">\t</span></span>'
            )
        body = "".join(f"<i>{html.escape(t)}</i>" if italic else html.escape(t) for t, italic in spans)
        paragraphs.append(f'<p style="{css}">{prefix}{body}</p>')
    return "\n".join(paragraphs)


def export_docx(entries, style="gbt7714", font_size=12, ieee=IEEEOptions(), layout=Layout()):
    entries = list(entries)
    width, spacing, after = _paragraph_settings(len(entries), style, font_size, layout)
    indent = Pt(width)
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = layout.latin_font
    normal.font.size = Pt(font_size)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), layout.east_asia_font)
    fmt = normal.paragraph_format
    fmt.left_indent = indent
    fmt.first_line_indent = -indent
    fmt.line_spacing = spacing
    fmt.space_after = Pt(after)
    fmt.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if layout.alignment == "justify" else WD_ALIGN_PARAGRAPH.LEFT
    fmt.space_before = Pt(0)
    fmt.keep_together = True
    for i, entry in enumerate(entries, 1):
        paragraph = doc.add_paragraph()
        label, spans = _parts(entry, i, style, ieee, layout)
        if label:
            paragraph.paragraph_format.tab_stops.add_tab_stop(indent)
            paragraph.add_run(label).add_tab()
        for text, italic in spans:
            run = paragraph.add_run(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text))
            run.italic = italic
    out = BytesIO()
    doc.save(out)
    return out.getvalue()
