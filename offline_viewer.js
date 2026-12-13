"use strict";
(async () => {
  const dataset = JSON.parse(document.getElementById("embeddedData").textContent);
  const books = dataset.books;
  const $ = id => document.getElementById(id);
  window.LocalFileDecrypt?.onStatus(message => {
    const output = $("uploadStatus");
    if (output) output.textContent = message;
  });
  const colors = ["#2667d8", "#db7432", "#2c9b82", "#9463c6", "#d34c7b", "#6f7a30", "#138eaa"];
  const transparent = color => `rgba(${[1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16)).join(",")},0.05)`;
  let storageKey = `excel-curves-v1-${dataset.fingerprint}`;
  const workspaceScope = dataset.workspaceScope || "empty-start-v1";
  const workspaceKey = `${workspaceScope}:${location.pathname}`;
  let database = null, importing = false, saving = Promise.resolve();
  let patches = Object.create(null);
  let history = [];
  let mode = "summary", selected = new Set(), page = 1, visibleRecords = [];
  const pinned = new Set();
  let searchMatches = [];
  let plotQueue = Promise.resolve();
  let model, records = [], relationIds = null, relationSources = [];
  const panels = new Map();
  let plotRevision = 0;
  const recordId = (b, s, r) => `${b}:${s}:${r}`;
  const cellKey = (b, s, r, c) => `${b}:${s}:${r}:${c}`;
  const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const original = (b, s, r, c) => books[b].sheets[s].rows[r][c] ?? null;
  const value = (b, s, r, c) => {
    const key = cellKey(b, s, r, c);
    return own(patches, key) ? patches[key].value : original(b, s, r, c);
  };
  const text = v => v == null ? "" : String(v);
  const numeric = v => typeof v === "number" && Number.isFinite(v);
  const columnName = index => {
    let result = "";
    for (let n = index + 1; n; n = Math.floor((n - 1) / 26)) result = String.fromCharCode(65 + (n - 1) % 26) + result;
    return result;
  };
  function element(tag, content, className) {
    const el = document.createElement(tag);
    if (content !== undefined) el.textContent = content;
    if (className) el.className = className;
    return el;
  }
  function message(content, error = false, warning = false) {
    $("message").textContent = content;
    $("message").className = `notice ${error ? "error" : warning ? "warning" : "success"}`;
    $("message").hidden = false;
  }
  function report(error) { console.error(error); message(error.message || String(error), true); }
  function renderImportDetails(errors = [], groups = OfflineExcel.notices(books)) {
    const body = $("importDetailsBody");
    body.replaceChildren();
    $("importDetails").hidden = !errors.length && !groups.length;
    $("importDetails").open = false;
    $("importDetailsSummary").textContent = `导入详情：${errors.length} 个失败，${groups.filter(g => g.type === "warning").length} 类数据提醒，${groups.filter(g => g.type === "note").length} 类格式说明（点击展开）`;
    if (errors.length) {
      body.append(element("p", "以下文件未导入："));
      const list = element("ul");
      errors.forEach(error => list.append(element("li", error)));
      body.append(list);
    }
    for (const group of groups) {
      const details = element("details"), summary = element("summary");
      summary.textContent = `${group.type === "note" ? "格式说明" : "数据提醒"} · ${group.sources.length} 个工作表：${group.message}`;
      const list = element("ul");
      group.sources.forEach(source => list.append(element("li", source)));
      details.append(summary, list); body.append(details);
    }
    return groups;
  }
  const limits = OfflineModel.limits;
  function rebuildModel() {
    model = OfflineModel.build(books, value);
    records = model.records;
    const existing = new Set(records.map(rec => rec.id));
    for (const id of pinned) if (!existing.has(id)) pinned.delete(id);
    if (relationIds) relationIds = new Set(records.filter(rec => relationSources.includes(rec.id)).flatMap(rec => rec.related));
    setOptions($("productFilter"), [["", "全部产品（分别成图）"], ...[...model.products.values()].map(p => [p.key, p.name])], $("productFilter").value);
    const previous = new Map([...$("currents").querySelectorAll("input")].map(input => [input.value, input.checked]));
    const currents = [...new Set(books.flatMap(book => book.sheets.flatMap(sheet => (sheet.pairs || []).map(pair => pair.current))))].sort((a, b) => {
      const aOrdinal = /^电流/.test(a), bOrdinal = /^电流/.test(b);
      return aOrdinal === bOrdinal ? aOrdinal ? a.localeCompare(b, "zh-CN", {numeric: true}) : Number(b) - Number(a) : aOrdinal ? 1 : -1;
    });
    $("currents").replaceChildren(element("span", "电流："));
    currents.forEach(current => {
      const label = element("label"), input = element("input");
      input.type = "checkbox"; input.value = current; input.checked = previous.get(current) ?? true;
      label.append(input, document.createTextNode(OfflineModel.currentLabel(current))); $("currents").append(label);
    });
  }
  function productName(rec) { return model.products.get(rec.product).name; }
  function headerIndex(rec, name) { return OfflineModel.headerIndex(books[rec.b].sheets[rec.s], name); }
  function field(rec, name) {
    const col = headerIndex(rec, name);
    return col < 0 ? "" : text(value(rec.b, rec.s, rec.r, col));
  }
  function verdict(rec) {
    const sheet = books[rec.b].sheets[rec.s];
    let invalid = false, ng = false;
    for (const metric of sheet.metrics) {
      const v = value(rec.b, rec.s, rec.r, metric.value);
      const range = limits(value(rec.b, rec.s, rec.r, metric.limit));
      if (!numeric(v) || !range) invalid = true;
      else if (v < range[0] || v > range[1]) ng = true;
    }
    return invalid ? "INVALID" : ng ? "NG" : "OK";
  }
  function label(rec) {
    if (rec.exactTest) return `${rec.barcode || "二维码未关联"} · ${rec.testId} · ${rec.station}`;
    if (rec.kind === "pq") return books[rec.b].sheets[rec.s].name;
    return field(rec, "二维码") || `第 ${rec.r + 1} 行`;
  }
  function shortLabel(rec) {
    if (rec.exactTest) return `${rec.part || "未关联"} · ${rec.testId} · ${rec.station}`;
    return rec.kind === "pq" ? `${rec.part || label(rec)} · ${rec.measurement === null ? "测次未注明" : `第${rec.measurement}次`}` : `${rec.part || "编号无效"} · 行${rec.r + 1}`;
  }
  function isModified(rec) {
    return rec.sheets.some(s => {
      const prefix = `${rec.b}:${s}:` + (rec.kind === "summary" ? `${rec.r}:` : "");
      return Object.keys(patches).some(key => key.startsWith(prefix));
    });
  }
  function validatePatches(input) {
    if (!input || input.fingerprint !== dataset.fingerprint || typeof input.patches !== "object" || input.patches === null || Array.isArray(input.patches))
      throw new Error("备份与当前数据版本不匹配，未导入任何修改。");
    const valid = Object.create(null);
    for (const [key, patch] of Object.entries(input.patches)) {
      if (!/^\d+:\d+:\d+:\d+$/.test(key) || !patch || typeof patch !== "object") throw new Error("备份单元格格式无效。");
      const [b, s, r, c] = key.split(":").map(Number);
      const sheet = books[b]?.sheets[s];
      if (!sheet || r < 1 || r >= sheet.rows.length || c >= sheet.rows[r].length) throw new Error(`备份包含不存在的单元格：${key}`);
      const v = patch.value, old = original(b, s, r, c);
      if (!(v === null || typeof v === "string" || numeric(v) || typeof v === "boolean")) throw new Error(`备份数值无效：${key}`);
      validateCell(b, s, c, v, old);
      if (!Object.is(v, old)) valid[key] = {value: v, time: typeof patch.time === "string" ? patch.time : new Date().toISOString()};
    }
    return valid;
  }
  function persist() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({fingerprint: dataset.fingerprint, patches}));
      $("storageStatus").textContent = "修改已保存到本浏览器。请同时导出 Excel 或 JSON 备份；移动 HTML、换浏览器或清理浏览器数据可能导致本地修订不可用。";
    } catch (error) {
      $("storageStatus").textContent = `本浏览器无法保存修改：${error.message}。当前编辑仍在内存中，请立即导出备份后再关闭页面。`;
      message($("storageStatus").textContent, true);
    }
    queueWorkspaceSave();
  }
  function workspaceState() {
    return {books, fingerprint: dataset.fingerprint, patches};
  }
  function queueWorkspaceSave() {
    if (!database) {
      $("uploadStatus").textContent = "浏览器本地数据库不可用，数据仅保留在当前页面。关闭前请保存完整离线 HTML。";
      return Promise.resolve(false);
    }
    const snapshot = structuredClone(workspaceState());
    saving = saving.then(() => new Promise((resolve, reject) => {
      const tx = database.transaction("workspaces", "readwrite");
      tx.objectStore("workspaces").put(snapshot, workspaceKey);
      tx.oncomplete = () => resolve(true);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error || new Error("本地存储事务已中止"));
    })).catch(error => {
      report(new Error(`数据无法保存到浏览器：${error.message}。当前页面数据仍保留，请保存完整离线 HTML。`));
      $("uploadStatus").textContent = "本地保存失败；关闭前请保存完整离线 HTML。";
      return false;
    });
    return saving;
  }
  async function restoreWorkspace() {
    if (dataset.initialPatches) patches = validatePatches({fingerprint: dataset.fingerprint, patches: dataset.initialPatches});
    try {
      database = await new Promise((resolve, reject) => {
        const request = indexedDB.open("pq-flow-analysis", 1);
        request.onupgradeneeded = () => request.result.createObjectStore("workspaces");
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
        request.onblocked = () => reject(new Error("本地数据库被其他页面阻塞"));
      });
      const state = await new Promise((resolve, reject) => {
        const request = database.transaction("workspaces").objectStore("workspaces").get(workspaceKey);
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      if (state) {
        if (!Array.isArray(state.books) || typeof state.fingerprint !== "string") throw new Error("已保存的数据格式无效");
        books.splice(0, books.length, ...state.books);
        dataset.fingerprint = state.fingerprint;
        storageKey = `excel-curves-v1-${dataset.fingerprint}`;
        patches = validatePatches(state);
      } else if (!dataset.initialPatches) {
        const cached = localStorage.getItem(storageKey);
        if (cached) patches = validatePatches(JSON.parse(cached));
      }
      $("uploadStatus").textContent = state ? "已恢复本浏览器保存的数据（包括追加导入和清空状态）。" : "支持追加导入，现有数据不会被清除。";
    } catch (error) {
      report(new Error(`无法恢复本地数据：${error.message}。请通过完整离线 HTML 备份保留数据。`));
      $("uploadStatus").textContent = "本地恢复失败；当前页面数据仍可使用，请及时保存完整离线 HTML。";
    }
  }
  async function updateFingerprint(nextBooks = books) {
    dataset.fingerprint = await OfflineModel.fingerprint(nextBooks);
    storageKey = `excel-curves-v1-${dataset.fingerprint}`;
  }
  function resetDataControls() {
    const options = books.map((book, i) => [String(i), book.name]);
    setOptions($("tableBook"), options, books.length ? "0" : "");
    setOptions($("exportBook"), options, books.length ? "0" : "");
    if (books.length) setTableBook(0);
    else $("tableSheet").replaceChildren();
    $("tableScope").value = "merged";
    $("fileFilter").value = ""; $("productFilter").value = ""; $("search").value = "";
    $("resultFilter").value = ""; $("modifiedFilter").checked = false; $("changedRows").checked = false;
    relationIds = null; relationSources = []; updateRelationInfo(); page = 1;
    initFileFilter(); refresh();
    if (!records.some(rec => rec.kind === mode) && records.length) switchMode(mode === "summary" ? "pq" : "summary");
    $("bookCount").textContent = books.length;
    $("summaryCount").textContent = records.filter(r => r.kind === "summary").length;
    $("pqCount").textContent = records.filter(r => r.kind === "pq").length;
    $("exportXlsx").disabled = !books.length;
    $("exportMerged").disabled = !records.length;
    $("exportCsv").disabled = !records.length;
  }
  function setImporting(active) {
    importing = active;
    ["uploadFiles", "uploadFolder", "clearData", "saveWorkspace"].forEach(id => { $(id).disabled = active; });
  }
  async function importFiles(files) {
    if (importing) return;
    setImporting(true);
    const candidates = [...files].filter(file => /\.xlsx$/i.test(file.name) && !file.name.startsWith("~$"));
    const errors = [], additions = [];
    let added = 0, saved = false;
    try {
      for (let i = 0; i < candidates.length; i++) {
        const file = candidates[i];
        $("uploadStatus").textContent = `正在读取 ${i + 1}/${candidates.length}：${file.webkitRelativePath || file.name}`;
        try {
          const book = await OfflineExcel.read(file);
          additions.push(book); added++;
        } catch (error) { errors.push(`${file.webkitRelativePath || file.name}：${error.message}`); }
      }
      if (added) {
        await updateFingerprint([...books, ...additions]);
        books.push(...additions);
        resetDataControls();
        persist();
        saved = await saving;
      }
      const groups = renderImportDetails(errors);
      const warning = groups.some(group => group.type === "warning");
      const pqCount = records.filter(rec => rec.kind === "pq").length;
      const status = `${added ? "导入成功：" : ""}已追加 ${added} 个工作簿；失败 ${errors.length} 个；跳过 ${files.length - candidates.length} 个非 .xlsx 或锁定文件。当前共 ${books.length} 个文件、${pqCount} 条 PQ 测量。${groups.length || errors.length ? " 格式说明及问题见折叠的“导入详情”。" : ""}`;
      $("uploadStatus").textContent = status;
      message(status + (added && !saved ? " 数据未保存到浏览器，关闭前请保存完整离线 HTML。" : ""), errors.length > 0 || !candidates.length || (added > 0 && !saved), warning);
    } catch (error) { report(error); }
    finally { setImporting(false); $("excelFiles").value = ""; $("excelFolder").value = ""; }
  }
  function validateCell(b, s, c, v, old) {
    const sheet = books[b].sheets[s];
    if (sheet.kind === "summary" && ["二维码", "唯一码"].includes(text(sheet.rows[0][c]).trim())) {
      if (!(v === null || typeof v === "string" || (typeof v === "number" && Number.isSafeInteger(v))))
        throw new Error("二维码/唯一码必须为文本或安全整数，不可使用丢失精度的数值。");
      return;
    }
    if (sheet.kind === "pq" || (sheet.kind === "summary" && sheet.metrics.some(m => m.value === c)) || typeof old === "number") {
      if (!numeric(v)) throw new Error("此列必须填写有限数值，不能留空。");
    }
    if (sheet.kind === "summary" && sheet.metrics.some(m => m.limit === c) && !limits(v))
      throw new Error("上下限格式应为 下限~上限，且下限不得大于上限，例如 9.34~11.42。");
    if (typeof old === "boolean" && typeof v !== "boolean") throw new Error("布尔单元格只接受 true 或 false。");
  }
  function parseEdit(b, s, r, c, input) {
    const old = original(b, s, r, c);
    const sheet = books[b].sheets[s];
    if (sheet.kind === "summary" && ["二维码", "唯一码"].includes(text(sheet.rows[0][c]).trim())) {
      const next = input === text(old) ? old : input === "" && old === null ? null : input;
      validateCell(b, s, c, next, old);
      return next;
    }
    const needsNumber = typeof old === "number" || sheet.kind === "pq" || (sheet.kind === "summary" && sheet.metrics.some(m => m.value === c));
    let next;
    if (needsNumber) {
      if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(input.trim())) throw new Error("请输入有效数字，不能留空。");
      next = Number(input);
    } else if (typeof old === "boolean") {
      if (!/^(true|false)$/i.test(input)) throw new Error("请输入 true 或 false。");
      next = input.toLowerCase() === "true";
    } else next = input === "" && old === null ? null : input;
    validateCell(b, s, c, next, old);
    return next;
  }
  function commitEdit(b, s, r, c, input) {
    const next = parseEdit(b, s, r, c, input);
    const key = cellKey(b, s, r, c);
    if (Object.is(next, value(b, s, r, c))) return;
    history.push({key, previous: own(patches, key) ? {...patches[key]} : null});
    if (Object.is(next, original(b, s, r, c))) delete patches[key];
    else patches[key] = {value: next, time: new Date().toISOString()};
    persist();
    refresh(false);
    message(`已更新 ${books[b].sheets[s].name}!${columnName(c)}${r + 1}，图表和当前判定已同步。`);
  }
  function setOptions(select, options, previous) {
    select.replaceChildren();
    options.forEach(([val, title]) => {
      const option = element("option", title);
      option.value = val;
      select.append(option);
    });
    if (options.some(([val]) => String(val) === previous)) select.value = previous;
  }
  function initFileFilter() {
    const options = [["", "全部源文件"]];
    books.forEach((b, i) => { if (b.sheets.some(s => s.kind === mode)) options.push([String(i), b.name]); });
    setOptions($("fileFilter"), options, "");
  }
  function filterRecords(includePinned = true) {
    const terms = OfflineModel.searchTerms($("search").value);
    return records.filter(rec => {
      if (rec.kind !== mode || ($("fileFilter").value !== "" && rec.b !== Number($("fileFilter").value))) return false;
      if ($("productFilter").value && rec.product !== $("productFilter").value) return false;
      if (relationIds && !relationIds.has(rec.id)) return false;
      if ($("modifiedFilter").checked && !isModified(rec)) return false;
      if (mode === "summary" && $("resultFilter").value && verdict(rec) !== $("resultFilter").value) return false;
      if (includePinned && pinned.has(rec.id)) return true;
      const searchable = mode === "summary"
        ? [label(rec), field(rec, "类型"), field(rec, "工位号"), field(rec, "日期时间"), field(rec, "唯一码")].join(" ")
        : [label(rec), rec.part, rec.testId, rec.station, rec.barcode, rec.measurement === null ? "" : `第${rec.measurement}次`, ...rec.related.map(id => {
          const linked = records.find(r => r.id === id);
          return [field(linked, "类型"), field(linked, "二维码")].join(" ");
        })].join(" ");
      return OfflineModel.matchesSearch(terms, rec.part, searchable);
    });
  }
  function renderParts() {
    $("parts").replaceChildren();
    const termCount = OfflineModel.searchTerms($("search").value).length;
    $("pinSearch").disabled = !termCount || !searchMatches.length || searchMatches.every(rec => pinned.has(rec.id));
    $("pinSearch").textContent = `固定本次搜索结果（${searchMatches.length}）`;
    $("clearPinned").disabled = !pinned.size;
    $("clearPinned").textContent = `清除全部固定（${pinned.size}）`;
    const fixedCount = records.filter(rec => rec.kind === mode && pinned.has(rec.id)).length;
    $("pinInfo").textContent = `${termCount} 个关键词命中 ${searchMatches.length} 条；本类别已固定 ${fixedCount} 条。批量输入自动勾选全部命中项；固定后可跨搜索叠加，其他筛选仍生效，刷新后取消固定。`;
    $("partCount").textContent = `${visibleRecords.length} 项 / 已选 ${selected.size}`;
    $("toggleAll").checked = visibleRecords.length > 0 && selected.size === visibleRecords.length;
    $("toggleAll").indeterminate = selected.size > 0 && selected.size < visibleRecords.length;
    $("toggleAll").disabled = !visibleRecords.length;
    $("showRelated").disabled = !chosen().some(rec => rec.related.length);
    $("showRelated").textContent = mode === "summary" ? "查看所选零件的关联流量—压力" : "查看所选零件的关联四点测量";
    for (const product of model.products.values()) {
      const groupRecords = visibleRecords.filter(rec => rec.product === product.key);
      if (!groupRecords.length) continue;
      const group = element("section", undefined, "part-group");
      group.dataset.product = product.key;
      const heading = element("label", undefined, "part-group-heading"), toggle = element("input");
      const count = groupRecords.filter(rec => selected.has(rec.id)).length;
      toggle.type = "checkbox";
      toggle.checked = count === groupRecords.length;
      toggle.indeterminate = count > 0 && count < groupRecords.length;
      toggle.setAttribute("aria-label", `${product.name} 全选 / 取消全选`);
      toggle.addEventListener("change", () => {
        groupRecords.forEach(rec => { if (toggle.checked) selected.add(rec.id); else selected.delete(rec.id); });
        renderParts(); syncTableToSelection(); draw(); renderTable();
      });
      heading.append(toggle, element("span", `${product.name} · ${groupRecords.length} 项 / 已选 ${count}`));
      group.append(heading); $("parts").append(group);
    for (const rec of groupRecords) {
      const row = element("label", undefined, `part ${rec.kind === "summary" && verdict(rec) === "NG" ? "is-ng" : ""}`);
      const input = element("input");
      input.type = "checkbox"; input.checked = selected.has(rec.id); input.dataset.record = rec.id;
      input.addEventListener("change", () => {
        if (input.checked) selected.add(rec.id); else selected.delete(rec.id);
        renderParts(); syncTableToSelection(); draw(); renderTable();
      });
      const span = element("span", shortLabel(rec));
      span.title = label(rec);
      if (isModified(rec)) span.append(element("em", " · 已修改"));
      if (pinned.has(rec.id)) span.append(element("em", " · 已固定"));
      span.append(element("small", books[rec.b].name));
      span.append(element("small", `${productName(rec)} · 编号 ${rec.part || "无效"} · 关联 ${rec.related.length} 条${rec.product === "ambiguous" ? "（候选：" + rec.candidates.map(key => model.products.get(key).name).join("、") + "）" : ""}`));
      if (rec.testId) span.append(element("small", `唯一码 ${rec.testId} · 工位 ${rec.station || "未注明"}${rec.exactTest && !rec.related.length ? " · 未匹配四点测试（不按后四位猜测）" : ""}${rec.identityConflict ? " · 同一唯一码对应多个二维码，请核对" : ""}`));
      if (rec.barcode) span.append(element("small", `二维码 ${rec.barcode}`));
      if (rec.kind === "summary") span.append(element("small", `${field(rec, "工位号")} · ${field(rec, "日期时间")} · 当前 ${verdict(rec)} / 原结果 ${field(rec, "结果")}`));
      row.append(input, span); group.append(row);
    }
    }
    if (!visibleRecords.length) $("parts").append(element("p", "没有符合筛选条件的记录。", "hint"));
  }
  function chosen() { return visibleRecords.filter(rec => selected.has(rec.id)); }
  function draw() {
    const groups = new Map();
    for (const rec of chosen()) {
      if (!groups.has(rec.product)) groups.set(rec.product, []);
      groups.get(rec.product).push(rec);
    }
    if (!groups.size) groups.set("empty", []);
    const revision = ++plotRevision;
    for (const [key, panel] of panels) if (!groups.has(key)) {
      Plotly.purge(panel.plot); panel.container.remove(); panels.delete(key);
    }
    $("chartTitle").textContent = mode === "summary" ? "四点测量 · 各产品独立汇总曲线" : "流量—压力 · 各产品独立汇总曲线";
    $("plotStatus").textContent = `已选 ${selected.size} 条记录 · ${groups.has("empty") ? 0 : groups.size} 个产品分区；同类数据跨文件合并，原测次独立保留。`;
    for (const [key, recs] of groups) {
      if (!panels.has(key)) {
        const container = element("div"), title = element("h3", model.products.get(key)?.name || "未选择记录"), plot = element("div", undefined, "chart"), status = element("p", undefined, "hint");
        container.append(title, plot, status); $("chartPanels").append(container);
        panels.set(key, {container, plot, status});
      }
      const panel = panels.get(key);
      panel.container.querySelector("h3").textContent = model.products.get(key)?.name || "未选择记录";
      drawGroup(recs, panel, revision);
    }
  }
  function drawGroup(chosenRecords, panel, revision) {
    const currentMode = mode, traces = [];
    let invalidCount = 0, paddingCount = 0;
    chosenRecords.forEach((rec, index) => {
      const sheet = books[rec.b].sheets[rec.s], color = colors[index % colors.length];
      const name = `${shortLabel(rec)} · ${books[rec.b].name.replace(".xlsx", "")}`;
      if (currentMode === "summary") {
        const x = sheet.metrics.map(m => m.name), y = [], lower = [], upper = [], outside = [];
        for (const metric of sheet.metrics) {
          const v = value(rec.b, rec.s, rec.r, metric.value), range = limits(value(rec.b, rec.s, rec.r, metric.limit));
          y.push(numeric(v) ? v : null);
          lower.push(range ? range[0] : null); upper.push(range ? range[1] : null);
          outside.push(numeric(v) && range && (v < range[0] || v > range[1]));
          if (!numeric(v) || !range) invalidCount++;
        }
        const group = rec.id;
        if (index === 0 || rec.product === "invalid") {
        traces.push({x, y: lower, name: `${productName(rec)} 下限`, legendgroup: `${group}:limits`, mode: "lines+markers+text",
          text: lower.map(v => text(v)), textposition: "bottom center", textfont: {size: 10, color},
          line: {color, dash: "dot", width: 1}, marker: {size: 4},
          hovertemplate: "%{x}<br>下限：%{y}<extra>%{fullData.name}</extra>"});
        traces.push({x, y: upper, name: `${productName(rec)} 上限`, legendgroup: `${group}:limits`, mode: "lines+markers+text",
          text: upper.map(v => text(v)), textposition: "top center", textfont: {size: 10, color},
          line: {color, dash: "dash", width: 1}, marker: {size: 4}, fill: "tonexty", fillcolor: transparent(color),
          hovertemplate: "%{x}<br>上限：%{y}<extra>%{fullData.name}</extra>"});
        }
        traces.push({x, y, name, legendgroup: group, mode: "lines+markers",
          line: {color, width: 2.5}, marker: {size: 9, color: outside.map(bad => bad ? "#d63c3c" : color), symbol: outside.map(bad => bad ? "x" : "circle")},
          customdata: y.map((v, i) => [lower[i], upper[i], outside[i] ? "超限" : v === null || lower[i] === null ? "无效" : "合格"]),
          hovertemplate: "%{x}<br>测量：%{y}<br>下限：%{customdata[0]}<br>上限：%{customdata[1]}<br>%{customdata[2]}<extra>%{fullData.name}</extra>"});
      } else {
        const enabled = new Set([...$("currents").querySelectorAll("input:checked")].map(el => el.value));
        rec.sheets.flatMap(s => books[rec.b].sheets[s].pairs.map(pair => ({s, pair}))).filter(({pair}) => enabled.has(pair.current)).forEach(({s, pair}) => {
          const sheet = books[rec.b].sheets[s];
          const x = [], y = [], customdata = [], sampleRows = [];
          const end = OfflineModel.curveRowEnd(sheet, pair, (r, c) => value(rec.b, s, r, c));
          paddingCount += sheet.rows.length - end;
          for (let r = 1; r < end; r++) {
            const xv = value(rec.b, s, r, pair.x), yv = value(rec.b, s, r, pair.y);
            const valid = numeric(xv) && numeric(yv);
            x.push(valid ? xv : null); y.push(valid ? yv : null); customdata.push(r + 1); sampleRows.push(r);
            if (!valid) invalidCount++;
          }
          const modifiedRows = sampleRows.filter(r => own(patches, cellKey(rec.b, s, r, pair.x)) || own(patches, cellKey(rec.b, s, r, pair.y)));
          const currentName = OfflineModel.currentLabel(pair.current);
          traces.push({type: "scattergl", x, y, customdata, name: `${name} / ${currentName}`, mode: "lines",
            line: {color, width: 1.8, dash: ["1900", "电流1"].includes(pair.current) ? "solid" : ["1100", "电流2"].includes(pair.current) ? "dash" : "dot"}, connectgaps: false,
            hovertemplate: "流量 %{x} L/min<br>压力 %{y} bar<br>Excel 行 %{customdata}<extra>%{fullData.name}</extra>"});
          if (modifiedRows.length) traces.push({x: modifiedRows.map(r => value(rec.b, s, r, pair.x)), y: modifiedRows.map(r => value(rec.b, s, r, pair.y)),
            name: `${shortLabel(rec)} ${currentName} 已修改`, mode: "markers", marker: {color: "#e5a021", size: 9, symbol: "diamond"}, customdata: modifiedRows.map(r => r + 1),
            hovertemplate: "已修改 · 行 %{customdata}<br>%{x} L/min / %{y} bar<extra></extra>"});
        });
      }
    });
    const layout = {margin: {l: 65, r: 25, t: 35, b: 65},
      paper_bgcolor: "#fff", plot_bgcolor: "#fff", font: {family: "Microsoft YaHei, sans-serif", color: "#465b74", size: 12},
      xaxis: {title: {text: currentMode === "summary" ? "测试项目" : "流量 (L/min)"}, gridcolor: "#edf0f5", automargin: true},
      yaxis: {title: {text: currentMode === "summary" ? "流量 (L/min)" : "压力 (bar)"}, gridcolor: "#e7edf5", automargin: true},
      showlegend: false, hovermode: "closest",
      uirevision: `${currentMode}:${chosenRecords.map(r => r.id).join(",")}`,
      annotations: traces.length ? [] : [{text: "请选择零件与电流以查看曲线", x: 0.5, y: 0.5, xref: "paper", yref: "paper", showarrow: false}]};
    if (currentMode === "summary") layout.xaxis.type = "category";
    panel.status.textContent = `已选 ${chosenRecords.length} 条记录 · ${traces.length} 条曲线${paddingCount ? ` · 绘图已忽略 ${paddingCount} 组尾部补零/空白，原始数据及导出保留。` : ""}${invalidCount ? ` · 警告：${invalidCount} 组无效数据未绘制，未以零值替代。` : ""}`;
    plotQueue = plotQueue.then(() => {
      if (revision !== plotRevision) return;
      return Plotly.react(panel.plot, traces, layout, {responsive: true, scrollZoom: true, displaylogo: false,
        toImageButtonOptions: {filename: "零件测试曲线", format: "png", scale: 2}});
    }).catch(report);
  }
  function setTableBook(b, s = 0) {
    if (!books[b]) return;
    $("tableBook").value = String(b);
    setOptions($("tableSheet"), books[b].sheets.map((sheet, i) => [String(i), `${sheet.name} · ${sheet.kind === "pq" ? "流量—压力" : sheet.kind === "summary" ? "四点数据" : sheet.kind === "empty" ? "空表" : "附加数据"}`]), String(s));
    $("exportBook").value = String(b);
    page = 1;
  }
  function syncTableToSelection() {
    const first = chosen()[0];
    if (first) setTableBook(first.b, first.s);
  }
  function tableCoordinates() { return [Number($("tableBook").value), Number($("tableSheet").value)]; }
  function tableRows() {
    const rows = [], changed = new Set(Object.keys(patches).map(key => key.split(":").slice(0, 3).join(":")));
    const add = (b, s, r, rec) => {
      if ($("selectedRows").checked && rec && !selected.has(rec.id)) return;
      if ($("changedRows").checked && !changed.has(`${b}:${s}:${r}`)) return;
      rows.push({b, s, r, rec});
    };
    if ($("tableScope").value === "merged") {
      for (const rec of visibleRecords) {
        if (rec.kind === "summary") add(rec.b, rec.s, rec.r, rec);
        else for (const s of rec.sheets) for (let r = 1; r < books[rec.b].sheets[s].rows.length; r++) add(rec.b, s, r, rec);
      }
    } else {
      const [b, s] = tableCoordinates(), sheet = books[b].sheets[s];
      const lookup = new Map(records.filter(rec => rec.b === b && rec.sheets.includes(s)).map(rec => [rec.r, rec]));
      for (let r = 1; r < sheet.rows.length; r++) add(b, s, r, lookup.get(sheet.kind === "pq" ? -1 : r));
    }
    return rows;
  }
  function tableColumns() {
    if ($("tableScope").value === "source") {
      const [b, s] = tableCoordinates();
      return (books[b]?.sheets[s]?.rows[0] || []).map((name, c) => ({name: `${columnName(c)} · ${text(name)}`, column: () => c}));
    }
    const headers = [];
    for (const rec of records.filter(rec => rec.kind === mode)) {
      const sheet = books[rec.b].sheets[rec.s];
      if (mode === "pq") {
        rec.sheets.flatMap(s => books[rec.b].sheets[s].pairs).forEach(pair => {
          for (const [axis, name] of [["x", `流量(L/min) - ${OfflineModel.currentLabel(pair.current)}`], ["y", `压力(bar) - ${OfflineModel.currentLabel(pair.current)}`]]) {
            if (!headers.some(col => col.name === name)) headers.push({name, column: row => books[row.b].sheets[row.s].pairs.find(p => p.current === pair.current)?.[axis] ?? -1});
          }
        });
      } else {
        sheet.rows[0].forEach(name => {
          if (!headers.some(col => col.name === text(name))) headers.push({name: text(name), column: row => books[row.b].sheets[row.s].rows[0].indexOf(name)});
        });
      }
    }
    return headers;
  }
  function metadata(row) {
    return [books[row.b].name, books[row.b].sheets[row.s].name, row.r + 1,
      row.rec ? productName(row.rec) : "", row.rec?.part || "", row.rec?.kind === "pq" ? row.rec.measurement ?? "未注明" : "",
      row.rec?.barcode || "", row.rec?.testId || "", row.rec?.station || "",
      (books[row.b].sheets[row.s].pairs || []).map(pair => OfflineModel.currentLabel(pair.current)).join(" / ")];
  }
  const metadataHeaders = ["源文件", "工作表", "Excel 行", "产品分组", "零件编号", "旧格式 PQ 测次", "关联二维码", "测试唯一码", "工位", "工作表电流"];
  function tableData() {
    const rows = tableRows(), columns = tableColumns(), merged = $("tableScope").value === "merged";
    return {rows, columns, headers: merged ? [...metadataHeaders, ...columns.map(c => c.name)] : ["Excel 行", ...columns.map(c => c.name)],
      values: row => [...(merged ? metadata(row) : [row.r + 1]), ...columns.map(col => {
        const c = col.column(row);
        return c < 0 ? null : value(row.b, row.s, row.r, c);
      })]};
  }
  function renderTable() {
    if (!books.length) $("tableScope").value = "merged";
    const [b, s] = tableCoordinates(), sheet = books[b]?.sheets[s];
    const merged = $("tableScope").value === "merged", {rows, columns, headers} = tableData();
    $("tableBook").disabled = merged; $("tableSheet").disabled = merged;
    const size = Number($("pageSize").value), pages = Math.max(1, Math.ceil(rows.length / size));
    page = Math.max(1, Math.min(page, pages));
    const table = element("table"), thead = element("thead"), head = element("tr"), body = element("tbody");
    headers.forEach(header => head.append(element("th", header)));
    thead.append(head); table.append(thead, body);
    rows.slice((page - 1) * size, page * size).forEach(row => {
      const {b, s, r} = row, sheet = books[b].sheets[s];
      const tr = element("tr");
      (merged ? metadata(row) : [r + 1]).forEach(v => tr.append(element("td", text(v))));
      columns.forEach(col => {
        const c = col.column(row);
        if (c < 0) { tr.append(element("td", "—")); return; }
        const key = cellKey(b, s, r, c), td = element("td"), input = element("input");
        const edited = own(patches, key);
        if (edited) td.classList.add("changed");
        input.value = text(value(b, s, r, c));
        input.setAttribute("aria-label", `${sheet.name}!${columnName(c)}${r + 1}`);
        input.dataset.cell = key;
        input.title = edited ? `已修改；原值：${text(original(b, s, r, c))}` : `原值：${text(original(b, s, r, c))}`;
        if (typeof original(b, s, r, c) === "number" || sheet.kind === "pq") input.inputMode = "decimal";
        const contentLength = input.value.length;
        input.style.minWidth = `${Math.max(95, Math.min(290, contentLength * 8 + 22))}px`;
        input.addEventListener("change", () => {
          try { commitEdit(b, s, r, c, input.value); }
          catch (error) { report(error); input.value = text(value(b, s, r, c)); input.focus(); }
        });
        input.addEventListener("keydown", event => { if (event.key === "Enter") input.blur(); if (event.key === "Escape") { input.value = text(value(b, s, r, c)); input.blur(); } });
        td.append(input); tr.append(td);
      });
      body.append(tr);
    });
    $("rawTable").replaceChildren(table);
    $("tableInfo").textContent = (merged
      ? `${mode === "summary" ? "四点测量" : "流量—压力"}跨文件合并 · ${visibleRecords.length} 条记录 · 当前条件 ${rows.length} 数据行 · 保留来源及原始行号，编辑仍对应原单元格。`
      : `${books[b].name} / ${sheet.name} · 数据 ${Math.max(0, sheet.rows.length - 1)} 行 · 当前条件 ${rows.length} 行 · 原表头只读。附加工作表同样保留。`) +
      (merged ? "" : sheet.warnings?.length ? " ⚠ " + sheet.warnings.join(" ") : "");
    $("pageInfo").textContent = `第 ${page} / ${pages} 页 · 共 ${rows.length} 行`;
    $("pageJump").value = page; $("pageJump").max = pages;
    $("prevPage").disabled = page <= 1; $("nextPage").disabled = page >= pages;
    $("restoreCell").disabled = !history.length;
  }
  function changeEntries(bookIndex = null) {
    return Object.entries(patches).map(([key, patch]) => {
      const [b, s, r, c] = key.split(":").map(Number);
      return {key, b, s, r, c, ...patch};
    }).filter(patch => bookIndex === null || patch.b === bookIndex).sort((a, b) => a.b - b.b || a.s - b.s || a.r - b.r || a.c - b.c);
  }
  function logRows(bookIndex = null) {
    return [["文件", "工作表", "单元格", "原始值", "修改值", "修改时间"],
      ...changeEntries(bookIndex).map(p => [books[p.b].name, books[p.b].sheets[p.s].name, `${columnName(p.c)}${p.r + 1}`,
        original(p.b, p.s, p.r, p.c), p.value, p.time])];
  }
  function renderChanges() {
    const count = Object.keys(patches).length;
    $("editCount").textContent = count; $("changeSummary").textContent = `修改记录（${count}）`;
    $("changesTable").replaceChildren();
    logRows().forEach((row, i) => {
      const tr = element("tr");
      row.forEach(v => tr.append(element(i ? "td" : "th", text(v))));
      $("changesTable").append(tr);
    });
    $("resetAll").disabled = count === 0;
  }
  function productRows() {
    const rows = [["产品", "四点上下限（项目顺序）", "四点记录", "四点零件数", "OK", "NG", "无效", "合格率", "PQ 测量记录", "PQ 零件数", "四点均值（项目顺序）"]];
    for (const product of model.products.values()) {
      const summary = records.filter(rec => rec.kind === "summary" && rec.product === product.key);
      const pq = records.filter(rec => rec.kind === "pq" && rec.product === product.key);
      const counts = {OK: 0, NG: 0, INVALID: 0};
      summary.forEach(rec => counts[verdict(rec)]++);
      const means = product.metrics.map(name => {
        const values = summary.map(rec => {
          const metric = books[rec.b].sheets[rec.s].metrics.find(m => m.name === name);
          return value(rec.b, rec.s, rec.r, metric.value);
        }).filter(numeric);
        return values.length ? Number((values.reduce((sum, v) => sum + v, 0) / values.length).toFixed(4)) : "—";
      });
      rows.push([product.name, product.ranges.map((range, i) => `${product.metrics[i]}: ${range.join("~")}`).join(" / ") || "不确定产品，不推测上下限",
        summary.length, new Set(summary.map(r => r.partKey).filter(Boolean)).size, counts.OK, counts.NG, counts.INVALID,
        summary.length ? `${(counts.OK / summary.length * 100).toFixed(1)}%` : "—",
        pq.length, new Set(pq.map(r => r.partKey).filter(Boolean)).size, means.join(" / ") || "—"]);
    }
    return rows;
  }
  function renderProducts() {
    $("productSummary").replaceChildren();
    const products = [...model.products.values()];
    productRows().forEach((row, i) => {
      const tr = element("tr");
      row.forEach(v => tr.append(element(i ? "td" : "th", text(v))));
      const td = element(i ? "td" : "th");
      if (i) {
        const button = element("button", "查看");
        button.onclick = () => { $("productFilter").value = products[i - 1].key; applyFilters(); };
        td.append(button);
      } else td.textContent = "筛选";
      tr.append(td); $("productSummary").append(tr);
    });
  }
  function refresh(chooseFirst = true, chooseMatch = false) {
    rebuildModel();
    searchMatches = filterRecords(false);
    visibleRecords = filterRecords();
    const available = new Set(visibleRecords.map(rec => rec.id));
    selected = new Set([...selected].filter(id => available.has(id)));
    if (chooseMatch && searchMatches.length) {
      if (OfflineModel.searchTerms($("search").value).length > 1) searchMatches.forEach(rec => selected.add(rec.id));
      else if (!searchMatches.some(rec => selected.has(rec.id))) selected.add(searchMatches[0].id);
    }
    if (chooseFirst && !selected.size && visibleRecords.length) selected.add(visibleRecords[0].id);
    renderParts(); draw(); renderTable(); renderChanges(); renderProducts();
  }
  function applyFilters(chooseMatch = false) { page = 1; refresh(true, chooseMatch === true); syncTableToSelection(); renderTable(); }
  function switchMode(next, preserveRelation = false) {
    if (!preserveRelation) { relationIds = null; relationSources = []; updateRelationInfo(); }
    mode = next;
    selected = new Set(records.filter(rec => rec.kind === mode && pinned.has(rec.id)).map(rec => rec.id));
    $("summaryTab").classList.toggle("active", mode === "summary"); $("pqTab").classList.toggle("active", mode === "pq");
    $("summaryTab").setAttribute("aria-selected", mode === "summary"); $("pqTab").setAttribute("aria-selected", mode === "pq");
    $("resultField").hidden = mode !== "summary"; $("currents").hidden = mode !== "pq";
    initFileFilter(); applyFilters(true);
  }
  function updateRelationInfo() {
    $("clearRelation").hidden = !relationIds;
    $("relationInfo").textContent = relationIds ? "正在显示所选记录的关联测试：工位文件按唯一码精确匹配；旧 XXXX-Y 表按二维码后四位关联。不同唯一码不会因二维码相同而混入。" : "";
  }
  function download(blob, filename) {
    const url = URL.createObjectURL(blob), a = element("a");
    a.href = url; a.download = filename; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  function escapeXml(v) {
    return text(v).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");
  }
  const encoder = new TextEncoder();
  const crcTable = Array.from({length: 256}, (_, n) => {
    for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
    return n >>> 0;
  });
  function crc32(bytes) {
    let crc = 0xffffffff;
    for (const byte of bytes) crc = crcTable[(crc ^ byte) & 255] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
  }
  function zip(entries) {
    const parts = [], central = [];
    let offset = 0, centralSize = 0;
    function header(size) {
      const bytes = new Uint8Array(size), view = new DataView(bytes.buffer);
      return {bytes, u16: (p, v) => view.setUint16(p, v, true), u32: (p, v) => view.setUint32(p, v, true)};
    }
    for (const [filename, content] of entries) {
      const name = encoder.encode(filename), data = encoder.encode(content), crc = crc32(data);
      const h = header(30); h.u32(0, 0x04034b50); h.u16(4, 20); h.u16(6, 0x800); h.u16(12, 33);
      h.u32(14, crc); h.u32(18, data.length); h.u32(22, data.length); h.u16(26, name.length);
      parts.push(h.bytes, name, data);
      const c = header(46); c.u32(0, 0x02014b50); c.u16(4, 20); c.u16(6, 20); c.u16(8, 0x800); c.u16(14, 33);
      c.u32(16, crc); c.u32(20, data.length); c.u32(24, data.length); c.u16(28, name.length); c.u32(42, offset);
      central.push(c.bytes, name); centralSize += 46 + name.length; offset += 30 + name.length + data.length;
    }
    const end = header(22); end.u32(0, 0x06054b50); end.u16(8, entries.length); end.u16(10, entries.length);
    end.u32(12, centralSize); end.u32(16, offset);
    return new Blob([...parts, ...central, end.bytes], {type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
  }
  function sheetXml(rows, getValue, changed) {
    const contents = rows.map((row, r) => {
      const cells = row.map((_, c) => {
        const v = getValue(r, c), ref = `${columnName(c)}${r + 1}`, style = changed(r, c) ? ' s="1"' : "";
        if (v === null || v === undefined) return `<c r="${ref}"${style}/>`;
        if (numeric(v)) return `<c r="${ref}"${style}><v>${v}</v></c>`;
        if (typeof v === "boolean") return `<c r="${ref}" t="b"${style}><v>${v ? 1 : 0}</v></c>`;
        return `<c r="${ref}" t="inlineStr"${style}><is><t xml:space="preserve">${escapeXml(v)}</t></is></c>`;
      }).join("");
      return `<row r="${r + 1}">${cells}</row>`;
    }).join("");
    return `<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${contents}</sheetData></worksheet>`;
  }
  function makeXlsx(b = null) {
    let sheets;
    if (b === null) {
      const {rows, columns, headers, values} = tableData();
      const data = [headers, ...rows.map(values)], offset = $("tableScope").value === "merged" ? metadataHeaders.length : 1;
      const summaries = productRows();
      sheets = [
        {name: mode === "summary" ? "四点合并数据" : "流量压力合并数据", rows: data, get: (r, c) => data[r][c], changed: (r, c) => {
          if (!r || c < offset) return false;
          const row = rows[r - 1], column = columns[c - offset].column(row);
          return column >= 0 && own(patches, cellKey(row.b, row.s, row.r, column));
        }},
        {name: "产品汇总", rows: summaries, get: (r, c) => summaries[r][c], changed: () => false}
      ];
    } else sheets = books[b].sheets.map((sheet, s) => ({name: sheet.name, rows: sheet.rows,
      get: (r, c) => value(b, s, r, c), changed: (r, c) => own(patches, cellKey(b, s, r, c))}));
    const logs = logRows(b), names = sheets.map(s => s.name);
    let logName = "修改记录", suffix = 1;
    while (names.includes(logName)) logName = `修改记录_${suffix++}`;
    names.push(logName);
    const ns = "http://schemas.openxmlformats.org";
    const entries = [
      ["[Content_Types].xml", `<?xml version="1.0" encoding="UTF-8"?><Types xmlns="${ns}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>${names.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("")}</Types>`],
      ["_rels/.rels", `<?xml version="1.0"?><Relationships xmlns="${ns}/package/2006/relationships"><Relationship Id="rId1" Type="${ns}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`],
      ["xl/workbook.xml", `<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="${ns}/spreadsheetml/2006/main" xmlns:r="${ns}/officeDocument/2006/relationships"><sheets>${names.map((name, i) => `<sheet name="${escapeXml(name)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("")}</sheets></workbook>`],
      ["xl/_rels/workbook.xml.rels", `<?xml version="1.0"?><Relationships xmlns="${ns}/package/2006/relationships">${names.map((_, i) => `<Relationship Id="rId${i + 1}" Type="${ns}/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("")}<Relationship Id="rId${names.length + 1}" Type="${ns}/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`],
      ["xl/styles.xml", `<?xml version="1.0"?><styleSheet xmlns="${ns}/spreadsheetml/2006/main"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFE6A6"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="0" fillId="2" borderId="0" xfId="0" applyFill="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`]
    ];
    sheets.forEach((sheet, s) => entries.push([`xl/worksheets/sheet${s + 1}.xml`, sheetXml(sheet.rows, sheet.get, sheet.changed)]));
    entries.push([`xl/worksheets/sheet${names.length}.xml`, sheetXml(logs, (r, c) => logs[r][c], () => false)]);
    return zip(entries);
  }
  function exportCsv() {
    const safeCsv = v => {
      let str = text(v);
      if (typeof v === "string" && /^[\s]*[=+\-@\t\r]/.test(str)) str = "'" + str;
      return `"${str.replace(/"/g, '""')}"`;
    };
    const data = tableData(), rows = [data.headers, ...data.rows.map(data.values)];
    download(new Blob(["\ufeff", rows.map(row => row.map(safeCsv).join(",")).join("\r\n")], {type: "text/csv;charset=utf-8"}), `${mode === "summary" ? "四点测量" : "流量压力"}_当前数据.csv`);
    message("已导出当前条件下的全部行（不受分页限制）。CSV 中公式样式的文本已加安全前缀；原始文本可通过 Excel 导出完整保留。");
  }
  await restoreWorkspace();
  $("storageStatus").textContent = "数据及修订尝试保存在本浏览器；更换浏览器或清理存储可能丢失。重要数据请保存完整离线 HTML。";
  rebuildModel();
  $("bookCount").textContent = books.length;
  $("summaryCount").textContent = records.filter(r => r.kind === "summary").length;
  $("pqCount").textContent = records.filter(r => r.kind === "pq").length;
  const bookOptions = books.map((b, i) => [String(i), b.name]);
  setOptions($("tableBook"), bookOptions, "0"); setOptions($("exportBook"), bookOptions, "0"); setTableBook(0);
  initFileFilter();
  $("summaryTab").onclick = () => switchMode("summary");
  $("pqTab").onclick = () => switchMode("pq");
  ["fileFilter", "productFilter", "resultFilter", "modifiedFilter"].forEach(id => $(id).addEventListener("change", applyFilters));
  $("search").addEventListener("input", () => applyFilters(true));
  $("pinSearch").onclick = () => {
    searchMatches.forEach(rec => { pinned.add(rec.id); selected.add(rec.id); });
    applyFilters();
    message(`已固定本次搜索命中的全部 ${searchMatches.length} 条记录，后续搜索可继续叠加曲线。固定仅本页有效，刷新后取消。`);
  };
  $("clearPinned").onclick = () => { pinned.clear(); applyFilters(true); };
  $("clearFilters").onclick = () => {
    $("fileFilter").value = ""; $("productFilter").value = ""; $("search").value = ""; $("resultFilter").value = ""; $("modifiedFilter").checked = false;
    relationIds = null; relationSources = []; updateRelationInfo(); applyFilters();
  };
  $("showRelated").onclick = () => {
    relationSources = chosen().filter(rec => rec.related.length).map(rec => rec.id);
    relationIds = new Set(chosen().flatMap(rec => rec.related));
    if (!relationIds.size) { relationIds = null; relationSources = []; message("所选记录没有匹配的关联测试。工位文件请核对唯一码；旧格式请核对二维码后四位。", true); return; }
    $("productFilter").value = ""; $("search").value = ""; $("resultFilter").value = ""; $("modifiedFilter").checked = false;
    switchMode(mode === "summary" ? "pq" : "summary", true);
    selected = new Set(visibleRecords.map(rec => rec.id));
    updateRelationInfo(); renderParts(); syncTableToSelection(); draw(); renderTable();
  };
  $("clearRelation").onclick = () => { relationIds = null; relationSources = []; updateRelationInfo(); applyFilters(); };
  $("currents").onchange = draw;
  $("selectAll").onclick = () => { selected = new Set(visibleRecords.map(rec => rec.id)); renderParts(); syncTableToSelection(); draw(); renderTable(); };
  $("selectNone").onclick = () => { selected.clear(); renderParts(); draw(); renderTable(); };
  $("toggleAll").onchange = () => { if ($("toggleAll").checked) $("selectAll").click(); else $("selectNone").click(); };
  $("tableBook").onchange = () => { setTableBook(Number($("tableBook").value)); renderTable(); };
  $("tableSheet").onchange = () => { page = 1; renderTable(); };
  ["tableScope", "selectedRows", "changedRows", "pageSize"].forEach(id => $(id).onchange = () => { page = 1; renderTable(); });
  $("prevPage").onclick = () => { page--; renderTable(); };
  $("nextPage").onclick = () => { page++; renderTable(); };
  $("jumpPage").onclick = () => {
    const target = Number($("pageJump").value), max = Number($("pageJump").max);
    if (!Number.isInteger(target) || target < 1 || target > max) { message(`请输入 1 到 ${max} 之间的整数页码。`, true); return; }
    page = target; renderTable();
  };
  $("restoreCell").onclick = () => {
    const entry = history.pop();
    if (!entry) return;
    if (entry.previous) patches[entry.key] = entry.previous; else delete patches[entry.key];
    persist(); refresh(false); message("已还原最后一次编辑。");
  };
  $("resetAll").onclick = () => {
    if (!confirm("确定清除全部修订并恢复原始 Excel 数据？请先导出重要修改。")) return;
    patches = Object.create(null); history = []; persist(); refresh(); message("已恢复全部原始数据。");
  };
  $("exportXlsx").onclick = () => {
    try {
      const b = Number($("exportBook").value);
      download(makeXlsx(b), books[b].name.split(/[\\/]/).pop().replace(/\.xlsx$/i, "_修改后.xlsx"));
      message("Excel 已生成，包含全部工作表、修订标记及修改记录。请在浏览器下载列表中查看。");
    } catch (error) { report(error); }
  };
  $("exportMerged").onclick = () => {
    if ($("tableScope").value !== "merged") {
      message("请先将数据范围切换为“当前类别合并数据”，再导出合并 Excel。", true); return;
    }
    try {
      download(makeXlsx(), `${mode === "summary" ? "四点测量" : "流量压力"}_合并数据.xlsx`);
      message("已导出当前条件下的合并数据，包含产品汇总、修改标记及修改记录。");
    } catch (error) { report(error); }
  };
  $("exportCsv").onclick = exportCsv;
  $("exportJson").onclick = () => download(new Blob([JSON.stringify({fingerprint: dataset.fingerprint, patches}, null, 2)], {type: "application/json"}), "曲线数据_修改备份.json");
  $("importJson").onclick = () => $("backupFile").click();
  $("backupFile").onchange = async () => {
    const file = $("backupFile").files[0];
    if (!file) return;
    try {
      const restored = validatePatches(JSON.parse(await file.text()));
      if (!confirm("恢复备份将替换当前全部修订，是否继续？")) return;
      patches = restored; history = []; persist(); refresh(); message("已恢复修改备份，图表与数据已更新。");
    } catch (error) { report(error); }
    finally { $("backupFile").value = ""; }
  };
  $("uploadFiles").onclick = () => $("excelFiles").click();
  $("uploadFolder").onclick = () => $("excelFolder").click();
  $("excelFiles").onchange = () => importFiles($("excelFiles").files);
  $("excelFolder").onchange = () => importFiles($("excelFolder").files);
  $("clearData").onclick = async () => {
    if (importing || !confirm("确定清空本模块全部工作簿及修改？磁盘文件不会删除。清空后可重新上传；重要数据请先保存完整离线 HTML。")) return;
    setImporting(true);
    try {
      books.splice(0); patches = Object.create(null); history = []; selected.clear(); pinned.clear();
      await updateFingerprint(); resetDataControls(); renderImportDetails(); persist();
      const saved = await saving;
      message("已清空本模块全部数据，可重新上传文件或文件夹。" + (!saved ? " 清空状态未能保存到浏览器，刷新后可能恢复旧数据。" : ""), !saved);
    } catch (error) { report(error); }
    finally { setImporting(false); }
  };
  $("saveWorkspace").onclick = () => {
    const doc = document.documentElement.cloneNode(true);
    doc.querySelector("#embeddedData").textContent = JSON.stringify({fingerprint: dataset.fingerprint, books, workspaceScope, initialPatches: patches}).replace(/</g, "\\u003c");
    // Runtime-generated Plotly DOM is rebuilt on opening the saved document.
    for (const id of ["parts", "chartPanels", "rawTable", "productSummary", "changesTable", "importDetailsBody"]) doc.querySelector(`#${id}`).replaceChildren();
    doc.querySelector("#mainProgramLink").hidden = true;
    download(new Blob(["<!doctype html>\n", doc.outerHTML], {type: "text/html;charset=utf-8"}), "PQ流量数据分析_完整备份.html");
    message("已生成完整离线 HTML，包含当前全部数据及修改，可独立打开。");
  };
  window.addEventListener("beforeunload", event => {
    if (importing || Object.keys(patches).length) { event.preventDefault(); event.returnValue = ""; }
  });
  applyFilters();
  resetDataControls();
  setImporting(false);
  const notices = renderImportDetails();
  if (notices.length && !$("message").classList.contains("error")) {
    message(`已载入 ${books.length} 个文件、${records.filter(rec => rec.kind === "pq").length} 条 PQ 测量。源表说明已合并，可展开“导入详情”查看。`, false, notices.some(group => group.type === "warning"));
  }
})().catch(error => {
  console.error(error);
  const message = document.getElementById("message");
  message.textContent = `PQ 模块初始化失败：${error.message}`;
  message.className = "notice error"; message.hidden = false;
});
