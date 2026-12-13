#!/usr/bin/env bash
# 契约静态断言 —— GOLD MES 工作台 UI 升级交付前自查
#
# 与 dom-snapshot.py 的分工：
#   check-contract.sh  → 字符串级存在性（快、粗、能进 CI 前置）
#   dom-snapshot.py    → 结构级指纹（标签/父级/容器归属，grep 抓不到的破坏）
# 两者都要跑。脚本只读，不修改任何文件。
#
# 用法（仓库根目录）：
#   bash ui-upgrade/tools/check-contract.sh            # 改动前基线：§6 显示 TODO
#   bash ui-upgrade/tools/check-contract.sh --after    # 交付前验收：§6 未完成即 FAIL
# 退出码 0 = 全部通过；非 0 = 有失败项，逐条看输出。

set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2

AFTER=0
[ "${1:-}" = "--after" ] && AFTER=1
if [ "${1:-}" = "--js" ] && [ -n "${2:-}" ]; then MES_JS="$2"; fi
if [ "${3:-}" = "--after" ] || [ "${1:-}" = "--after" ]; then AFTER=1; fi

MES_HTML="mes_workspace/templates/mes.html"
MES_JS="${MES_JS:-${MES_JS_OVERRIDE:-mes_workspace/static/workspace.js}}"   # 可用 --js 覆盖，用于夹具测试
INDEX_HTML="templates/index.html"
MODE_HTML="templates/select_mode.html"
MES_CSS="mes_workspace/static/workspace.css"
STYLES="static/styles.css"
TOKENS="ui-upgrade/tokens.css"

fail=0
pass=0
note() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; pass=$((pass+1)); }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; fail=$((fail+1)); }
todo() { if [ "$AFTER" = "1" ]; then bad "$1"; else printf '  \033[33mTODO\033[0m  %s\n' "$1"; fi; }
section() { printf '\n\033[1m%s\033[0m\n' "$1"; }

head "1. workspace.js 引用的每个 id 都必须存在于 mes.html"
# loadConfig() 运行时动态创建这 16 个 id，不在 HTML 里，必须白名单排除
DYNAMIC=""
for st in global force sql read clean transform dashboard check; do
  DYNAMIC="$DYNAMIC ${st}_rpc_url ${st}_card_url"
done
missing=0
while read -r id; do
  [ -z "$id" ] && continue
  skip=0
  for d in $DYNAMIC; do [ "$id" = "$d" ] && skip=1 && break; done
  [ "$skip" = "1" ] && continue
  if ! grep -q "id=\"$id\"" "$MES_HTML"; then
    bad "缺失 id: #$id（$MES_JS 引用，$MES_HTML 找不到）"
    missing=$((missing+1))
  fi
done < <(grep -o '\$("[a-zA-Z0-9_]*")' "$MES_JS" | sed 's/\$("//; s/")//' | sort -u)
[ "$missing" = "0" ] && note "$(grep -o '\$("[a-zA-Z0-9_]*")' "$MES_JS" | sort -u | wc -l | tr -d ' ') 个 \$() 引用的 id 全部存在（已排除 16 个动态生成的 Agent 字段）"

section "2. JS 依赖的 class 必须仍被使用（区分「HTML 必须有」与「JS 运行时生成」）"
# HTML 必须自己提供的（JS 只查询，不创建）
for cls in tab-panel admin-only plot table-scroll dashboard-grid; do
  n=$(grep -o 'class="[^"]*"' "$MES_HTML" 2>/dev/null | grep -cw "$cls" || true)
  if grep -q "$cls" "$MES_JS"; then
    if [ "${n:-0}" -gt 0 ]; then note ".$cls 在 HTML 中保留（$n 处）"
    else bad ".$cls 在 JS 中被查询，但 HTML 里已不存在"; fi
  fi
done
# JS 在运行时 createElement + className 生成的，HTML 里本来就没有
for cls in dashboard-block attachment-link agent-endpoint chat-message; do
  if grep -q "$cls" "$MES_JS"; then
    note ".$cls 由 JS 运行时生成（HTML 不该出现，n=${n:-0}）"
  fi
done
grep -q 'className = `dashboard-block \${block.type}`' "$MES_JS" \
  && note "dashboard-block 仍由 JS 按 block.type 拼装（样式需同时覆盖 .metric/.table/.bar/.line）" \
  || printf '  \033[33mINFO\033[0m  dashboard-block 的拼装写法变了，确认样式选择器仍匹配\n'

section "3. tab / stage 机制未变"
tp=$(grep -o 'class="[^"]*tab-panel[^"]*"' "$MES_HTML" | wc -l | tr -d ' ')
[ "$tp" = "4" ] && note ".tab-panel 恰好 4 个" || bad ".tab-panel 数量 = $tp（应为 4）"
for t in queryPanel pipelinePanel publishedPanel adminPanel; do
  grep -q "data-tab=\"$t\"" "$MES_HTML" && note "data-tab=$t 存在" || bad "data-tab=$t 丢失"
done
if grep -qE 'data-tab=["'"'"']forcePanel["'"'"']' "$MES_HTML"; then
  bad "#forcePanel 被加进了导航（点击会导致所有 panel 隐藏 → 白屏）"
else
  note "forcePanel 未被加入导航（正确）"
fi
n_stage=$(grep -o 'data-stage="[a-z]*"' "$MES_HTML" | sort -u | wc -l | tr -d ' ')
[ "$n_stage" = "5" ] && note "data-stage 5 个阶段齐全" || bad "data-stage 数量 = $n_stage（应为 5）"
grep -q 'el.hidden = el.id !== id' "$MES_JS" \
  && note "MES tab 显隐仍是 hidden 属性机制" || bad "MES tab 显隐机制被改动"
grep -q "style.display = 'none'" "$INDEX_HTML" \
  && note "主工具页 tab 仍是 style.display 机制（两套不可统一）" || bad "主工具页 tab 机制被改动"

section "4. 结构敏感元素"
grep -q 'id="publishedForceHost"' "$MES_HTML" \
  && note "#publishedForceHost 存在" || bad "#publishedForceHost 丢失 —— workspace.js:18 会抛错，整个工作台失效"
grep -q 'id="forcePanel"' "$MES_HTML" \
  && note "#forcePanel 存在" || bad "#forcePanel 丢失"
if grep -q 'id="forcePanel"[^>]*class="[^"]*tab-panel' "$MES_HTML" || grep -q 'class="[^"]*tab-panel[^"]*"[^>]*id="forcePanel"' "$MES_HTML"; then
  bad "#forcePanel 被加了 .tab-panel 类 —— 会永久不可见"
else
  note "#forcePanel 未带 .tab-panel（正确）"
fi
grep -q 'id="chatFiles" multiple' "$MES_HTML" && grep -q '<select id="chatFiles"' "$MES_HTML" \
  && note "#chatFiles 仍是 select[multiple]" || bad "#chatFiles 不再是 select[multiple]（.options 会报错）"
grep -q '<select id="chatReferences" multiple' "$MES_HTML" \
  && note "#chatReferences 仍是 select[multiple]" || bad "#chatReferences 不再是 select[multiple]"
grep -qE '<pre[^>]*id="stageHelp"' "$MES_HTML" \
  && note "#stageHelp 仍是 <pre>" || bad "#stageHelp 不再是 <pre>（JS 用 textContent 写入）"
grep -q 'id="notice"' "$MES_HTML" && note "#notice 存在" || bad "#notice 丢失（所有错误提示失效）"

section "5. 显隐机制没被 CSS 抢走"
if [ -f "$TOKENS" ] && grep -qE '\[hidden\]' "$TOKENS"; then
  note "tokens.css 保留了 [hidden] 保护"
elif grep -qE '\[hidden\]' "$MES_CSS" 2>/dev/null; then
  note "workspace.css 保留了 [hidden] 保护（但将被重写，需迁移到新 CSS）"
else
  bad "没有 [hidden]{display:none} 保护 —— 组件 display 规则会让 hidden 失效"
fi
# .admin-only / .tab-panel 的 display 检查统一由第 6 节的 CSS-3 承担（已剥注释，避免假阳性）

section "6. 本轮批准的改动是否到位（D-01 ~ D-05）+ CSS 接入"
# 这一节全部用 Python 做「形态判断」而不是「字符串存在判断」。
# 理由：D-05 的原 bug 是「语句存在但只在 .then 路径」，纯 grep 永远 PASS —— 那是橡皮图章。
run_patch_checks() {
python - "$MES_JS" "$INDEX_HTML" "$MES_HTML" "$STYLES" "$TOKENS" "$MES_CSS" <<'PYEOF'
import re, sys

js, index, mes, styles, tokens, mescss = sys.argv[1:7]

def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""

JS, INDEX, MES, STYLES, TOKENS, MESC = map(read, (js, index, mes, styles, tokens, mescss))
out = []
def emit(status, ident, msg):
    out.append((status, ident, msg))

def flat(text):
    return re.sub(r"\s+", " ", text)

def strip_css(text):
    """剥掉 /* ... */ 与 // 行注释：注释里常写着"不要这样写"，会被正则误判。"""
    text = re.sub(r"/\*[\s\S]*?\*/", " ", text)
    return re.sub(r"(?m)//.*$", " ", text)

def strip_js(text):
    text = re.sub(r"/\*[\s\S]*?\*/", " ", text)
    return re.sub(r"(?m)//[^\n]*$", " ", text)

# ── D-01 登录落点：必须落在 ready() 函数体内，且用户动作跳转恰好 3 处 ──────────
m_ready = re.search(r"async function ready\(\)\s*\{", JS)
ready_body = JS[m_ready.end():m_ready.end() + 1500] if m_ready else ""
n_pub = len(re.findall(r'tab\("publishedPanel"\)', JS))
if not m_ready:
    emit("FAIL", "D-01", "找不到 ready() 函数体（结构被改动，无法校验落点）")
else:
    has_query = bool(re.search(r'tab\("queryPanel"\)', ready_body))
    has_pub_in_ready = bool(re.search(r'tab\("publishedPanel"\)', ready_body))
    if has_query and n_pub == 3:
        emit("PASS", "D-01", "登录落点已改为 queryPanel；publishedPanel 剩 3 处（点卡片/应用建议/发布完成）")
    elif has_query and n_pub != 3:
        emit("FAIL", "D-01", f"落点已改但 publishedPanel 有 {n_pub} 处（应为 3），可能误改了 127/248/393")
    elif has_pub_in_ready:
        emit("TODO", "D-01", "登录落点仍是 publishedPanel（待改 workspace.js 的 ready() 尾部）")
    else:
        emit("FAIL", "D-01", "ready() 里既没有 queryPanel 也没有 publishedPanel 的 tab 调用（落点丢失）")

# ── D-02 改密确认：字段必须存在，且必须有「两个新密码」的比较表达式 ──────────
has_field = bool(re.search(r'id="newPassword2"', MES))
cmp_pat = re.compile(r"newPassword2[\s\S]{0,160}?(?:!==|!=|===|==)|(?:!==|!=)[\s\S]{0,160}?newPassword2")
has_cmp = bool(cmp_pat.search(JS))
guard = bool(re.search(r"newPassword2", JS)) and bool(re.search(r"throw new Error", JS))
if has_field and has_cmp:
    emit("PASS", "D-02", "确认密码字段 + 前端比较表达式都在")
elif has_field:
    emit("FAIL", "D-02", "只加了输入框、没有比较逻辑（用户仍可能打错密码被锁死）")
elif has_cmp:
    emit("FAIL", "D-02", "JS 里有比较但 HTML 没有 newPassword2 输入框（永远 undefined !== 值）")
else:
    emit("TODO", "D-02", "尚未实现（mes.html 加 newPassword2 + workspace.js 加比较）")

# ── D-03 清除全部：onsubmit 必须挂在 action 含 clear_all 的那个 form 上 ──────
forms = re.findall(r"<form[^>]*>", INDEX)
target = [f for f in forms if "clear_all" in f]
if not target:
    emit("FAIL", "D-03", "找不到 action 含 clear_all 的 form（表单结构被改动）")
elif any("onsubmit" in f for f in target):
    emit("PASS", "D-03", "clear_all 表单已挂 onsubmit 确认")
else:
    emit("TODO", "D-03", "clear_all 表单还没有 onsubmit 确认（注意：必须挂在 form 上，挂 button 上无效）")

# ── D-04 示功主操作文案 ─────────────────────────────────────────────────
a, b = "重新读取当前版本" in MES, "按以上筛选读取" in MES
if a and b:
    emit("PASS", "D-04", "两个按钮文案已切分（发布区 / 示功面板内）")
elif a or b:
    emit("FAIL", "D-04", f"只改了其中一个（发布区={a} 示功面板={b}），用户仍无法区分")
else:
    emit("TODO", "D-04", "文案未改")

# ── D-05 登录按钮死锁：解除动作必须在 catch 或 finally 路径 ────────────────
i = JS.find('api("/session")')
block = flat(strip_js(JS[i:])) if i >= 0 else ""
if not block:
    emit("FAIL", "D-05", '找不到 api("/session") 启动块（结构被改动）')
else:
    # 允许 .finally(() => { ... }) / .catch(e => { ... }) 这类带箭头函数的写法：
    # 关键字与代码块之间最多 60 个非花括号字符，再要求块内出现解除语句。
    in_finally = re.search(r"finally[^{]{0,60}\{[^{}]*?disabled\s*=\s*false", block)
    in_catch = re.search(r"catch\s*\([^{]{0,60}\)\s*\{[^{}]*?disabled\s*=\s*false", block)
    has_unlock = "disabled = false" in block
    if in_finally:
        emit("PASS", "D-05", "解除语句在 finally 块内（成功/失败都会执行）")
    elif in_catch:
        emit("PASS", "D-05", "解除语句在 catch 块内（失败路径也会解除）")
    elif has_unlock:
        emit("FAIL", "D-05", "解除语句只在 .then 路径 —— /session 失败时登录按钮仍永久灰死（原 bug 未修）")
    else:
        emit("FAIL", "D-05", "完全没有解除语句")

# ── CSS-1 tokens.css 是否真的被三个模板引用（部署≠接入）───────────────────
missing, misordered = [], []
for name, text in (("index.html", INDEX), ("select_mode.html", read("templates/select_mode.html")), ("mes.html", MES)):
    if "tokens.css" not in text:
        missing.append(name)
if "tokens.css" in MES and "workspace.css" in MES:
    if MES.index("workspace.css") > MES.index("tokens.css"):
        misordered.append("mes.html 中 workspace.css 在 tokens.css 之后加载（旧 ID 级规则会反压新方案）")
# 两种问题必须分别报：顺序错会静默反压，比"未引用"更危险，不能因为同时缺失就吞掉
if misordered:
    emit("FAIL", "CSS-1", "; ".join(misordered) + ("；另外未引用：" + str(missing) if missing else ""))
elif missing:
    emit("TODO", "CSS-1", f"tokens.css 未被引用：{missing}（文件已部署但页面没加载 = 全部样式不生效）")
else:
    emit("PASS", "CSS-1", "三个模板都已引用 tokens.css，且 mes.html 中它排在 workspace.css 之后")

# ── CSS-2 旧 workspace.css 是否仍持有会被反压的 ID 级规则 ──────────────────
hot = []
for pat, label in ((r"#notice\s*\{[^}]*position\s*:\s*sticky", "#notice{position:sticky}"),
                   (r"\.mes-layout\s+label\s*\{[^}]*display\s*:\s*block", ".mes-layout label{display:block}"),
                   (r"\.mes-workbench\s*\{[^}]*grid-template-columns", ".mes-workbench{grid-template-columns}"),
                   (r"@media\s*\(max-width\s*:\s*1100px\)", "@media(max-width:1100px) 旧断点")):
    if re.search(pat, flat(strip_css(MESC))):
        hot.append(label)
if hot:
    emit("FAIL", "CSS-2", "workspace.css 仍有会被反压的旧规则：" + "、".join(hot)
         + "（必须重写 workspace.css 或调整 link 顺序）")
else:
    emit("PASS", "CSS-2", "workspace.css 无旧的反压规则")

# ── CSS-3 .admin-only / .tab-panel 不得被 CSS 赋予 display ───────────────
CSS_ALL = strip_css(STYLES + "\n" + TOKENS + "\n" + MESC)
bad_admin = re.search(r"\.admin-only[^{}]*\{[^{}]*display\s*:", flat(CSS_ALL))
bad_panel = re.search(r"\.tab-panel[^{}]*\{[^{}]*display\s*:\s*none", flat(strip_css(STYLES + "\n" + TOKENS)))
if bad_admin:
    emit("FAIL", "CSS-3", ".admin-only 被写了 display 规则（非管理员可能看到管理面板）")
elif bad_panel:
    emit("FAIL", "CSS-3", ".tab-panel 被写了 display:none（会绕过 JS 的显隐控制）")
else:
    emit("PASS", "CSS-3", ".admin-only / .tab-panel 都没有被 CSS 抢走 display")

for status, ident, msg in out:
    print(f"{status}\t{ident}\t{msg}")
PYEOF
}

while IFS=$'\t' read -r st id msg; do
  case "$st" in
    PASS) note "[$id] $msg" ;;
    FAIL) bad  "[$id] $msg" ;;
    TODO) todo "[$id] $msg" ;;
  esac
done < <(run_patch_checks)

section "7. 内联 JS 与外部资源未越界"
grep -qE 'src="https?://|href="https?://|@import +url\(https?://' "$MES_HTML" "$INDEX_HTML" "$MODE_HTML" "$STYLES" "$TOKENS" 2>/dev/null \
  && bad "出现外部网络资源（离线包会失效）" || note "无外部网络资源"
[ "$(grep -c '<script' "$INDEX_HTML" | tr -d ' ')" -ge 2 ] \
  && note "主工具页 script 块数正常" || bad "主工具页 script 块数异常"
grep -q 'id="files"' "$INDEX_HTML" && grep -q 'id="analyze-form"' "$INDEX_HTML" \
  && note "主工具页上传表单关键 id 保留" || bad "主工具页 upload 表单 id 丢失"
grep -q 'id="local-agent-status"' "$MODE_HTML" \
  && note "入口页 #local-agent-status 保留" || bad "入口页状态行 id 丢失"

printf '\n\033[1m合计：%d 通过 / %d 失败\033[0m\n' "$pass" "$fail"
[ "$fail" -eq 0 ] || exit 1
