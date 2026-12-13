import json
import re
import unittest
from html.parser import HTMLParser
from unittest.mock import patch

from app import app
from build_production import render_production
from package_release import release_files, ROOT


class ProductionTests(unittest.TestCase):
    def test_route_and_mode(self):
        client = app.test_client()
        self.assertIn("产线阻尼力 Excel", client.get("/select_mode").get_data(as_text=True))
        client.post("/set_mode", data={"analysis_mode": "production_excel"})
        self.assertTrue(client.get("/").location.endswith("/production_analysis"))
        self.assertTrue(client.post("/analyze").location.endswith("/production_analysis"))
        with patch("build_production.read_files", side_effect=AssertionError("No server business data")):
            response = client.get("/production_analysis")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="mainProgramLink" class=', html)
        self.assertIn("const ProductionModel", html)
        for control in ("allSelected", "selectAll", "selectNone", "familyFilter", "partFilter", "wideTable", "exportTable",
                        "speedPart", "speedGroup", "speedSettings", "speedHistory", "undoSpeed"):
            self.assertIn(f'id="{control}"', html)
        payload = json.loads(re.search(r'<script id="productionData" type="application/json">(.*?)</script>', html, re.S)[1])
        self.assertEqual(payload["books"], [])

    def test_offline_is_embedded_and_escaped(self):
        html = render_production([{"name": "</script><script>alert(1)</script>", "sheets": []}])
        self.assertIn('id="mainProgramLink" hidden', html)
        class ResourceParser(HTMLParser):
            resources = []

            def handle_starttag(self, tag, attrs):
                for name, value in attrs:
                    if name == "src" or (tag == "link" and name == "href"):
                        self.resources.append(value)

        parser = ResourceParser()
        parser.feed(html)
        self.assertEqual(parser.resources, [])
        self.assertNotIn("/*__APP__*/", html)
        self.assertNotIn("/*__STYLE__*/", html)
        self.assertNotIn("/*__PLOTLY__*/", html)
        payload = json.loads(re.search(r'<script id="productionData" type="application/json">(.*?)</script>', html, re.S)[1])
        self.assertEqual(payload["books"][0]["name"], "</script><script>alert(1)</script>")

    def test_speed_panel_is_collapsed_above_filters(self):
        html = render_production([])
        self.assertIn('<details id="speedPanel" class="panel"><summary>', html)
        self.assertLess(html.index('id="stats"'), html.index('id="speedPanel"'))
        self.assertLess(html.index('id="speedPanel"'), html.index('id="search"'))
        self.assertEqual(html.count('id="speedSettings"'), 1)

    def test_workspace_embeds_speed_corrections_and_history(self):
        workspace = {"edits": {}, "history": [], "speedSettings": {'["AQ1","Group1","1"]': .052},
                     "speedHistory": [{"type": "set", "before": None, "after": .052}]}
        html = render_production([], workspace=workspace)
        payload = json.loads(re.search(r'<script id="productionData" type="application/json">(.*?)</script>', html, re.S)[1])
        self.assertEqual(payload["speedSettings"], workspace["speedSettings"])
        self.assertEqual(payload["speedHistory"], workspace["speedHistory"])
        plain = render_production([])
        plain_payload = json.loads(re.search(r'<script id="productionData" type="application/json">(.*?)</script>', plain, re.S)[1])
        self.assertNotEqual(payload["scope"], plain_payload["scope"])
        for control in ("exportSpeedConfig", "importSpeedConfig", "speedConfigFile", "saveSpeedHtml"):
            self.assertIn(f'id="{control}"', html)
        for invalid in (-1, float("inf"), True, "0.052"):
            with self.assertRaises(ValueError):
                render_production([], workspace={**workspace, "speedSettings": {'["AQ1","Group1","1"]': invalid}})

    def test_wide_table_freezes_product_verdict_current(self):
        html = render_production([])
        self.assertIn("<th>产品</th><th>整件判定</th><th>电流 (A)</th>", html)
        self.assertIn("#wideTable td:nth-child(-n+3)", html)
        self.assertIn("--frozen-product-width", html)
        self.assertIn("--frozen-current-left", html)
        self.assertIn('["产品条码", "整件当前判定", "电流 (A)"', html)

    def test_packaging_includes_sources_not_private_report(self):
        paths = {p.name for p in release_files(ROOT)}
        self.assertTrue({"build_production.py", "production_model.js", "production_viewer.js",
                         "production_viewer.html"}.issubset(paths))
        self.assertNotIn("产线阻尼力分析.html", paths)
        self.assertNotIn("XM昆仑_产线阻尼力分析.html", paths)


if __name__ == "__main__":
    unittest.main()
