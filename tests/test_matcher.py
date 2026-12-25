"""Unit tests for citation matching, CJK skip, preprint upgrades, and hallucination detection."""

import unittest

from citeguard.matcher import evaluate_entry, title_similarity
from citeguard.models import CandidateRecord, CitationEntry, VerificationStatus


class TestMatcher(unittest.TestCase):
    def test_cjk_skipped(self) -> None:
        entry = CitationEntry(key="cn1", title="基于多模态融合的情感分析方法", authors=["张三"], year="2023")
        res = evaluate_entry(1, entry, [], [])
        self.assertEqual(res.status, VerificationStatus.SKIPPED_CJK)

    def test_verified_with_doi_enrichment(self) -> None:
        entry = CitationEntry(
            key="vaswani2017",
            title="Attention Is All You Need",
            authors=["Vaswani, Ashish", "Shazeer, Noam"],
            year="2017",
            venue="NeurIPS",
        )
        cand = CandidateRecord(
            source="openalex",
            title="Attention Is All You Need",
            authors=["Ashish Vaswani", "Noam Shazeer"],
            year="2017",
            venue="Advances in Neural Information Processing Systems",
            doi="10.5555/3295222.3295349",
            is_preprint=False,
        )
        res = evaluate_entry(1, entry, [cand], ["openalex"])
        self.assertEqual(res.status, VerificationStatus.VERIFIED)
        self.assertEqual(res.cleaned.doi, "10.5555/3295222.3295349")

    def test_mismatch_year(self) -> None:
        entry = CitationEntry(
            key="he2015",
            title="Deep Residual Learning for Image Recognition",
            authors=["He, Kaiming", "Zhang, Xiangyu"],
            year="2015",
            venue="CVPR",
        )
        cand = CandidateRecord(
            source="crossref",
            title="Deep Residual Learning for Image Recognition",
            authors=["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Jian Sun"],
            year="2016",
            venue="2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR)",
            doi="10.1109/CVPR.2016.90",
            is_preprint=False,
        )
        res = evaluate_entry(1, entry, [cand], ["crossref"])
        self.assertEqual(res.status, VerificationStatus.MISMATCH)
        self.assertEqual(res.cleaned.year, "2016")
        self.assertTrue(any(d.field == "year" for d in res.diffs))

    def test_preprint_upgraded_to_published(self) -> None:
        entry = CitationEntry(
            key="vit2020",
            title="An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
            authors=["Dosovitskiy, Alexey", "Beyer, Lucas"],
            year="2020",
            venue="arXiv preprint arXiv:2010.11929",
            arxiv_id="2010.11929",
        )
        cand = CandidateRecord(
            source="dblp",
            title="An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
            authors=["Alexey Dosovitskiy", "Lucas Beyer"],
            year="2021",
            venue="ICLR",
            entry_type="inproceedings",
            is_preprint=False,
        )
        res = evaluate_entry(1, entry, [cand], ["arxiv(id)", "dblp"])
        self.assertEqual(res.status, VerificationStatus.PREPRINT_PUBLISHED)
        self.assertEqual(res.cleaned.venue, "ICLR")
        self.assertEqual(res.cleaned.entry_type, "inproceedings")

    def test_suspected_hallucination(self) -> None:
        entry = CitationEntry(
            key="fake2024",
            title="Quantum Hyperbolic Graph Transformers for Autonomous Underwater Tea Brewing",
            authors=["Smith, John"],
            year="2024",
        )
        res = evaluate_entry(1, entry, [], ["openalex", "crossref", "dblp", "arxiv"])
        self.assertEqual(res.status, VerificationStatus.SUSPECTED_HALLUCINATION)

    def test_title_similarity_normalization(self) -> None:
        self.assertEqual(title_similarity("Attention Is All You Need!", "attention is all you need"), 1.0)
        self.assertEqual(title_similarity("Sørensen–Dice & Łukasz", "Sorensen-Dice and Lukasz"), title_similarity("Sorensen-Dice & Lukasz", "Sorensen-Dice and Lukasz"))

    def test_multiword_surnames_suffixes_and_latin_folds(self) -> None:
        entry = CitationEntry(
            key="tsne2008",
            title="Visualizing Data using t-SNE",
            authors=["Laurens van der Maaten", "Robert J. Smith Jr.", "Sørensen, Poul"],
            year="2008",
        )
        cand = CandidateRecord(
            source="crossref",
            title="Visualizing Data using t-SNE",
            authors=["van der Maaten, Laurens", "Smith, Robert J., Jr.", "Sorensen, Poul"],
            year="2008",
            venue="Journal of Machine Learning Research",
            is_preprint=False,
        )
        res = evaluate_entry(1, entry, [cand], ["crossref"])
        self.assertEqual(res.status, VerificationStatus.VERIFIED)
        self.assertEqual(res.author_similarity, 1.0)

    def test_merge_complementary_fields_across_sources(self) -> None:
        entry = CitationEntry(
            key="vit",
            title="An Image is Worth 16x16 Words",
            authors=["Dosovitskiy, Alexey"],
            year="2021",
        )
        dblp = CandidateRecord(
            source="dblp",
            title="An Image is Worth 16x16 Words",
            authors=["Alexey Dosovitskiy"],
            year="2021",
            venue="ICLR",
            entry_type="inproceedings",
            is_preprint=False,
        )
        crossref = CandidateRecord(
            source="crossref",
            title="An Image is Worth 16x16 Words",
            authors=["Dosovitskiy, Alexey"],
            year="2021",
            venue="ICLR",
            doi="10.1234/iclr.2021.1",
            pages="1-12",
            event_location="Virtual",
            is_preprint=False,
        )
        res = evaluate_entry(1, entry, [dblp, crossref], ["dblp", "crossref"])
        self.assertEqual(res.status, VerificationStatus.VERIFIED)
        self.assertEqual(res.cleaned.doi, "10.1234/iclr.2021.1")
        self.assertEqual(res.cleaned.pages, "1-12")
        self.assertEqual(res.cleaned.event_location, "Virtual")


if __name__ == "__main__":
    unittest.main()
