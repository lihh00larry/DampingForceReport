from __future__ import annotations

import io
from pathlib import Path

from app import app, _data_store

ROOT = Path(__file__).resolve().parents[1]
SIQI_SAMPLE = ROOT / "tsl" / "新建文件夹" / "52-L-JY" / "Result.txt"
PROD_SAMPLE = ROOT / "2026.3.4.csv"


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def set_mode(client, mode: str):
    return client.post("/set_mode", data={"analysis_mode": mode}, follow_redirects=True)


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def run() -> None:
    app.config["TESTING"] = True
    with app.test_client() as client:
        r = client.get("/select_mode")
        assert_true(r.status_code == 200, "GET /select_mode failed")

        # Siqi mode analyze
        assert_true(SIQI_SAMPLE.exists(), f"Missing sample: {SIQI_SAMPLE}")
        r = set_mode(client, "siqi")
        assert_true(r.status_code == 200, "Set siqi mode failed")
        siqi_bytes = read_bytes(SIQI_SAMPLE)
        data = {
            "plot_backend": "plotly",
            "analyze_mode": "replace",
            "files": [(io.BytesIO(siqi_bytes), "Result.txt")],
        }
        r = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
        assert_true(r.status_code == 200, "Siqi analyze failed")
        with client.session_transaction() as sess:
            sid = sess.get("sid")
        assert_true(bool(sid), "Siqi sid missing")
        entry = _data_store.get(sid)
        assert_true(bool(entry and entry.get("datasets")), "Siqi dataset missing")

        # Production mode analyze
        assert_true(PROD_SAMPLE.exists(), f"Missing sample: {PROD_SAMPLE}")
        r = set_mode(client, "prod")
        assert_true(r.status_code == 200, "Set prod mode failed")
        prod_bytes = read_bytes(PROD_SAMPLE)
        data = {
            "plot_backend": "plotly",
            "analyze_mode": "replace",
            "files": [(io.BytesIO(prod_bytes), "2026.3.4.csv")],
        }
        r = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
        assert_true(r.status_code == 200, "Prod analyze failed")
        with client.session_transaction() as sess:
            sid = sess.get("sid")
        assert_true(bool(sid), "Prod sid missing")
        entry = _data_store.get(sid)
        assert_true(bool(entry and entry.get("datasets")), "Prod dataset missing")

        # MTS mode sanity path: no dpd in workspace, expect graceful response
        r = set_mode(client, "mts")
        assert_true(r.status_code == 200, "Set mts mode failed")
        data = {
            "plot_backend": "plotly",
            "analyze_mode": "replace",
            "files": [(io.BytesIO(prod_bytes), "2026.3.4.csv")],
        }
        r = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
        assert_true(r.status_code == 200, "MTS graceful fallback failed")

    print("SMOKE_TEST_OK")


if __name__ == "__main__":
    run()
