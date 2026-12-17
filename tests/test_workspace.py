"""Integration tests for the SQLite-backed catalogue and workspace API."""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from app import create_app
from backend import database

DATA = Path(__file__).resolve().parents[1] / "data/government_schemes.csv"


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.config = {"TESTING": True, "DATABASE_PATH": str(self.path), "SECRET_KEY": "test-only"}
        self.app = create_app(DATA, self.config)
        self.client = self.app.test_client()
        self.items = self.client.get("/api/schemes").json["schemes"]
        self.first, self.second, self.third = [x["scheme_id"] for x in self.items[:3]]

    @staticmethod
    def token(client):
        return {"X-CSRF-Token": client.get("/api/workspace").json["csrf_token"]}

    def test_paginated_catalogue_filters_and_search(self):
        data = self.client.get("/api/categories").json
        self.assertEqual(data["total"], len(self.items))
        first = self.client.get("/api/schemes?page=1&limit=10").json
        second = self.client.get("/api/schemes?page=2&limit=10").json
        self.assertEqual(first["count"], len(self.items))
        self.assertEqual(len(first["schemes"]), 10)
        self.assertEqual(first["total_pages"], 10)
        self.assertTrue(set(s["scheme_id"] for s in first["schemes"]).isdisjoint(s["scheme_id"] for s in second["schemes"]))
        cat = self.items[0]["category"]
        filtered = self.client.get("/api/schemes", query_string={"category": cat,"q":"scholarship","sort":"name","page":1,"limit":50}).json
        self.assertGreater(filtered["count"], 0)
        self.assertTrue(all(s["category"] == cat for s in filtered["schemes"]))
        names = [s["scheme_name"].casefold() for s in filtered["schemes"]]
        self.assertEqual(names, sorted(names))
        injection = self.client.get("/api/schemes", query_string={"q": "' OR 1=1 --"}).json
        self.assertEqual(injection["count"], 0)

    def test_invalid_filters(self):
        for query in ("page=0","limit=51","page=abc","sort=unknown","q="+"a"*121):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/api/schemes?"+query).status_code,400)

    def test_comparison_preserves_order(self):
        response=self.client.get("/api/compare",query_string=[("id",self.third),("id",self.first)])
        self.assertEqual([s["scheme_id"] for s in response.json["schemes"]],[self.third,self.first])
        for ids in ([self.first],[self.first,self.first],[self.first,self.second,self.third,"XYZ"]):
            self.assertEqual(self.client.get("/api/compare",query_string=[("id",i) for i in ids]).status_code,400)
        self.assertEqual(self.client.get("/api/compare",query_string=[("id",self.first),("id","missing")]).status_code,404)

    def test_workspace_crud_and_idempotence(self):
        headers=self.token(self.client)
        url="/api/workspace/schemes/"+self.first
        saved=self.client.put(url,headers=headers).json
        self.assertEqual(saved["counts"]["saved"],1)
        changed=self.client.patch(url,headers=headers,json={"status":"researching"}).json
        self.assertEqual(changed["items"][0]["status"],"researching")
        self.assertEqual(self.client.put(url,headers=headers).json["items"][0]["status"],"researching")
        self.assertEqual(self.client.patch(url,headers=headers,json={"status":"unknown"}).status_code,400)
        self.assertEqual(self.client.patch(url,headers=headers,json={"status":"ready","x":1}).status_code,400)
        self.assertEqual(self.client.put("/api/workspace/schemes/unknown",headers=headers).status_code,404)
        self.assertEqual(self.client.delete(url,headers=headers).json["total"],0)
        self.assertEqual(self.client.delete(url,headers=headers).status_code,200)

    def test_csrf_and_workspace_isolation(self):
        url="/api/workspace/schemes/"+self.first
        owner_headers=self.token(self.client)
        self.assertEqual(self.client.put(url).status_code,403)
        self.assertEqual(self.client.put(url,headers=owner_headers).status_code,200)
        other=self.app.test_client()
        self.assertEqual(other.get("/api/workspace").json["total"],0)
        self.assertEqual(other.delete(url,headers=owner_headers).status_code,403)
        other_headers=self.token(other)
        self.assertEqual(other.patch(url,headers=other_headers,json={"status":"applied"}).status_code,404)
        self.assertEqual(other.delete(url,headers=other_headers).json["total"],0)
        self.assertEqual(self.client.get("/api/workspace").json["total"],1)
        cleared=self.client.delete("/api/workspace",headers=owner_headers).json
        self.assertEqual(cleared["total"],0)
        self.assertNotEqual(cleared["csrf_token"],owner_headers["X-CSRF-Token"])
        self.assertEqual(self.client.put(url,headers=owner_headers).status_code,403)

    def test_persistence_and_reseed(self):
        headers=self.token(self.client)
        url="/api/workspace/schemes/"+self.first
        self.client.put(url,headers=headers)
        self.client.patch(url,headers=headers,json={"status":"ready"})
        cookie=self.client.get_cookie("session")
        # A new process starts against the same file and stable session signing secret.
        new=create_app(DATA,self.config).test_client()
        new.set_cookie("session",cookie.value)
        self.assertEqual(new.get("/api/workspace").json["items"][0]["status"],"ready")
        with DATA.open(newline="",encoding="utf-8") as source:
            reader=csv.DictReader(source); rows=list(reader); fields=reader.fieldnames
        altered=Path(self.temp.name)/"updated.csv"
        with altered.open("w",newline="",encoding="utf-8") as stream:
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(rows[1:])
        reseeded=create_app(altered,self.config).test_client()
        reseeded.set_cookie("session",cookie.value)
        item=reseeded.get("/api/workspace").json["items"][0]
        self.assertEqual(item["status"],"ready")
        self.assertFalse(item["available"])
        self.assertEqual(reseeded.get("/api/scheme/"+self.first).status_code,404)

    def test_expired_workspace_and_profile_not_persisted(self):
        headers=self.token(self.client)
        self.client.post("/api/chat",json={"stage":"age","message":"21","profile":{"interests":["Education and scholarships"]}})
        self.client.post("/api/recommend",json={"profile":{"age":21,"annual_income":350000}})
        with database.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0],0)
        self.client.put("/api/workspace/schemes/"+self.first,headers=headers)
        stale=(datetime.now(timezone.utc)-timedelta(days=31)).isoformat(timespec="seconds")
        with database.connect(self.path) as conn:
            conn.execute("UPDATE workspaces SET last_seen=?",(stale,))
        self.assertEqual(self.client.get("/api/workspace").json["total"],0)
        self.client.put("/api/workspace/schemes/"+self.second,headers=headers)
        saved=self.client.get("/api/workspace").json
        self.assertEqual([i["scheme"]["scheme_id"] for i in saved["items"]],[self.second])

    def test_security_headers(self):
        response=self.client.get("/api/workspace")
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertIn("HttpOnly",response.headers["Set-Cookie"])
        self.assertIn("SameSite=Lax",response.headers["Set-Cookie"])
        self.assertIn("frame-ancestors 'none'",response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["X-Content-Type-Options"],"nosniff")
