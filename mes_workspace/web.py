from __future__ import annotations

import hmac
import json
import os
import re
import threading
import time
import uuid
from importlib.metadata import version
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, make_response, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import a2a, pipeline, query, store
from .query import WorkspaceError


bp = Blueprint("mes", __name__, url_prefix="/mes", template_folder="templates",
               static_folder="static")
_init_lock = threading.Lock()
COOKIE = "mes_session"
CSRF_COOKIE = "mes_csrf"


def fail(message, status=400):
    response = jsonify(error=message)
    response.status_code = status
    return response


def body():
    value = request.get_json()
    if not isinstance(value, dict):
        raise WorkspaceError("请求必须为 JSON 对象。")
    return value


def admin():
    if g.user["role"] != "admin":
        from werkzeug.exceptions import Forbidden
        raise Forbidden("仅管理员可执行此操作。")


def cookie(response, name, value, age):
    response.set_cookie(name, value, max_age=age, httponly=True,
                        secure=request.is_secure or os.environ.get("MES_COOKIE_SECURE") == "1",
                        samesite="Strict", path="/mes")


def password_valid(value):
    if not isinstance(value, str) or not 10 <= len(value) <= 128 or value == "admin123":
        raise WorkspaceError("新密码须为 10–128 字符，不能使用初始密码。")


def user_public(row):
    return {k: row[k] for k in ("id", "username", "role", "active", "must_change")}


def engine_fingerprint():
    files = ("pipeline.py", "query.py", "oracle_runner.py", "force.py")
    return pipeline.ENGINE + ":" + store.digest("".join(
        Path(__file__).with_name(name).read_text(encoding="utf-8") for name in files
    ) + version("pandas") + ":" + version("sqlglot"))


_LOADED_ENGINE = engine_fingerprint()


def runtime_engine():
    if engine_fingerprint() != _LOADED_ENGINE:
        raise WorkspaceError("执行引擎文件已更新，请重启服务后重新验证并发布，避免混用新旧代码。")
    return _LOADED_ENGINE


@bp.before_request
def protect():
    if request.endpoint == "mes.static" or request.endpoint == "mes.index":
        return None
    request.max_content_length = 5 * 1024 * 1024 if request.endpoint == "mes.chat_upload" else 256 * 1024
    key = str(store.data_dir().resolve())
    with _init_lock:
        initialized = current_app.extensions.setdefault("mes_initialized", set())
        if key not in initialized:
            store.initialize()
            initialized.add(key)
    token = request.cookies.get(COOKIE, "")
    with store.database() as db:
        g.user = db.execute(
            "SELECT u.*,s.csrf FROM users u JOIN sessions s ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires>? AND u.active=1",
            (store.digest(token), time.time()),
        ).fetchone() if token else None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            return fail("请求来源不匹配。", 403)
        expected = g.user["csrf"] if g.user else request.cookies.get(CSRF_COOKIE, "")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            return fail("CSRF 校验失败，请刷新页面。", 403)
    if request.endpoint in ("mes.session_info", "mes.login"):
        return None
    if not g.user:
        return fail("请先登录。", 401)
    if g.user["must_change"] and request.endpoint not in ("mes.change_password", "mes.logout"):
        return fail("首次登录或重置密码后必须先修改密码。", 403)
    return None


@bp.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


@bp.errorhandler(WorkspaceError)
def invalid(exc):
    with store.database() as db:
        store.audit(db, g.user["username"] if getattr(g, "user", None) else "",
                    "request_rejected", False, request.path)
    return fail(str(exc))


@bp.errorhandler(HTTPException)
def http_error(exc):
    return fail(exc.description, exc.code)


@bp.errorhandler(Exception)
def unexpected(exc):
    incident = uuid.uuid4().hex[:12]
    current_app.logger.error("MES failure %s %s %s", incident, request.path, type(exc).__name__)
    return fail(f"服务异常，事件编号 {incident}；未声明操作成功，请联系管理员。", 500)


@bp.get("/")
def index():
    return render_template("mes.html")


@bp.get("/api/session")
def session_info():
    csrf = g.user["csrf"] if g.user else store.new_token()
    response = jsonify(user=user_public(g.user) if g.user else None, csrf=csrf)
    cookie(response, CSRF_COOKIE, csrf, 8 * 3600)
    return response


@bp.post("/api/login")
def login():
    data = body()
    username, password = data.get("username", ""), data.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str) or len(username) > 64 or len(password) > 128:
        raise WorkspaceError("登录参数无效。")
    username = username.strip().lower()
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        count = db.execute(
            "SELECT COUNT(*) FROM audit WHERE action='login' AND success=0 AND at>? "
            "AND (actor=? OR ip=?)", (time.time() - 900, username, request.remote_addr or ""),
        ).fetchone()[0]
        if count >= 10:
            store.audit(db, username, "login_limited", False)
            return fail("失败次数过多，请 15 分钟后重试。", 429)
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row or not row["active"] or not check_password_hash(row["password_hash"], password):
            store.audit(db, username, "login", False)
            return fail("用户名或密码错误，或账号已停用。", 401)
        token, csrf = store.new_token(), store.new_token()
        db.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        db.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                   (store.digest(token), row["id"], csrf, time.time() + 8 * 3600))
        store.audit(db, username, "login")
    response = jsonify(user=user_public(row), csrf=csrf)
    cookie(response, COOKIE, token, 8 * 3600)
    cookie(response, CSRF_COOKIE, csrf, 8 * 3600)
    return response


@bp.post("/api/logout")
def logout():
    with store.database() as db:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (store.digest(request.cookies.get(COOKIE, "")),))
        store.audit(db, g.user["username"], "logout")
    response = jsonify(ok=True)
    cookie(response, COOKIE, "", 0)
    return response


@bp.post("/api/password")
def change_password():
    data = body()
    old, new = data.get("old_password"), data.get("new_password")
    password_valid(new)
    if not isinstance(old, str) or not check_password_hash(g.user["password_hash"], old):
        raise WorkspaceError("原密码不正确。")
    if old == new:
        raise WorkspaceError("新密码不能与旧密码相同。")
    with store.database() as db:
        db.execute("UPDATE users SET password_hash=?,must_change=0 WHERE id=?",
                   (generate_password_hash(new), g.user["id"]))
        db.execute("DELETE FROM sessions WHERE user_id=?", (g.user["id"],))
        store.audit(db, g.user["username"], "password_changed")
    response = jsonify(ok=True)
    cookie(response, COOKIE, "", 0)
    return response


@bp.get("/api/users")
def users():
    admin()
    with store.database() as db:
        return jsonify(users=[user_public(row) for row in db.execute("SELECT * FROM users ORDER BY id")])


@bp.post("/api/users")
def create_user():
    admin()
    data = body()
    username, role, password = data.get("username"), data.get("role"), data.get("password")
    if not isinstance(username, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,64}", username):
        raise WorkspaceError("用户名须为 3–64 位字母、数字、点、下划线或横线。")
    if role not in ("admin", "user"):
        raise WorkspaceError("角色无效。")
    password_valid(password)
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users WHERE username=?", (username.lower(),)).fetchone():
            raise WorkspaceError("用户名已存在。")
        db.execute("INSERT INTO users(username,password_hash,role,created_at) VALUES (?,?,?,?)",
                   (username.lower(), generate_password_hash(password), role, time.time()))
        store.audit(db, g.user["username"], "user_created", detail=username.lower())
    return jsonify(ok=True)


@bp.route("/api/users/<int:user_id>", methods=["PATCH", "DELETE"])
def update_user(user_id):
    admin()
    if user_id == g.user["id"]:
        raise WorkspaceError("不能在管理界面停用、删除或更改自己的账号；请使用修改密码。")
    data = body() if request.method == "PATCH" else {}
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            return fail("账号不存在。", 404)
        removing_admin = request.method == "DELETE" or data.get("role", row["role"]) != "admin" or data.get("active", True) is False
        if row["role"] == "admin" and row["active"] and removing_admin:
            count = db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]
            if count <= 1:
                raise WorkspaceError("必须至少保留一个启用的管理员。")
        if request.method == "DELETE":
            if db.execute("SELECT 1 FROM pipelines WHERE owner=? UNION SELECT 1 FROM releases WHERE published_by=? "
                          "UNION SELECT 1 FROM runs WHERE actor=? LIMIT 1", (user_id, user_id, user_id)).fetchone():
                raise WorkspaceError("账号有关联项目/发布/执行记录，请停用而非删除，以保留审计。")
            db.execute("DELETE FROM users WHERE id=?", (user_id,))
        else:
            role, active = data.get("role", row["role"]), data.get("active", bool(row["active"]))
            if role not in ("admin", "user") or type(active) is not bool:
                raise WorkspaceError("角色或启用状态无效。")
            username = data.get("username", row["username"])
            if not isinstance(username, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,64}", username):
                raise WorkspaceError("用户名格式无效。")
            if db.execute("SELECT 1 FROM users WHERE username=? AND id<>?", (username.lower(), user_id)).fetchone():
                raise WorkspaceError("用户名已存在。")
            db.execute("UPDATE users SET username=?,role=?,active=? WHERE id=?",
                       (username.lower(), role, int(active), user_id))
            if data.get("password"):
                password_valid(data["password"])
                db.execute("UPDATE users SET password_hash=?,must_change=1 WHERE id=?",
                           (generate_password_hash(data["password"]), user_id))
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        store.audit(db, g.user["username"], "user_" + request.method.lower(), detail=f"id={user_id}")
    return jsonify(ok=True)


@bp.get("/api/audit")
def audit_log():
    admin()
    try:
        before = int(request.args.get("before", "9223372036854775807"))
    except ValueError as exc:
        raise WorkspaceError("审计分页参数无效。") from exc
    with store.database() as db:
        rows = db.execute("SELECT * FROM audit WHERE id<? ORDER BY id DESC LIMIT 100", (before,)).fetchall()
        return jsonify(events=[dict(row) for row in rows], next_before=rows[-1]["id"] if rows else None)


@bp.route("/api/config", methods=["GET", "PUT"])
def config():
    if request.method == "GET":
        from .force import SCHEMA_HELP as force_schema
        cfg = store.settings()
        return jsonify(config=cfg if g.user["role"] == "admin" else {
            "schema": cfg["schema"], "objects": cfg["objects"], "stages": list(cfg["agents"])
        }, oracle_configured=all(os.environ.get(k) for k in (
            "MES_ORACLE_DSN", "MES_ORACLE_USER", "MES_ORACLE_PASSWORD", "MES_ORACLE_LIB")),
            a2a_token_configured=bool(os.environ.get("MES_A2A_TOKEN")), schema=pipeline.SCHEMA_HELP,
            example=pipeline.EXAMPLE, force_schema=force_schema)
    admin()
    data = body()
    pipeline.fields(data, ("schema", "objects", "agents"))
    schema = query.identifier(data["schema"])
    if not isinstance(data["objects"], list) or len(data["objects"]) > 200:
        raise WorkspaceError("最多配置 200 个表/视图。")
    objects = sorted({query.identifier(value) for value in data["objects"]})
    if not isinstance(data["agents"], dict) or not data["agents"].keys() <= set(pipeline.STAGES):
        raise WorkspaceError("Agent 阶段配置无效。")
    agents = {}
    for stage, entry in data["agents"].items():
        pipeline.fields(entry, ("rpc_url",), ("card_url",))
        agents[stage] = {"rpc_url": a2a.endpoint(entry["rpc_url"])}
        if entry.get("card_url"):
            agents[stage]["card_url"] = a2a.endpoint(entry["card_url"])
    with store.database() as db:
        db.execute("UPDATE settings SET value=? WHERE id=1",
                   (json.dumps({"schema": schema, "objects": objects, "agents": agents}),))
        db.execute("UPDATE pipelines SET validated_hash=NULL")
        store.audit(db, g.user["username"], "config_updated")
    return jsonify(ok=True)


@bp.post("/api/connection-test")
def connection_test():
    admin()
    result = query.bridge("SELECT 1 AS OK FROM DUAL", 1)
    with store.database() as db:
        store.audit(db, g.user["username"], "connection_test")
    return jsonify(ok=True, result=result)


@bp.get("/api/tables")
def tables():
    cfg = store.settings()
    keyword = request.args.get("q", "").upper()
    return jsonify(tables=[f"{cfg['schema']}.{t}" for t in cfg["objects"] if keyword in t])


@bp.get("/api/columns")
def columns():
    return jsonify(query.columns(request.args.get("table", ""), store.settings()))


@bp.post("/api/query")
def sql_query():
    data = body()
    result = query.query(data.get("sql"), store.settings(), data.get("max_rows", 200))
    with store.database() as db:
        store.audit(db, g.user["username"], "query", detail=f"rows={len(result['rows'])};sql={store.digest(data['sql'])}")
    return jsonify(result)


@bp.post("/api/export")
def export():
    data = body()
    result = query.query(data.get("sql"), store.settings(), data.get("max_rows", 50000))
    if result["truncated"]:
        raise WorkspaceError("导出超过行数上限，未生成不完整文件。请使用日期/主键范围拆分查询。")
    with store.database() as db:
        store.audit(db, g.user["username"], "export", detail=f"rows={len(result['rows'])};sql={store.digest(data['sql'])}")
    response = make_response(query.csv_bytes(result))
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="mes-export.csv"'
    return response


def owned(db, ident):
    row = db.execute("SELECT * FROM pipelines WHERE id=?", (ident,)).fetchone()
    if not row or (row["owner"] != g.user["id"] and g.user["role"] != "admin"):
        from werkzeug.exceptions import NotFound
        raise NotFound("项目不存在或没有访问权限。")
    return row


@bp.get("/api/pipelines")
def list_pipelines():
    with store.database() as db:
        rows = db.execute("SELECT id,name,revision,updated_at FROM pipelines WHERE owner=? OR ?='admin' ORDER BY updated_at DESC",
                          (g.user["id"], g.user["role"])).fetchall()
        return jsonify(pipelines=[dict(row) for row in rows])


@bp.post("/api/pipelines")
def create_pipeline():
    data = body()
    spec = pipeline.validate(data.get("spec"), store.settings())
    ident = uuid.uuid4().hex
    with store.database() as db:
        db.execute("INSERT INTO pipelines(id,owner,name,spec,revision,updated_at) VALUES (?,?,?,?,1,?)",
                   (ident, g.user["id"], spec["title"], pipeline.canonical(spec), time.time()))
        store.audit(db, g.user["username"], "draft_created", detail=ident)
    return jsonify(id=ident, revision=1)


@bp.route("/api/pipelines/<ident>", methods=["GET", "PUT"])
def draft(ident):
    with store.database() as db:
        row = owned(db, ident)
        if request.method == "GET":
            return jsonify(id=ident, spec=json.loads(row["spec"]), revision=row["revision"])
        data = body()
        spec = pipeline.validate(data.get("spec"), store.settings())
        if spec.get("kind", "pipeline") != json.loads(row["spec"]).get("kind", "pipeline"):
            raise WorkspaceError("已绑定流水线的看板应用不能切换类型，请新建应用。")
        changed = db.execute(
            "UPDATE pipelines SET name=?,spec=?,revision=revision+1,validated_hash=NULL,updated_at=? "
            "WHERE id=? AND revision=?",
            (spec["title"], pipeline.canonical(spec), time.time(), ident, data.get("revision")),
        ).rowcount
        if not changed:
            return fail("草稿已被其他页面修改，请重新加载后合并。", 409)
        store.audit(db, g.user["username"], "draft_saved", detail=ident)
    return jsonify(id=ident, revision=row["revision"] + 1)


def evaluate(spec, filters=None):
    cfg = store.settings()
    pipeline.validate(spec, cfg)
    if spec.get("kind") == "force":
        from .force import evaluate as evaluate_force
        if filters is not None and not isinstance(filters, dict):
            raise WorkspaceError("看板筛选必须为对象。")
        return evaluate_force(spec, filters)
    if filters is not None:
        raise WorkspaceError("此看板未定义运行时筛选参数，请修改其绑定流水线。")
    return pipeline.execute(spec, query.query(spec["source"]["sql"], cfg, spec["source"]["max_rows"]))


@bp.post("/api/pipelines/<ident>/preview")
def preview(ident):
    with store.database() as db:
        row = owned(db, ident)
    spec = json.loads(row["spec"])
    result = evaluate(spec)
    with store.database() as db:
        changed = db.execute("UPDATE pipelines SET validated_hash=? WHERE id=? AND revision=?",
                             (store.digest(pipeline.spec_hash(spec) + runtime_engine()) if result["passed"] else None,
                              ident, row["revision"])).rowcount
        if not changed:
            return fail("预览期间草稿已变化，请重新预览。", 409)
        store.audit(db, g.user["username"], "draft_preview", detail=f"{ident};passed={result['passed']}")
    return jsonify(result)


@bp.post("/api/pipelines/<ident>/publish")
def publish(ident):
    admin()
    data = body()
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = owned(db, ident)
        spec = pipeline.validate(json.loads(row["spec"]), store.settings())
        engine = runtime_engine()
        if data.get("revision") != row["revision"]:
            return fail("版本冲突，请重新加载草稿。", 409)
        if row["validated_hash"] != store.digest(pipeline.spec_hash(spec) + engine):
            raise WorkspaceError("必须先对当前草稿完成预览，且所有检查通过，才能发布。")
        version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM releases WHERE pipeline_id=?", (ident,)).fetchone()[0]
        release_id = uuid.uuid4().hex
        db.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?)",
                   (release_id, ident, version, row["spec"], pipeline.spec_hash(spec), engine, g.user["id"], time.time()))
        store.audit(db, g.user["username"], "published", detail=f"{release_id};v={version}")
    return jsonify(id=release_id, version=version)


@bp.get("/api/releases")
def releases():
    with store.database() as db:
        rows = db.execute("SELECT id,pipeline_id,version,spec,digest,published_at FROM releases ORDER BY published_at DESC").fetchall()
    return jsonify(releases=[{**dict(row), "title": json.loads(row["spec"])["title"]}
                             for row in rows])


@bp.get("/api/applications")
def applications():
    from .force import ensure_application
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        ensure_application(db)
        rows = db.execute("SELECT r.*,p.owner FROM releases r JOIN pipelines p ON p.id=r.pipeline_id "
                          "ORDER BY r.version DESC,r.published_at DESC").fetchall()
    grouped = {}
    for row in rows:
        spec = json.loads(row["spec"])
        ident = row["pipeline_id"]
        if ident not in grouped:
            grouped[ident] = {"id": ident, "pipeline_id": ident, "title": spec["title"],
                             "kind": spec.get("kind", "pipeline"),
                             "editable": row["owner"] == g.user["id"] or g.user["role"] == "admin", "versions": []}
        grouped[ident]["versions"].append({"id": row["id"], "version": row["version"], "spec": spec})
    return jsonify(applications=list(grouped.values()))


@bp.get("/api/applications/<ident>/pipeline")
def application_pipeline(ident):
    with store.database() as db:
        row = db.execute("SELECT * FROM pipelines WHERE id=?", (ident,)).fetchone()
        published = db.execute("SELECT spec FROM releases WHERE pipeline_id=? ORDER BY version DESC LIMIT 1", (ident,)).fetchone()
        if not row or not published:
            from werkzeug.exceptions import NotFound
            raise NotFound("看板应用不存在。")
        editable = row["owner"] == g.user["id"] or g.user["role"] == "admin"
        return jsonify(id=ident, pipeline_id=ident, editable=editable,
                       revision=row["revision"] if editable else None,
                       spec=json.loads(row["spec"] if editable else published["spec"]))


def released(db, ident):
    row = db.execute("SELECT * FROM releases WHERE id=?", (ident,)).fetchone()
    if not row:
        from werkzeug.exceptions import NotFound
        raise NotFound("发布版本不存在。")
    return row


@bp.get("/api/releases/<ident>/manifest")
def manifest(ident):
    with store.database() as db:
        row = dict(released(db, ident))
    row["spec"] = json.loads(row["spec"])
    response = jsonify(row)
    response.headers["Content-Disposition"] = 'attachment; filename="mes-release.json"'
    return response


@bp.post("/api/releases/<ident>/refresh")
def refresh(ident):
    with store.database() as db:
        row = released(db, ident)
    data = body()
    pipeline.fields(data, (), ("filters",))
    return jsonify(execute_release(row, data.get("filters")))


def execute_release(row, filters=None):
    ident = row["id"]
    spec = json.loads(row["spec"])
    if row["engine"] != runtime_engine() or row["digest"] != pipeline.spec_hash(spec):
        raise WorkspaceError("执行引擎或发布内容与固化版本不一致，请管理员重新验证并发布；不会静默使用新代码。")
    result = evaluate(spec, filters)
    result.update(pipeline_id=row["pipeline_id"], release_id=ident)
    run_id = uuid.uuid4().hex
    with store.database() as db:
        if spec.get("kind") == "force":
            from .force import save_result
            result["id"] = save_result(db, result)
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                   (run_id, ident, row["pipeline_id"], g.user["id"], time.time(), json.dumps(result, ensure_ascii=False)))
        # Retain the latest 20 bounded snapshots per release, not an unlimited data archive.
        db.execute("DELETE FROM runs WHERE release_id=? AND id NOT IN "
                   "(SELECT id FROM runs WHERE release_id=? ORDER BY at DESC LIMIT 20)", (ident, ident))
        store.audit(db, g.user["username"], "release_refreshed", detail=f"{ident};run={run_id};passed={result['passed']}")
    return {"id": run_id, "release_id": ident, "pipeline_id": row["pipeline_id"], "result": result}


@bp.get("/api/releases/<ident>/latest")
def latest(ident):
    with store.database() as db:
        released(db, ident)
        row = db.execute("SELECT id,at,result,actor FROM runs WHERE release_id=? ORDER BY at DESC LIMIT 1", (ident,)).fetchone()
    if not row:
        return jsonify(run=None)
    result = json.loads(row["result"])
    if result.get("kind") == "force" and row["actor"] != g.user["id"]:
        result.pop("id", None)
    return jsonify(run={"id": row["id"], "at": row["at"], "result": result})


@bp.post("/api/agent/probe")
def probe():
    admin()
    stage = body().get("stage")
    entry = store.settings()["agents"].get(stage)
    if not entry or not entry.get("card_url"):
        raise WorkspaceError("请为该阶段配置准确的 Agent Card URL。")
    card = a2a.transport(entry["card_url"])
    if not isinstance(card, dict) or not isinstance(card.get("name"), str):
        raise WorkspaceError("无效 Agent Card。")
    with store.database() as db:
        store.audit(db, g.user["username"], "agent_probe", detail=stage)
    return jsonify(name=card["name"], protocolVersion=card.get("protocolVersion"),
                   capabilities=card.get("capabilities", {}))


def conversation(db, ident, stage):
    owned(db, ident)
    if stage not in pipeline.STAGES:
        raise WorkspaceError("Agent 阶段无效。")
    entry = store.settings()["agents"].get(stage)
    if not entry:
        raise WorkspaceError("该阶段尚未配置 A2A Agent。")
    row = db.execute("SELECT * FROM conversations WHERE owner=? AND pipeline_id=? AND stage=?",
                     (g.user["id"], ident, stage)).fetchone()
    if row and row["endpoint"] != entry["rpc_url"]:
        raise WorkspaceError("Agent 地址已改变，请先重置该阶段对话。")
    if not row:
        cid = uuid.uuid4().hex
        db.execute("INSERT INTO conversations(id,owner,pipeline_id,stage,endpoint) VALUES (?,?,?,?,?)",
                   (cid, g.user["id"], ident, stage, entry["rpc_url"]))
        row = db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    return row


@bp.route("/api/pipelines/<ident>/agent/<stage>", methods=["GET", "POST", "DELETE"])
def agent_chat(ident, stage):
    data = body() if request.method == "POST" else {}
    with store.database() as db:
        owned(db, ident)
        if request.method == "DELETE":
            db.execute("DELETE FROM conversations WHERE owner=? AND pipeline_id=? AND stage=?",
                       (g.user["id"], ident, stage))
            store.audit(db, g.user["username"], "chat_reset", detail=f"{ident};{stage}")
            return jsonify(ok=True)
        conv = conversation(db, ident, stage)
        if request.method == "GET":
            messages = db.execute("SELECT role,content,at FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 40",
                                  (conv["id"],)).fetchall()
            return jsonify(messages=[dict(row) for row in reversed(messages)], task_id=conv["task_id"],
                           state=conv["task_state"], busy=bool(conv["busy"]))
        current = owned(db, ident)
        if data.get("poll") is True:
            if not conv["task_id"]:
                raise WorkspaceError("没有可查询的 Agent 任务。")
        else:
            text = data.get("message")
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
                raise WorkspaceError("消息长度须为 1–4000 字符。")
            if conv["task_id"] and conv["task_state"] != "input-required":
                raise WorkspaceError("Agent 任务尚未完成，请先查询状态或重置对话。")
            db.execute("INSERT INTO messages(conversation_id,role,content,at) VALUES (?,?,?,?)",
                       (conv["id"], "user", text, time.time()))
        if not db.execute("UPDATE conversations SET busy=1 WHERE id=? AND busy=0", (conv["id"],)).rowcount:
            raise WorkspaceError("此对话已有请求进行中；若服务曾中断，请重置对话。")
    try:
        if data.get("poll") is True:
            result = a2a.normalize(a2a.rpc(conv["endpoint"], "tasks/get", {"id": conv["task_id"], "historyLength": 1}))
        else:
            prompt = (
                "你是 MES 只读分析助手。使用 Oracle 11g，不执行 SQL/代码，不发布。"
                "所有结果仅为人工审核建议。仅返回解释及可选 JSON 代码块："
                '{"sql":"建议查询"} 或 {"spec":完整流水线对象}。'
                "不得返回 Python/JS/HTML。不要要求密码或原始数据。\n"
                + json.dumps({"stage": stage, "pipeline": json.loads(current["spec"]),
                              "contract": pipeline.SCHEMA_HELP,
                              "allowed_objects": store.settings()["objects"],
                              "question": text}, ensure_ascii=False)
            )
            result = a2a.normalize(a2a.send(conv["endpoint"], prompt, conv["context_id"], conv["task_id"]))
        with store.database() as db:
            if not db.execute("SELECT 1 FROM conversations WHERE id=?", (conv["id"],)).fetchone():
                raise WorkspaceError("请求期间对话已重置，响应未应用。")
            db.execute("UPDATE conversations SET context_id=?,task_id=?,task_state=? WHERE id=?",
                       (result["context_id"] or conv["context_id"],
                        result["task_id"] if result["state"] in ("working", "submitted", "input-required") else None,
                        result["state"], conv["id"]))
            db.execute("INSERT INTO messages(conversation_id,role,content,at) VALUES (?,?,?,?)",
                       (conv["id"], "agent", json.dumps(result, ensure_ascii=False), time.time()))
            db.execute("DELETE FROM messages WHERE conversation_id=? AND id NOT IN "
                       "(SELECT id FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 200)",
                       (conv["id"], conv["id"]))
            store.audit(db, g.user["username"], "agent_chat", detail=f"{ident};{stage};{result['state']}")
    finally:
        with store.database() as db:
            db.execute("UPDATE conversations SET busy=0 WHERE id=?", (conv["id"],))
    return jsonify(result)
