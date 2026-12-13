import csv
import json
import re
import unittest

import build_siqi_report as report


class SiqiReportTest(unittest.TestCase):
    def test_report_contains_all_original_values(self):
        html = report.OUTPUT.read_text(encoding="utf-8")
        match = re.search(r"const DATA = (.*?);\nconst COLORS", html)
        self.assertIsNotNone(match)
        data = json.loads(match.group(1))
        folders = sorted(path for path in report.SOURCE.iterdir() if path.is_dir())
        self.assertEqual([test["name"] for test in data], [path.name for path in folders])
        for test, folder in zip(data, folders):
            lines = (folder / "Result.txt").read_text(encoding="utf-8-sig").splitlines()
            first = lines.index("(Hz)\t(mm)\tVel. (m/s)\t(N)\tVel. (m/s)\t(N)\t(Nm)") + 1
            self.assertEqual(test["fv"], [line.split("\t") for line in lines[first:] if line.strip()])
            self.assertEqual(len(test["fv"]), len(test["fs"]))
            for index, curve in enumerate(test["fs"], 1):
                self.assertEqual(curve["file"], f"Speed{index}.tsi")
                with (folder / curve["file"]).open(encoding="utf-8-sig", newline="") as stream:
                    source = list(csv.reader(stream, delimiter="\t"))
                self.assertEqual(curve["rows"], source[4:])
        self.assertNotIn("/*__PLOTLY__*/", html)
        self.assertNotIn("/*__DATA__*/", html)
        self.assertNotRegex(html, r'<script\s+[^>]*src=')
        self.assertEqual(report.OUTPUT.name, "siqi_damping_force_report.html")
        for filename in ("siqi_fs_all_data.csv", "siqi_fs_selected_data.csv", "damping_force_curve"):
            self.assertIn(filename, html)

    def test_invalid_tsi_rows_are_rejected(self):
        with self.assertRaises(ValueError):
            report.numeric_row(["1", "NaN"], 2, "sample")
        with self.assertRaises(ValueError):
            report.numeric_row(["1"], 2, "sample")


if __name__ == "__main__":
    unittest.main()
