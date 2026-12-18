"""User-defined formatting must not change bibliographic data."""

from io import BytesIO
import unittest

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

from citeguard.formatter import export_formatted_text, export_latex
from citeguard.layout import Layout
from citeguard.models import CitationEntry
from citeguard.web.app import app
from citeguard.word import export_docx, rich_text


class TestLayout(unittest.TestCase):
    def setUp(self):
        self.entry = CitationEntry(
            key="one",
            title="Nature in art",
            venue="Nature",
            year="2022",
            doi="10.1234/ABC",
            volume="4",
            number="2",
        )

    def test_custom_word(self):
        layout = Layout(
            numbering="parentheses",
            start=99,
            doi="url",
            indent_cm=1.27,
            latin_font="Arial",
            east_asia_font="黑体",
            alignment="justify",
            line_spacing=1.5,
            space_after=0,
        )
        entries = [self.entry] * 2
        doc = Document(BytesIO(export_docx(entries, "ieee", 10.5, layout=layout)))
        self.assertTrue(doc.paragraphs[1].text.startswith("(100)\t"))
        normal = doc.styles["Normal"]
        self.assertEqual(normal.font.name, "Arial")
        self.assertEqual(normal.element.rPr.rFonts.get(qn("w:eastAsia")), "黑体")
        fmt = normal.paragraph_format
        self.assertEqual(fmt.line_spacing, 1.5)
        self.assertEqual(fmt.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertEqual(fmt.space_after.pt, 0)
        self.assertEqual(fmt.left_indent.pt, 36)
        self.assertEqual(fmt.first_line_indent.pt, -36)
        for p in doc.paragraphs:
            self.assertEqual(p.paragraph_format.tab_stops[0].position, fmt.left_indent)
            self.assertEqual(p.text.count("https://doi.org/10.1234/ABC"), 1)
        html = rich_text(entries, "ieee", 10.5, layout=layout)
        for value in ("150%", "36.0pt", "(99)", "(100)", "Arial", "黑体", "text-align:justify"):
            self.assertIn(value, html)

    def test_numbering_and_italics(self):
        layout = Layout(venue_style="italic", numbering="none", doi="hidden")
        html = rich_text([self.entry], "gbt7714", layout=layout)
        self.assertIn("Nature in art[J]. <i>Nature</i>", html)
        self.assertNotIn("10.1234", html)
        self.assertNotIn("[1]", html)
        plain = export_formatted_text([self.entry], "apa", layout=Layout(numbering="dot", start=5))
        self.assertTrue(plain.startswith("5. "))
        self.assertIn("https://doi.org/10.1234/ABC", plain)
        tex = export_latex(
            [self.entry], "ieee", layout=Layout(numbering="brackets", start=5, venue_style="normal")
        )
        self.assertIn(r"\bibitem{one}", tex)
        self.assertNotIn("[5]", tex)
        self.assertNotIn(r"\textit", tex)

    def test_api_and_validation(self):
        with TestClient(app) as client:
            data = {
                "entries": [self.entry.model_dump()],
                "format": "rich",
                "layout": {"numbering": "none", "doi": "hidden"},
            }
            r = client.post("/api/export", json=data)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("10.1234", r.text)
            data["format"] = "bibtex"
            self.assertIn("10.1234", client.post("/api/export", json=data).text)
            for override in (
                {"start": 0},
                {"author_limit": 0},
                {"author_limit": True},
                {"author_limit": 1.5},
                {"author_limit": 10000},
                {"author_overrides": {"1": "invalid"}},
                {"author_overrides": {"0": 1}},
                {"latin_font": "missing"},
                {"line_spacing": -1},
                {"indent_cm": 99},
            ):
                data["layout"] = override
                self.assertEqual(client.post("/api/export", json=data).status_code, 422)

    def test_author_limit_across_outputs(self):
        self.entry.authors = ["Alice Smith", "Ben Jones", "Cam Lee"]
        original = self.entry.model_dump()
        layout = Layout(author_limit=2)
        for style, expected in (
            ("gbt7714", "SMITH A, JONES B, et al."),
            ("ieee", "A. Smith, B. Jones et al.,"),
            ("apa", "Smith, A., Jones, B., et al. (2022)."),
        ):
            entries = [self.entry]
            doc = Document(BytesIO(export_docx(entries, style, layout=layout)))
            for output in (
                export_formatted_text(entries, style, layout=layout),
                export_latex(entries, style, layout=layout),
                rich_text(entries, style, layout=layout),
                doc.paragraphs[0].text,
            ):
                self.assertIn(expected, output)
                self.assertNotIn("lee", output.lower())
            exact = export_formatted_text(entries, style, layout=Layout(author_limit=3))
            self.assertIn("lee", exact.lower())
            self.assertNotIn("et al.", exact)
        self.assertEqual(self.entry.model_dump(), original)

    def test_style_defaults_and_all_authors(self):
        self.entry.authors = [f"Writer{i:02}" for i in range(1, 22)]
        for style, expected in (
            ("gbt7714", "WRITER01, WRITER02, WRITER03, et al."),
            ("ieee", "Writer01 et al."),
            ("apa", "Writer19, … Writer21."),
        ):
            layout = Layout(author_limit="all", author_overrides={2: "auto", 3: 1}, start=8)
            full, default, first = export_formatted_text([self.entry] * 3, style, layout=layout).splitlines()
            self.assertEqual(full.lower().count("writer"), 21)
            self.assertIn(expected, default)
            self.assertEqual(first.lower().count("writer"), 1)
            self.assertIn("et al.", first)

    def test_incomplete_and_hidden_authors(self):
        self.entry.authors = ["张三", "李四", "王五"]
        self.entry.title = "中文论文"
        self.entry.truncated_authors = True
        layout = Layout(
            author_limit=2, author_overrides={2: "all", 3: 5}, overrides={4: {"authors": False}}
        )
        short, full, longer, hidden = export_formatted_text([self.entry] * 4, layout=layout).splitlines()
        self.assertIn("张三, 李四, 等. 中文论文", short)
        for line in (full, longer):
            self.assertIn("张三, 李四, 王五, 等. 中文论文", line)
        self.assertTrue(hidden.startswith("[4] 中文论文"))

    def test_author_limit_api(self):
        self.entry.authors = ["Alice Smith", "Ben Jones"]
        data = {
            "format": "ieee",
            "entries": [self.entry.model_dump()] * 2,
            "layout": {"author_limit": 1, "author_overrides": {"2": "all"}},
        }
        with TestClient(app) as client:
            first, second = client.post("/api/export", json=data).text.splitlines()
            self.assertIn("A. Smith et al.", first)
            self.assertIn("A. Smith and B. Jones", second)
            data["format"] = "bibtex"
            data["entries"] = data["entries"][:1]
            self.assertIn("Alice Smith and Ben Jones", client.post("/api/export", json=data).text)

    def test_fields_in_all_outputs(self):
        conf = self.entry.model_copy(
            update={
                "entry_type": "inproceedings",
                "event_date": "2022-04-12",
                "event_location": "Seattle",
                "pages": "210-218",
                "publisher": "Press",
            }
        )
        prefs = Layout(
            fields={
                "venue": False,
                "doi": False,
                "number": False,
                "volume": False,
                "year": False,
                "publisher": False,
                "pages": False,
            },
            overrides={
                2: {"event_location": True, "event_date": True, "venue": True, "doi": True, "publisher": True}
            },
        )
        for style in ("ieee", "gbt7714", "apa"):
            first, second = export_formatted_text([self.entry, conf], style, layout=prefs).splitlines()
            self.assertNotIn("2022", first)
            self.assertNotIn("n.d.", first)
            self.assertEqual(first.count("Nature"), 1)
            self.assertEqual(second.count("Nature"), 2)
            self.assertNotIn("10.1234", first)
            for part in ("Seattle", "2022", "10.1234", "Press"):
                self.assertIn(part, second)
            for part in ("no. 2", "pp.", "210", "vol. 4", " ,", ", .", ".."):
                self.assertNotIn(part, second)
            paragraphs = Document(BytesIO(export_docx([self.entry, conf], style, layout=prefs))).paragraphs
            self.assertEqual([p.text.replace("\t", " ") for p in paragraphs], [first, second])
        self.assertEqual(conf.pages, "210-218")
        self.assertEqual(conf.doi, self.entry.doi)

    def test_article_numbers_dont_leak_via_pages(self):
        self.entry.article_number = self.entry.pages = "e1234"
        for style in ("ieee", "gbt7714", "apa"):
            for article in (True, False):
                opts = Layout(fields={"pages": not article, "article_number": article})
                self.assertEqual(
                    export_formatted_text([self.entry], style, layout=opts).count("e1234"), int(article)
                )

    def test_api_fields_by_position(self):
        with TestClient(app) as client:
            data = {
                "format": "ieee",
                "entries": [self.entry.model_dump()] * 2,
                "layout": {
                    "fields": {"doi": False, "authors": False},
                    "overrides": {"2": {"doi": True, "number": False}},
                },
            }
            first, second = client.post("/api/export", json=data).text.splitlines()
            self.assertNotIn("10.1234", first)
            self.assertIn("no. 2", first)
            self.assertIn("10.1234", second)
            self.assertNotIn("no. 2", second)
            data["format"] = "rich"
            self.assertEqual(client.post("/api/export", json=data).text.count("10.1234"), 1)
