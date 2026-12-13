import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from build_offline import describe_sheet, read_workbooks


class OfflineParserTests(unittest.TestCase):
    def test_summary_pairs_by_name_not_position(self):
        headers = []
        for i in range(4):
            headers.extend([f"QPI{i}_测量值", f"QPI{i}_上下限"])
        result = describe_sheet([headers])
        self.assertEqual(result["kind"], "summary")
        self.assertEqual([(m["value"], m["limit"]) for m in result["metrics"]],
                         [(0, 1), (2, 3), (4, 5), (6, 7)])

    def test_invalid_summary_fails_explicitly(self):
        with self.assertRaisesRegex(ValueError, "Missing limits"):
            describe_sheet([["QPI1_测量值"]])

    def test_pq_header_anomaly_is_preserved_and_reported(self):
        headers = ["9", "压力(bar) - 1900mA", "流量(L/min) - 1100mA",
                   "压力(bar) - 1100mA", "流量(L/min) - 0mA", "压力(bar) - 0mA"]
        result = describe_sheet([headers])
        self.assertEqual(len(result["pairs"]), 3)
        self.assertEqual(result["pairs"][0], {"current": "1900", "x": 0, "y": 1})
        self.assertEqual(len(result["warnings"]), 1)
        self.assertEqual(headers[0], "9")

    def test_keep_empty_auxiliary_sheets_and_skip_locks(self):
        with tempfile.TemporaryDirectory() as folder:
            book = Workbook()
            book.active.append(["说明", "零件"])
            book.active.append(["验证", "0026"])
            book.create_sheet("空表")
            path = Path(folder)
            book.save(path / "source.xlsx")
            (path / "~$source.xlsx").write_bytes(b"not an xlsx")
            result = read_workbooks(path)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sheets"][0]["rows"][1][1], "0026")
        self.assertEqual(result[0]["sheets"][1]["kind"], "empty")

    def test_current_sheets_use_named_axes(self):
        for flow, pressure in (("F1", "P1_1"), ("F2", "P2_1"), ("F3", "P3-1"), ("F4", "P4-1")):
            result = describe_sheet([[pressure, flow], [9, 3]], "1600mA")
            self.assertEqual(result["pairs"], [{"current": "1600", "x": 1, "y": 0}])
            self.assertEqual(result["layout"], "current-sheet")
        with self.assertRaisesRegex(ValueError, "missing flow"):
            describe_sheet([["a", "b"], [1, 2]], "1900mA")
        self.assertEqual(describe_sheet([[None]], "1900mA")["kind"], "empty")

    def test_recursive_station_pq_skips_running_in_and_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            directory = root / "261027143242333" / "nested"
            directory.mkdir(parents=True)
            book = Workbook()
            book.active.title = "跑合"
            book.active.append(["invalid_测量值"])
            for name in ("1900mA", "1100mA", "0mA"):
                sheet = book.create_sheet(name)
                sheet.append(["F3", "P3-1"])
                sheet.append([3, 9])
            book.create_sheet("Sheet5")
            book.create_sheet("500mA")
            book.save(directory / "ST3.xlsx")
            result = read_workbooks(root)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["format"], "station-pq")
        self.assertEqual(result[0]["testId"], "261027143242333")
        self.assertEqual(result[0]["station"], "ST3")
        self.assertEqual([s["name"] for s in result[0]["sheets"]], ["1900mA", "1100mA", "0mA"])
        self.assertEqual(result[0]["sheets"][0]["rows"][1], [3, 9])

    def test_station_file_without_uid_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            book = Workbook()
            book.active.title = "1900mA"
            book.active.append(["F1", "P1_1"])
            book.active.append([3, 9])
            book.save(Path(folder) / "ST1.xlsx")
            with self.assertRaisesRegex(ValueError, "missing unique test ID"):
                read_workbooks(Path(folder))

    def test_combined_current_station_workbook(self):
        for channel, separator in (("1", "_"), ("2", "_"), ("3", "-"), ("4", "-")):
            pressure, flow = f"P{channel}{separator}1", f"F{channel}"
            headers = [pressure, flow, f"CA{channel}", flow, pressure, flow, pressure, flow, pressure]
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                directory = root / "261123201234330"
                directory.mkdir()
                book = Workbook()
                book.active.title = "Sheet1"
                book.active.append(headers)
                book.active.append([99, 88, 77, 1, 2, 3, 4, 5, 6])
                book.active.append([None, None, None, 7, 8, None, None, None, None])
                book.create_sheet("Sheet2")
                book.save(directory / f"ST{channel}.xlsx")
                parsed = read_workbooks(root)[0]
            self.assertEqual(parsed["format"], "station-pq")
            self.assertEqual(parsed["testId"], "261123201234330")
            self.assertEqual(len(parsed["sheets"]), 1)
            sheet = parsed["sheets"][0]
            self.assertNotIn("warnings", sheet)
            self.assertEqual(len(sheet["notes"]), 1)
            self.assertEqual(sheet["pairs"], [
                {"current": "电流1", "x": 3, "y": 4}, {"current": "电流2", "x": 5, "y": 6},
                {"current": "电流3", "x": 7, "y": 8},
            ])
            self.assertEqual(sheet["rows"][1][:3], [99, 88, 77])
            self.assertEqual(sheet["rows"][2][5:], [None] * 4)
            headers[8] = "P9_1"
            with self.assertRaisesRegex(ValueError, "incomplete or inconsistent"):
                describe_sheet([headers, [1]], "Sheet1")


if __name__ == "__main__":
    unittest.main()
