from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from app.demo import COOKIE
from main import create_app
from src.core.config import CloudSettings, Settings
from test_api import TestEmbedder, TestLlm, pdf


class DemoDeployment(unittest.TestCase):
    origin = "https://demo.example.com"
    password = "fixture-only-password"

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = Settings(Path(temp.name) / "faiss", cloud=CloudSettings(
            ("demo.example.com",), self.password, "fixture-only-signing-key-01234567890",
            documents=1, questions_day=2,
        ))

    def browser(self, app=None):
        return TestClient(app or self.app(), base_url=self.origin, follow_redirects=False,
                          headers={"Origin": self.origin})

    def app(self):
        return create_app(self.settings, embedder=TestEmbedder(), llm=TestLlm())

    def sign_in(self, browser):
        response = browser.post("/login", data={"password": self.password})
        self.assertEqual(response.status_code, 303)
        cookie = response.headers["set-cookie"].lower()
        for attribute in ("secure", "httponly", "samesite=strict"):
            self.assertIn(attribute, cookie)

    def upload(self, browser, text="The venue is Seminar Hall."):
        return browser.post("/api/documents", files={"file": ("event.pdf", pdf(text))})

    def test_auth_host_origin_and_limits_before_parsing(self):
        browser = self.browser()
        self.assertEqual(browser.get("/").status_code, 303)
        self.assertEqual(browser.get("/api/documents").status_code, 401)
        self.assertEqual(browser.get("/api/health", headers={"Host": "healthcheck.railway.app"}).status_code, 200)
        self.assertEqual(browser.get("/api/documents", headers={"Host": "healthcheck.railway.app"}).status_code, 400)
        self.assertEqual(browser.get("/api/health", headers={"Host": "foreign.example"}).status_code, 400)
        self.assertEqual(browser.post("/login", data={"password": self.password},
                                      headers={"Origin": "https://foreign.example"}).status_code, 403)
        self.sign_in(browser)
        self.assertEqual(browser.post("/api/documents", headers={"Content-Length": "999999999"}).status_code, 413)
        self.assertEqual(browser.get("/openapi.json").status_code, 404)
        self.assertEqual(browser.get("/api/documents", headers={"Cookie": f"{COOKIE}=tampered"}).status_code, 401)

    def test_isolation_deduplication_deletion_and_restart(self):
        app = self.app()
        first, second = self.browser(app), self.browser(app)
        self.sign_in(first)
        self.sign_in(second)
        upload = self.upload(first)
        self.assertEqual(upload.status_code, 201, upload.text)
        identifier = upload.json()["id"]
        path = f"/api/documents/{identifier}"
        self.assertEqual(self.upload(first).json()["id"], identifier)
        self.assertEqual(self.upload(first, "A different document.").status_code, 409)
        self.assertEqual(second.get("/api/documents").json(), [])
        self.assertEqual(second.get(path).status_code, 404)
        self.assertEqual(second.delete(path).status_code, 404)
        self.assertEqual(second.post(path + "/questions", json={"question": "Venue?"}).status_code, 404)
        other = self.upload(second).json()["id"]
        self.assertNotEqual(other, identifier)
        self.assertEqual(first.post(path + "/questions", json={
            "question": "Venue?", "additional_document_ids": [other],
        }).status_code, 404)
        restarted = self.browser()
        restarted.cookies.update(first.cookies)
        self.assertEqual(restarted.get(path).status_code, 200)
        self.assertEqual(restarted.delete(path).status_code, 204)
        self.assertEqual(restarted.get(path).status_code, 404)
        cookie = restarted.cookies.get(COOKIE)
        self.assertEqual(restarted.post("/logout").status_code, 303)
        self.assertEqual(restarted.get("/api/documents", headers={"Cookie": f"{COOKIE}={cookie}"}).status_code, 401)

    def test_question_budget_survives_restart_and_empty_scope_skips_model(self):
        browser = self.browser()
        self.sign_in(browser)
        identifier = self.upload(browser).json()["id"]
        path = f"/api/documents/{identifier}/questions"
        for mode in ("grounded", "strict"):
            result = browser.post(path, json={"question": "What is on page 99?", "mode": mode})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["performance"]["model_calls"], 0)
        fresh = self.browser()
        fresh.cookies.update(browser.cookies)
        self.assertEqual(fresh.post(path, json={"question": "Venue?"}).status_code, 429)
