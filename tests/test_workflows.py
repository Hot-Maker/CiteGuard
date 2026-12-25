"""End-to-end writing workflows and regression tests for evidence handling."""

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner
from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient
import httpx

from citeguard.cache import LocalCache
from citeguard.cli import main
from citeguard.clients import AcademicAPIClient
from citeguard.engine import CitationEngine
from citeguard.formatter import export_bibtex, export_latex, export_formatted_text
from citeguard.matcher import evaluate_entry
from citeguard.models import CitationEntry, CandidateRecord
from citeguard.parser import parse_references
from citeguard.web.app import app
from citeguard.word import export_docx, rich_text

BIB = r"""@article{old_1,
title={{AI} in Nature \& Society}, author={Smith, Ann and Li, Ben},
journal={Nature}, year={2020}, volume={8}, number={2}, pages={11--18},
doi={10.1234/abc_2}, url={https://example.org/x}, eprint={2001.12345},
archivePrefix={arXiv}, primaryClass={cs.CL}}"""


class TestWriting(unittest.TestCase):
    def setUp(self):
        self.entry = parse_references(BIB)[0][0]

    def test_apa_docx_round_trip(self):
        data = export_docx([self.entry], "apa", 10.5)
        doc = Document(BytesIO(data))
        paragraph = doc.paragraphs[0]
        self.assertEqual(paragraph.text, export_formatted_text([self.entry], "apa").strip())
        self.assertEqual([r.text for r in paragraph.runs if r.italic], ["Nature", "8"])
        normal = doc.styles["Normal"]
        self.assertEqual(normal.font.size.pt, 10.5)
        self.assertEqual(normal.element.rPr.rFonts.get(qn("w:eastAsia")), "宋体")
        self.assertEqual(normal.paragraph_format.first_line_indent.inches, -0.5)
        self.assertEqual(normal.paragraph_format.line_spacing, 2)

    def test_ieee_and_gb(self):
        self.entry.entry_type = "inproceedings"
        self.entry.title = "<img> & Data"
        rich = rich_text([self.entry], "ieee")
        self.assertIn("in <i>Nature</i>", rich)
        self.assertIn("&lt;img&gt; &amp; Data", rich)
        self.assertNotIn("<i>", rich_text([self.entry], "gbt7714"))

    def test_latex_and_bibtex(self):
        bib = export_bibtex([self.entry])
        for value in (
            r"{AI} in Nature \& Society",
            "old_1",
            "primaryclass",
            "2001.12345",
            "https://example.org/x",
            "11--18",
            "10.1234/abc_2",
        ):
            self.assertIn(value, bib)
        self.assertEqual(bib, export_bibtex(parse_references(bib)[0]))
        tex = export_latex([self.entry], "ieee")
        self.assertIn(r"\bibitem{old_1}", tex)
        self.assertIn(r"\textit{Nature}", tex)
        self.assertIn(r"abc\_2", tex)
        self.assertNotIn("[1]", tex)
        with self.assertRaises(ValueError):
            export_bibtex([self.entry, self.entry])
        self.assertIn("smith2020nature_2", export_bibtex([self.entry, self.entry], True))

    def test_reference_lines(self):
        entries, _ = parse_references(
            "References\n[1] 张三. 我的论文[J].\n学报, 2021, 10(4): 2012-2014.\n"
            '[2] B. Doe, "Sample," in XYZ, pp. 12-17, 2019. doi:10.1234/a.2023.'
        )
        self.assertEqual(len(entries), 2)
        a, b = entries
        self.assertEqual((a.year, a.volume, a.number, a.pages), ("2021", "10", "4", "2012-2014"))
        self.assertEqual(
            (b.year, b.doi, b.pages, b.entry_type), ("2019", "10.1234/a.2023", "12-17", "inproceedings")
        )
        apa = parse_references("Doe, J., & Xu, A. (2020). My paper. Nature, 9(3), 100–109.")[0][0]
        self.assertEqual(apa.authors, ["Doe, J.", "Xu, A."])
        self.assertEqual(apa.number, "3")

    def test_offline_cli(self):
        runner = CliRunner()
        with runner.isolated_filesystem(), patch("citeguard.cli.CitationEngine") as engine:
            Path("refs.bib").write_text(BIB, encoding="utf-8")
            args = [
                "check",
                "refs.bib",
                "--offline",
                "--format",
                "apa",
                "--output-docx",
                "refs.docx",
                "--output-tex",
                "refs.tex",
            ]
            result = runner.invoke(main, args)
            self.assertEqual(result.exit_code, 0, result.output)
            engine.assert_not_called()
            self.assertIn("Nature", Document("refs.docx").paragraphs[0].text)
            self.assertIn(r"\bibitem{old_1}", Path("refs.tex").read_text(encoding="utf-8"))

    def test_cli_creates_parent_dirs_and_fail_on_hallucination(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path("refs.bib").write_text(BIB, encoding="utf-8")
            res = runner.invoke(
                main,
                ["check", "refs.bib", "--offline", "-o", "nested/dir/clean.bib"],
            )
            self.assertEqual(res.exit_code, 0, res.output)
            self.assertTrue(Path("nested/dir/clean.bib").exists())

            fake_api = AsyncMock()
            fake_api.lookup_crossref_doi.return_value = None
            fake_api.lookup_openalex_doi.return_value = None
            fake_api.lookup_arxiv_id.return_value = []
            for name in ("openalex", "crossref", "dblp", "arxiv"):
                getattr(fake_api, "search_" + name + "_title").return_value = []
            with patch(
                "citeguard.cli.CitationEngine",
                return_value=CitationEngine(api_client=fake_api),
            ):
                Path("fake.bib").write_text(
                    "@article{x, title={Fabricated Nonexistent Study}, author={Doe, Jane}, year={2025}}",
                    encoding="utf-8",
                )
                fail_res = runner.invoke(main, ["check", "fake.bib", "--fail-on-hallucination"])
                self.assertEqual(fail_res.exit_code, 2)

            with tempfile.TemporaryDirectory() as cache_dir:
                cache = LocalCache(Path(cache_dir) / "api_cache.db")
                cache.set("ns", "k", {"v": 1})
                with patch("citeguard.cli.LocalCache", return_value=cache):
                    cleared = runner.invoke(main, ["clear-cache"])
                    self.assertEqual(cleared.exit_code, 0)
                    self.assertIn("删除1条记录", "".join(cleared.output.split()))

    def test_api(self):
        with TestClient(app) as client:
            self.assertEqual(client.post("/api/parse", json={"text": BIB[:-1]}).status_code, 400)
            data = client.post("/api/parse", json={"text": BIB}).json()
            result = client.post(
                "/api/export", json={"format": "docx", "style": "apa", "entries": data["entries"]}
            )
            self.assertEqual(len(Document(BytesIO(result.content)).paragraphs), 1)
            stream = client.post("/api/verify/stream", json={"text": "中文文章标题", "use_cache": False})
            progress, report = map(json.loads, stream.text.splitlines())
            self.assertEqual(progress["done"], 1)
            self.assertEqual(report["summary"]["skipped_cjk"], 1)


class TestEvidence(unittest.IsolatedAsyncioTestCase):
    async def test_doi_only_and_duplicate(self):
        api = AsyncMock()
        api.lookup_crossref_doi.return_value = CandidateRecord(
            title="Deep learning", doi="10.1038/nature14539", source="crossref"
        )
        report = await CitationEngine(api_client=api).check_text(
            "10.1038/nature14539\nhttps://doi.org/10.1038/nature14539"
        )
        self.assertEqual(report.summary.verified, 2)
        self.assertEqual(report.results[1].duplicate_of, 1)
        self.assertEqual(report.results[1].cleaned.key, "ref_2")
        self.assertEqual(report.results[0].cleaned.title, "Deep learning")
        api.lookup_crossref_doi.assert_awaited_once()
        api.search_openalex_title.assert_not_called()

    async def test_failure_does_not_poison_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = LocalCache(Path(tmp) / "test.db")
            api = AcademicAPIClient(cache)
            replies = [httpx.Response(403), httpx.Response(200, json={"results": []})]
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: replies.pop(0))) as client:
                with self.assertRaises(ConnectionError):
                    await api.search_openalex_title(client, "test")
                self.assertEqual(await api.search_openalex_title(client, "test"), [])
                self.assertFalse(replies)

    async def test_outage(self):
        api = AsyncMock()
        api.search_crossref_title.side_effect = httpx.ReadTimeout("down")
        for name in ("openalex", "dblp", "arxiv"):
            getattr(api, "search_" + name + "_title").return_value = []
        report = await CitationEngine(api_client=api).check_text("An example publication")
        self.assertEqual(report.results[0].failed_sources, ["crossref"])
        self.assertEqual(report.summary.unverified, 1)
        self.assertEqual(report.summary.suspected_hallucination, 0)

    async def test_author_conflict_and_pages(self):
        entry = CitationEntry(key="id", title="Deep learning", authors=["J. Doe"], pages="11-18")
        cand = CandidateRecord(title=entry.title, authors=["S. Wu"], source="dblp", pages="11-23")
        conflict = evaluate_entry(1, entry, [cand], ["dblp"])
        self.assertEqual(conflict.status, "unverified")
        self.assertEqual(conflict.cleaned, entry)
        cand.authors = ["Doe, John"]
        result = evaluate_entry(1, entry, [cand], ["dblp"])
        self.assertEqual(result.status, "mismatch")
        self.assertEqual(result.cleaned.pages, "11-23")

    async def test_arxiv_id_only_upgrades_to_published(self):
        api = AsyncMock()
        api.lookup_arxiv_id.return_value = [
            CandidateRecord(
                source="arxiv",
                title="An Image is Worth 16x16 Words",
                authors=["Alexey Dosovitskiy", "Lucas Beyer"],
                year="2020",
                venue="arXiv preprint arXiv:2010.11929",
                arxiv_id="2010.11929",
                is_preprint=True,
            )
        ]
        api.search_openalex_title.return_value = [
            CandidateRecord(
                source="openalex",
                title="An Image is Worth 16x16 Words",
                authors=["Alexey Dosovitskiy", "Lucas Beyer"],
                year="2021",
                venue="International Conference on Learning Representations",
                entry_type="inproceedings",
                is_preprint=False,
            )
        ]
        api.search_crossref_title.return_value = []
        api.search_dblp_title.return_value = []
        api.search_arxiv_title.return_value = []

        report = await CitationEngine(api_client=api).check_text("arXiv:2010.11929")
        self.assertEqual(report.summary.preprint_published, 1)
        res = report.results[0]
        self.assertEqual(res.cleaned.title, "An Image is Worth 16x16 Words")
        self.assertEqual(res.cleaned.venue, "International Conference on Learning Representations")
        self.assertEqual(res.cleaned.year, "2021")

    async def test_crossref_404_falls_back_to_openalex_doi(self):
        api = AsyncMock()
        api.lookup_crossref_doi.return_value = None
        api.lookup_openalex_doi.return_value = CandidateRecord(
            source="openalex",
            title="Fallback Paper",
            authors=["Alice Smith"],
            year="2022",
            venue="Open Journal",
            doi="10.9999/fallback",
            is_preprint=False,
        )
        report = await CitationEngine(api_client=api).check_text("10.9999/fallback")
        self.assertEqual(report.summary.verified, 1)
        self.assertEqual(report.results[0].cleaned.title, "Fallback Paper")
        api.lookup_openalex_doi.assert_awaited_once()
