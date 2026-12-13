# UI 升级共享简报（团队唯一事实源）

> 由主理人实测产出，成员**不必重复探查**。若与代码不符，以代码为准并在回传中标注。

## 1. 项目事实

技术栈：**Flask + Jinja2 模板 + 原生 JS + 手写 CSS**。无构建工具、无框架、无 npm、无 Tailwind。
本地启动：`app.py` 末尾 `app.run(debug=True, host="127.0.0.1", port=5000)` → **端口 5000**（不是 5080）。
MES 模块以 Blueprint 挂载，`url_prefix` 见 `mes_workspace/__init__.py`，页面入口 `/mes/`。

存在离线打包脚本 `build_offline.py` / `build_production.py`，`dist/` 为分发产物 ⇒ **系统可能在无外网环境运行**。

### 前端资产清单（实测行数/字节）

| 文件 | 体积 | 角色 |
|---|---|---|
| `templates/index.html` | 1765 行 / 85 KB | 阻尼力可视化主工具；**前 ~300 行是 HTML，后 ~1462 行是内联 `<script>`**；5 个 tab |
| `static/styles.css` | 20.5 KB | 全站样式 + design tokens（`:root`） |
| `templates/select_mode.html` | 3.7 KB | 模式选择首页（入口） |
| `mes_workspace/templates/mes.html` | 201 行 / 14.7 KB | **MES 智能数据工作台**，纯 HTML 骨架，无内联 JS |
| `mes_workspace/static/workspace.css` | 3.6 KB / **仅 2 行**（高度压缩） | MES 全部样式，极度简陋 **【更正 2026-12-13】末尾有一个 `@media(max-width:1100px)`，并非"零媒体查询"——主理人最初口述有误，以本条为准** |
| `mes_workspace/static/workspace.js` | 45 KB | MES 全部业务逻辑 |
| `templates/batch_analysis.html` | 1.5 KB | 批量分析小页 |

### 现有设计 tokens（`static/styles.css` 顶部 `:root`）

```css
--bg:#f5f2eb; --panel:#fffdf8; --ink:#26221d; --muted:#6b6360;
--accent:#0f7c6e; --accent-h:#0d6a5f; --accent-2:#e57c23; --line:#d9cfbf;
--tab-h:44px;
```

现状观感：米黄底 + 青绿主色 + 1px 暖褐描边 + 12/14px 圆角，body 用两层 radial-gradient 做暖色晕染。
问题：控件全是浏览器原生 `input/select/button/textarea`，无统一高度/焦点态；按钮层级混乱（`btn-secondary` 在主页面出现 27 次却不区分主次）；MES 页把 20+ 个表单控件平铺成一列 label，视觉噪音极高。

## 2. 不可破坏契约（硬约束）

违反任一条即视为功能损坏。**这是"不丢功能"的技术底线。**

### 2.1 MES 页（`mes.html` + `workspace.js`）

`workspace.js` 中 **`innerHTML` 出现 0 次**，全部用 `createElement` + `className`。因此**允许重构 HTML 结构，但必须保留**：

1. **全部 `id`**（约 60 个），JS 通过 `$("id")` 取用。改结构可以，改 id 不行。
2. 以下 class（JS 动态写入或查询）：
   - 查询/切换：`.tab-panel`、`[data-tab]`、`[data-stage]`、`.admin-only`
   - 动态生成：`table-scroll`、`plot`、`dashboard-grid`、`dashboard-block`、`attachment-link`、`agent-endpoint`、`chat-message`、`good`、`bad`、`error`
3. tab 显隐机制是 **`hidden` 属性**，不是 CSS class：
   `el.hidden = el.id !== id`。**不要改成 `.active` 控制显隐**，否则 JS 失效。
   `.active` 仅用于按钮高亮样式。
4. `.admin-only` 由 JS 设 `hidden`，非管理员不可见 ⇒ 不要用 `display:none` 硬编码替代。

### 2.2 主工具页（`index.html`）

1. **1462 行内联 JS 依赖大量 `id` 与 `onclick="fn()"`**，全部保留。
2. tab 机制与 MES **不同**：这里用 `showTab('main')` + `.tab-panel.active`，且初始 `style="display:none"` 内联在非活动 tab 上。
   ⇒ **两套机制不可统一**，改动时必须分别对待。
3. 关键 class：`.tab-btn[data-tab]`、`.tab-panel`、`.panel`、`.btn-secondary`(27处)、`.btn-export`、`.file-label`、`.ref-*`（参考曲线表格）、`.summary-*`、`.mode-*`。
4. `{{ ... | safe }}` 注入的是**服务端渲染的图表/表格 HTML**（Plotly/matplotlib），不受样式控制，不要试图改写其内部结构。

### 2.3 全局

- Plotly.js 为**本地文件** `static/plotly.js`，Pickr 为本地库。不得替换为 CDN。
- **禁止引入任何外部网络资源**：不得使用 Google Fonts、CDN、在线图标库、`@import url(http...)`。
- 图标只能用内联 SVG 或纯 CSS 绘制。
- Jinja 变量、`{% %}` 语句、`url_for()` 一字不改。

## 3. 升级目标（用户原话拆解）

> 「整体设计理念和思路符合当下审美，富有现代感，又要简约克制。保证不会丢失信息和任何功能。」

- **现代感**：不是加渐变和圆角，而是排版层级、留白节奏、克制的色彩、精准的微交互。
- **简约克制**：减少装饰，靠布局和字重建立层级；强调色只用于真正需要决策的位置。
- **不丢信息**：所有说明性文案（大量 `.hint`、安全提示、只读约束说明）必须保留，但可重组为更好的层级（如折叠、分组、脚注）。
- **不丢功能**：见第 2 节契约。

## 3.5 已知的 CSS 冲突点（UX 实测，落地必须处理）

`workspace.css` 现有规则的**特异性会反压** `tokens.css`，且现象极难排查（"主工具页变漂亮了，MES 页几乎没变"）：

| 旧规则（workspace.css） | 特异性 | 会顶掉 tokens 的什么 |
|---|---|---|
| `#notice{position:sticky;top:0;z-index:10}` | ID (1,0,0) | tokens 的 `#notice{position:static}` → 侧栏遮挡问题回来 |
| `.mes-layout label{display:block;margin:10px 0;font-weight:500}` | (0,2,0) | 字段组内联布局 → 五层字阶白做。**另注：`font-weight:500` 在微软雅黑上会被合成为糊字** |
| `.mes-layout button{...}` | (0,2,0) | tokens 的按钮三级体系 |
| `.mes-workbench` / `.agent-panel` / `.table-scroll` | 类 | 新栅格与 sticky 方案 |

**唯一正确处置：整体重写 `workspace.css`，旧规则不得保留。** 不允许"两个文件都留同名规则让浏览器猜加载顺序"。

## 4. 交付边界

- 允许重写：`static/styles.css`、`mes_workspace/static/workspace.css`
- 允许重构结构但保 id：`mes.html`、`select_mode.html`
- 谨慎改动：`index.html`（只动前 ~300 行 HTML 与其 class，**不碰内联 JS**）
- 禁止改动：`workspace.js`（除非为配合新 DOM 必须，且需主理人批准）、所有 Python
