"""Unit tests for BibTeX, GB/T 7714, IEEE, APA, and HTML report export."""

import unittest

from citeguard.formatter import (
    export_bibtex,
    export_formatted_text,
    export_html_report,
    export_latex,
)
from citeguard.parser import parse_bibtex
from citeguard.models import (
    CitationEntry,
    VerificationReport,
    VerificationResult,
    VerificationStatus,
    VerificationSummary,
)


class TestFormatter(unittest.TestCase):
    def setUp(self) -> None:
        self.entry = CitationEntry(
            key="raw_key",
            entry_type="inproceedings",
            title="Deep Residual Learning for Image Recognition",
            authors=["He, Kaiming", "Zhang, Xiangyu", "Ren, Shaoqing", "Sun, Jian"],
            year="2016",
            venue="IEEE Conference on Computer Vision and Pattern Recognition (CVPR)",
            pages="770-778",
            doi="10.1109/CVPR.2016.90",
        )

    def test_export_bibtex_normalize_keys(self) -> None:
        bib = export_bibtex([self.entry], normalize_keys=True)
        self.assertIn("@inproceedings{he2016deep,", bib)
        self.assertIn("booktitle", bib)
        self.assertIn("770--778", bib)
        self.assertIn("10.1109/CVPR.2016.90", bib)

    def test_export_gbt7714_ieee_apa(self) -> None:
        gbt = export_formatted_text([self.entry], style="gbt7714")
        self.assertIn("[1] HE K, ZHANG X, REN S, et al.", gbt)
        self.assertIn("[C]//IEEE Conference", gbt)
        self.assertIn("DOI: 10.1109/CVPR.2016.90.", gbt)

        ieee = export_formatted_text([self.entry], style="ieee")
        self.assertIn('[1] K. He, X. Zhang, S. Ren, and J. Sun, "Deep Residual Learning for Image Recognition,"', ieee)
        self.assertIn("pp. 770–778", ieee)

        apa = export_formatted_text([self.entry], style="apa")
        self.assertIn("He, K., Zhang, X., Ren, S., & Sun, J. (2016).", apa)
        self.assertIn("https://doi.org/10.1109/CVPR.2016.90", apa)

    def test_arxiv_misc_fallback(self) -> None:
        entry = parse_bibtex(
            r"""
            @misc{gpt4,
              title={GPT-4 Technical Report},
              author={OpenAI},
              year={2023},
              eprint={2303.08774},
              archivePrefix={arXiv},
              primaryClass={cs.CL}
            }
            """
        )[0]
        for style in ("ieee", "apa", "gbt7714"):
            text = export_formatted_text([entry], style)
            self.assertIn("arXiv preprint arXiv:2303.08774", text)
            self.assertIn("https://arxiv.org/abs/2303.08774", text)
        self.assertIn("[EB/OL]", export_formatted_text([entry], "gbt7714"))

    def test_thesis_and_report_keep_school_and_institution(self) -> None:
        thesis, report = parse_bibtex(
            r"""
            @phdthesis{thesis,
              title={A Thesis},
              author={Radford, Alec},
              school={University of Toronto},
              year={2019}
            }
            @techreport{report,
              title={A Report},
              author={Radford, Alec},
              institution={OpenAI},
              year={2019}
            }
            """
        )
        for entry, value in ((thesis, "University of Toronto"), (report, "OpenAI")):
            for style in ("ieee", "apa", "gbt7714"):
                self.assertIn(value, export_formatted_text([entry], style))
        bib = export_bibtex([thesis, report])
        self.assertIn("school", bib)
        self.assertIn("institution", bib)
        self.assertIn("University of Toronto", bib)
        self.assertIn("OpenAI", bib)
        self.assertNotIn("publisher", bib)

    def test_ieee_title_question_and_exclamation(self) -> None:
        for title in ("Can Transformers Reason?", "Amazing Results!"):
            entry = self.entry.model_copy(
                update={"title": title, "entry_type": "article", "venue": "Nature"}
            )
            ieee = export_formatted_text([entry], "ieee")
            self.assertIn(f'"{title}" Nature', ieee)
            self.assertNotIn(f'{title},"', ieee)

    def test_hyphenated_given_names(self) -> None:
        entry = self.entry.model_copy(update={"authors": ["Chen, Mei-Ling", "Müller, Hans-Jürgen"]})
        apa = export_formatted_text([entry], "apa")
        self.assertIn("Chen, M.-L.", apa)
        self.assertIn("Müller, H.-J.", apa)
        gbt = export_formatted_text([entry], "gbt7714")
        self.assertIn("CHEN M-L", gbt)
        self.assertIn("MÜLLER H-J", gbt)

    def test_latex_export_quotes_and_accents(self) -> None:
        entry = parse_bibtex(
            r"""
            @article{accents,
              title={Schr{\"o}dinger on {t-SNE}},
              author={M{\"u}ller, Hans-J{\"u}rgen},
              journal={Journal of Physics},
              year={2023}
            }
            """
        )[0]
        tex = export_latex([entry], "ieee")
        self.assertIn("``Schrödinger on t-SNE,''", tex)
        self.assertNotIn('"Schrödinger', tex)
        self.assertNotIn(r'\textbackslash{}"', tex)

    def test_incollection_gbt7714_book_chapter(self) -> None:
        entry = self.entry.model_copy(
            update={
                "entry_type": "incollection",
                "title": "A Book Chapter",
                "venue": "Edited Book",
                "publisher": "Springer",
                "year": "2020",
                "doi": None,
                "pages": None,
            }
        )
        gbt = export_formatted_text([entry], "gbt7714")
        self.assertIn("A Book Chapter[M]//Edited Book.", gbt)
        self.assertIn("Springer", gbt)

    def test_export_html_report(self) -> None:
        report = VerificationReport(
            summary=VerificationSummary(total=1, verified=1),
            results=[
                VerificationResult(
                    index=1,
                    original=self.entry,
                    status=VerificationStatus.VERIFIED,
                    confidence=0.98,
                    matched_source="crossref",
                    summary="已验证",
                    cleaned=self.entry,
                )
            ],
            metadata={"generated_at": "2026-12-16T00:00:00Z"},
        )
        html_str = export_html_report(report)
        self.assertIn("CiteGuard 参考文献核查报告", html_str)
        self.assertIn("Deep Residual Learning for Image Recognition", html_str)


if __name__ == "__main__":
    unittest.main()
