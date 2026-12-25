"""Unit tests for BibTeX and plain-text citation parsing."""

import unittest

from citeguard.parser import parse_bibtex, parse_plaintext_references, parse_references


class TestParser(unittest.TestCase):
    def test_parse_bibtex_nested_braces_and_fields(self) -> None:
        bib = r"""
        @inproceedings{vaswani2017attention,
          title={{Attention} Is All You Need},
          author={Vaswani, Ashish and Shazeer, Noam and Parmar, Niki},
          booktitle={Advances in Neural Information Processing Systems},
          year={2017},
          pages={5998--6008},
          doi={https://doi.org/10.5555/3295222.3295349}
        }
        """
        entries = parse_bibtex(bib)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e.key, "vaswani2017attention")
        self.assertEqual(e.entry_type, "inproceedings")
        self.assertEqual(e.title, "Attention Is All You Need")
        self.assertEqual(len(e.authors), 3)
        self.assertEqual(e.year, "2017")
        self.assertEqual(e.doi, "10.5555/3295222.3295349")
        self.assertEqual(e.pages, "5998-6008")

    def test_parse_arxiv_extraction(self) -> None:
        bib = """
        @article{dosovitskiy2020vit,
          title={An Image is Worth 16x16 Words},
          author={Dosovitskiy, Alexey},
          journal={arXiv preprint arXiv:2010.11929v2},
          year={2020}
        }
        """
        entries = parse_bibtex(bib)
        self.assertEqual(entries[0].arxiv_id, "2010.11929")

    def test_parse_plaintext_ieee_and_gbt(self) -> None:
        text = (
            '[1] A. Vaswani, N. Shazeer, "Attention Is All You Need," NeurIPS, 2017.\n'
            "[2] 张三, 李四. 基于多模态融合的在线学习情感识别研究[J]. 计算机学报, 2023, 46(5): 1001-1015.\n"
        )
        entries, fmt = parse_references(text)
        self.assertEqual(fmt, "plaintext")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].title, "Attention Is All You Need")
        self.assertEqual(entries[0].year, "2017")
        self.assertIn("基于多模态融合", entries[1].title)
        self.assertEqual(entries[1].year, "2023")

    def test_parse_plaintext_skips_short_noise(self) -> None:
        entries = parse_plaintext_references("References\n\n[1] Smith, J. (2022). Deep Learning Basics. Nature.\n")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].title, "Deep Learning Basics")
        self.assertEqual(entries[0].year, "2022")

    def test_parse_latex_accents(self) -> None:
        bib = r"""
        @article{accents,
          title={Schr{\"o}dinger, {R}{\'e}nyi, \c{c}a, \o, \ae},
          author={M{\"u}ller, Hans-J{\"u}rgen},
          journal={Journal of Physics},
          year={2023}
        }
        """
        entry = parse_bibtex(bib)[0]
        self.assertEqual(entry.title, "Schrödinger, Rényi, ça, ø, æ")
        self.assertEqual(entry.authors, ["Müller, Hans-Jürgen"])

    def test_parse_thesis_and_report_institution(self) -> None:
        bib = r"""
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
        thesis, report = parse_bibtex(bib)
        self.assertEqual(thesis.publisher, "University of Toronto")
        self.assertEqual(report.publisher, "OpenAI")
        self.assertNotIn("school", thesis.extra_fields)
        self.assertNotIn("institution", report.extra_fields)

    def test_parse_bibtex_string_macros_and_no_duplicate_eventlocation(self) -> None:
        bib = r"""
        @string{IEEE = "IEEE/CVF"}
        @string{CVPR = IEEE # " Conference on Computer Vision"}
        @inproceedings{he2016,
          title={Deep Residual Learning},
          author={He, Kaiming},
          booktitle=CVPR,
          month=jun,
          year=2016,
          eventlocation={Las Vegas, NV}
        }
        """
        entry = parse_bibtex(bib)[0]
        self.assertEqual(entry.venue, "IEEE/CVF Conference on Computer Vision")
        self.assertEqual(entry.extra_fields.get("month"), "June")
        self.assertEqual(entry.event_location, "Las Vegas, NV")
        self.assertNotIn("eventlocation", entry.extra_fields)

    def test_parse_apa_abbreviations_and_question_titles(self) -> None:
        text = (
            "Smith, A. (2020a). Node.js vs. U.S. policy in v2.0. Nature, 12(3), 10-20.\n"
            "Lee, B. (2021). Can Transformers Reason? Science, 5(1), 1-9.\n"
        )
        entries = parse_plaintext_references(text)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].title, "Node.js vs. U.S. policy in v2.0")
        self.assertEqual(entries[0].year, "2020")
        self.assertEqual(entries[0].venue, "Nature")
        self.assertEqual(entries[1].title, "Can Transformers Reason?")
        self.assertEqual(entries[1].venue, "Science")

    def test_parse_unnumbered_multiline_paragraphs(self) -> None:
        text = (
            "References\n\n"
            "Smith, A. (2020). Deep Learning\n"
            "for Computer Vision. Nature, 12(3), 1-10.\n\n"
            "Jones, B. (2021). Graph Neural\n"
            "Networks. Science, 5(1), 20-30.\n"
        )
        entries = parse_plaintext_references(text)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].title, "Deep Learning for Computer Vision")
        self.assertEqual(entries[1].title, "Graph Neural Networks")


if __name__ == "__main__":
    unittest.main()
