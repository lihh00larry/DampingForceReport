"use strict";
(() => {
  const M = ProductionModel, $ = id => document.getElementById(id);
  const template = "<!doctype html>\n" + document.documentElement.outerHTML;
  const seed = JSON.parse($("productionData").textContent);
  seed.speedSettings ??= {};
  seed.speedHistory ??= [];
  const storageKey = `production-damping-v1:${location.pathname}:${seed.scope}`;
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
  const statusText = {OK: "OK 合格", NG: "NG 不合格", INVALID: "数据不完整"};
  const badge = s => `<span class="${s.toLowerCase()}">${statusText[s]}</span>`;
  const colName = c => { let s = ""; for (c++; c; c = Math.floor((c - 1) / 26)) s = String.fromCharCode(65 + (c - 1) % 26) + s; return s; };
  let state = seed, records = [], selected = new Set(), focus = "", products = new Map();
  let selectionGroups = [], tablePage = 0;
  const pageSize = 30;
  const frozenColumnsObserver = new ResizeObserver(updateFrozenColumns);
  function updateFrozenColumns() {
    const headers = $("wideTable").querySelectorAll("thead th");
    if (headers.length < 3) return;
    $("wideTable").style.setProperty("--frozen-product-width", `${headers[0].getBoundingClientRect().width}px`);
    $("wideTable").style.setProperty("--frozen-current-left", `${headers[0].getBoundingClientRect().width + headers[1].getBoundingClientRect().width}px`);
  }
  function message(text) { $("message").textContent = text; $("message").hidden = !text; }
  window.LocalFileDecrypt?.onStatus(text => message(text));
  function persist() {
    try { localStorage.setItem(storageKey, JSON.stringify(state)); }
    catch (error) { message(`浏览器保存失败：${error.message}。当前修改仍在页面中，请立即保存完整离线 HTML。`); }
  }
  const key = (rec, c) => `${rec.id}:${c}`;
  const initial = (rec, c) => M.base(rec.row, rec.schema, c);
  const get = (rec, c) => Object.hasOwn(state.edits, key(rec, c)) ? state.edits[key(rec, c)] : initial(rec, c);
  const changed = (rec, c) => Object.hasOwn(state.edits, key(rec, c));
  const speed = (rec, p) => M.matchedSpeed(state.speedSettings, productInfo(rec).partNumber, p);
  const speedLabel = (rec, p) => { const s = speed(rec, p); return `${s.value} m/s（${s.configured ? "手动设置" : "暂用原表"}）`; };
  const recChanged = rec => rec.schema.headers.some((_, c) => changed(rec, c)) || rec.schema.points.some(p => speed(rec, p).configured);
  const pointChanged = (rec, p) => [p.valueColumn, p.lowerColumn, p.upperColumn, p.currentColumn].some(c => changed(rec, c)) || speed(rec, p).configured;
  const productKey = rec => M.blank(get(rec, rec.schema.barcode)) ? `missing:${rec.id}` : `barcode:${String(get(rec, rec.schema.barcode)).trim()}`;
  const label = rec => String(get(rec, rec.schema.barcode) ?? "").trim() || `条码缺失 · ${rec.book.name} / ${rec.sheet.name} 行${rec.r + 1}`;
  const productInfo = rec => M.classifyBarcode(get(rec, rec.schema.barcode));
  const familyRank = family => ["EQ", "AQ", "其他", "条码缺失"].indexOf(family);
  const compareProducts = (a, b) => familyRank(productInfo(a).family) - familyRank(productInfo(b).family) ||
    productInfo(a).partNumber.localeCompare(productInfo(b).partNumber) || label(a).localeCompare(label(b)) || a.id.localeCompare(b.id);
  function index() {
    records = [];
    const warnings = [];
    state.books.forEach((book, b) => book.sheets.forEach((sheet, s) => {
      const schema = M.describe(sheet.rows);
      if (schema.kind !== "production") {
        warnings.push(`${book.name} / ${sheet.name}：非产线表，保留原始数据于完整 HTML，不参与判定`);
        return;
      }
      new Set([...schema.warnings, ...(sheet.warnings || [])]).forEach(w => warnings.push(`${book.name} / ${sheet.name}：${w}`));
      sheet.rows.forEach((row, r) => {
        if (!r || row.every(M.blank)) return;
        const rec = {id: `${b}:${s}:${r}`, b, s, r, book, sheet, row, schema};
        records.push(rec);
        if (M.blank(get(rec, schema.barcode))) warnings.push(`${book.name} / ${sheet.name} 行${r + 1}：产品条码缺失，已单列`);
      });
    }));
    $("warnings").textContent = warnings.join("\n") || "未发现表头异常。";
    if (!records.some(r => r.id === focus)) focus = records[0]?.id || "";
  }
  function recalculate() {
    products = new Map();
    records.forEach(rec => {
      rec.result = M.evaluate(rec.schema, c => get(rec, c));
      const id = productKey(rec);
      if (!products.has(id)) products.set(id, []);
      products.get(id).push(rec);
    });
    products.forEach(items => {
      const statuses = items.map(rec => rec.result.status);
      if (M.blank(get(items[0], items[0].schema.barcode))) statuses.push("INVALID");
      const status = M.combine(statuses);
      items.forEach(rec => { rec.status = status; });
    });
  }
  function filtered() {
    const query = $("search").value.trim().toLowerCase(), verdict = $("verdict").value;
    return records.filter(rec => (!query || `${label(rec)} ${rec.book.name}`.toLowerCase().includes(query)) &&
      (!verdict || rec.status === verdict) && (!$("modified").checked || recChanged(rec)) &&
      (!$("familyFilter").value || productInfo(rec).family === $("familyFilter").value) &&
      (!$("partFilter").value || productInfo(rec).partNumber === $("partFilter").value)).sort(compareProducts);
  }
  function renderProductFilters() {
    const family = $("familyFilter").value, part = $("partFilter").value;
    const families = [...new Set(records.map(rec => productInfo(rec).family))].sort((a, b) => familyRank(a) - familyRank(b));
    $("familyFilter").innerHTML = '<option value="">全部系列</option>' + families.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    $("familyFilter").value = families.includes(family) ? family : "";
    const parts = [...new Set(records.filter(rec => !$("familyFilter").value || productInfo(rec).family === $("familyFilter").value)
      .map(rec => productInfo(rec).partNumber))].sort();
    $("partFilter").innerHTML = '<option value="">全部零件号</option>' + parts.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    $("partFilter").value = parts.includes(part) ? part : "";
  }
  function renderSpeedSettings() {
    const part = $("speedPart").value, group = $("speedGroup").value;
    const parts = [...new Set(records.filter(rec => !M.blank(get(rec, rec.schema.barcode))).map(rec => productInfo(rec).partNumber))].sort();
    $("speedPart").innerHTML = parts.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    $("speedPart").value = parts.includes(part) ? part : parts[0] || "";
    const points = records.filter(rec => productInfo(rec).partNumber === $("speedPart").value).flatMap(rec => rec.schema.points);
    const groups = [...new Set(points.map(p => p.group))].sort((a, b) => a.localeCompare(b, undefined, {numeric: true}));
    $("speedGroup").innerHTML = groups.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    $("speedGroup").value = groups.includes(group) ? group : groups[0] || "";
    const items = points.filter(p => p.group === $("speedGroup").value);
    const steps = [...new Set(items.map(p => M.stepId(p.step)))].sort((a, b) => M.compareSteps({step: a}, {step: b}));
    $("speedSettings").innerHTML = "<thead><tr><th>档位</th><th>原表速度参考（不作为合并依据）</th><th>手动匹配速度 (m/s) · 复原/压缩共用</th></tr></thead><tbody>" +
      steps.map(step => {
        const key = M.speedKey($("speedPart").value, $("speedGroup").value, step);
        const original = [...new Set(items.filter(p => M.stepId(p.step) === step).map(p => `${p.direction} ${p.speed}`))].join("；");
        return `<tr><td>第${step}速</td><td>${esc(original)}</td><td class="${Object.hasOwn(state.speedSettings, key) ? "changed" : ""}"><input data-speed-step="${esc(step)}" aria-label="第${esc(step)}速匹配速度" inputmode="decimal" placeholder="留空暂用原表" value="${esc(state.speedSettings[key] ?? "")}"></td></tr>`;
      }).join("") + "</tbody>";
    $("speedStatus").textContent = `已设置 ${Object.keys(state.speedSettings).length} 个“零件号 / Group / 档位”速度；共 ${state.speedHistory.length} 次操作。设置随完整离线 HTML 一起保存。`;
    $("undoSpeed").disabled = !state.speedHistory.some(h => (h.type === "set" || h.type === "import") && !h.undone);
    $("speedHistory").innerHTML = "<thead><tr><th>时间</th><th>零件号 / Group / 档位</th><th>修改前 → 后 (m/s)</th><th>操作</th></tr></thead><tbody>" +
      [...state.speedHistory].reverse().flatMap(h => (h.changes || [h]).map(change =>
        `<tr><td>${esc(h.time)}</td><td>${esc(change.part)} / ${esc(change.group)} / 第${esc(change.step)}速</td><td>${esc(change.before ?? "原表")} → ${esc(change.after ?? "原表")}</td><td>${h.type === "undo" ? "撤销" : h.type === "import" ? `配置导入 ${esc(h.file)}` : "设置"}${h.undone && h.type !== "undo" ? "（已撤销）" : ""}</td></tr>`)).join("") + "</tbody>";
  }
  function stats() {
    const counts = {OK: 0, NG: 0, INVALID: 0};
    products.forEach(items => counts[items[0].status]++);
    $("stats").innerHTML = [[state.books.length, "源文件"], [records.length, "测试记录"],
      [products.size, "零件（含无条码单列）"], [counts.OK, "整件合格"], [counts.NG, "整件不合格"],
      [counts.INVALID, "数据不完整"]].map(([n, t]) => `<div class="stat"><b>${n}</b>${t}</div>`).join("");
  }
  function renderParts() {
    const visible = filtered();
    selectionGroups = [];
    const partHTML = rec => `<div class="part"><label><input type="checkbox" data-select="${rec.id}" ${selected.has(rec.id) ? "checked" : ""}> ${esc(label(rec))}</label>
      <small>${esc(rec.book.name)} / ${esc(rec.sheet.name)} / 行 ${rec.r + 1}${recChanged(rec) ? " · 已修改" : ""}</small>
      ${badge(rec.status)} <button data-focus="${rec.id}">查看 / 编辑</button></div>`;
    const groupHTML = (name, items, content) => {
      const i = selectionGroups.push(items) - 1, count = items.filter(rec => selected.has(rec.id)).length;
      return `<section class="selection-group"><div class="group-heading"><label><input type="checkbox" data-selection-group="${i}" ${count === items.length ? "checked" : ""}>${esc(name)}</label>
        <small> 已选 ${count} / ${items.length}</small><div class="tools"><button data-group-all="${i}">全选</button><button data-group-none="${i}">取消全选</button></div></div>${content}</section>`;
    };
    $("parts").innerHTML = [...new Set(visible.map(rec => productInfo(rec).family))].map(family => {
      const items = visible.filter(rec => productInfo(rec).family === family);
      const content = [...new Set(items.map(rec => productInfo(rec).partNumber))].map(part => {
        const subset = items.filter(rec => productInfo(rec).partNumber === part);
        return groupHTML(part, subset, subset.map(partHTML).join(""));
      }).join("");
      return groupHTML(family === "EQ" || family === "AQ" ? `${family} 系列` : family, items, content);
    }).join("") || '<p class="hint">暂无匹配记录，请导入 Excel 或调整筛选。</p>';
    $("parts").querySelectorAll("[data-selection-group]").forEach(el => {
      const items = selectionGroups[Number(el.dataset.selectionGroup)], count = items.filter(rec => selected.has(rec.id)).length;
      el.indeterminate = count > 0 && count < items.length;
    });
    const count = visible.filter(rec => selected.has(rec.id)).length;
    $("allSelected").checked = visible.length > 0 && count === visible.length;
    $("allSelected").indeterminate = count > 0 && count < visible.length;
    $("allSelected").disabled = !visible.length;
    $("record").innerHTML = records.map(rec => `<option value="${rec.id}">${esc(label(rec))} · ${esc(rec.book.name)} 行${rec.r + 1}</option>`).join("");
    $("record").value = focus;
    const current = $("current").value;
    const currents = [...new Set(records.flatMap(r => r.result.points.map(p => p.current)).filter(v => v !== null))].sort((a, b) => a - b);
    $("current").innerHTML = '<option value="">全部电流</option>' + currents.map(v => `<option value="${v}">${v} A</option>`).join("");
    $("current").value = currents.some(v => String(v) === current) ? current : "";
  }
  function inputCell(rec, c) {
    const sourceCol = rec.schema.transforms.get(c) ?? c;
    const title = `源 ${colName(sourceCol)}${rec.r + 1}: ${rec.row[sourceCol] ?? "空"}；标准化初值: ${initial(rec, c) ?? "空"}${changed(rec, c) ? "；已人工修改" : ""}`;
    return `<td class="${changed(rec, c) ? "changed" : ""}" title="${esc(title)}"><input aria-label="${esc(rec.schema.headers[c])}" data-record="${rec.id}" data-cell="${c}" value="${esc(get(rec, c))}"></td>`;
  }
  function wideData() {
    const rows = [];
    for (const rec of filtered()) {
      if ($("tableSelected").checked && !selected.has(rec.id)) continue;
      for (const group of rec.schema.groups.keys()) {
        const points = rec.result.points.filter(p => p.group === group);
        if (!points.length || ($("current").value !== "" && String(points[0].current) !== $("current").value)) continue;
        rows.push({rec, group, current: points[0].current, currentColumn: points[0].currentColumn, points,
          values: new Map(points.map(p => [M.pointKey(p), p]))});
      }
      if (!rec.result.points.length && $("current").value === "") {
        rows.push({rec, group: "未启用测试组", current: null, currentColumn: null, points: [], values: new Map()});
      }
    }
    rows.sort((a, b) => compareProducts(a.rec, b.rec) ||
      (a.current ?? Infinity) - (b.current ?? Infinity) || a.group.localeCompare(b.group));
    return {rows, columns: M.forceColumns(rows.flatMap(row => row.points))};
  }
  const forceHeading = c => `${c.direction} 第${c.step}速`;
  function columnSpeed(rows, column) {
    const values = new Set();
    rows.forEach(row => { const p = row.values.get(column.key); if (p) values.add(speedLabel(row.rec, p)); });
    return [...values].join(" / ");
  }
  function renderWideTable() {
    const {rows, columns} = wideData();
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    tablePage = Math.min(tablePage, pages - 1);
    $("wideTable").innerHTML = `<thead><tr><th>产品</th><th>整件判定</th><th>电流 (A)</th>${columns.map(c => `<th class="${c.direction === "复原力" ? "force-rebound" : "force-compression"}">${esc(forceHeading(c))}<br><small style="display:block;max-width:240px;white-space:normal">匹配速度：${esc(columnSpeed(rows, c))}</small>阻尼力 (N)</th>`).join("")}<th>来源 / 电流组</th><th>操作</th></tr></thead><tbody>` +
      rows.slice(tablePage * pageSize, (tablePage + 1) * pageSize).map(row => {
        const {rec} = row;
        return `<tr data-wide-record="${rec.id}" data-wide-group="${row.group}"><td class="product-cell"><b>${esc(productInfo(rec).partNumber)}</b><small>${esc(label(rec))}</small></td>
          <td>${badge(rec.status)}</td>${row.currentColumn === null ? "<td>—</td>" : inputCell(rec, row.currentColumn)}${columns.map(c => {
            const p = row.values.get(c.key);
            return p ? inputCell(rec, p.valueColumn).replace("<td ", `<td data-status="${p.status}" `)
              .replace("</td>", `<small style="display:block" class="${speed(rec, p).configured ? "changed" : "hint"}">${esc(speedLabel(rec, p))}</small></td>`) : '<td title="该组没有此速度档位">—</td>';
          }).join("")}<td>${esc(rec.book.name)} / ${esc(rec.sheet.name)} 行${rec.r + 1} / ${row.group}</td><td><button data-focus="${rec.id}">上下限 / 详情</button></td></tr>`;
      }).join("") + "</tbody>";
    frozenColumnsObserver.disconnect();
    $("wideTable").querySelectorAll("thead th:nth-child(-n+3)").forEach(header => frozenColumnsObserver.observe(header));
    updateFrozenColumns();
    $("tablePage").textContent = `第 ${tablePage + 1} / ${pages} 页 · 共 ${rows.length} 行（每页 ${pageSize} 行）`;
    $("prevTable").disabled = tablePage === 0;
    $("nextTable").disabled = tablePage + 1 === pages;
    $("exportTable").disabled = !rows.length;
  }
  function renderData() {
    const rec = records.find(r => r.id === focus);
    if (!rec) {
      ["points", "raw", "source", "recordInfo"].forEach(id => { $(id).innerHTML = ""; });
      return;
    }
    const issues = rec.result.points.filter(p => p.status !== "OK");
    $("recordInfo").innerHTML = `${esc(label(rec))} · ${esc(rec.book.name)} / ${esc(rec.sheet.name)} / Excel 行 ${rec.r + 1} · 整件 ${badge(rec.status)} · 本记录 ${badge(rec.result.status)}<br>
      启用 ${rec.result.points.length} 个力值点；超限 ${issues.filter(p => p.status === "NG").length} 点；缺失/无效 ${issues.filter(p => p.status === "INVALID").length} 点。`;
    $("points").innerHTML = "<thead><tr><th>组 / 档位</th><th>方向</th><th>速度 m/s</th><th>电流 A</th><th>阻尼力 N</th><th>下限 N</th><th>上限 N</th><th>当前判定 / 原因</th></tr></thead><tbody>" +
      [...rec.result.points].sort((a, b) => a.group.localeCompare(b.group, undefined, {numeric: true}) ||
        (a.direction === b.direction ? 0 : a.direction === "复原力" ? -1 : 1) || M.compareSteps(a, b))
        .map(p => `<tr><td>${p.group} 第${esc(p.step)}速</td><td>${p.direction}</td><td class="${speed(rec, p).configured ? "changed" : ""}" title="原速度 ${p.speed} m/s">${esc(speedLabel(rec, p))}</td>${inputCell(rec, p.currentColumn)}${inputCell(rec, p.valueColumn)}${inputCell(rec, p.lowerColumn)}${inputCell(rec, p.upperColumn)}<td>${badge(p.status)} ${esc(p.reason)}</td></tr>`).join("") + "</tbody>";
    $("raw").innerHTML = "<thead><tr><th>Excel 列</th><th>原始字段名</th><th>当前标准化值</th></tr></thead><tbody>" +
      rec.schema.headers.map((h, c) => `<tr><td>${colName(c)}</td><td>${esc(h)}</td>${/结果/.test(h) ? `<td>${esc(get(rec, c))}（源结果，只读）</td>` : inputCell(rec, c)}</tr>`).join("") + "</tbody>";
    $("source").innerHTML = "<thead><tr><th>Excel 单元格</th><th>源字段</th><th>源值（原文）</th></tr></thead><tbody>" +
      rec.schema.headers.map((h, c) => `<tr><td>${colName(c)}${rec.r + 1}</td><td>${esc(h)}</td><td>${esc(rec.row[c])}</td></tr>`).join("") + "</tbody>";
  }
  function draw() {
    const traces = [], palette = ["#0f7c6e", "#e57c23", "#4477aa", "#aa4499", "#669933", "#886633"];
    let colorIndex = 0;
    const visible = filtered().filter(rec => selected.has(rec.id));
    for (const rec of visible) {
      for (const [group] of rec.schema.groups) for (const direction of ["复原力", "压缩力"]) {
        const points = rec.result.points.filter(p => p.group === group && p.direction === direction &&
          ($("current").value === "" || String(p.current) === $("current").value)).sort(M.compareSteps);
        if (!points.length) continue;
        const color = palette[colorIndex++ % palette.length], name = `${label(rec)} · ${group} ${points[0].current ?? "缺失"}A · ${direction}`;
        const texts = points.map(p => `${esc(label(rec))}<br>${esc(rec.book.name)} / ${esc(rec.sheet.name)} 行${rec.r + 1}<br>${group} 第${esc(p.step)}速 · ${direction}<br>匹配速度 ${esc(speedLabel(rec, p))} · 原速度 ${p.speed} m/s<br>电流 ${p.current ?? "缺失"} A<br>下限 ${p.lower ?? "缺失"} / 上限 ${p.upper ?? "缺失"} N<br>${statusText[p.status]}${pointChanged(rec, p) ? " · 已修改" : ""}`);
        const x = points.map(p => speed(rec, p).value);
        const common = {x, name: esc(name), legendgroup: `${rec.id}:${group}:${direction}`, type: "scatter", connectgaps: false};
        traces.push({...common, y: points.map(p => p.value), mode: "lines+markers", line: {color},
          marker: {color: points.map(p => p.status === "NG" ? "#b42318" : pointChanged(rec, p) ? "#e57c23" : color),
            symbol: points.map(p => p.status === "NG" ? "x" : pointChanged(rec, p) ? "diamond" : "circle"), size: 9},
          text: texts, hovertemplate: "%{text}<br>速度 %{x} m/s<br>阻尼力 %{y} N<extra></extra>"});
        if ($("limits").checked) for (const field of ["lower", "upper"]) traces.push({...common,
          y: points.map(p => p[field]), name: esc(`${name} ${field === "lower" ? "下限" : "上限"}`), showlegend: false,
          mode: "lines", line: {color, dash: "dot", width: 1}, opacity: .55,
          hovertemplate: `${field === "lower" ? "下限" : "上限"} %{y} N · %{x} m/s<extra></extra>`});
        if ($("original").checked && recChanged(rec)) traces.push({...common, y: points.map(p => M.number(initial(rec, p.valueColumn))),
          name: esc(`${name} 修订前`), showlegend: false, mode: "lines", line: {color, dash: "dash", width: 1},
          hovertemplate: "修订前 %{y} N · %{x} m/s<extra></extra>"});
      }
    }
    Plotly.react($("chart"), traces, {paper_bgcolor: "#fffdf8", plot_bgcolor: "#fffdf8", font: {family: "Microsoft YaHei, sans-serif", color: "#26221d"},
      margin: {l: 70, r: 20, t: 30, b: 65}, xaxis: {title: {text: "速度 (m/s)"}, zeroline: true, automargin: true},
      yaxis: {title: {text: "阻尼力 (N) · 复原正 / 压缩负"}, zeroline: true, zerolinecolor: "#6b6360", automargin: true},
      showlegend: false, hovermode: "closest", uirevision: `production:${JSON.stringify(state.speedSettings)}`,
      annotations: traces.length ? [] : [{text: "请选择记录或导入产线 Excel", x: .5, y: .5, xref: "paper", yref: "paper", showarrow: false}]},
    {responsive: true, displaylogo: false, scrollZoom: true}).catch(error => message(`绘图失败：${error.message}`));
  }
  function renderHistory() {
    $("editCount").textContent = `· 当前 ${Object.keys(state.edits).length} 个修订单元格 / ${state.history.length} 次操作`;
    $("undo").disabled = !state.history.some(h => h.type === "edit" && !h.undone);
    $("changes").innerHTML = "<thead><tr><th>时间 / 操作</th><th>源文件 / 表 / 条码</th><th>单元格 / 字段</th><th>源值 / 标准化初值</th><th>修改前 → 后</th></tr></thead><tbody>" +
      [...state.history].reverse().map(h => `<tr><td>${esc(h.time)}<br>${h.type === "undo" ? "撤销" : h.undone ? "修改（已撤销）" : "修改"}</td><td>${esc(h.source)}<br>${esc(h.barcode)}</td><td>${esc(h.cell)} / ${esc(h.header)}</td><td>${esc(h.original)} / ${esc(h.base)}</td><td>${esc(h.before)} → ${esc(h.after)}</td></tr>`).join("") + "</tbody>";
  }
  function render() { recalculate(); stats(); renderProductFilters(); renderSpeedSettings(); renderParts(); renderWideTable(); renderData(); renderHistory(); draw(); }
  function edit(event) {
    const el = event.target;
    if (!el.matches("[data-cell]")) return;
    const rec = records.find(r => r.id === el.dataset.record), c = Number(el.dataset.cell);
    let next = el.value.trim() === "" ? null : el.value;
    if (rec.schema.numeric.has(c) && next !== null) {
      if (M.number(next) === null) { message("请输入有限数值，或留空标记为数据缺失。"); el.value = get(rec, c) ?? ""; return; }
      next = M.number(next);
      if (rec.schema.transforms.has(c)) next = -Math.abs(next);
    }
    const before = get(rec, c);
    if (before === next || (!M.blank(before) && !M.blank(next) && String(before) === String(next))) return;
    const id = key(rec, c), base = initial(rec, c);
    if (next === base || (!M.blank(next) && !M.blank(base) && String(next) === String(base))) delete state.edits[id];
    else state.edits[id] = next;
    state.history.push({type: "edit", key: id, time: new Date().toISOString(), source: `${rec.book.name} / ${rec.sheet.name}`,
      barcode: label(rec), cell: `${colName(c)}${rec.r + 1}`, header: rec.schema.headers[c],
      original: rec.row[rec.schema.transforms.get(c) ?? c] ?? null, base, before, after: next});
    message(""); index(); render(); persist();
  }
  function download(content, name, type) {
    const url = URL.createObjectURL(new Blob([content], {type})), a = document.createElement("a");
    a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function downloadCSV(rows, name) {
    const csv = rows.map(row => row.map(v => {
      let text = String(v ?? "");
      if (typeof v === "string" && /^[=+@\-\t\r]/.test(text)) text = "'" + text;
      return `"${text.replace(/"/g, '""')}"`;
    }).join(",")).join("\r\n");
    download("\ufeff" + csv, name, "text/csv;charset=utf-8");
  }
  $("exportTable").onclick = () => {
    const {rows, columns} = wideData();
    const output = [["产品条码", "整件当前判定", "电流 (A)", ...columns.map(c => `${forceHeading(c)} 阻尼力 (N) · 匹配速度：${columnSpeed(rows, c)}`),
      "零件号", "产品系列", "源文件", "工作表", "Excel行", "电流组", "修改位置",
      ...columns.flatMap(c => [`${forceHeading(c)} 匹配速度 (m/s)`, `${forceHeading(c)} 速度来源`, `${forceHeading(c)} 原速度 (m/s)`])]];
    rows.forEach(row => {
      const {rec} = row;
      output.push([label(rec), statusText[rec.status], row.currentColumn === null ? null : get(rec, row.currentColumn),
        ...columns.map(c => { const p = row.values.get(c.key); return p ? get(rec, p.valueColumn) : null; }),
        productInfo(rec).partNumber, productInfo(rec).family, rec.book.name, rec.sheet.name,
        rec.r + 1, row.group, [...rec.schema.headers.flatMap((h, c) => changed(rec, c) ? [`${colName(c)}${rec.r + 1} ${h}`] : []),
          ...row.points.filter(p => speed(rec, p).configured).map(p => `${p.group} 第${M.stepId(p.step)}速匹配速度 ${speed(rec, p).value} m/s`)].join("；"),
        ...columns.flatMap(c => { const p = row.values.get(c.key); return p ? [speed(rec, p).value, speed(rec, p).configured ? "手动设置" : "暂用原表", p.speed] : [null, null, null]; })]);
    });
    downloadCSV(output, "产线阻尼力_产品电流速度表.csv");
  };
  function saveOfflineHtml() {
    const payload = JSON.stringify({...state, scope: `${Date.now()}-${Math.random().toString(36).slice(2)}`}).replace(/</g, "\\u003c").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
    const html = template.replace(/(<script id="productionData" type="application\/json">)[\s\S]*?(<\/script>)/, (_, a, b) => a + payload + b)
      .replace('id="mainProgramLink" class=', 'id="mainProgramLink" hidden class=');
    download(html, "产线阻尼力_完整修订版.html", "text/html;charset=utf-8");
    message("已生成完整离线 HTML，内含当前速度配置、原始数据及修改记录。请保存下载文件；移动到其他电脑后同样生效。");
  }
  $("save").onclick = saveOfflineHtml;
  $("saveSpeedHtml").onclick = saveOfflineHtml;
  $("exportSpeedConfig").onclick = () => {
    const entries = new Map();
    records.forEach(rec => {
      if (M.blank(get(rec, rec.schema.barcode))) return;
      const part = productInfo(rec).partNumber;
      rec.schema.points.forEach(p => {
        const key = M.speedKey(part, p.group, p.step);
        if (!entries.has(key)) entries.set(key, {key, part, group: p.group, step: M.stepId(p.step), originals: new Set()});
        entries.get(key).originals.add(`${p.direction} ${p.speed}`);
      });
    });
    Object.keys(state.speedSettings).forEach(key => {
      if (entries.has(key)) return;
      const [part, group, step] = JSON.parse(key);
      entries.set(key, {key, part, group, step, originals: new Set()});
    });
    const sorted = [...entries.values()].sort((a, b) => a.part.localeCompare(b.part) ||
      a.group.localeCompare(b.group, undefined, {numeric: true}) || M.compareSteps(a, b));
    if (!sorted.length) { message("没有可导出的速度配置，请先导入产线 Excel 或速度配置。"); return; }
    downloadCSV([ [...M.configHeaders, "原表速度参考（只读参考）"],
      ...sorted.map(item => [item.part, item.group, Number(item.step), state.speedSettings[item.key] ?? null, [...item.originals].join("；")]) ],
    "产线阻尼力_速度配置.csv");
    message(`已导出 ${sorted.length} 个档位的配置（含未设置档位）。请用 CSV UTF-8 保存编辑结果后导入。`);
  };
  $("importSpeedConfig").onclick = () => $("speedConfigFile").click();
  $("speedConfigFile").onchange = async () => {
    const file = $("speedConfigFile").files[0];
    if (!file) return;
    $("importSpeedConfig").disabled = true;
    try {
      if (!/\.csv$/i.test(file.name)) throw new Error("请选择 CSV UTF-8 配置文件");
      if (file.size > 5 * 1024 * 1024) throw new Error("配置文件超过 5MB，请拆分后导入");
      const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
      const entries = M.parseSpeedConfig(text);
      const changes = entries.flatMap(item => {
        const before = state.speedSettings[item.key] ?? null;
        return before === item.speed ? [] : [{...item, before, after: item.speed}];
      });
      if (!changes.length) { message(`配置校验通过，共 ${entries.length} 行，与当前配置一致，无需更新。`); return; }
      const reset = changes.filter(item => item.after === null).length;
      if (!confirm(`配置 ${file.name} 校验通过：${entries.length} 行，将更新 ${changes.length} 个档位（其中 ${reset} 个恢复原表）。未列出的档位保持不变。是否应用？`)) {
        message("已取消导入，速度配置未改变。"); return;
      }
      changes.forEach(item => {
        if (item.after === null) delete state.speedSettings[item.key];
        else state.speedSettings[item.key] = item.after;
      });
      state.speedHistory.push({type: "import", file: file.name, time: new Date().toISOString(), changes});
      render();
      message(`已导入 ${file.name}：更新 ${changes.length} 个档位，${reset} 个恢复原表；未列出的配置保留。可撤销整次导入。请固化保存离线 HTML 以便在其他电脑使用。`);
      persist();
    } catch (error) {
      message(`配置导入失败：${error.message}。请检查 CSV UTF-8 格式及各行内容；校验失败不会应用任何配置。`);
    } finally { $("importSpeedConfig").disabled = false; $("speedConfigFile").value = ""; }
  };
  $("csv").onclick = () => {
    const rows = [["源文件", "工作表", "Excel行", "产品条码", "整件当前判定", "字段", "标准化当前值", "源字段", "源原值", "标准化初值", "人工修改", "匹配速度 (m/s)", "速度来源"]];
    records.forEach(rec => rec.schema.headers.forEach((h, c) => {
      const sourceCol = rec.schema.transforms.get(c) ?? c;
      const p = rec.schema.points.find(p => p.value === c || p.lower === c || p.upper === c);
      rows.push([rec.book.name, rec.sheet.name, rec.r + 1, label(rec), statusText[rec.status], h, get(rec, c),
        rec.schema.headers[sourceCol], rec.row[sourceCol], initial(rec, c), changed(rec, c) ? "是" : "否",
        p ? speed(rec, p).value : null, p ? speed(rec, p).configured ? "手动设置" : "暂用原表" : null]);
    }));
    downloadCSV(rows, "产线阻尼力_全部标准化数据.csv");
  };
  $("undo").onclick = () => {
    const h = [...state.history].reverse().find(h => h.type === "edit" && !h.undone);
    if (!h) return;
    if (h.before === h.base || (!M.blank(h.before) && !M.blank(h.base) && String(h.before) === String(h.base))) delete state.edits[h.key];
    else state.edits[h.key] = h.before;
    h.undone = true;
    state.history.push({...h, type: "undo", time: new Date().toISOString(), before: h.after, after: h.before});
    index(); render(); persist();
  };
  $("clear").onclick = () => {
    if (!confirm("清空本模块全部文件与修订？原 Excel 和其他模块不受影响。请先保存完整离线 HTML。")) return;
    state = {...state, books: [], edits: {}, history: [], speedSettings: {}, speedHistory: []}; selected.clear(); focus = ""; index(); render(); persist();
  };
  $("upload").onclick = () => $("files").click();
  $("files").onchange = async () => {
    $("upload").disabled = true;
    const errors = []; let added = 0;
    try {
      for (const file of $("files").files) {
        if (file.name.startsWith("~$")) continue;
        try {
          if (!/\.xlsx$/i.test(file.name)) throw new Error("仅支持未加密 .xlsx 文件");
          const book = await OfflineExcel.read(file, {describeSheet: rows => {
            const schema = M.describe(rows);
            return {kind: schema.kind, warnings: schema.warnings || []};
          }, kinds: ["production"], errorMessage: "未找到产线阻尼力数据，请检查产品条码及 Group 速度表头"});
          state.books.push(book); added++;
        } catch (error) { errors.push(`${file.name}：${error.message}`); }
      }
      index();
      if (!selected.size && records.length) selected.add(records[0].id);
      render(); message(`已追加 ${added} 个文件。${errors.length ? "\n导入失败：\n" + errors.join("\n") : ""}`); persist();
    } finally { $("upload").disabled = false; $("files").value = ""; }
  };
  $("parts").onchange = event => {
    if (event.target.dataset.selectionGroup !== undefined) {
      selectRecords(selectionGroups[Number(event.target.dataset.selectionGroup)], event.target.checked);
      return;
    }
    const id = event.target.dataset.select;
    if (!id) return;
    if (event.target.checked) selected.add(id); else selected.delete(id);
    renderParts(); renderWideTable(); draw();
  };
  $("parts").onclick = event => {
    if (event.target.dataset.groupAll !== undefined || event.target.dataset.groupNone !== undefined) {
      const all = event.target.dataset.groupAll !== undefined;
      selectRecords(selectionGroups[Number(all ? event.target.dataset.groupAll : event.target.dataset.groupNone)], all);
      return;
    }
    const id = event.target.dataset.focus;
    if (!id) return;
    focus = id; $("record").value = id; renderData();
  };
  $("wideTable").onclick = event => {
    const id = event.target.dataset.focus;
    if (!id) return;
    focus = id; $("record").value = id; renderData(); $("record").scrollIntoView({block: "center"});
  };
  $("record").onchange = () => { focus = $("record").value; renderData(); };
  ["speedPart", "speedGroup"].forEach(id => $(id).onchange = renderSpeedSettings);
  $("speedSettings").onchange = event => {
    const el = event.target;
    if (!el.matches("[data-speed-step]")) return;
    const part = $("speedPart").value, group = $("speedGroup").value, step = el.dataset.speedStep;
    const key = M.speedKey(part, group, step), before = state.speedSettings[key] ?? null;
    const after = M.blank(el.value) ? null : M.number(el.value);
    if (!M.blank(el.value) && (after === null || after < 0)) {
      message("匹配速度必须是非负有限数值（m/s）；留空恢复原表速度。");
      el.value = before ?? ""; return;
    }
    if (before === after) return;
    if (after === null) delete state.speedSettings[key]; else state.speedSettings[key] = after;
    state.speedHistory.push({type: "set", time: new Date().toISOString(), part, group, step, key, before, after});
    message(""); render(); persist();
  };
  $("undoSpeed").onclick = () => {
    const h = [...state.speedHistory].reverse().find(h => (h.type === "set" || h.type === "import") && !h.undone);
    if (!h) return;
    const changes = h.changes || [h];
    changes.forEach(item => {
      if (item.before === null) delete state.speedSettings[item.key]; else state.speedSettings[item.key] = item.before;
    });
    h.undone = true;
    state.speedHistory.push({type: "undo", time: new Date().toISOString(),
      changes: changes.map(item => ({...item, before: item.after, after: item.before}))});
    render(); persist();
  };
  ["points", "raw", "wideTable"].forEach(id => $(id).onchange = edit);
  ["search", "verdict", "modified", "familyFilter", "partFilter"].forEach(id => $(id).addEventListener("input", () => {
    tablePage = 0; renderProductFilters(); renderParts(); renderWideTable(); draw();
  }));
  $("current").onchange = () => { tablePage = 0; renderWideTable(); draw(); };
  ["limits", "original"].forEach(id => $(id).onchange = draw);
  function selectRecords(items, checked) {
    items.forEach(rec => { if (checked) selected.add(rec.id); else selected.delete(rec.id); });
    renderParts(); renderWideTable(); draw();
  }
  $("selectAll").onclick = () => selectRecords(filtered(), true);
  $("selectNone").onclick = () => selectRecords(filtered(), false);
  $("allSelected").onchange = () => selectRecords(filtered(), $("allSelected").checked);
  $("tableSelected").onchange = () => { tablePage = 0; renderWideTable(); };
  $("prevTable").onclick = () => { tablePage--; renderWideTable(); };
  $("nextTable").onclick = () => { tablePage++; renderWideTable(); };
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved) {
      const parsed = JSON.parse(saved);
      if (!Array.isArray(parsed.books) || !parsed.edits || !Array.isArray(parsed.history)) throw new Error("保存数据结构无效");
      parsed.speedSettings ??= {};
      parsed.speedHistory ??= [];
      if (typeof parsed.speedSettings !== "object" || Array.isArray(parsed.speedSettings) || !Array.isArray(parsed.speedHistory) ||
          Object.values(parsed.speedSettings).some(v => M.number(v) === null || M.number(v) < 0)) throw new Error("保存的速度设置无效");
      state = parsed;
    }
    index();
  } catch (error) {
    message(`无法恢复浏览器数据：${error.message}。已改用 HTML 内嵌数据；原浏览器存储未覆盖。`);
    state = seed; index();
  }
  if (records.length) selected.add(records[0].id);
  render();
})();
