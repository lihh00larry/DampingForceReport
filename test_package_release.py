from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from package_release import APP_VERSION, MANIFEST_NAME, RELEASE_DIRS, RELEASE_FILES, build_package


class PackageReleaseTests(unittest.TestCase):
    def make_source(self, root):
        for name in RELEASE_FILES:
            (root / name).write_text("source", encoding="utf-8")
        for name in RELEASE_DIRS:
            (root / name).mkdir()
        (root / "templates" / "index.html").write_text("template", encoding="utf-8")
        vendor = root / "static" / "vendor"
        vendor.mkdir()
        (vendor / "library.js").write_text("library", encoding="utf-8")
        (root / "damping_batch" / "web").mkdir(parents=True)
        (root / "damping_batch" / "web" / "index.html").write_text("batch", encoding="utf-8")
        (root / "damping_batch" / "engine" / "templates").mkdir(parents=True)
        (root / "damping_batch" / "engine" / "templates" / "spec.xlsx").write_bytes(b"xlsx")

    def test_package_layout_exclusions_and_rebuild(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.make_source(root)
            for name in (
                "data", ".venv", "static\\data", "static\\__pycache__",
                "damping_batch\\\u751f\u6210\u7ed3\u679c",
                "damping_batch\\\u6807\u7b7e\u6570\u636e\u5e93",
                "damping_batch\\uploads",
            ):
                directory = root / name
                directory.mkdir()
                (directory / "private.txt").write_text("private", encoding="utf-8")
            for name in ("private.xlsx", "\u79bb\u7ebf\u66f2\u7ebf\u5206\u6790.html",
                         "static\\measurements.xlsx", "static\\~$lock.xlsx",
                         "mes_workspace\\workspace.sqlite3", "mes_workspace\\workspace.sqlite3-wal",
                         "mes_workspace\\workspace.sqlite3-shm", "mes_workspace\\workspace.sqlite3-journal"):
                (root / name).write_text("private", encoding="utf-8")
            output = build_package(root)
            self.assertEqual(output, root / "dist" / f"webapp_{APP_VERSION}.zip")
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(set(archive.namelist()), set(RELEASE_FILES) | {MANIFEST_NAME} | {
                    "templates/index.html", "static/vendor/library.js",
                    "damping_batch/web/index.html",
                    "damping_batch/engine/templates/spec.xlsx",
                })
                manifest = __import__("json").loads(archive.read(MANIFEST_NAME))
                self.assertEqual(manifest["version"], APP_VERSION)
                manifest_paths = {item["path"] for item in manifest["files"]}
                self.assertEqual(manifest_paths, set(RELEASE_FILES) | {
                    "templates/index.html", "static/vendor/library.js",
                    "damping_batch/web/index.html",
                    "damping_batch/engine/templates/spec.xlsx",
                })
            (root / "app.py").write_text("updated", encoding="utf-8")
            self.assertEqual(build_package(root), output)
            with ZipFile(output) as archive:
                self.assertEqual(archive.read("app.py"), b"updated")
            self.assertEqual(list((root / "dist").iterdir()), [output])

    def test_missing_source_preserves_previous_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.make_source(root)
            output = build_package(root)
            original = output.read_bytes()
            (root / "app.py").unlink()
            with self.assertRaisesRegex(ValueError, "Missing required file"):
                build_package(root)
            self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
