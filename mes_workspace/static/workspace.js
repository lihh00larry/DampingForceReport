"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const stages = {global: "全局工作台", force: "示功阻尼力看板", sql: "SQL 查询", read: "数据读取", clean: "数据清理", transform: "处理转化", dashboard: "生成看板", check: "分析与检查"};
  const keys = {read: "source", clean: "clean", transform: "transform", dashboard: "dashboard", check: "checks"};
  let csrf = "", user = null, config = null, spec = null, selectedStage = "read";
  let draftId = "", revision = 0, auditBefore = null, timer = null, refreshing = false;
  let chatId = "", chatState = null, chatCreating = null, uploadBusy = 0, chatBusy = false, sessionVersion = 0;
  let forceData = null, forceSamples = [], forceTableData = null;
  let applications = [], applicationId = "", activeReleaseId = "", draftReadOnly = false;
  const previewUrls = [];
  $("publishedForceHost").append($("forcePanel"));

  function notice(text, error = false) {
    $("notice").textContent = text; $("notice").classList.toggle("error", error); $("notice").hidden = !text;
    // #notice 已改为参与文档流的占位式（不再 sticky），长页面下错误可能落在视口外，
    // 用户会以为"点了没反应"。只在完全不可见时才滚：
    // 自动刷新每 60 秒可能失败一次，若每次都滚会把正在读表格的用户反复拉走。
    if (text) {
      const rect = $("notice").getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight) $("notice").scrollIntoView({block: "nearest"});
    }
  }
  async function api(path, method = "GET", payload, download = false) {
    const version = sessionVersion;
    const multipart = payload instanceof FormData;
    const response = await fetch(`/mes/api${path}`, {
      method, credentials: "same-origin",
      headers: {...(multipart ? {} : {"Content-Type": "application/json"}), "X-CSRF-Token": csrf},
      ...(payload !== undefined ? {body: multipart ? payload : JSON.stringify(payload)} : {})
    });
    if (version !== sessionVersion) throw new Error("登录会话已变更，已忽略旧请求结果。");
    if (!response.ok) {
      const error = await response.json().catch(() => ({error: `HTTP ${response.status}`}));
      if (response.status === 401 && path !== "/login") {
        user = null; showSession();
      }
      throw new Error(error.error || `HTTP ${response.status}`);
    }
    const result = download ? await response.blob() : await response.json();
    if (version !== sessionVersion) throw new Error("登录会话已变更，已忽略旧请求结果。");
    return result;
  }
  function handle(element, event, action) {
    element.addEventListener(event, async e => {
      if (event === "submit") e.preventDefault();
      const buttons = element.tagName === "FORM" ? [...element.querySelectorAll("button")] : [element];
      // disabled 必须保留（防重复提交，pointer-events 拦不住键盘 Enter 触发的 submit）；
      // aria-busy 只用于让 CSS 恢复"进行中 = 原色 + 进度环"，而不是灰死。
      buttons.forEach(b => { b.disabled = true; b.setAttribute("aria-busy", "true"); });
      try { await action(e); }
      catch (error) { notice(error.message, true); }
      finally { buttons.forEach(b => { b.disabled = false; b.removeAttribute("aria-busy"); }); }
    });
  }
  function options(element, items, empty) {
    element.replaceChildren();
    if (empty) element.append(new Option(empty, ""));
    items.forEach(([value, label]) => element.append(new Option(label, value)));
  }
  function makeTable(host, columns, rows) {
    host.replaceChildren();
    const table = document.createElement("table"), head = table.createTHead().insertRow();
    columns.forEach(name => { const th = document.createElement("th"); th.textContent = name; head.append(th); });
    const body = table.createTBody();
    rows.forEach(values => {
      const row = body.insertRow();
      values.forEach(value => { row.insertCell().textContent = value === null ? "—" : String(value); });
    });
    host.append(table);
    return table;
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function showSession() {
    $("identity").textContent = user ? `${user.username} · ${user.role === "admin" ? "管理员" : "用户"}` : "";
    $("loginPanel").hidden = !!user; $("workspace").hidden = !user || !!user.must_change;
    $("passwordPanel").hidden = !user || !user.must_change;
    $("logout").hidden = !user; $("passwordToggle").hidden = !user || !!user.must_change;
    document.querySelectorAll(".admin-only").forEach(el => { el.hidden = user?.role !== "admin"; });
    if (!user) {
      sessionVersion++;
      applicationId = ""; activeReleaseId = ""; applications = [];
      chatId = ""; chatState = null; forceData = null; forceTableData = null;
      previewUrls.splice(0).forEach(url => URL.revokeObjectURL(url));
      Plotly.purge($("forcePlot")); $("forcePlot").replaceChildren();
      ["forceTable", "forceWarnings", "chatFiles", "chatPreviews", "chatReferences", "chatThreads"].forEach(id => $(id).replaceChildren());
      clearInterval(timer); timer = null; $("autoRefresh").checked = false;
      ["queryResult", "columnResult", "draftResult", "releaseResult", "chat", "agentProposals", "users", "audit"].forEach(id => {
        $(id).querySelectorAll(".plot").forEach(el => Plotly.purge(el)); $(id).replaceChildren();
      });
    }
  }
  function tab(id) {
    document.querySelectorAll(".tab-panel").forEach(el => { el.hidden = el.id !== id; });
    document.querySelectorAll("[data-tab]").forEach(el => el.classList.toggle("active", el.dataset.tab === id));
  }
  function syncEditor() {
    if (!spec) return;
    if (draftReadOnly) throw new Error("这里只能查看已发布流水线，请由应用所有者或管理员修改。");
    try { spec[keys[selectedStage]] = JSON.parse($("stageEditor").value); }
    catch { throw new Error("当前阶段 JSON 格式不正确，请先修正。"); }
    spec.title = $("pipelineTitle").value;
  }
  function showStage(stage) {
    selectedStage = stage;
    $("stageLabel").textContent = `${stages[stage]}规则（JSON）`;
    $("stageEditor").value = JSON.stringify(spec[keys[stage]], null, 2);
    $("stageHelp").textContent = JSON.stringify((spec.kind === "force" ? config.force_schema : config.schema)[keys[stage]], null, 2);
    document.querySelectorAll("[data-stage]").forEach(el => el.classList.toggle("active", el.dataset.stage === stage));
  }
  function showDraft() {
    $("pipelineTitle").value = spec.title;
    $("sql").value = spec.source.sql || "";
    $("draftStatus").textContent = draftId ? `应用 / 绑定流水线 ${draftId} · ${draftReadOnly ? "已发布规则（只读）" : `草稿修订 ${revision}`}（发布版本独立保留）` : "新应用：首次保存时分配唯一流水线";
    $("pipelineTitle").readOnly = $("stageEditor").readOnly = draftReadOnly;
    ["saveDraft", "previewDraft", "publishDraft"].forEach(id => { $(id).disabled = draftReadOnly; });
    $("chatUseDraft").disabled = draftReadOnly;
    if (draftReadOnly) $("chatUseDraft").checked = false;
    showStage(selectedStage);
  }
  async function lists() {
    const published = await api("/applications");
    const drafts = await api("/pipelines");
    const chosenRelease = $("releases").value;
    options($("pipelines"), drafts.pipelines.map(p => [p.id, `${p.name} · r${p.revision}`]), "选择草稿");
    $("pipelines").value = draftId;
    applications = published.applications;
    options($("applications"), applications.map(a => [a.id, a.title]));
    $("applicationCards").replaceChildren();
    for (const app of applications) {
      const button = document.createElement("button"); button.className = "dashboard-block";
      button.textContent = `${app.title} · v${app.versions[0].version} · ${app.versions.length} 个版本`;
      handle(button, "click", async () => { await switchApplication(app.id); tab("publishedPanel"); });
      $("applicationCards").append(button);
    }
    const chosen = applications.find(a => a.id === applicationId) || applications.find(a => a.id === "builtin-force") || applications[0];
    if (chosen) await selectApplication(chosen.id, chosenRelease);
  }
  function currentVersion() {
    return applications.find(a => a.id === applicationId)?.versions.find(v => v.id === $("releases").value);
  }
  async function loadApplicationPipeline() {
    const id = applicationId, row = await api(`/applications/${id}/pipeline`);
    if (id !== applicationId) return;
    draftId = row.id; revision = row.revision; spec = row.spec; draftReadOnly = !row.editable; showDraft();
    $("draftResult").replaceChildren(); $("pipelines").value = row.id;
  }
  async function selectApplication(id, versionId) {
    const app = applications.find(a => a.id === id);
    if (!app) throw new Error("请选择看板应用。");
    applicationId = id; $("applications").value = id;
    options($("releases"), app.versions.map(v => [v.id, `v${v.version} · ${v.spec.title}`]));
    const version = app.versions.find(v => v.id === versionId) || app.versions[0];
    $("releases").value = version.id;
    $("applicationBinding").textContent = `应用 ${app.id} ↔ 流水线 ${app.pipeline_id} · 当前 v${version.version}`;
    if (activeReleaseId === version.id) return;
    activeReleaseId = version.id; forceData = null; forceTableData = null;
    clearInterval(timer); timer = null; $("autoRefresh").checked = false;
    $("releaseResult").querySelectorAll(".plot").forEach(el => Plotly.purge(el));
    $("releaseResult").replaceChildren(); $("releaseStatus").textContent = "尚未加载此版本的数据。";
    Plotly.purge($("forcePlot")); $("forcePlot").replaceChildren();
    ["forceTable", "forceWarnings"].forEach(id => $(id).replaceChildren());
    $("forcePanel").hidden = version.spec.kind !== "force";
    if (version.spec.kind === "force") {
      applyForceFilters({drawing: "", device: "", barcodes: [], start: "", end: "", retests: "latest", ...version.spec.source.filters});
      $("forceSummary").textContent = "按此版本的绑定流水线读取数据；请指定筛选范围。";
      if (config.config.objects.includes("GED_VIEW_TZX_W94")) {
        try { await loadForceSamples(); }
        catch (error) { notice(`应用已打开，但样本列表加载失败：${error.message}`, true); return; }
        if (activeReleaseId !== version.id) return;
        if (!forceFilters().drawing && !forceFilters().barcodes.length && !forceFilters().start && !forceFilters().end) selectForceSample();
      }
    }
  }
  async function switchApplication(id) {
    if (!confirm("打开应用会加载对应流水线，未保存的草稿修改将被替换。继续？")) {
      $("applications").value = applicationId; return;
    }
    await selectApplication(id);
    await loadApplicationPipeline();
  }
  async function saveDraft() {
    syncEditor();
    const result = await api(draftId ? `/pipelines/${draftId}` : "/pipelines",
      draftId ? "PUT" : "POST", {spec, revision});
    draftId = result.id; revision = result.revision;
    $("draftStatus").textContent = `草稿 ${draftId.slice(0, 8)} · 修订 ${revision}（发布版本独立保留）`;
    await lists();
    return result;
  }
  function requireDraft() { if (!draftId) throw new Error("请先创建并保存流水线草稿。"); }
  function releaseId() { const id = $("releases").value; if (!id) throw new Error("请选择发布版本。"); return id; }

  async function showResult(host, result) {
    if (result.kind === "force") {
      if (host === $("releaseResult")) await displayForce(result);
      else makeTable(host, ["单品码", "设备", "电流", "速度点数", "判定结果", "检查"],
        result.curves.map(c => [c.barcode, c.device, c.current, c.points.length, c.verdict, c.issues.join("；")]));
      return;
    }
    host.querySelectorAll(".plot").forEach(el => Plotly.purge(el));
    host.replaceChildren();
    const summary = document.createElement("p");
    summary.textContent = `处理后 ${result.row_count} 行；检查${result.passed ? "通过" : "未通过"}。` +
      result.stages.map(s => `${stages[s.stage]} ${s.rows} 行/${s.columns} 列`).join(" → ");
    summary.className = result.passed ? "good" : "bad"; host.append(summary);
    if (result.checks.length) {
      const checks = document.createElement("div"); checks.className = "table-scroll"; host.append(checks);
      makeTable(checks, ["检查", "字段", "失败行数", "结论"],
        result.checks.map(c => [c.type, c.column, c.failures, c.passed ? "通过" : "未通过"]));
    }
    const grid = document.createElement("div"); grid.className = "dashboard-grid"; host.append(grid);
    for (const block of result.blocks) {
      const card = document.createElement("section"); card.className = `dashboard-block ${block.type}`;
      const title = document.createElement("h3"); title.textContent = block.title; card.append(title); grid.append(card);
      if (block.type === "metric") {
        const value = document.createElement("strong"); value.textContent = block.value ?? "无数据"; card.append(value);
      } else if (block.type === "table") {
        const wrap = document.createElement("div"); wrap.className = "table-scroll"; card.append(wrap);
        makeTable(wrap, block.columns, block.rows);
        if (block.truncated) { const p = document.createElement("p"); p.textContent = "表格显示前 200 行，指标/检查使用完整读取结果。"; card.append(p); }
      } else {
        const plot = document.createElement("div"); plot.className = "plot"; card.append(plot);
        await Plotly.newPlot(plot, [{
          type: block.type === "bar" ? "bar" : "scatter",
          mode: block.type === "line" ? "lines+markers" : "markers",
          x: block.data.map(r => r[0]), y: block.data.map(r => r[1])
        }], {margin: {t: 20, b: 60, l: 55, r: 20}, xaxis: {title: {text: block.x}}, yaxis: {title: {text: block.y}}},
        {responsive: true, displaylogo: false});
      }
    }
  }
  function chatMessage(role, text) {
    const div = document.createElement("div"); div.className = `chat-message ${role}`;
    div.textContent = `${role === "user" ? "我" : "Agent"}：${text}`; $("chat").append(div);
    $("chat").scrollTop = $("chat").scrollHeight;
  }
  function suggestions(result) {
    $("agentProposals").replaceChildren();
    chatMessage("agent", `[${result.state}] ${result.text || "请查询任务状态或按提示继续对话。"}`);
    for (const proposal of result.proposals || []) {
      const section = document.createElement("section"), pre = document.createElement("pre"), button = document.createElement("button");
      pre.textContent = JSON.stringify(proposal, null, 2);
      const explanation = document.createElement("p"); explanation.textContent = "请审核以下建议。应用只修改编辑器，保存时由服务端校验。";
      button.textContent = "应用到编辑器（未运行、未发布）";
      button.disabled = result.state !== "completed";
      handle(button, "click", () => {
        if (!proposal || typeof proposal !== "object") throw new Error("不支持的建议格式。");
        if (!confirm("确认用此建议替换对应的本地草稿规则？不会修改已发布版本。")) return;
        const scope = $("agentStage").value, locked = !$("chatAutoScope").checked && scope !== "global";
        if (proposal.force_filters) {
          if (locked && scope !== "force") throw new Error("当前范围已锁定，不能修改示功看板。");
          if (currentVersion()?.spec.kind !== "force") throw new Error("请先在已发布看板中打开示功应用。");
          applyForceFilters(proposal.force_filters); tab("publishedPanel"); notice("筛选建议已放入看板，点击读取后才会执行。"); return;
        }
        syncEditor();
        if (typeof proposal.sql === "string") {
          if (spec.kind === "force") throw new Error("示功流水线使用受限视图和绑定筛选，不接受任意 SQL 替换。");
          if (locked && !["sql", "read"].includes(scope)) throw new Error("当前范围已锁定，不能修改 SQL。");
          spec.source.sql = proposal.sql; $("sql").value = proposal.sql;
        } else if (proposal.spec && typeof proposal.spec === "object") {
          const candidate = structuredClone(proposal.spec);
          if (!candidate.source || !Array.isArray(candidate.clean) || !Array.isArray(candidate.transform) ||
              !Array.isArray(candidate.dashboard) || !Array.isArray(candidate.checks)) throw new Error("Agent 流水线结构不完整。");
          if (locked) {
            if (scope === "force" && spec.kind === "force" && candidate.kind === "force") spec = candidate;
            else {
              const key = scope === "sql" ? "source" : keys[scope];
              if (!key) throw new Error("当前范围不允许修改流水线。");
              spec[key] = candidate[key];
            }
          } else { spec = candidate; }
        } else { throw new Error("建议需要 sql 或 spec 字段。"); }
        showDraft(); tab("pipelinePanel"); notice("建议已放入编辑器，请保存并运行验证后再发布。");
      });
      section.append(explanation, pre);
      if (proposal && (proposal.sql || proposal.spec || proposal.force_filters)) section.append(button);
      $("agentProposals").append(section);
    }
  }
  async function loadConfig() {
    config = await api("/config");
    const cfg = config.config;
    $("connectionStatus").textContent = config.oracle_configured ? "Oracle 服务器配置已提供；请执行查询验证连通性。" : "Oracle 尚未配置。管理员须设置连接环境、客户端和表白名单。";
    if (user.role === "admin") {
      $("schema").value = cfg.schema; $("objects").value = cfg.objects.join("\n");
      $("agentConfig").replaceChildren();
      for (const [stage, label] of Object.entries(stages)) {
        const div = document.createElement("div"); div.className = "agent-endpoint";
        const h = document.createElement("h4"); h.textContent = `${label} Agent`; div.append(h);
        for (const [field, title] of [["rpc_url", "A2A RPC URL"], ["card_url", "Agent Card URL（可选）"]]) {
          const l = document.createElement("label"), input = document.createElement("input");
          l.textContent = title; input.id = `${stage}_${field}`; input.type = "url";
          input.value = cfg.agents[stage]?.[field] || ""; l.append(input); div.append(l);
        }
        const probe = document.createElement("button"); probe.type = "button"; probe.textContent = "读取 Agent Card";
        handle(probe, "click", async () => notice(JSON.stringify(await api("/agent/probe", "POST", {stage}))));
        div.append(probe); $("agentConfig").append(div);
      }
    }
    await loadTables();
  }
  async function loadTables() {
    const result = await api(`/tables?q=${encodeURIComponent($("tableSearch").value)}`);
    options($("tables"), result.tables.map(t => [t, t]));
  }
  async function loadUsers() {
    const result = await api("/users");
    const table = makeTable($("users"), ["用户名", "角色", "启用", "需改密", "操作"], []);
    result.users.forEach(account => {
      const row = table.tBodies[0].insertRow();
      [account.username, account.role, account.active ? "是" : "否", account.must_change ? "是" : "否"].forEach(v => { row.insertCell().textContent = v; });
      const td = row.insertCell(), edit = document.createElement("button"), remove = document.createElement("button");
      edit.textContent = "编辑"; remove.textContent = "删除";
      edit.disabled = remove.disabled = account.id === user.id;
      handle(edit, "click", () => {
        $("userId").value = account.id; $("accountName").value = account.username; $("accountRole").value = account.role;
        $("accountPassword").value = ""; $("accountActive").checked = !!account.active;
      });
      handle(remove, "click", async () => {
        if (!confirm(`删除账号 ${account.username}？`)) return;
        await api(`/users/${account.id}`, "DELETE"); await loadUsers(); notice("账号已删除。");
      });
      td.append(edit, remove);
    });
  }
  async function loadAudit(before) {
    const result = await api(`/audit${before ? `?before=${before}` : ""}`);
    auditBefore = result.next_before;
    makeTable($("audit"), ["时间", "账号", "动作", "IP", "成功", "详情", "客户端"],
      result.events.map(e => [new Date(e.at * 1000).toLocaleString(), e.actor, e.action, e.ip, !!e.success, e.detail, e.user_agent]));
  }
  async function ready() {
    showSession();
    if (!user || user.must_change) return;
    await loadConfig();
    spec = structuredClone(config.example); draftId = ""; revision = 0;
    draftReadOnly = false; showDraft(); tab("queryPanel"); await lists(); await loadApplicationPipeline();
    if (user.role === "admin") await loadUsers();
    await Promise.all([loadThreads(), loadReferences()]);
  }

  handle($("loginForm"), "submit", async () => {
    const result = await api("/login", "POST", {username: $("username").value, password: $("password").value});
    user = result.user; csrf = result.csrf; $("password").value = ""; notice(user.must_change ? "请先修改初始密码。" : "登录成功。"); await ready();
  });
  handle($("logout"), "click", async () => { await api("/logout", "POST", {}); user = null; showSession(); const s = await api("/session"); csrf = s.csrf; notice("已退出。"); });
  handle($("passwordToggle"), "click", () => { $("passwordPanel").hidden = !$("passwordPanel").hidden; });
  handle($("passwordForm"), "submit", async () => {
    // 前端先比对两次输入：打错一个字符就会把自己锁在门外（U-02）。
    // 抛错由 handle() 捕获并写入 #notice，不新增错误 UI、不改 payload。
    if ($("newPassword").value !== $("newPassword2").value) throw new Error("两次输入的新密码不一致。");
    await api("/password", "POST", {old_password: $("oldPassword").value, new_password: $("newPassword").value});
    $("passwordForm").reset(); user = null; showSession(); csrf = (await api("/session")).csrf; notice("密码已修改，请重新登录。");
  });
  document.querySelectorAll("[data-tab]").forEach(el => handle(el, "click", () => tab(el.dataset.tab)));
  document.querySelectorAll("[data-stage]").forEach(el => handle(el, "click", () => { if (!draftReadOnly) syncEditor(); showStage(el.dataset.stage); $("agentStage").value = el.dataset.stage; }));
  handle($("tableSearch"), "change", loadTables);
  handle($("loadColumns"), "click", async () => {
    const table = $("tables").value.split(".").slice(1).join(".");
    const result = await api(`/columns?table=${encodeURIComponent(table)}`);
    makeTable($("columnResult"), result.columns, result.rows);
  });
  handle($("useTable"), "click", () => {
    if (!$("tables").value) throw new Error("请先配置或选择表。");
    $("sql").value = `SELECT * FROM ${$("tables").value} WHERE ROWNUM <= 200`;
  });
  handle($("runQuery"), "click", async () => {
    const result = await api("/query", "POST", {sql: $("sql").value, max_rows: Number($("queryLimit").value)});
    makeTable($("queryResult"), result.columns, result.rows);
    $("querySummary").textContent = `${result.rows.length} 行${result.truncated ? "（结果已截断，不能视为全量）" : ""}`;
    notice("查询完成。");
  });
  handle($("exportQuery"), "click", async () => {
    const blob = await api("/export", "POST", {sql: $("sql").value, max_rows: 50000}, true);
    download(blob, "MES数据.csv"); notice("CSV 已生成；文本公式前缀已做安全转义。");
  });
  handle($("sqlAssistant"), "click", () => { $("agentStage").value = "sql"; $("chatUseDraft").checked = true; $("question").focus(); notice("输入查询需求后发送；当前 SQL 会作为草稿上下文。"); });
  handle($("newDraft"), "click", () => {
    if (!confirm("新建空白草稿？未保存的编辑将被替换。")) return;
    spec = structuredClone(config.example); draftId = ""; revision = 0; draftReadOnly = false; showDraft(); $("draftResult").replaceChildren();
  });
  handle($("loadDraft"), "click", async () => {
    const id = $("pipelines").value; if (!id) throw new Error("请选择草稿。");
    if (!confirm("加载草稿将替换编辑器中的未保存内容，继续？")) return;
    const row = await api(`/pipelines/${id}`); draftId = id; revision = row.revision; spec = row.spec; draftReadOnly = false; showDraft();
    $("draftResult").replaceChildren(); $("chat").replaceChildren(); $("agentProposals").replaceChildren();
  });
  handle($("saveDraft"), "click", async () => { await saveDraft(); notice("草稿已保存，尚未发布。"); });
  handle($("previewDraft"), "click", async () => {
    await saveDraft(); const result = await api(`/pipelines/${draftId}/preview`, "POST", {});
    await showResult($("draftResult"), result); notice(result.passed ? "草稿运行完成且检查通过，可由管理员发布。" : "检查未通过，不可发布。", !result.passed);
  });
  handle($("publishDraft"), "click", async () => {
    requireDraft(); syncEditor();
    const saved = await api(`/pipelines/${draftId}`);
    const stable = value => Array.isArray(value) ? value.map(stable) : value && typeof value === "object"
      ? Object.fromEntries(Object.keys(value).sort().map(key => [key, stable(value[key])])) : value;
    if (JSON.stringify(stable(saved.spec)) !== JSON.stringify(stable(spec))) throw new Error("编辑器有未保存变更，请先运行并验证。");
    if (!confirm("发布后所有模块用户均可查看此版本的规则和看板。确认发布？")) return;
    const result = await api(`/pipelines/${draftId}/publish`, "POST", {revision});
    await lists(); await selectApplication(draftId, result.id); notice(`应用已发布 v${result.version}，绑定流水线不变。`); tab("publishedPanel");
  });
  handle($("applications"), "change", () => switchApplication($("applications").value));
  handle($("releases"), "change", () => selectApplication(applicationId, $("releases").value));
  handle($("editApplication"), "click", async () => {
    if (!confirm("加载此应用绑定的流水线？未保存的编辑会被替换。")) return;
    await loadApplicationPipeline(); tab("pipelinePanel");
  });
  handle($("viewRelease"), "click", async () => {
    const result = await api(`/releases/${releaseId()}/latest`);
    if (!result.run) { $("releaseResult").replaceChildren(); notice("此版本尚无数据快照，请刷新最新数据。"); return; }
    await showResult($("releaseResult"), result.run.result);
    $("releaseStatus").textContent = `快照时间：${new Date(result.run.at * 1000).toLocaleString()}`;
  });
  async function refreshRelease() {
    if (refreshing) return;
    const id = releaseId();
    refreshing = true;
    try {
      const run = await api(`/releases/${id}/refresh`, "POST",
        currentVersion()?.spec.kind === "force" ? {filters: forceFilters()} : {});
      if (!user || $("releases").value !== id) return;
      await showResult($("releaseResult"), run.result);
      $("releaseStatus").textContent = `已按固定规则刷新：${new Date().toLocaleString()} · ${run.id.slice(0, 8)}`;
      if (!run.result.passed) notice("最新数据检查未通过，请查看看板检查结果。", true);
    } finally { refreshing = false; }
  }
  handle($("refreshRelease"), "click", refreshRelease);
  handle($("downloadRelease"), "click", async () => download(await api(`/releases/${releaseId()}/manifest`, "GET", undefined, true), "MES固化规则.json"));
  handle($("autoRefresh"), "change", () => {
    clearInterval(timer); timer = null;
    if (!$("autoRefresh").checked) return;
    try { releaseId(); } catch (error) { $("autoRefresh").checked = false; throw error; }
    timer = setInterval(() => refreshRelease().catch(error => {
      clearInterval(timer); timer = null; $("autoRefresh").checked = false;
      notice(`自动刷新已停止：${error.message}`, true);
    }), 60000);
  });
  handle($("configForm"), "submit", async () => {
    const agents = {};
    for (const stage of Object.keys(stages)) {
      const rpc = $(`${stage}_rpc_url`).value.trim(), card = $(`${stage}_card_url`).value.trim();
      if (rpc) agents[stage] = {rpc_url: rpc, ...(card ? {card_url: card} : {})};
    }
    await api("/config", "PUT", {schema: $("schema").value, objects: $("objects").value.split(/\s+/).filter(Boolean), agents});
    await loadConfig(); notice("配置已保存；现有草稿发布前需重新验证。");
  });
  handle($("testConnection"), "click", async () => { await api("/connection-test", "POST", {}); notice("MES Oracle 只读连接成功。"); });
  handle($("userForm"), "submit", async () => {
    const id = $("userId").value;
    const payload = {username: $("accountName").value, role: $("accountRole").value, active: $("accountActive").checked};
    if ($("accountPassword").value) payload.password = $("accountPassword").value;
    await api(id ? `/users/${id}` : "/users", id ? "PATCH" : "POST", payload);
    $("userForm").reset(); $("userId").value = ""; await loadUsers(); notice("账号已保存；重置密码或权限变更会撤销旧会话。");
  });
  handle($("resetUserForm"), "click", () => { $("userForm").reset(); $("userId").value = ""; });
  handle($("reloadAudit"), "click", () => loadAudit());
  handle($("olderAudit"), "click", () => loadAudit(auditBefore));
  async function loadThreads() {
    const result = await api("/chats");
    options($("chatThreads"), result.chats.map(c => [c.id, `${c.title} · ${stages[c.scope]}`]), "选择对话");
    $("chatThreads").value = chatId;
  }
  async function loadReferences() {
    const selected = new Set([...$("chatReferences").selectedOptions].map(o => o.value));
    const result = await api("/chat-references");
    options($("chatReferences"), result.references.map(r => [JSON.stringify({kind: r.kind, id: r.id}), r.title]));
    [...$("chatReferences").options].forEach(o => { o.selected = selected.has(o.value); });
  }
  function clearChat() {
    chatId = ""; chatState = null; $("chatTitle").value = "";
    ["chat", "agentProposals", "chatFiles", "chatPreviews"].forEach(id => $(id).replaceChildren());
    previewUrls.splice(0).forEach(url => URL.revokeObjectURL(url));
  }
  async function ensureChat() {
    if (chatId) return;
    if (!chatCreating) chatCreating = (async () => {
      const result = await api("/chats", "POST", {title: $("chatTitle").value || $("question").value.slice(0, 80) || "新对话",
        scope: $("agentStage").value, auto_scope: $("chatAutoScope").checked,
        pipeline_id: $("chatUseDraft").checked ? draftId || null : null});
      chatId = result.id; chatState = null; await loadThreads();
    })();
    try { await chatCreating; } finally { chatCreating = null; }
  }
  async function displayChat() {
    const currentId = chatId;
    const result = await api(`/chats/${currentId}`);
    if (!user || chatId !== currentId) return;
    chatState = result.thread; $("agentStage").value = chatState.scope;
    $("chatAutoScope").checked = !!chatState.auto_scope;
    $("chatUseDraft").checked = !!chatState.pipeline_id;
    $("chatScopeStatus").textContent = `${stages[chatState.scope]} · ${chatState.auto_scope ? "自动调整" : "范围锁定"} · ${chatState.task_state || "新对话"}`;
    $("chat").replaceChildren(); $("agentProposals").replaceChildren();
    result.messages.forEach(m => {
      if (m.role === "agent") suggestions(m.content);
      else {
        chatMessage("user", m.content.text + ((m.content.references || []).length ? `\n引用 ${m.content.references.length} 项成果` : ""));
        for (const file of m.content.files || []) {
          const link = document.createElement("a");
          link.href = `/mes/api/chats/${chatId}/files/${file.id}`; link.textContent = `附件：${file.name}`;
          link.className = "attachment-link"; $("chat").append(link);
        }
      }
    });
    const chosen = new Set([...$("chatFiles").selectedOptions].map(o => o.value));
    options($("chatFiles"), result.files.map(f => [f.id, `${f.name} (${Math.ceil(f.size / 1024)} KiB)`]));
    [...$("chatFiles").options].forEach(o => { o.selected = chosen.has(o.value); });
  }
  async function uploadFiles(files) {
    if (!files.length) return;
    uploadBusy++;
    try {
      await ensureChat();
      for (const file of files) {
        if (file.size > 4 * 1024 * 1024) throw new Error("单文件不能超过 4 MiB。");
        const payload = new FormData(); payload.append("file", file, file.name || "pasted-image.png");
        const result = await api(`/chats/${chatId}/files`, "POST", payload);
        $("chatFiles").append(new Option(result.name, result.id, true, true));
        if (result.mime.startsWith("image/")) {
          const image = document.createElement("img"), url = URL.createObjectURL(file);
          previewUrls.push(url); image.src = url; image.alt = result.name; $("chatPreviews").append(image);
        }
      }
      notice("附件已保存。只在发送消息时，将选中的附件传给 Agent。");
    } finally { uploadBusy--; }
  }
  handle($("newChat"), "click", async () => {
    if (uploadBusy || chatCreating || chatBusy) throw new Error("请等待当前对话请求完成。");
    clearChat(); await ensureChat(); notice("已新建独立对话，旧对话仍保留。");
  });
  handle($("loadChat"), "click", async () => {
    if (uploadBusy || chatCreating || chatBusy) throw new Error("请等待当前对话请求完成。");
    const chosen = $("chatThreads").value; if (!chosen) throw new Error("请选择对话。");
    if (!confirm("加载对话时会同时载入其绑定草稿，未保存编辑可能被替换。继续？")) return;
    clearChat(); chatId = chosen; await displayChat();
    if (chatState?.pipeline_id) {
      const draft = await api(`/pipelines/${chatState.pipeline_id}`);
      draftId = draft.id; revision = draft.revision; spec = draft.spec; draftReadOnly = false; showDraft();
    }
  });
  handle($("resetChat"), "click", async () => {
    if (uploadBusy || chatCreating || chatBusy) throw new Error("请等待当前对话请求完成。");
    if (!chatId) throw new Error("请选择对话。");
    if (!confirm("删除此对话及全部附件？不会取消远端已经开始的任务。")) return;
    await api(`/chats/${chatId}`, "DELETE"); clearChat(); await loadThreads(); await loadReferences();
  });
  handle($("reloadReferences"), "click", loadReferences);
  handle($("chatUpload"), "change", async () => { await uploadFiles([...$("chatUpload").files]); $("chatUpload").value = ""; });
  $("question").addEventListener("paste", e => {
    const files = [...(e.clipboardData?.items || [])].filter(i => i.kind === "file").map(i => i.getAsFile()).filter(Boolean);
    if (files.length) { e.preventDefault(); uploadFiles(files).catch(error => notice(error.message, true)); }
  });
  $("chatDrop").addEventListener("dragover", e => e.preventDefault());
  $("chatDrop").addEventListener("drop", e => { e.preventDefault(); uploadFiles([...e.dataTransfer.files]).catch(error => notice(error.message, true)); });
  handle($("chatForm"), "submit", async () => {
    if (uploadBusy) throw new Error("请等待附件上传完成再发送。");
    if (chatBusy) throw new Error("请等待当前对话请求完成。");
    chatBusy = true;
    try {
    if ($("chatUseDraft").checked) {
      syncEditor();
      if ($("agentStage").value === "sql") {
        if (spec.kind === "force") throw new Error("示功应用请编辑读取阶段的筛选参数，而不是替换 SQL。");
        spec.source.sql = $("sql").value; showStage(selectedStage);
      }
      await saveDraft();
    }
    await ensureChat();
    const desired = {scope: $("agentStage").value, auto_scope: $("chatAutoScope").checked,
      pipeline_id: $("chatUseDraft").checked ? draftId : null};
    if (!chatState || chatState.scope !== desired.scope || !!chatState.auto_scope !== desired.auto_scope || chatState.pipeline_id !== desired.pipeline_id) {
      if (chatState && chatState.pipeline_id !== desired.pipeline_id &&
          !confirm("本次发送将改变此对话引用的草稿。确认继续？")) return;
      await api(`/chats/${chatId}`, "PATCH", desired);
    }
    const result = await api(`/chats/${chatId}/send`, "POST", {message: $("question").value,
      references: [...$("chatReferences").selectedOptions].map(o => JSON.parse(o.value)),
      files: [...$("chatFiles").selectedOptions].map(o => o.value)});
    $("question").value = ""; [...$("chatFiles").options].forEach(o => { o.selected = false; });
    await displayChat(); await loadThreads(); await loadReferences();
    notice(`回复已保存 · 范围：${stages[result.scope]}${result.endpoint_changed ? "（已切换 Agent，上下文使用本地近期历史）" : ""}。`);
    } finally { chatBusy = false; }
  });
  handle($("pollAgent"), "click", async () => {
    if (!chatId) throw new Error("请选择对话。");
    if (chatBusy) throw new Error("请等待当前对话请求完成。");
    chatBusy = true;
    try { await api(`/chats/${chatId}/send`, "POST", {poll: true}); await displayChat(); await loadReferences(); }
    finally { chatBusy = false; }
  });

  function forceFilters() {
    return {drawing: $("forceDrawingFilter").value, device: $("forceDevice").value,
      barcodes: $("forceBarcodes").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean),
      start: $("forceStart").value, end: $("forceEnd").value, retests: $("forceRetests").value};
  }
  function applyForceFilters(value) {
    if (!value || typeof value !== "object" || (value.barcodes !== undefined && !Array.isArray(value.barcodes))) throw new Error("看板筛选建议格式无效。");
    for (const [key, id] of Object.entries({drawing: "forceDrawingFilter", device: "forceDevice", start: "forceStart", end: "forceEnd", retests: "forceRetests"})) {
      if (value[key] !== undefined) $(id).value = value[key];
    }
    if (value.barcodes) $("forceBarcodes").value = value.barcodes.join("\n");
  }
  async function loadForceSamples() {
    const result = await api("/force/options"); forceSamples = result.items;
    options($("forceSamples"), forceSamples.map((s, i) => [String(i), `${s.drawing} · ${s.barcode}`]));
    $("forceSummary").textContent = result.note;
  }
  function selectForceSample() {
    const selected = forceSamples[Number($("forceSamples").value)]; if (!selected) return;
    $("forceDrawingFilter").value = selected.drawing || ""; $("forceBarcodes").value = selected.barcode || "";
    $("forceDevice").value = selected.device || "";
  }
  async function runForce() {
    if (currentVersion()?.spec.kind !== "force") throw new Error("请先选择示功看板应用。");
    notice("正在按筛选范围读取完整参数并标准化，请稍候……");
    await refreshRelease();
  }
  async function displayForce(result) {
    forceData = result;
    options($("forceDrawing"), [...new Set(result.curves.map(c => c.drawing))].map(s => [s, s]));
    options($("forceCurrent"), [...new Set(result.curves.map(c => String(c.current)))].map(s => [s, s === "null" ? "未知电流" : `${s} A`]), "全部电流");
    options($("forceProduct"), [...new Set(result.curves.map(c => c.barcode))].map(s => [s, s]), "全部产品");
    const n = result.counts;
    $("forceSummary").textContent = `原始 ${n.raw} 行 → 整行去重 ${n.deduplicated} 行（重复 ${n.duplicates}）；${n.products} 个产品、${n.events} 次测试、${n.groups} 个电流组；忽略旧测试 ${n.omitted_retests} 次。${result.source_window}`;
    $("forceWarnings").replaceChildren();
    for (const warning of result.warnings) { const p = document.createElement("p"); p.textContent = warning; $("forceWarnings").append(p); }
    const plotted = await renderForce(); await loadReferences();
    if (plotted !== false) notice(result.warnings.length ? "看板已生成，请查看标准化检查中的缺值或冲突。" : "示功看板已生成。");
  }
  async function renderForce() {
    if (!forceData) return;
    const curves = forceData.curves.filter(c => c.drawing === $("forceDrawing").value &&
      (!$("forceCurrent").value || String(c.current) === $("forceCurrent").value) &&
      (!$("forceProduct").value || c.barcode === $("forceProduct").value));
    const speeds = ["复原力", "压缩力"].flatMap(direction => [...new Set(curves.flatMap(c => c.points.filter(p => p.direction === direction).map(p => p.speed)))].sort((a, b) => a - b).map(speed => ({direction, speed})));
    const columns = ["单品码", "设备", "电流", ...speeds.map(p => `${p.direction} ${p.speed} m/s`), "判定结果"];
    const rows = curves.map(c => [c.barcode, c.device, `${c.current ?? "未知"} A · ${c.group}`, ...speeds.map(s => {
      const points = c.points.filter(p => p.direction === s.direction && p.speed === s.speed);
      return points.length > 1 ? "冲突" : points[0]?.force ?? null;
    }), c.verdict]);
    forceTableData = {columns, rows};
    const table = makeTable($("forceTable"), columns, rows);
    curves.forEach((c, i) => {
      const row = table.tBodies[0].rows[i]; row.classList.toggle("bad", c.verdict !== "合格");
      row.title = `${c.drawing} / ID ${c.event_id} / ${c.at}\nMES: ${c.mes_result.join(",")}\n${c.issues.join("\n")}`;
      speeds.forEach((s, j) => {
        const p = c.points.find(p => p.direction === s.direction && p.speed === s.speed);
        if (p) row.cells[j + 3].title = `${p.slot}：下限 ${p.lower ?? "缺失"}，上限 ${p.upper ?? "缺失"}，MES 判定 ${p.judgement ?? "缺失"}`;
      });
    });
    Plotly.purge($("forcePlot")); $("forcePlot").replaceChildren();
    if (curves.length > 30) { notice("表格已生成，但绘图超过 30 个电流组，请用电流或产品筛选缩小绘图范围。", true); return false; }
    const colors = ["#167d78", "#cb6b32", "#4579c5", "#9b4bb5", "#b84255", "#64863e"];
    const traces = [];
    curves.forEach((c, i) => {
      for (const direction of ["复原力", "压缩力"]) {
        const points = c.points.filter(p => p.direction === direction).sort((a, b) => a.speed - b.speed);
        if (!points.length) continue;
        const label = `${c.barcode} · ${c.current ?? "?"}A · ${c.group} · ${direction} · ID${c.event_id}`;
        for (const [field, suffix] of [["force", "实测"], ["lower", "下限"], ["upper", "上限"]]) {
          traces.push({type: "scatter", mode: field === "force" ? "lines+markers" : "lines",
            x: points.map(p => p.speed), y: points.map(p => p.ambiguous ? null : p[field]),
            name: `${label} ${suffix}`, legendgroup: label, connectgaps: false,
            line: {color: colors[i % colors.length], dash: field === "force" ? "solid" : field === "lower" ? "dot" : "dash"},
            hovertemplate: "Speed %{x} m/s<br>Force %{y}<extra>%{fullData.name}</extra>"});
        }
      }
    });
    await Plotly.newPlot($("forcePlot"), traces, {title: {text: `${$("forceDrawing").value || "无数据"} · ${forceData.chart_title || "Force vs. Speed"}`},
      xaxis: {title: {text: "Speed (m/s)"}, rangemode: "tozero"}, yaxis: {title: {text: "Force（参数原单位）"}, zeroline: true},
      margin: {l: 70, r: 20, t: 55, b: 65}, legend: {orientation: "h", y: -0.25}, height: 600},
      {responsive: true, displaylogo: false});
  }
  handle($("forceForm"), "submit", runForce);
  handle($("forceLoadSamples"), "click", loadForceSamples);
  handle($("forceSamples"), "change", selectForceSample);
  ["forceDrawing", "forceCurrent", "forceProduct"].forEach(id => handle($(id), "change", renderForce));
  handle($("forceExport"), "click", () => {
    if (!forceTableData) throw new Error("请先生成看板。");
    const cell = value => { let s = value === null ? "" : String(value); if (typeof value === "string" && /^\s*[=+@-]/.test(s)) s = "'" + s; return `"${s.replaceAll('"', '""')}"`; };
    const text = [forceTableData.columns, ...forceTableData.rows].map(row => row.map(cell).join(",")).join("\r\n");
    download(new Blob(["\ufeff", text], {type: "text/csv;charset=utf-8"}), "MES示功标准表.csv");
  });
  handle($("forceReference"), "click", async () => {
    if (!forceData?.id) throw new Error("请先刷新生成本人的看板成果再引用。");
    await loadReferences();
    const value = JSON.stringify({kind: "result", id: forceData.id});
    [...$("chatReferences").options].forEach(o => { if (o.value === value) o.selected = true; });
    $("agentStage").value = "force"; $("question").focus(); notice("已选择本次成果引用，发送时会传入最多 5 组曲线摘要。");
  });
  (async () => {
    try {
      const session = await api("/session");
      user = session.user; csrf = session.csrf; await ready();
    } catch (error) {
      notice(error.message, true);
    } finally {
      // 无论探测成功与否都要解锁登录按钮：原先只在 .then 路径解除，
      // /session 一旦失败（网络抖动/服务重启）按钮会永久灰死，用户只能刷新页面。
      $("loginForm").querySelector("button").disabled = false;
    }
  })();
})();
