"""Integration tests for FastAPI endpoints and async engine with mocked academic APIs."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from citeguard.engine import CitationEngine
from citeguard.models import CandidateRecord, VerificationStatus
from citeguard.web.app import app


class FakeAPIClient:
    async def lookup_crossref_doi(self, client, doi):
        return None

    async def lookup_arxiv_id(self, client, arxiv_id):
        return []

    async def search_openalex_title(self, client, title):
        if "attention is all you need" in title.lower():
            return [
                CandidateRecord(
                    source="openalex",
                    title="Attention Is All You Need",
                    authors=["Ashish Vaswani", "Noam Shazeer"],
                    year="2017",
                    venue="Advances in Neural Information Processing Systems",
                    doi="10.5555/3295222.3295349",
                    is_preprint=False,
                )
            ]
        return []

    async def search_crossref_title(self, client, title):
        return []

    async def search_dblp_title(self, client, title):
        return []

    async def search_arxiv_title(self, client, title):
        return []


class TestWebAndEngine(unittest.TestCase):
    def test_engine_check_text(self) -> None:
        engine = CitationEngine(api_client=FakeAPIClient())
        bib = """
        @inproceedings{v2017,
          title={Attention Is All You Need},
          author={Vaswani, Ashish and Shazeer, Noam},
          year={2017}
        }
        @article{fake2025,
          title={Completely Fabricated Paper About Invisible Elephants},
          author={Nobody, Test},
          year={2025}
        }
        """
        report = asyncio.run(engine.check_text(bib))
        self.assertEqual(report.summary.total, 2)
        self.assertEqual(report.summary.verified, 1)
        self.assertEqual(report.summary.suspected_hallucination, 1)
        self.assertEqual(report.results[0].status, VerificationStatus.VERIFIED)
        self.assertEqual(report.results[1].status, VerificationStatus.SUSPECTED_HALLUCINATION)

    def test_fastapi_routes(self) -> None:
        client = TestClient(app)

        health = client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        index = client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("CiteGuard", index.text)

        fake_engine = CitationEngine(api_client=FakeAPIClient())
        with patch("citeguard.web.app.CitationEngine", return_value=fake_engine):
            resp = client.post(
                "/api/verify",
                json={
                    "text": "@inproceedings{v2017, title={Attention Is All You Need}, author={Vaswani, Ashish}, year={2017}}",
                    "use_cache": False,
                },
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["summary"]["verified"], 1)

            exp = client.post(
                "/api/export",
                json={
                    "entries": [data["results"][0]["cleaned"]],
                    "format": "gbt7714",
                },
            )
            self.assertEqual(exp.status_code, 200)
            self.assertIn("Attention Is All You Need", exp.text)

    def test_stream_error_and_payload_limits(self) -> None:
        client = TestClient(app)
        oversized = client.post("/api/parse", json={"text": "a" * 500_001})
        self.assertEqual(oversized.status_code, 422)

        failing_engine = AsyncMock()
        failing_engine.check_entries.side_effect = RuntimeError("boom")
        with patch("citeguard.web.app.CitationEngine", return_value=failing_engine):
            resp = client.post(
                "/api/verify/stream",
                json={"text": "10.1038/nature14539", "use_cache": False},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn('"error"', resp.text)


if __name__ == "__main__":
    unittest.main()
