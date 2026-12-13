import unittest
import tempfile
import base64
from pathlib import Path

import tempfile
from pathlib import Path
from urllib.parse import quote

from app import app
from portable_analyzer_bridge import _load_analyzer_module
from portable_analyzer_bridge import _load_analyzer_module


class BatchIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

    def test_mode_entry_and_wrapper(self):
        response = self.client.get("/select_mode")
        self.assertEqual(response.status_code, 200)
        self.assertIn("阻尼力批次数据分析 1.7.23", response.get_data(as_text=True))

        response = self.client.post(
            "/set_mode", data={"analysis_mode": "batch_analysis"}, follow_redirects=False
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/"))

        response = self.client.get("/batch_analysis")
        self.assertEqual(response.status_code, 200)
        self.assertIn('class="batch-frame"', response.get_data(as_text=True))

    def test_integrated_service_endpoints(self):
        response = self.client.get("/batch_portable/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("读取原始 Excel", response.get_data(as_text=True))

        response = self.client.get("/batch_portable/config")
        self.assertEqual(response.status_code, 200)
        self.assertIn("产品配置", response.get_data(as_text=True))

        response = self.client.get("/batch_portable/api/products")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.get_json().get("products"), list)

        response = self.client.get("/batch_portable/api/spec-template.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data.startswith(b"PK"))

    def test_generated_excel_is_downloaded_to_browser(self):
        analyzer = _load_analyzer_module()
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "测试结果.xlsx"
            output.write_bytes(b"PK-test-workbook")
            session_id = "download-test"
            analyzer.SESSIONS[session_id] = {
                "organizedPaths": {str(output)},
            }
            try:
                response = self.client.get(
                    "/batch_portable/api/organized-download",
                    query_string={"path": str(output)},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"PK-test-workbook")
                self.assertIn("attachment", response.headers["Content-Disposition"])
            finally:
                analyzer.SESSIONS.pop(session_id, None)

    def test_remote_result_and_curve_fallback_ui(self):
        page = self.client.get("/batch_portable/").get_data(as_text=True)
        self.assertIn("/batch_portable/api/organized-download?path=", page)
        self.assertNotIn("/batch_portable/api/organized-location?path=", page)
        self.assertIn("文件已在服务器生成，请从下方下载保存到当前电脑。", page)
        report_builder = (
            Path(__file__).resolve().parent / "damping_batch" / "engine" / "build_report.py"
        ).read_text(encoding="utf-8")
        self.assertIn("return 'prepared';", report_builder)
        self.assertIn("save.download=name;", report_builder)
        self.assertIn("curveCopyDownloadPanel", report_builder)
        self.assertIn("新窗口打开", report_builder)
        self.assertIn("const currentLabel=String(curveCurrent||'').endsWith('A')", report_builder)
        self.assertIn("card.append(hint,actions,preview)", report_builder)
        self.assertIn("window.frameElement", report_builder)
        self.assertIn("const visibleTop=frameRect?", report_builder)
        self.assertIn("z-index:10", report_builder)
        self.assertIn("/batch_portable/api/png-export", report_builder)
        definition = report_builder.index("window.absForceTone=window.absForceTone||")
        first_use = report_builder.index("window.absForceTone(", definition)
        self.assertLess(definition, first_use)

    def test_png_export_download(self):
        payload = b"\x89PNG\r\n\x1a\nverified-png"
        name = "后减_1.1A.png"
        response = self.client.post(
            "/batch_portable/api/png-export",
            data=payload,
            headers={
                "Content-Type": "image/png",
                "X-File-Name-B64": base64.b64encode(name.encode("utf-8")).decode(),
            },
        )
        self.assertEqual(response.status_code, 200)
        url = response.get_json()["url"]
        download = self.client.get(url)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.data, payload)
        self.assertEqual(download.headers["Content-Type"], "image/png")
        self.assertIn("attachment", download.headers["Content-Disposition"])
        self.assertIn("filename*=UTF-8", download.headers["Content-Disposition"])
    def test_decrypt_agent_resources(self):
        response = self.client.get("/static/local-decrypt.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("87, 0x7d", response.get_data(as_text=True))
        response.close()
        for path in (
            "/static/local-agent/start-agent.cmd",
            "/static/local-agent/agent.ps1",
            "/static/local-agent/README.txt",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                response.close()

        response = self.client.get("/select_mode")
        page = response.get_data(as_text=True)
        self.assertIn("加密 Excel 支持", page)
        self.assertIn("local-agent/start-agent.cmd", page)
        response.close()

    def test_generated_organize_file_downloads(self):
        analyzer = _load_analyzer_module()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "阻尼力数据整理.xlsx"
            path.write_bytes(b"PK-test-workbook")
            session_id = "download-integration-test"
            analyzer.SESSIONS[session_id] = {"organizedPaths": {str(path)}}
            try:
                url = "/batch_portable/api/organized-download?path=" + quote(str(path), safe="")
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"PK-test-workbook")
                self.assertIn("attachment", response.headers["Content-Disposition"])
                self.assertIn("filename*=UTF-8", response.headers["Content-Disposition"])
            finally:
                analyzer.SESSIONS.pop(session_id, None)

    def test_report_image_copy_has_download_fallback(self):
        source = (
            Path(__file__).parent
            / "damping_batch"
            / "engine"
            / "build_report.py"
        ).read_text(encoding="utf-8")
        self.assertIn("curveCopyDownloadPanel", source)
        self.assertIn("新窗口打开", source)
        self.assertIn("下载 PNG", source)


if __name__ == "__main__":
    unittest.main()
