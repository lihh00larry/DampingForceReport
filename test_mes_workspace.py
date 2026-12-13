import copy
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

from mes_workspace import init_app
from mes_workspace import a2a, force, pipeline, query, store
from mes_workspace.query import WorkspaceError


CONFIG = {"schema": "GUOKUNCPS", "objects": ["MEASUREMENTS"], "agents": {}}
SPEC = {
    "title": "测试看板",
    "source": {"sql": "SELECT MACHINE, FORCE FROM GUOKUNCPS.MEASUREMENTS", "max_rows": 100},
    "clean": [{"op": "trim", "columns": ["MACHINE"]}, {"op": "cast", "column": "FORCE", "type": "number"}],
    "transform": [{"op": "group", "by": ["MACHINE"], "metrics": [{"column": "FORCE", "op": "sum", "as": "TOTAL"}]}],
    "dashboard": [{"type": "bar", "title": "机台合计", "x": "MACHINE", "y": "TOTAL"},
                  {"type": "metric", "title": "合计", "column": "TOTAL", "aggregate": "sum"}],
    "checks": [{"type": "range", "column": "TOTAL", "min": 0, "max": 100}],
}
DATA = {"columns": ["MACHINE", "FORCE"], "rows": [[" A ", "10"], ["A", "20"], ["B", "5"]], "truncated": False}


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, MES_DATA_DIR=self.tmp.name)
        init_app(self.app)
        self.client = self.app.test_client()
        self.env = patch.dict(os.environ, {"MES_BOOTSTRAP_PASSWORD": "admin123"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.csrf = self.client.get("/mes/api/session").json["csrf"]

    def call(self, path, data=None, method="POST", client=None, csrf=None, **kwargs):
        return (client or self.client).open("/mes/api" + path, method=method, json=data,
                                           headers={"X-CSRF-Token": csrf or self.csrf}, **kwargs)

    def login(self, username="admin", password="admin123", client=None):
        client = client or self.client
        token = client.get("/mes/api/session").json["csrf"]
        response = self.call("/login", {"username": username, "password": password}, client=client, csrf=token)
        if client is self.client and response.status_code == 200:
            self.csrf = response.json["csrf"]
        return response

    def admin_ready(self):
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.call("/password", {"old_password": "admin123", "new_password": "Strong-test-123"}).status_code, 200)
        self.assertEqual(self.login(password="Strong-test-123").status_code, 200)
        self.assertEqual(self.call("/config", CONFIG, "PUT").status_code, 200)

    def create_draft(self):
        response = self.call("/pipelines", {"spec": SPEC})
        self.assertEqual(response.status_code, 200, response.json)
        return response.json["id"]

    def test_login_force_password_csrf_and_audit_ip(self):
        self.assertEqual(self.client.get("/mes/api/pipelines").status_code, 401)
        self.assertEqual(self.client.post("/mes/api/login", json={}).status_code, 403)
        response = self.call("/login", {"username": "admin", "password": "admin123"},
                             environ_overrides={"REMOTE_ADDR": "192.0.2.50"})
        self.csrf = response.json["csrf"]
        self.assertEqual(response.json["user"]["must_change"], 1)
        self.assertEqual(self.client.get("/mes/api/config").status_code, 403)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("Path=/mes", response.headers["Set-Cookie"])
        self.assertEqual(self.call("/password", {"old_password": "bad", "new_password": "Strong-test-123"}).status_code, 400)
        self.assertEqual(self.call("/password", {"old_password": "admin123", "new_password": "Strong-test-123"}).status_code, 200)
        self.assertEqual(self.client.get("/mes/api/config").status_code, 401)
        self.login(password="Strong-test-123")
        events = self.client.get("/mes/api/audit").json["events"]
        self.assertTrue(any(e["action"] == "login" and e["ip"] == "192.0.2.50" for e in events))
        self.assertNotIn("Strong-test", json.dumps(events))

    def test_account_lifecycle_permissions_and_revocation(self):
        self.admin_ready()
        self.assertEqual(self.call("/users", {"username": "tester", "role": "user", "password": "User-test-123"}).status_code, 200)
        other = self.app.test_client()
        logged = self.login("tester", "User-test-123", other)
        token = logged.json["csrf"]
        self.assertEqual(self.call("/password", {"old_password": "User-test-123", "new_password": "Changed-test-123"}, client=other, csrf=token).status_code, 200)
        token = self.login("tester", "Changed-test-123", other).json["csrf"]
        self.assertEqual(other.get("/mes/api/users").status_code, 403)
        self.assertEqual(self.call("/config", CONFIG, "PUT", client=other, csrf=token).status_code, 403)
        users = self.client.get("/mes/api/users").json["users"]
        target = next(u["id"] for u in users if u["username"] == "tester")
        self.assertEqual(self.call(f"/users/{target}", {"active": False}, "PATCH").status_code, 200)
        self.assertEqual(other.get("/mes/api/releases").status_code, 401)
        self.assertEqual(self.call("/users/1", method="DELETE").status_code, 400)
        self.assertEqual(self.call(f"/users/{target}", method="DELETE").status_code, 200)

    def test_failed_logins_throttled(self):
        for _ in range(10):
            self.assertEqual(self.call("/login", {"username": "admin", "password": "wrong"}).status_code, 401)
        self.assertEqual(self.call("/login", {"username": "admin", "password": "admin123"}).status_code, 429)

    def test_draft_validation_publication_and_frozen_refresh(self):
        self.admin_ready()
        ident = self.create_draft()
        self.assertEqual(self.call(f"/pipelines/{ident}/publish", {"revision": 1}).status_code, 400)
        with patch("mes_workspace.query.bridge", return_value=copy.deepcopy(DATA)):
            response = self.call(f"/pipelines/{ident}/preview", {})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["blocks"][1]["value"], 35)
            release = self.call(f"/pipelines/{ident}/publish", {"revision": 1})
            self.assertEqual(release.status_code, 200, release.json)
            rid = release.json["id"]
            original = self.client.get(f"/mes/api/releases/{rid}/manifest").json
            changed = copy.deepcopy(SPEC); changed["title"] = "新草稿"
            self.assertEqual(self.call(f"/pipelines/{ident}", {"spec": changed, "revision": 1}, "PUT").status_code, 200)
            self.assertEqual(self.call(f"/pipelines/{ident}", {"spec": SPEC, "revision": 1}, "PUT").status_code, 409)
            with patch("mes_workspace.a2a.send", side_effect=AssertionError("Refresh must not call Agent")):
                refreshed = self.call(f"/releases/{rid}/refresh", {})
                self.assertEqual(refreshed.status_code, 200, refreshed.json)
            self.assertEqual(self.client.get(f"/mes/api/releases/{rid}/manifest").json, original)
            self.assertIsNotNone(self.client.get(f"/mes/api/releases/{rid}/latest").json["run"])
            with patch("mes_workspace.web.runtime_engine", return_value="new-engine"):
                self.assertEqual(self.call(f"/releases/{rid}/refresh", {}).status_code, 400)

    def test_query_export_and_truncation(self):
        self.admin_ready()
        with patch("mes_workspace.query.bridge", return_value={"columns": ["TEXT"], "rows": [["=1+1"]], "truncated": False}):
            response = self.call("/export", {"sql": SPEC["source"]["sql"]})
            self.assertEqual(response.status_code, 200)
            self.assertIn("'=1+1", response.data.decode("utf-8-sig"))
        with patch("mes_workspace.query.bridge", return_value={**DATA, "truncated": True}):
            self.assertTrue(self.call("/query", {"sql": SPEC["source"]["sql"]}).json["truncated"])
            self.assertEqual(self.call("/export", {"sql": SPEC["source"]["sql"]}).status_code, 400)
            ident = self.create_draft()
            self.assertEqual(self.call(f"/pipelines/{ident}/preview", {}).status_code, 400)
        with patch.dict(os.environ, {"MES_ORACLE_PASSWORD": ""}):
            response = self.call("/query", {"sql": SPEC["source"]["sql"]})
            self.assertEqual(response.status_code, 400)
            self.assertIn("未配置", response.json["error"])

    def test_users_cannot_read_others_drafts_or_publish(self):
        self.admin_ready()
        ident = self.create_draft()
        self.call("/users", {"username": "normal", "role": "user", "password": "Normal-test-123"})
        client = self.app.test_client()
        token = self.login("normal", "Normal-test-123", client).json["csrf"]
        self.call("/password", {"old_password": "Normal-test-123", "new_password": "Normal-change-123"}, client=client, csrf=token)
        token = self.login("normal", "Normal-change-123", client).json["csrf"]
        self.assertEqual(client.get(f"/mes/api/pipelines/{ident}").status_code, 404)
        self.assertEqual(self.call(f"/pipelines/{ident}/publish", {"revision": 1}, client=client, csrf=token).status_code, 403)
        self.assertEqual(client.get("/mes/api/pipelines").json["pipelines"], [])

    def test_agent_dialogue_is_scoped_and_does_not_apply(self):
        self.admin_ready()
        ident = self.create_draft()
        with patch.dict(os.environ, {"MES_A2A_ALLOWED_ORIGINS": "https://agent.example"}):
            cfg = copy.deepcopy(CONFIG); cfg["agents"] = {"clean": {"rpc_url": "https://agent.example/a2a/test"}}
            self.assertEqual(self.call("/config", cfg, "PUT").status_code, 200)
            with patch("mes_workspace.a2a.send", return_value={
                "kind": "message", "contextId": "context-one",
                "parts": [{"kind": "text", "text": "建议"}, {"kind": "data", "data": {"spec": SPEC}}],
            }) as send:
                response = self.call(f"/pipelines/{ident}/agent/clean", {"message": "清理机台空格"})
                self.assertEqual(response.status_code, 200, response.json)
                prompt = send.call_args.args[1]
                self.assertIn("清理机台空格", prompt)
                self.assertNotIn('"rows"', prompt)
                self.assertNotIn("MES_ORACLE_PASSWORD", prompt)
            self.assertEqual(self.client.get(f"/mes/api/pipelines/{ident}").json["revision"], 1)
            history = self.client.get(f"/mes/api/pipelines/{ident}/agent/clean").json
            self.assertEqual(len(history["messages"]), 2)
            self.assertEqual(self.client.get("/mes/api/releases").json["releases"], [])

    def test_agent_pending_poll_continuation_and_busy_recovery(self):
        self.admin_ready()
        ident = self.create_draft()
        path = f"/pipelines/{ident}/agent/clean"
        with patch.dict(os.environ, {"MES_A2A_ALLOWED_ORIGINS": "https://agent.example"}):
            cfg = copy.deepcopy(CONFIG)
            cfg["agents"] = {"clean": {"rpc_url": "https://agent.example/a2a/test"}}
            self.assertEqual(self.call("/config", cfg, "PUT").status_code, 200)
            task = {"kind": "task", "id": "task-one", "contextId": "ctx", "status": {"state": "working"}}
            with patch("mes_workspace.a2a.send", return_value=task) as send:
                self.assertEqual(self.call(path, {"message": "开始"}).json["state"], "working")
                self.assertEqual(self.call(path, {"message": "不可重复提交"}).status_code, 400)
                self.assertEqual(send.call_count, 1)
            pending_input = {**task, "status": {"state": "input-required", "message": {
                "parts": [{"kind": "text", "text": "请选择列"}]}}}
            with patch("mes_workspace.a2a.rpc", return_value=pending_input) as rpc:
                self.assertEqual(self.call(path, {"poll": True}).json["state"], "input-required")
                self.assertEqual(rpc.call_args.args[1:], ("tasks/get", {"id": "task-one", "historyLength": 1}))
            completed = {"kind": "message", "contextId": "ctx", "parts": [{"kind": "text", "text": "完成"}]}
            with patch("mes_workspace.a2a.send", return_value=completed) as send:
                self.assertEqual(self.call(path, {"message": "MACHINE"}).json["state"], "completed")
                self.assertEqual(send.call_args.args[2:], ("ctx", "task-one"))
            self.assertIsNone(self.client.get("/mes/api" + path).json["task_id"])
            with self.app.app_context(), store.database() as db:
                db.execute("UPDATE conversations SET busy=1")
            with patch("mes_workspace.a2a.send") as send:
                self.assertEqual(self.call(path, {"message": "并发冲突"}).status_code, 400)
                send.assert_not_called()
            with self.app.app_context(), store.database() as db:
                db.execute("UPDATE conversations SET busy=0")
            with patch("mes_workspace.a2a.send", side_effect=WorkspaceError("测试超时")):
                self.assertEqual(self.call(path, {"message": "超时"}).status_code, 400)
            history = self.client.get("/mes/api" + path).json
            self.assertFalse(history["busy"])
            self.assertFalse(any(item["content"] == "并发冲突" for item in history["messages"]))

    def test_global_chat_files_references_history_and_scope(self):
        from PIL import Image
        self.admin_ready()
        with patch.dict(os.environ, {"MES_A2A_ALLOWED_ORIGINS": "https://agent.example"}):
            cfg = {**CONFIG, "agents": {"global": {"rpc_url": "https://agent.example/a2a"}}}
            self.assertEqual(self.call("/config", cfg, "PUT").status_code, 200)
            first = self.call("/chats", {"title": "多轮", "scope": "global", "auto_scope": True}).json["id"]
            second = self.call("/chats", {"title": "独立"}).json["id"]
            image = io.BytesIO(); Image.new("RGB", (2, 2)).save(image, format="PNG"); image.seek(0)
            uploaded = self.client.post(f"/mes/api/chats/{first}/files",
                                       data={"file": (image, "paste.png")}, headers={"X-CSRF-Token": self.csrf})
            self.assertEqual(uploaded.status_code, 200, uploaded.json)
            fid = uploaded.json["id"]
            self.assertEqual(self.client.get(f"/mes/api/chats/{second}/files/{fid}").status_code, 404)
            reply = {"kind": "message", "contextId": "global-context", "parts": [
                {"kind": "text", "text": "先清理"}, {"kind": "data", "data": {"scope": "clean"}}]}
            with patch("mes_workspace.a2a.send", return_value=reply) as send:
                response = self.call(f"/chats/{first}/send", {"message": "对示功数据去重", "files": [fid],
                    "references": [{"kind": "force", "id": "force"}]})
                self.assertEqual(response.status_code, 200, response.json)
                self.assertEqual(response.json["scope"], "clean")
                self.assertEqual(send.call_args.args[4][0]["file"]["mimeType"], "image/png")
                response = self.call(f"/chats/{first}/send", {"message": "继续整理"})
                self.assertEqual(response.status_code, 200, response.json)
                self.assertIn("先清理", send.call_args.args[1])
                self.assertEqual(send.call_args.args[2], "global-context")
            self.assertEqual(len(self.client.get(f"/mes/api/chats/{first}").json["messages"]), 4)
            self.assertEqual(self.client.get(f"/mes/api/chats/{second}").json["messages"], [])
            bad = self.call(f"/chats/{second}/send", {"message": "引用别的会话附件", "files": [fid]})
            self.assertEqual(bad.status_code, 400)
            bad_image = self.client.post(f"/mes/api/chats/{first}/files", data={"file": (io.BytesIO(b"bad"), "fake.png")},
                                        headers={"X-CSRF-Token": self.csrf})
            self.assertEqual(bad_image.status_code, 400)
            with patch("mes_workspace.chat.Image.open", side_effect=SyntaxError("broken PNG chunk")):
                malformed = self.client.post(f"/mes/api/chats/{first}/files",
                    data={"file": (io.BytesIO(b"broken"), "bad-crc.png")}, headers={"X-CSRF-Token": self.csrf})
                self.assertEqual(malformed.status_code, 400)
            self.call(f"/chats/{first}", {"scope": "dashboard", "auto_scope": False}, "PATCH")
            with patch("mes_workspace.a2a.send", return_value=reply):
                self.assertEqual(self.call(f"/chats/{first}/send", {"message": "SQL"}).json["scope"], "dashboard")
            with patch("mes_workspace.a2a.send", side_effect=WorkspaceError("测试网络中断")):
                self.assertEqual(self.call(f"/chats/{first}/send", {"message": "重试"}).status_code, 400)
            self.assertFalse(self.client.get(f"/mes/api/chats/{first}").json["thread"]["busy"])
            self.call(f"/chats/{first}", method="DELETE")
            self.assertEqual(self.client.get(f"/mes/api/chats/{first}/files/{fid}").status_code, 404)

    def test_force_result_owned_and_bound_filters(self):
        self.admin_ready()
        selection = force.filters({"barcodes": ["S' OR 1=1"], "retests": "latest"})
        cfg = {"schema": "GUOKUNCPS", "objects": [force.TABLE], "agents": {}}
        self.call("/config", cfg, "PUT")
        with patch("mes_workspace.query.bridge", return_value=force_fixture()) as bridge:
            response = self.call("/force/query", selection)
            self.assertEqual(response.status_code, 200, response.json)
            self.assertNotIn("S' OR 1=1", bridge.call_args.args[0])
            self.assertEqual(bridge.call_args.args[2]["f_code0"], "S' OR 1=1")
            ident = response.json["id"]
            self.assertEqual(self.client.get(f"/mes/api/force/results/{ident}").status_code, 200)
        with patch("mes_workspace.query.bridge", return_value={**force_fixture(), "truncated": True}):
            self.assertEqual(self.call("/force/query", selection).status_code, 400)
        with self.app.app_context(), store.database() as db:
            db.execute("INSERT INTO users(username,password_hash,role,must_change,created_at) "
                       "SELECT 'other-reader',password_hash,'user',0,created_at FROM users WHERE username='admin'")
        other = self.app.test_client()
        self.assertEqual(self.login("other-reader", "Strong-test-123", other).status_code, 200)
        self.assertEqual(other.get(f"/mes/api/force/results/{ident}").status_code, 400)

    def test_application_pipeline_binding_versions_and_force_refresh(self):
        self.admin_ready()
        self.call("/config", {"schema": "GUOKUNCPS", "objects": [force.TABLE], "agents": {}}, "PUT")
        apps = self.client.get("/mes/api/applications").json["applications"]
        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app["id"], app["pipeline_id"])
        self.assertEqual(app["id"], force.APPLICATION_ID)
        rid = app["versions"][0]["id"]
        manifest = self.client.get(f"/mes/api/releases/{rid}/manifest").json
        selection = {"drawing": "D1", "device": "E1", "barcodes": ["S1"],
                     "start": "2026-12-12T00:00", "end": "2026-12-13T00:00", "retests": "latest"}
        with patch("mes_workspace.query.bridge", return_value=force_fixture()) as bridge:
            response = self.call(f"/releases/{rid}/refresh", {"filters": selection})
            self.assertEqual(response.status_code, 200, response.json)
            sql, _, binds = bridge.call_args.args
            self.assertIn(":f_start_at", sql)
            self.assertIn(":f_end_at", sql)
            self.assertNotIn(":start", sql)
            self.assertEqual(set(binds), {"f_drawing", "f_device", "f_start_at", "f_end_at", "f_code0"})
            self.assertEqual(response.json["result"]["pipeline_id"], app["id"])
            self.assertEqual(response.json["result"]["release_id"], rid)
            self.assertEqual(response.json["result"]["kind"], "force")
            self.assertEqual(self.client.get(f"/mes/api/releases/{rid}/manifest").json, manifest)
            spec = copy.deepcopy(manifest["spec"])
            spec["source"]["filters"] = selection
            spec["dashboard"][0]["title"] = "修改后的图表"
            self.assertEqual(self.call(f"/pipelines/{app['id']}", {"spec": spec, "revision": 1}, "PUT").status_code, 200)
            self.assertEqual(self.call(f"/pipelines/{app['id']}/preview", {}).status_code, 200)
            published = self.call(f"/pipelines/{app['id']}/publish", {"revision": 2})
            self.assertEqual(published.status_code, 200, published.json)
            self.assertEqual(published.json["version"], 2)
        again = self.client.get("/mes/api/applications").json["applications"]
        self.assertEqual(len(again), 1)
        self.assertEqual(len(again[0]["versions"]), 2)
        self.assertEqual(again[0]["pipeline_id"], app["id"])
        spec["title"] = "未发布的私有草稿"
        self.call(f"/pipelines/{app['id']}", {"spec": spec, "revision": 2}, "PUT")
        with self.app.app_context(), store.database() as db:
            db.execute("INSERT INTO users(username,password_hash,role,must_change,created_at) "
                       "SELECT 'app-viewer',password_hash,'user',0,created_at FROM users WHERE username='admin'")
        viewer = self.app.test_client()
        login = self.login("app-viewer", "Strong-test-123", viewer)
        detail = viewer.get(f"/mes/api/applications/{app['id']}/pipeline").json
        self.assertFalse(detail["editable"])
        self.assertNotEqual(detail["spec"]["title"], spec["title"])
        self.assertEqual(self.call(f"/pipelines/{app['id']}", {"spec": spec, "revision": 3}, "PUT",
                                  client=viewer, csrf=login.json["csrf"]).status_code, 404)
        latest = viewer.get(f"/mes/api/releases/{rid}/latest").json
        self.assertNotIn("id", latest["run"]["result"])


def force_fixture():
    columns = list(force.REQUIRED) + ["特性"]
    rows = []
    for slot, speed in (("第一速", 0.524), ("第二速", 0.052)):
        for direction in ("复原力", "压缩力"):
            for suffix, value in ((f"({speed}){direction}", "900"), (direction + "上限", "1100"),
                                  (direction + "下限", "700"), (direction + "判断结果", "合格")):
                rows.append([1, "D1", "S1", "E1", "2026-12-12 10:00:00", "P", "Group1" + slot + suffix, value, "1"])
    rows.append([1, "D1", "S1", "E1", "2026-12-12 10:00:00", "P", "Group1激励电流", "0", "1"])
    return {"columns": columns, "rows": rows + [rows[0].copy()], "truncated": False}


class ForceTests(unittest.TestCase):
    def test_dedup_order_sign_bounds_and_retests(self):
        selection = force.filters({"barcodes": ["S1"]})
        result = force.standardize(force_fixture(), selection)
        self.assertEqual(result["counts"]["duplicates"], 1)
        curve = result["curves"][0]
        self.assertEqual(curve["current"], 0)
        self.assertEqual(curve["verdict"], "合格")
        self.assertEqual([p["speed"] for p in curve["points"]], [0.052, 0.524, 0.052, 0.524])
        compression = curve["points"][-1]
        self.assertEqual((compression["force"], compression["lower"], compression["upper"]), (-900, -1100, -700))
        data = force_fixture()
        newer = [row.copy() for row in data["rows"]]
        for row in newer:
            row[0] = 2; row[4] = "2026-12-12 11:00:00"
        data["rows"] += newer
        result = force.standardize(data, selection)
        self.assertEqual(result["counts"]["omitted_retests"], 1)
        self.assertEqual(result["curves"][0]["event_id"], 2)
        self.assertEqual(len(force.standardize(data, {**selection, "retests": "all"})["curves"]), 2)

    def test_conflicting_values_missing_limits_and_ambiguous_speeds(self):
        data = force_fixture()
        conflict = data["rows"][0].copy(); conflict[7] = "999"; data["rows"].append(conflict)
        result = force.standardize(data, force.filters({"barcodes": ["S1"]}))
        self.assertEqual(result["curves"][0]["verdict"], "待检查")
        self.assertIsNone(next(p for p in result["curves"][0]["points"] if p["direction"] == "复原力" and p["speed"] == 0.524)["force"])
        self.assertTrue(any("冲突" in s for s in result["warnings"]))
        data = force_fixture()
        data["rows"] = [r for r in data["rows"] if not r[6].endswith("下限")]
        result = force.standardize(data, force.filters({"barcodes": ["S1"]}))
        self.assertTrue(all(p["lower"] is None for p in result["curves"][0]["points"]))
        self.assertEqual(result["curves"][0]["verdict"], "待检查")
        with self.assertRaises(WorkspaceError):
            force.standardize({**data, "truncated": True}, force.filters({"barcodes": ["S1"]}))
        data = force_fixture()
        for row in data["rows"]:
            if "判断结果" in row[6]:
                row[7] = None
        result = force.standardize(data, force.filters({"barcodes": ["S1"]}))
        self.assertEqual(result["curves"][0]["verdict"], "待检查")
        self.assertTrue(any("缺少有效判定" in s for s in result["warnings"]))


class RuleTests(unittest.TestCase):
    def test_select_cte_and_rejected_sql(self):
        for sql in (
            SPEC["source"]["sql"],
            "SELECT MACHINE, SUM(FORCE) AS F FROM GUOKUNCPS.MEASUREMENTS GROUP BY MACHINE",
            "WITH Q AS (SELECT FORCE FROM GUOKUNCPS.MEASUREMENTS) SELECT MAX(FORCE) FROM Q",
            "WITH q AS (SELECT FORCE FROM guokuncps.measurements) SELECT MAX(FORCE) FROM Q",
            "SELECT TO_DATE('2026-01-01','YYYY-MM-DD'), TRUNC(FORCE), DECODE(MACHINE,'A',1,0) FROM GUOKUNCPS.MEASUREMENTS",
        ):
            with self.subTest(sql=sql):
                self.assertEqual(query.validate_sql(sql, CONFIG), sql)
        for sql in (
            "DELETE FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT * FROM GUOKUNCPS.MEASUREMENTS; DELETE FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT * FROM GUOKUNCPS.MEASUREMENTS FOR UPDATE",
            "SELECT * FROM OTHER.MEASUREMENTS",
            'SELECT * FROM GUOKUNCPS."measurements"',
            "SELECT * FROM GUOKUNCPS.MEASUREMENTS@REMOTE",
            "SELECT UTL_HTTP.REQUEST('https://example.com') FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT evil(FORCE) FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT FORCE INTO x FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT MEASUREMENTS.NEXTVAL FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT MEASUREMENTS.CURRVAL FROM GUOKUNCPS.MEASUREMENTS",
            "SELECT * FROM UNAPPROVED WHERE EXISTS (WITH UNAPPROVED AS "
            "(SELECT * FROM GUOKUNCPS.MEASUREMENTS) SELECT * FROM UNAPPROVED)",
        ):
            with self.subTest(sql=sql), self.assertRaises(WorkspaceError):
                query.validate_sql(sql, CONFIG)

    def test_pipeline_semantics_and_rejections(self):
        pipeline.validate(SPEC, CONFIG)
        result = pipeline.execute(SPEC, copy.deepcopy(DATA))
        self.assertEqual(result["data"]["rows"], [["A", 30], ["B", 5]])
        self.assertTrue(result["passed"])
        invalid = copy.deepcopy(SPEC); invalid["transform"] = [{"op": "python", "code": "print(1)"}]
        with self.assertRaises(WorkspaceError):
            pipeline.validate(invalid, CONFIG)
        changed = copy.deepcopy(SPEC); changed["checks"][0]["max"] = 25
        self.assertFalse(pipeline.execute(changed, copy.deepcopy(DATA))["passed"])
        with self.assertRaises(WorkspaceError):
            pipeline.execute(SPEC, {**DATA, "truncated": True})
        broken = copy.deepcopy(DATA); broken["rows"][0][1] = "not-a-number"
        with self.assertRaises(WorkspaceError):
            pipeline.execute(SPEC, broken)
        from mes_workspace.web import runtime_engine
        with patch("mes_workspace.web.engine_fingerprint", return_value="changed-on-disk"):
            with self.assertRaisesRegex(WorkspaceError, "重启"):
                runtime_engine()

    def test_a2a_rpc_contract_and_task_states(self):
        def respond(url, data=None):
            self.assertEqual(data["method"], "message/send")
            self.assertEqual(data["params"]["message"]["contextId"], "previous")
            self.assertEqual(data["params"]["message"]["taskId"], "pending")
            return {"jsonrpc": "2.0", "id": data["id"], "result": {
                "kind": "task", "id": "task-one", "contextId": "ctx", "status": {"state": "working"}
            }}
        with patch("mes_workspace.a2a.transport", side_effect=respond):
            result = a2a.normalize(a2a.send("https://agent.example/a2a", "hello", "previous", "pending"))
            self.assertEqual(result["state"], "working")
        with self.assertRaises(WorkspaceError):
            a2a.normalize({"kind": "task", "id": "task", "status": {"state": "failed"}})
        with self.assertRaises(WorkspaceError):
            a2a.normalize({"kind": "message", "parts": [{"kind": "text", "text": "```json\ninvalid\n```"}]})
        with patch.dict(os.environ, {"MES_A2A_ALLOWED_ORIGINS": "https://agent.example"}):
            with self.assertRaises(WorkspaceError):
                a2a.endpoint("https://different.example/a2a")
            with self.assertRaises(WorkspaceError):
                a2a.endpoint("https://secret@agent.example/a2a")


if __name__ == "__main__":
    unittest.main()
