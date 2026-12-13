import unittest
import os
import subprocess
import sys
import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from app import app
from build_offline import build, render_viewer
from version import APP_VERSION


class PQModuleTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_module_entry_and_return_link(self):
        response = self.client.get("/select_mode")
        self.assertIn("PQ流量数据分析", response.get_data(as_text=True))
        self.assertIn(APP_VERSION, response.get_data(as_text=True))
        response = self.client.post("/set_mode", data={"analysis_mode": "pq"})
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/")
        self.assertTrue(response.location.endswith("/pq_analysis"))
        with patch("build_offline.read_workbooks", side_effect=AssertionError("Must not load default workbooks")):
            response = self.client.get("/pq_analysis")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('id="mainProgramLink" href="/select_mode"', body)
        self.assertIn("webkitdirectory", body)
        self.assertIn("const OfflineExcel", body)
        self.assertIn(APP_VERSION, body)
        self.assertNotIn("/*__APP__*/", body)
        payload = json.loads(re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>', body, re.S)[1])
        self.assertEqual(payload["books"], [])
        self.assertEqual(payload["workspaceScope"], "empty-start-v1")

    def test_existing_modes_keep_existing_page(self):
        for mode in ("mts", "siqi", "prod"):
            self.client.post("/set_mode", data={"analysis_mode": mode})
            response = self.client.get("/")
            self.assertEqual(response.status_code, 200, mode)
            self.assertIn('action="/analyze"', response.get_data(as_text=True))

    def test_legacy_analyze_does_not_parse_pq_as_force(self):
        self.client.post("/set_mode", data={"analysis_mode": "pq"})
        response = self.client.post("/analyze")
        self.assertTrue(response.location.endswith("/pq_analysis"))

    def test_empty_offline_viewer_still_contains_upload_ui(self):
        html = render_viewer([])
        self.assertIn('"books":[]', html)
        self.assertIn('id="mainProgramLink" hidden', html)
        self.assertIn('id="clearData"', html)
        self.assertIn('id="saveWorkspace"', html)

    def test_default_build_does_not_read_business_data(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "empty.html"
            with patch("build_offline.read_workbooks", side_effect=AssertionError("Must not read data")):
                build(None, output)
            body = output.read_text(encoding="utf-8")
        payload = json.loads(re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>', body, re.S)[1])
        self.assertEqual(payload["books"], [])

    def test_secret_key_can_be_set_without_editing_source(self):
        env = dict(os.environ, SECRET_KEY="deployment-test-not-a-real-secret")
        result = subprocess.run(
            [sys.executable, "-c",
             "from app import app; assert app.config['SECRET_KEY'] == 'deployment-test-not-a-real-secret'"],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
