"""Unit tests for academic API response parsers, DOI fallback, and retry/rate-limit handling."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from citeguard.cache import LocalCache
from citeguard.clients import (
    AcademicAPIClient,
    _parse_arxiv_xml,
    _parse_dblp_hits,
    _parse_openalex_item,
)

ARXIV_ATOM_VALID = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2010.11929v2</id>
    <published>2020-10-22T17:55:59Z</published>
    <title>  An Image is Worth 16x16 Words:
      Transformers for Image Recognition at Scale </title>
    <author><name>Alexey Dosovitskiy</name></author>
    <author><name>Lucas Beyer</name></author>
    <arxiv:journal_ref>ICLR 2021</arxiv:journal_ref>
  </entry>
</feed>"""

ARXIV_ATOM_ERROR = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>Error</title></entry>
</feed>"""


class TestClientParsers(unittest.TestCase):
    def test_parse_openalex_item(self) -> None:
        record = _parse_openalex_item(
            {
                "id": "https://openalex.org/W123",
                "display_name": "Deep Learning",
                "publication_year": 2015,
                "doi": "https://doi.org/10.1038/nature14539",
                "type": "article",
                "authorships": [
                    {"author": {"display_name": "Yann LeCun"}},
                    {"author": {"display_name": "Yoshua Bengio"}},
                ],
                "primary_location": {"source": {"display_name": "Nature", "type": "journal"}},
                "biblio": {"volume": "521", "issue": "7553", "first_page": "436", "last_page": "444"},
            }
        )
        self.assertEqual(record.source, "openalex")
        self.assertEqual(record.title, "Deep Learning")
        self.assertEqual(record.authors, ["Yann LeCun", "Yoshua Bengio"])
        self.assertEqual(record.year, "2015")
        self.assertEqual(record.venue, "Nature")
        self.assertEqual(record.volume, "521")
        self.assertEqual(record.number, "7553")
        self.assertEqual(record.pages, "436-444")
        self.assertEqual(record.doi, "10.1038/nature14539")
        self.assertFalse(record.is_preprint)

    def test_parse_arxiv_xml_valid_and_errors(self) -> None:
        records = _parse_arxiv_xml(ARXIV_ATOM_VALID)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.arxiv_id, "2010.11929")
        self.assertEqual(rec.year, "2020")
        self.assertEqual(rec.venue, "ICLR 2021")
        self.assertFalse(rec.is_preprint)
        self.assertEqual(rec.authors, ["Alexey Dosovitskiy", "Lucas Beyer"])

        with self.assertRaises(ValueError):
            _parse_arxiv_xml(ARXIV_ATOM_ERROR)
        with self.assertRaises(ValueError):
            _parse_arxiv_xml("<not-valid-xml")
        with self.assertRaises(ValueError):
            _parse_arxiv_xml("<html/>")

    def test_parse_dblp_hits_single_author_and_disambiguation(self) -> None:
        records = _parse_dblp_hits(
            {
                "result": {
                    "hits": {
                        "hit": [
                            {
                                "info": {
                                    "title": "Sample Paper.",
                                    "authors": {"author": {"text": "Wei Wang 0001"}},
                                    "venue": "CVPR",
                                    "year": "2023",
                                    "type": "Conference and Workshop Papers",
                                    "pages": "100-110",
                                    "doi": "10.1109/CVPR.2023.00010",
                                }
                            }
                        ]
                    }
                }
            }
        )
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.title, "Sample Paper")
        self.assertEqual(rec.authors, ["Wei Wang"])
        self.assertEqual(rec.entry_type, "inproceedings")
        self.assertFalse(rec.is_preprint)


class TestClientRetryAndFallback(unittest.IsolatedAsyncioTestCase):
    async def test_retry_after_header_on_429_and_503(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = LocalCache(Path(tmp) / "test.db")
            api = AcademicAPIClient(cache, source_intervals={"openalex": 0.0})
            replies = [
                httpx.Response(429, headers={"Retry-After": "1.5"}),
                httpx.Response(503),
                httpx.Response(200, json={"results": []}),
            ]
            sleep_mock = AsyncMock()
            with patch("citeguard.clients.asyncio.sleep", sleep_mock):
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(lambda req: replies.pop(0))
                ) as client:
                    records = await api.search_openalex_title(client, "test paper")
            self.assertEqual(records, [])
            self.assertEqual(sleep_mock.await_count, 2)
            self.assertEqual(sleep_mock.await_args_list[0].args[0], 1.5)

    async def test_lookup_openalex_doi_hit_and_404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = LocalCache(Path(tmp) / "test.db")
            api = AcademicAPIClient(cache, source_intervals={"openalex": 0.0})
            replies = [
                httpx.Response(
                    200,
                    json={
                        "id": "https://openalex.org/W42",
                        "display_name": "Deep Learning",
                        "publication_year": 2015,
                        "doi": "https://doi.org/10.1038/nature14539",
                        "authorships": [{"author": {"display_name": "Yann LeCun"}}],
                        "primary_location": {"source": {"display_name": "Nature"}},
                    },
                ),
                httpx.Response(404),
            ]
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda req: replies.pop(0))
            ) as client:
                hit = await api.lookup_openalex_doi(client, "10.1038/nature14539")
                miss = await api.lookup_openalex_doi(client, "10.9999/nonexistent")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit.title, "Deep Learning")
            self.assertEqual(hit.venue, "Nature")
            self.assertIsNone(miss)


if __name__ == "__main__":
    unittest.main()
