"""Build a self-contained offline report from the Siqi test exports."""

import csv
import json
import math
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "data" / "siqi damping force raw data"
OUTPUT = ROOT / "siqi_damping_force_report.html"
EXPECTED_COLUMNS = [
    "Time", "Node CurrentA", "AI input2", "AI input2",
    "SpecimenTemperature", "Speed X", "Force Ex", "Disp X",
]


def numeric_row(row, length, context):
    if len(row) != length:
        raise ValueError(f"{context}: expected {length} columns, got {len(row)}")
    for value in row:
        try:
            number = float(value)
        except ValueError as exc:
            raise ValueError(f"{context}: invalid number {value!r}") from exc
        if not math.isfinite(number):
            raise ValueError(f"{context}: non-finite number {value!r}")
    return row


def read_result(path):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    header = "Frequency\tAmplitude\tRebound\tRebound\tCompression\tCompression\tWork"
    try:
        index = lines.index(header)
    except ValueError as exc:
        raise ValueError(f"{path}: FV header not found") from exc
    expected_units = "(Hz)\t(mm)\tVel. (m/s)\t(N)\tVel. (m/s)\t(N)\t(Nm)"
    if index + 1 >= len(lines) or lines[index + 1] != expected_units:
        raise ValueError(f"{path}: unexpected FV units")
    rows = [
        numeric_row(line.split("\t"), 7, f"{path}:{i + 1}")
        for i, line in enumerate(lines[index + 2:], start=index + 2)
        if line.strip()
    ]
    if not rows:
        raise ValueError(f"{path}: no FV data")
    meta = {}
    for line in lines[:index]:
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return rows, meta


def read_tsi(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream, delimiter="\t"))
    if (len(rows) < 5 or not rows[0] or rows[0][0] != "SI ASCII format"
            or rows[1] != EXPECTED_COLUMNS
            or rows[2] != ["s", "A", "Units", "Units", "  ", "m/s", "N", "mm"]):
        raise ValueError(f"{path}: unexpected TSI header or units")
    numeric_row(rows[3], 8, f"{path}: scale row")
    samples = [
        numeric_row(row, 8, f"{path}:{i}")
        for i, row in enumerate(rows[4:], start=5)
        if any(cell.strip() for cell in row)
    ]
    if not samples:
        raise ValueError(f"{path}: no samples")
    return samples


def load_data():
    tests = []
    folders = sorted(path for path in SOURCE.iterdir() if path.is_dir())
    if not folders:
        raise ValueError(f"{SOURCE}: no test folders")
    for folder in folders:
        fv, meta = read_result(folder / "Result.txt")
        files = list(folder.glob("*.tsi"))
        matched = []
        for path in files:
            match = re.fullmatch(r"Speed(\d+)\.tsi", path.name, re.IGNORECASE)
            if not match:
                raise ValueError(f"{path}: cannot determine speed index")
            matched.append((int(match.group(1)), path))
        matched.sort()
        if [index for index, _ in matched] != list(range(1, len(fv) + 1)):
            raise ValueError(f"{folder}: TSI speed indices do not match FV rows")
        tests.append({
            "name": folder.name,
            "meta": meta,
            "fv": fv,
            "fs": [{"file": path.name, "rows": read_tsi(path)} for _, path in matched],
        })
    return tests


def main():
    tests = load_data()
    template = (ROOT / "siqi_report_template.html").read_text(encoding="utf-8")
    plotly = (ROOT / "static" / "plotly.js").read_text(encoding="utf-8")
    data = json.dumps(tests, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    for token in ("/*__PLOTLY__*/", "/*__DATA__*/"):
        if template.count(token) != 1:
            raise ValueError(f"template must contain exactly one {token}")
    report = template.replace("/*__PLOTLY__*/", plotly).replace("/*__DATA__*/", data)
    OUTPUT.write_text(report, encoding="utf-8")
    print(f"Built {OUTPUT}: {len(tests)} tests, "
          f"{sum(len(t['fs']) for t in tests)} FS curves, "
          f"{sum(len(f['rows']) for t in tests for f in t['fs'])} samples")


if __name__ == "__main__":
    main()
