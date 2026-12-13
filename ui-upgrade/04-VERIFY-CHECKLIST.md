# 04 · 验收清单与视觉方案交叉复核

> 配套：`02-ux-spec.md`（结构规范）、`01-visual-direction.md` + `tokens.css`（视觉方案）。
> 本文只做两件事：**把契约变成可勾选的检查**，**只报冲突不改视觉方案**。
> 所有脚本只读，不改任何业务文件。工具在 `ui-upgrade/tools/`。

---

## §0 怎么用（三步）

```bash
# ① 改动前（已完成，基线已生成）
python ui-upgrade/tools/dom-snapshot.py snapshot     # → ui-upgrade/baseline-dom.json

# ② 改完之后，在仓库根目录跑三条
python ui-upgrade/tools/dom-snapshot.py assert       # 结构断言，20 项
python ui-upgrade/tools/dom-snapshot.py diff ui-upgrade/baseline-dom.json   # 与你改之前逐 id 比对
bash   ui-upgrade/tools/check-contract.sh --after    # 字符串级 35 项 + D-01~D-05 到位检查
```

**两个工具的分工**（都要跑，不能互相替代）：

| 工具 | 抓什么 | 抓不到什么 |
|---|---|---|
| `check-contract.sh` | 字符串级存在性：id 是否还在、class 是否还在、外部资源、两套 tab 机制、批准改动的到位情况 | 标签类型被换、元素被搬到别的容器、被套进 hidden 壳 |
| `dom-snapshot.py` | 结构级指纹：每个 id 的 `tagName` / 父级 / 所属 `.tab-panel` / 是否有 hidden 或未展开 `<details>` 祖先 | 语义与交互（必须手工） |

**为什么需要第二个工具**：`grep 'id="chatFiles"'` 在 `<div id="chatFiles">` 上同样命中，但 `$("chatFiles").options` 会当场炸。同理，把 `#publishedForceHost` 移到 `publishedPanel` 外面，grep 全绿，而整个工作台白屏。这两类事故只有结构指纹能发现。

已做的负向测试（证明工具真的会报错，不是摆设）：
- 给 `#forcePanel` 加 `.tab-panel` → 报 1 条 FATAL + 1 条连锁
- 删掉 `#publishedForceHost` → 报 ID 丢失（结构敏感）
- 把 `#chatFiles` 从 `<select>` 改成 `<div>` → 报 tag + caps 双条 FATAL
- 用未展开的 `<details>` 包住 `#forcePanel` → 报 `closed_details_ancestor` FATAL

---

## §1 契约回归清单（R-01 ~ R-12）

勾选方式：每条都要有「自动化通过」+「手工确认」两个来源；标 `[auto]` 的由脚本覆盖，标 `[manual]` 的必须人看。

### 1.1 结构与 id（最高优先，错一条就白屏/报废）

| # | 检查项 | 检查方法 | 自动化 |
|---|---|---|---|
| R-01 | `#publishedForceHost` 存在、是 `div`、且仍是 `publishedPanel` 的后代 | `snapshot assert` + `diff` | `[auto]` |
| R-01b | `#publishedForceHost` **只被移动位置，没被移出 `publishedPanel`** | `diff` 的 `panel` 字段（critical 单列 FATAL） | `[auto]` |
| R-02 | `#forcePanel` 没有 `.tab-panel` 类 | 脚本 grep + `assert` | `[auto]` |
| R-02b | `#forcePanel` 的静态位置只允许「不在任何 tab-panel 内」或「已在 publishedPanel 内」 | `assert` | `[auto]` |
| R-03 | 没有任何 `data-tab="forcePanel"` 的导航按钮 | `check-contract.sh` §3 | `[auto]` |
| R-04 | `#forcePanel` 没有 hidden 祖先（`#workspace` 除外）、没有被未展开 `<details>` 包住 | `assert` 两条 | `[auto]` |
| R-04b | `#forcePanel` 初始仍带 `hidden` 属性 | `assert` | `[auto]` |
| R-05 | `.tab-panel` 恰好 4 个、`[data-tab]` 恰好 4 个且值一致、`[data-stage]` 5 个 | `assert` + `check-contract.sh` §3 | `[auto]` |
| R-05b | MES 显隐仍是 `el.hidden = el.id !== id`；主工具页仍是 `style.display` | `check-contract.sh` §3 | `[auto]` |
| R-06 | 主工具页 5 个 `.tab-panel` 的内联 `style="display:none"` 仍在（除 `tab-main`） | 人看 `index.html` 一次 | `[manual]` |
| R-07 | CSS 里没有 `.admin-only{display:…}`，也没有 `.tab-panel{display:none}` | `check-contract.sh` §5 | `[auto]` |
| R-08 | `#chatFiles` / `#chatReferences` 仍是 `<select multiple>` | `assert` + §4 | `[auto]` |
| R-09 | `#stageHelp` 仍是 `<pre>` 且仍在 `<details>` 内 | `assert` + 人看 | `[auto]`+`[manual]` |
| R-10 | `#releaseResult` / `#releaseStatus` / `#applicationCards` 存在；`#applicationCards` 仍带 `dashboard-grid` | `assert` | `[auto]` |
| R-11 | `#forcePanel` 内没有新增 `[data-stage]` / `[data-tab]` 元素 | `diff` 的 `data_stage`/`data_tab` 字段 | `[auto]` |
| R-12 | `#notice` 存在 | `assert` | `[auto]` |
| — | 无重复 id | `assert` | `[auto]` |
| — | 105 个 `$()` 引用的 id 全在（排除 16 个 `loadConfig()` 动态生成的 `${stage}_rpc_url` / `${stage}_card_url`） | `check-contract.sh` §1 | `[auto]` |

### 1.2 本轮批准的 5 处改动（D-01 ~ D-05）是否**只**改在该改的地方

| # | 应做 | 反例（出现即失败） | 自动化 |
|---|---|---|---|
| D-01 | `workspace.js:332` 出现 `tab("queryPanel")`；`tab("publishedPanel")` 从 4 处变 **3 处** | 出现 2 处或更少（说明把 127/248/393 也改了）；或出现 5 处（说明改错地方） | `check-contract.sh` §6 |
| D-02 | `mes.html` 有 `id="newPassword2"`，**且** `workspace.js` 里有比对逻辑 | 只加字段不加比对（用户仍会被锁死） | §6 |
| D-03 | `index.html` 第 88 行 `<form>` 上有 `onsubmit="return confirm(…)`；内联 `<script>` 未动 | 动了内联 JS；或确认放在按钮上而非 form 上（`type=submit` 的按钮加 onsubmit 无效） | §6 + `[manual]` 比对 script 行数 |
| D-04 | 出现 `重新读取当前版本` 与 `按以上筛选读取` 两个文案 | 只改了一个（另一个仍是旧文案，用户仍无法区分） | §6 |
| D-05 | `/session` 的 `.catch` 分支解除登录按钮 `disabled` | 改成 `finally` 也可以；只要失败路径能解除 | `[manual]`（脚本只能查存在性） |

### 1.3 结构规范里可机械验证的部分

| 检查项 | 方法 |
|---|---|
| `.mes-tabs` / `.stage-tabs` 按钮**没有**被加 `role="tab"`（无 `aria-selected` 同步时反而更差） | grep `role="tab"` 应为 0 |
| `#chatDrop` 的 `tabindex` 已移除 | grep `id="chatDrop"` 所在行不应含 `tabindex` |
| `#forcePlot` 有 `role="img"` + `aria-label` | grep |
| `#notice` 有 `aria-atomic="true"` | grep |
| 5 个结果区有 `role="region"`：`#queryResult` `#columnResult` `#releaseResult` `#draftResult` `#forceTable` | grep `role="region"` 计数 |
| 首个可聚焦元素是 skip-link | 打开页面按一次 Tab，焦点应落在「跳到主内容」 |
| 空态文案写在**容器内部**（不是相邻 `<p>`） | 手工：查询一次再看空态是否被 `replaceChildren()` 清掉 |

> 空态实现陷阱（必须提醒前端）：`showSession()` 在登出时会 `replaceChildren()` 掉 `queryResult / columnResult / draftResult / releaseResult / users / audit` 等容器。所以**空态占位必须放在容器内部**——放在容器外会导致"有结果了空态还在"，放在容器内则登出后消失（可接受）。

### 1.4 不可丢清单（id 全量）

- `mes.html`：**109 个唯一 id**，其中 `workspace.js` 通过 `$()` 引用 **105 个**（全部存在，零缺失）。
- 剩余 4 个不是 `$()` 引用、而是靠 `data-tab` 字符串匹配：`queryPanel` / `pipelinePanel` / `publishedPanel` / `adminPanel` —— **必须连 `data-tab` 一起校验**（`tab()` 用的是 `el.id !== id`，其中 `id` 来自按钮的 `data-tab`）。
- `index.html`：57 个 id（1462 行内联 JS 大量依赖 + `onclick="fn()"`）。
- `select_mode.html`：仅 1 个 id（`local-agent-status`）—— 位置可移、不能删。
- 动态生成的 16 个：`{global,force,sql,read,clean,transform,dashboard,check}_{rpc_url,card_url}`，由 `loadConfig()` 创建，**不在 HTML 里，验收时不能按"缺失 id"判错**。

---

## §2 视觉方案 × 体验风险复核

复核对象：`01-visual-direction.md`（868 行）+ `tokens.css`（2067 行 / 130 变量）。
**只报冲突，不改方案**。每条给出「冲突点 / 后果 / 建议（最小改动）」。

### 2-1 `[高]` tokens.css 尚未接入，且 `workspace.css` 的旧规则会**反向覆盖**新方案

**冲突点**：
- `static/styles.css` 顶部仍是旧 token（`--bg:#f5f2eb`…），**没有** `@import` 或引用 `ui-upgrade/tokens.css`。
- `mes_workspace/static/workspace.css` 仍是 3605 字节旧规则，且它**在 `styles.css` 之后加载**（`mes.html` 的 link 顺序）。
- 两者存在大量同特异性冲突：`#notice`（id 选择器）、`.mes-layout label`、`.mes-layout button`、`.mes-workbench`、`.agent-panel`、`.table-scroll`、`.mes-layout a`。

**后果**：若 `tokens.css` 以追加方式并入 `styles.css`，则 `workspace.css` 里所有同名规则**后加载胜出**——
`#notice{position:sticky;z-index:10}` 会把视觉刚修好的 `position:static` 顶回去（侧栏又会被通知压住）；`.mes-layout label{display:block}` 会把新字段组布局顶回去（五层字阶白做）；`@media(max-width:1100px)` 会把断点顶回去。**表现是"MES 页看起来几乎没变，主工具页变漂亮了"**——这种半生效最难排查。

**建议（最小改动）**：把 `tokens.css` 作为**最后一个** `<link>` 加载（在 `workspace.css` 之后），或者按 `00-BRIEF` 的授权直接把 `workspace.css` 重写为空壳（它只有 2 行压缩代码，本来就是待替换对象）。二者选一，**不能两个文件都保留同名规则让浏览器猜**。

**验证**：DevTools 选中 `#notice` 看 computed `position` 是否为 `static`；选中任意 `label` 看 `display` 是否为 `block`。

### 2-2 `[中]` 断点阈值冲突：旧 1100 vs 新 1023

**冲突点**：`workspace.css` 有 `@media(max-width:1100px){.mes-workbench{grid-template-columns:1fr}.agent-panel{position:static}}`；`tokens.css` 用 `@media(max-width:1023px)`。**1024–1100 这 76px 区间两者都命中**，谁生效取决于加载顺序。

**后果**：在同一台 1280×800 笔记本缩小窗口到约 1080px 时，布局可能突然切单列又切回双列，或者停在错误的状态（主区被压到 600px 但侧栏还在挤）。

**建议**：删掉旧的 `@media(max-width:1100px)` 段，统一到 1023。顺带修正 `02-ux-spec.md` 里"零媒体查询"的表述（已修正：这条断点确实存在）。

### 2-3 `[中]` 5 个「状态数据」元素被归入 L5 hint，会被降成三级灰

**冲突点**：`tokens.css:1202-1207` 把 `#forceSummary` `#connectionStatus` `#chatScopeStatus` `#draftStatus` `#releaseStatus` 与 `.hint` 一起统一为 `--text-tertiary` 13px。

**后果**：这 5 个不是附注，是**状态与结果**：
- `#forceSummary` 由 JS 写入「原始 12 万行 → 去重 8.6 万行；37 个产品、41 次测试、12 个电流组；忽略旧测试 9 次」——这是读取结果的**唯一结论行**；
- `#releaseStatus` 写入「已按固定规则刷新：2026-01-13 14:22 · run 8f3a2c1」，是"数据新鲜度"的唯一来源；
- `#draftStatus` 写入「草稿 xxxxx · 修订 7」，决定用户敢不敢保存；
- `#connectionStatus` 在「Oracle 尚未配置」时等于**阻断性告警**。

把它们降到三级灰（4.6:1 但视觉最弱），等于把"数据能不能信"的关键信息做成脚注。而且 `#forceSummary` 的语义混乱本就是我 U-06 指出的问题，现在又被视觉强化成"附注"。

**建议（只改分组归属，不改字阶定义）**：把这 5 个从 L5 组移出，归到 **L4 正文**（14px / `--text-secondary`）；`#connectionStatus` 在未配置态另用 warning 语义色（视觉已有 `--warning-fg/bg`）。L5 组只保留真正的说明文字：`.hint` `.upload-hint` `.ref-help` `.local-agent-hint` `#applicationBinding`。

### 2-4 `[中]` 触摸目标偏小，且无 `pointer: coarse` 兜底

**冲突点**：`--ctl-sm: 28px`（分页、表格内工具）、`--ctl-md: 32px`（默认）、`.mes-tabs` 分段控件按钮 h28、`select[multiple] option{padding:4px 8px}`。全库 **0 处** `@media (pointer: coarse)`。

**后果**：WCAG 2.2 AA 2.5.8 只要 24×24，所以**达标**；但本项目明确包含"车间触摸屏"，44×44（AAA 2.5.5）才是可用线。28px 的分页按钮在戴手套/颠簸环境下误触率很高。

**建议（不动默认密度）**：加一段粗指针覆盖，桌面观感完全不变：
```css
@media (pointer: coarse) {
  :root { --ctl-sm: 36px; --ctl-md: 44px; --ctl-lg: 44px; }
  .mes-tabs button, .stage-tabs button { min-height: 44px; padding-inline: 16px; }
  .pager button, .summary-list-controls button { min-width: 44px; }
}
```

### 2-5 `[中]` `#notice` 取消 sticky 解决了遮挡，但引入了"错误看不见"

**冲突点**：`#notice{position:static}` 是正确决定（z-index 战从根上消失，我同意方案 a）。但示功面板很长（筛选 + 600px 图 + 宽表，滚动深度常超过 2 屏）。

**后果**：用户在页面底部点「导出当前标准表」失败（JS 抛"请先生成看板"），错误被写到**页首**的 `#notice`——用户完全看不到，只觉得"点了没反应"。这比遮挡更糟：遮挡至少能被发现。

**建议（二选一，都最小）**：
1. 允许改 1 行 JS：在 `notice()` 内加 `$("notice").scrollIntoView({block:"nearest"})`（需 team-lead 批准，属 D-05 同批）；
2. 不改 JS 的折中：给 `#notice` 在**每个 tab 面板的顶部各放一个视觉占位**是不可行的（会破坏单例）→ 所以纯 CSS 无解，**建议走方案 1**。

### 2-6 `[中]` `<select multiple>` 只被"看起来更好"，交互问题仍在

**冲突点**：`tokens.css` 给 `select[multiple]` 做了 listbox 视觉（`min-height:calc(--ctl-md*3)`、`option{padding}`、`option:checked` 底色）。但：
1. 桌面端**仍需 Ctrl+点击**才能多选（这是元素语义，不是样式）；
2. Windows Chrome 对原生 listbox 的 `option:checked` 背景支持不稳定，可能完全忽略。

**后果**：车间触摸屏/不熟悉 Ctrl 的用户依然选不了多个附件；视觉投入没有换来可用性。

**建议**：视觉方案保留（外观确实更好），但**必须同时执行 `02-ux-spec.md` C.4 / P1-09**：去掉 `size` 属性（移动端自动变系统复选框面板）+ 加静态「已选 N 项」摘要行 + 「桌面端按住 Ctrl 逐项选择」提示 + `#chatFiles` 标签改为「已上传附件（勾选后随本条消息发送）」。

### 2-7 `[低]` dark mode 与图表/内联 HTML 冲突

**冲突点**：`tokens.css:208` 实现了 `@media (prefers-color-scheme: dark)` 全套 token 覆盖。但：
1. `#forcePlot` 的 Plotly layout（`renderForce()` 里）只传了 title/axis/margin，**没传 `paper_bgcolor`/`plot_bgcolor`** → 暗色页面上是一块纯白图；
2. `{{ … | safe }}` 注入的服务端图表（Plotly/matplotlib HTML）同理，且 `00-BRIEF` 明确不能改其内部结构；
3. `.attachment-link`、`chat-message` 等由 JS 生成的元素用 token 色，会正常跟随。

**后果**：暗色模式下"黑页白图"，对比极刺眼；车间强光环境下反而更糟。

**建议（视觉决策，我只报冲突）**：
- 方案 A（推荐，零风险）：本轮 dark 只作用于 UI 外壳，图表容器统一 `background: var(--surface-1)` 并保留白底图（在暗色里表现为"白色卡片里的白图"，可接受）；
- 方案 B：`dark` 段整体暂不启用（注释掉），等 JS 支持图表配色再做；
- **不建议**：在 dark 下给 Plotly 传透明（会与 `#forceTable` 白底不一致）。

### 2-8 已核对**通过**的项（我逐条查过，不用再返工）

为免前端重复劳动，以下是我确认视觉方案已经做对、与我的规范一致的部分：

| 项 | 结论 |
|---|---|
| 五层字阶（含"正文 14 vs hint 13"的字号落差） | ✅ 与我的 B.1 三层分区一一对应，`.field-group*` 类名可直接用于新 DOM |
| `.hint` 对比度 | ✅ `--text-tertiary #6b7684` 白底 4.6:1 / `#656f7c` 5.1:1；且明确禁止放在 `--surface-sunken` 上 |
| 「禁用 vs 进行中」拆成两个状态 | ✅ 正好解掉我 U-05 的核心痛点（`.is-busy` 保留原配色 + spinner，`aria-busy` 承担语义） |
| `#notice` 的 z-index 方案 | ✅ 与我 F.7 一致（方案 a 占位式） |
| `[hidden]{display:none !important}` 兜底 | ✅ 且全文 0 处给 `.admin-only` 写 `display` |
| 表格十字冻结 | ✅ 五条背景有序规则都作用于 `td`（不用 `inherit`，对）、尊重 `.pin-first-col` 开关、表头首列用 sunken 色 |
| MES 示功宽表恒定冻结 | ✅ `#forceTable table thead th:first-child`（1630）已实现，补上了我担心的缺口 |
| `#data-table thead th { top: 18px !important }` | ✅ 保住了既有 `.table-scroll-top-wrap` 的 14px 滚动条机制 |
| `.mes-layout thead th / tbody td` 被显式覆盖 | ✅ 没有只写 `.table` 而漏掉 JS 生成的无 class 表格 |
| 三档宽度断点 + 高度断点 | ✅ 采纳我的三档，并补了 `max-height:820px`（1366×768 主战场的真实矛盾）——这条我接受并已并入 02-ux-spec E.1 |
| `prefers-reduced-motion` | ✅ 已实现（spinner 豁免合理，它是状态指示不是装饰） |
| `.no-data` / `.empty-state` | ✅ 提供了我 P1-05 需要的类名 |

### 2-9 对视觉侧 4 个待确认项的答复

| # | 问题 | 我的答复 |
|---|---|---|
| 1 | `tokens.css` 第 14 段 `[MES]` 侧栏 flex 固定结构（`#chat` 独立滚动、`#chatForm` 固定底）是否越界 | **不越界，且我支持这个修复**——它正好解掉我在 D.3 里指出的"输入框随对话滚动跑走"。两个前置条件请务必满足：① `#chat{flex:1; min-height:0}`（flex 子项默认 `min-height:auto` 不会收缩，漏掉这行滚动会失效）；② `<1024` 单列时必须 `height:auto`（否则"固定底"在手机上变成吸底遮挡）。 |
| 2 | label 默认 column、4 个 checkbox 用 `:has()` 转横排；是否在 DOM 加 `.label-inline` | **双保险，两个都要**。`:has()` 在 Chrome105+/FF121+ 才可用，企业锁旧版浏览器时会退化成"标签在上、复选框在下"，这 4 处（`#autoRefresh` `#accountActive` `#chatAutoScope` `#chatUseDraft`）都在密集表单里，竖排会明显占双倍高度。加 4 个 class 的成本几乎为 0。 |
| 3 | 数值列右对齐排除 prod 模式 | **同意，保持现状**。`nth-child` 推断在未知列结构上必然误伤；宁可不对齐，也不能把文本列错排成数值列。 |
| 4 | 导出报告 `XM昆仑_产线阻尼力分析.html` 是第二套视觉体系，本轮不动 | **确认收到**，复核时不计入不一致。仅提醒：若入口页有链接通向该报告，观感断裂需要一句说明（P2，不影响本轮验收）。 |

### 2-10 需要视觉侧回改的 4 条（我这边无法代劳）

| # | 事项 | 位置 |
|---|---|---|
| a | 删掉 `workspace.css` 的旧规则 / 调整 link 顺序，确保 tokens 最终生效 | 见 2-1 |
| b | 删旧 `@media(max-width:1100px)`，统一到 1023 | 见 2-2 |
| c | 上述 5 个状态元素从 L5 hint 组移到 L4 | 见 2-3 |
| d | 加 `@media (pointer: coarse)` 兜底 | 见 2-4 |

---

## §3 验收脚本

### 3.1 结构指纹：`ui-upgrade/tools/dom-snapshot.py`

无第三方依赖（仅标准库 `html.parser`），适配离线环境。

```bash
python ui-upgrade/tools/dom-snapshot.py snapshot    # 生成/更新基线 → ui-upgrade/baseline-dom.json
python ui-upgrade/tools/dom-snapshot.py assert      # 20 项结构断言（当前 20/20 通过）
python ui-upgrade/tools/dom-snapshot.py diff ui-upgrade/baseline-dom.json
python ui-upgrade/tools/dom-snapshot.py assert -f 某副本.html    # 对改造中的副本预检
```

每个 id 记录：`tag` / `parent_id` / `ancestors` / 所属 `panel` / `self_hidden` / `hidden_ancestor` / `closed_details_ancestor` / `admin_only` / `is_tab_panel` / `classes` / `caps`（该元素被 JS 假设具备的能力，如 `options`、`selectedOptions`、`files`、`checked`）/ 受关注属性。

**退出码**：`0` 通过，`1` 有破坏性变更 → 可直接串进交付前脚本。

`diff` 的严重度分级：`tag` / `caps` / `panel` / `hidden_ancestor` / `closed_details_ancestor` / `parent_id`（critical id）/ `data-tab` / `data-stage` 变化 → **FATAL**；纯新增 id、非结构性 class 变化 → warn。连锁变化会**归并成一条**（避免一个根因刷 18 行淹没信号）。

### 3.2 字符串断言：`ui-upgrade/tools/check-contract.sh`

```bash
bash ui-upgrade/tools/check-contract.sh            # 改动前：35 通过 / 0 失败 / 5 TODO
bash ui-upgrade/tools/check-contract.sh --after    # 交付前：TODO 变 FAIL，未做完就红
```

7 节内容：① 105 个 `$()` id 存在性（排除 16 个动态 id）；② JS 依赖 class（区分「HTML 必须有」与「JS 运行时生成」，后者不该在 HTML 里）；③ tab/stage 机制与 `data-tab` 集合；④ 结构敏感元素；⑤ 显隐机制没被 CSS 抢走；⑥ D-01~D-05 到位情况；⑦ 无外部资源 + 三个页面的关键 id。

`--after` 的意义：改动前那 5 条必然未做，默认只报 TODO 不报错，免得天天红；交付时加 `--after` 就必须全绿。

### 3.3 手工验收（脚本覆盖不到的交互，12 项）

在 `1366×768` 下逐条做，全部通过才算交付：

| # | 操作 | 期望 |
|---|---|---|
| 1 | 打开 `/mes/`，按一次 `Tab` | 焦点落在「跳到主内容」；再按 Enter 跳到主区 |
| 2 | 登录（admin / 初始密码） | 改密面板出现；**必须**有"确认新密码"，两次不一致时报错且不提交 |
| 3 | 改密成功 → 重新登录 | 落在**「数据查询与导出」**（不是"已发布看板"） |
| 4 | 点「已发布看板」→ 点含示功的应用卡片 | **面板顺序：应用/版本 → 重读按钮 → 状态 → 示功筛选 → 曲线 → 宽表**（筛选在结果之上） |
| 5 | 示功面板内**不填**筛选直接点「按以上筛选读取」 | 明确报"必须指定精确单品码/图纸号/或完整起止时间"，不发起全量查询 |
| 6 | 滚动到示功面板底部，点「导出当前标准表」（未读数据时） | **错误提示可见**（见 §2-5，若未采纳方案 1 则此处必然失败） |
| 7 | 切到「流水线设计」→ 故意把 JSON 改坏 → 点另一个阶段 | 焦点停留在编辑器附近可看到错误；错误不是只在页首一闪 |
| 8 | 用非管理员账号登录 | 看不到「发布当前版本」，但**能看到一句"发布需管理员"的说明** |
| 9 | 「数据查询」执行一次查询 | 点击后有"正在执行"过程反馈（不是只有按钮变灰） |
| 10 | 键盘走完主任务：Tab → 选表 → 填入查询 → 执行 → 导出 | 全程不出现焦点丢失、不需要鼠标 |
| 11 | 窗口从 1440 拖到 1024 再到 900 | 双列→双列(300px)→单列，**不出现中间态错乱**（§2-2 的 76px 区间） |
| 12 | 系统开启"减少动效" | `#busy-overlay` 的 spinner 停转但**文字仍在**（"正在运行，请稍候…"） |

### 3.4 本次交付物清单

| 文件 | 作用 |
|---|---|
| `ui-upgrade/baseline-dom.json` | 改动前的结构基线（109 个 id 的指纹），diff 的比较对象 |
| `ui-upgrade/tools/dom-snapshot.py` | 快照 / 断言 / 比对 三合一，退出码可用于 CI |
| `ui-upgrade/tools/check-contract.sh` | 35 项字符串断言，`--after` 用作交付门禁 |
| `ui-upgrade/02-ux-spec.md` | 结构与体验规范（含 R-01~R-12 风险附录） |
| `ui-upgrade/04-VERIFY-CHECKLIST.md` | 本文 |
