import csv
import tempfile
import unittest
from pathlib import Path

from app import create_app
from backend.recommender import FIELDS, load_schemes


class CatalogueContractTests(unittest.TestCase):
    def test_health_privacy_and_request_limits(self):
        client = create_app().test_client()
        health = client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertGreater(health.json["schemes"], 0)
        self.assertEqual(health.headers["Cache-Control"], "no-store")
        self.assertEqual(health.headers["X-Content-Type-Options"], "nosniff")
        oversized = client.post("/api/chat", data="x" * 16385, content_type="application/json")
        self.assertEqual(oversized.status_code, 413)
        self.assertIn("error", oversized.json)

    def test_catalogue_rejects_duplicate_ids_and_missing_required_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.csv"
            row = {field: "" for field in FIELDS}
            row.update(scheme_id="one", scheme_name="Example", category="Example")
            for rows in ([row, row], [{**row, "category": ""}], []):
                with path.open("w", newline="", encoding="utf-8") as file:
                    writer = csv.DictWriter(file, fieldnames=FIELDS)
                    writer.writeheader()
                    writer.writerows(rows)
                with self.assertRaises(ValueError):
                    load_schemes(path)

    def test_start_and_skip_discard_prior_answers(self):
        client = create_app().test_client()
        reset = client.post("/api/chat", json={"stage":"start", "profile":{"age":25}}).json
        self.assertEqual(reset["profile"], {})
        skipped = client.post("/api/chat", json={"stage":"age","message":"skip","profile":{"age":25}}).json
        self.assertNotIn("age", skipped["profile"])
