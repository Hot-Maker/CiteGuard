"""Bibliographies must not accumulate fields after import and automatic enrichment."""

import unittest

from citeguard.clients import _parse_crossref_item
from citeguard.formatter import IEEEOptions, export_formatted_text
from citeguard.matcher import evaluate_entry
from citeguard.parser import parse_references


class TestAutomaticFormatting(unittest.TestCase):
    def test_compact_journal(self):
        text = "Smith, A. (2020). Deep Learning. Nature 12(3): 22-25. https://doi.org/10.1000/sample"
        entry = parse_references(text)[0][0]
        self.assertEqual(
            (entry.venue, entry.volume, entry.number, entry.pages), ("Nature", "12", "3", "22-25")
        )
        self.assertEqual(
            export_formatted_text([entry], "apa").strip(),
            "Smith, A. (2020). Deep Learning. Nature, 12(3), 22–25. https://doi.org/10.1000/sample",
        )

    def test_conference_doi(self):
        entry = parse_references("10.1109/CVPR.2016.90")[0][0]
        record = _parse_crossref_item(
            {
                "type": "proceedings-article",
                "DOI": entry.doi,
                "author": [{"given": "Kaiming", "family": "He"}],
                "title": ["Deep Residual Learning for Image Recognition"],
                "container-title": ["2016 IEEE Conference on Computer Vision and Pattern Recognition"],
                "event": {
                    "location": "Las Vegas, NV, USA",
                    "start": {"date-parts": [[2016, 6, 27]]},
                    "end": {"date-parts": [[2016, 6, 30]]},
                },
                "issued": {"date-parts": [[2016]]},
                "publisher": "IEEE",
                "page": "770-778",
            }
        )
        result = evaluate_entry(1, entry, [record], ["crossref(doi)"])
        cleaned = result.cleaned
        self.assertEqual(result.status, "verified")
        self.assertEqual(cleaned.event_date, "2016-06-27/2016-06-30")
        self.assertEqual(cleaned.publication_type, "会议论文")
        self.assertEqual(cleaned.paper_url, "https://doi.org/10.1109/CVPR.2016.90")
        self.assertIsNone(cleaned.publisher_place)
        for style in ("apa", "ieee", "gbt7714"):
            ref = export_formatted_text([cleaned], style)
            self.assertEqual(ref.count(entry.doi), 1)
            self.assertNotIn("Las Vegas", ref)
            self.assertNotIn("Jun.", ref)
            self.assertEqual(export_formatted_text(parse_references(ref)[0], style), ref)

        for location in (True, False):
            for dates in (True, False):
                opts = IEEEOptions(location, dates)
                ref = export_formatted_text([cleaned], "ieee", opts)
                self.assertEqual("Las Vegas" in ref, location)
                self.assertEqual("Jun. 27–30" in ref, dates)
                self.assertIn("2016", ref)
                pasted = parse_references(ref)[0]
                self.assertEqual(
                    export_formatted_text(pasted, "ieee"), export_formatted_text([cleaned], "ieee")
                )

    def test_contaminated_proceedings_and_journal(self):
        raw = (
            '[1] Girshick and R, "Fast R-CNN," in In Proceedings of the IEEE International Conference '
            "on Computer Vision (ICCV), Santiago, Chile, 7–13 December 2015; pp, 2015, pp. 1440-1448.\n"
            '[2] Smith, J. Lee, and A, "Sample," IEEE Access 2020, vol. 8, pp. 10–19, 2020.'
        )
        entries = parse_references(raw)[0]
        out = export_formatted_text(entries, "ieee")
        self.assertIn('R. Girshick, "Fast R-CNN," in Proc. IEEE', out)
        self.assertNotIn("Chile", out)
        self.assertNotIn("December", out)
        self.assertEqual(out.count("2015"), 1)
        self.assertEqual(out.count("2020"), 1)
        self.assertEqual(out.count("pp."), 2)
        self.assertIn("J. Smith and A. Lee", out)
        self.assertEqual(entries[0].event_location, "Santiago, Chile")
        self.assertEqual(export_formatted_text(parse_references(out)[0], "ieee"), out)

    def test_publisher_source(self):
        raw = "Doe, J.; Smith, A. Sample title. In Proceedings of the AAAI Conference on Artificial Intelligence, Virtual, 22 February–1 March 2022; pp. 100–110."
        e = parse_references(raw)[0][0]
        self.assertEqual(e.title, "Sample title")
        self.assertEqual(e.event_location, "Virtual")
        self.assertEqual(e.event_date, "22 February–1 March 2022")
        self.assertEqual(e.pages, "100–110")

    def test_ieee_issue_and_article_id_are_independent(self):
        raw = '[1] A. Smith, "Sample," Heliyon, vol. 9, no. 4, Art. no. e14558, 2023.'
        entry = parse_references(raw)[0][0]
        self.assertEqual(entry.number, "4")
        hidden = export_formatted_text([entry], "ieee", IEEEOptions(show_issue=False))
        self.assertEqual(hidden.strip(), raw.replace("no. 4, ", ""))
        parsed = parse_references(hidden)[0][0]
        self.assertIsNone(parsed.number)
        self.assertEqual(parsed.article_number, "e14558")
        self.assertEqual(export_formatted_text([parsed], "ieee"), hidden)
        self.assertEqual(export_formatted_text([entry], "ieee").strip(), raw)

    def test_publisher_chapter_and_authors(self):
        raw = (
            "Carion, N.; Massa, F. Example. In Computer Vision—ECCV 2020; Springer: Cham, 2020; pp. 213–229."
        )
        e = parse_references(raw)[0][0]
        self.assertEqual(e.authors, ["Carion, N", "Massa, F"])
        self.assertEqual(
            (e.venue, e.publisher, e.publisher_place), ("Computer Vision—ECCV", "Springer", "Cham")
        )
        self.assertEqual(e.entry_type, "incollection")
        self.assertEqual(export_formatted_text([e], "ieee").count("2020"), 1)

    def test_abbreviated_authors(self):
        text = '[1] A. Smith et al., "Sample paper," Nature, vol. 12, pp. 10-23, 2024.'
        entry = parse_references(text)[0][0]
        self.assertEqual(entry.authors, ["A. Smith"])
        self.assertEqual(export_formatted_text([entry], "ieee").strip(), text.replace("10-23", "10–23"))

    def test_doi_conflict_does_not_silently_replace_entry(self):
        entry = parse_references("@article{x,title={A different paper about physics},doi={10.1234/abc}}")[0][
            0
        ]
        records = [
            _parse_crossref_item({"title": [title], "DOI": doi})
            for title, doi in [("A study of biology", entry.doi), (entry.title, "10.1111/other")]
        ]
        result = evaluate_entry(1, entry, records, ["crossref"])
        self.assertEqual(result.status, "unverified")
        self.assertEqual(result.cleaned, entry)
