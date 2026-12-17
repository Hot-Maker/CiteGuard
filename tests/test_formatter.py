"""Unit tests for BibTeX, GB/T 7714, IEEE, APA, and HTML report export."""

import unittest

from citeguard.formatter import (
    export_bibtex,
    export_formatted_text,
    export_html_report,
)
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
