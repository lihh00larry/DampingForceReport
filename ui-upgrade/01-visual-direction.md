# 视觉设计方向 · GOLD MES + 阻尼力分析工具

> 版本 v1.0 · 视觉设计架构师 · 配套交付 `tokens.css`
> 适用范围：`select_mode.html`（入口）、`mes.html`（工作台）、`index.html`（主工具）、`batch_analysis.html`
> 硬前提：零外部资源（无 CDN / 无 Web Font / 无图标库）、不用预处理器、产物为纯 CSS、可离线运行。

---

## 0. 一句话主张

> **「冷灰仪表盘」——让数据本身发光，UI 退到灰阶里去。**

这个工具的用户每天要在同一块屏幕上比对 50 行数字、200 条曲线、一段 JSON 和一句 AI 结论。界面越有"设计感"（渐变、大圆角、彩色阴影、米黄暖调），认知预算被装饰吃掉的比例越高。因此本次升级的核心动作不是"加"，而是**减饱和度、减圆角、减描边色、减按钮层级**，把有限的视觉张力全部让给三样东西：**数字、曲线、当前焦点**。

一句话的检验标准：*截图去掉品牌色之后，界面应当看起来像一台精密仪器，而不是一份 PPT。*

---

## 1. 设计理念

### 原则 1 · 灰阶承重，单色发声
结构的边界、层级、分隔全部由中性灰完成；青绿 `#0f7c6e` **只在四种情形出现**：主操作按钮、当前选中项、键盘焦点环、正在进行的状态。
**所以具体怎么做**：一个页面里青绿填充色块的数量 ≤ 2 处；其余所有"看起来该高亮"的地方，改用字重 + 灰度对比解决。禁止把青绿用于：次级按钮边框、图标装饰、标题、卡片左边条、表头。

### 原则 2 · 密度是功能，不是妥协
工程师要的是「一屏看到 20 行」而不是「一屏看到 3 张漂亮卡片」。压缩 padding，扩大可视数据区。
**所以具体怎么做**：表格行高 32px、单元格内边距 `0 10px`；面板内边距 16px（现状 18–22px）；页面级间距 16px；说明性文字统一收进 13px 次级灰，而不是撑高容器。任何"为了让页面透气"而增加的留白，必须能说明它服务了哪一段阅读。

### 原则 3 · 层级靠排版，不靠容器
现状是「卡片里套面板，面板里套边框盒子」，每层都加 1px 描边 + 12px 圆角，视觉噪音指数级叠加。
**所以具体怎么做**：**最多两层容器**（页面底 → 内容块）。第三层信息用「分组标题 + 细分隔线 + 间距」表达，不再加边框。同一屏内可见的描边矩形数量控制在 5 个以内。

### 原则 4 · 描边即边界，阴影只属于浮层
不用彩色阴影（现状 `box-shadow: 0 4px 10px rgba(215,111,27,.28)` 是暖色投影，最伤"精密感"）。
**所以具体怎么做**：平面内容一律 1px `#dde4ea`；阴影仅出现在三类元素——下拉浮层、模态、`busy` 覆盖层，且必须是中性灰投影。**卡片在静态下不带阴影**。

### 原则 5 · 数字是一等公民
这是数字工具，不是文档工具。所有数值列必须右对齐 + 等宽数字，判读结果必须有可扫描的颜色语义。
**所以具体怎么做**：数值单元格 `text-align:right; font-variant-numeric: tabular-nums`；单品码/图纸号/时间戳/ID 用等宽字族（利于逐字符比对）；判定失败的行加 2px 左侧色条 + 极淡红底，让"不合格"在滚动中一眼可数。

### 原则 6 · 动效只确认状态，不表演
**所以具体怎么做**：只允许颜色/描边/透明度/≤1px 位移的变化，120–180ms。数据表格内的行不允许任何 `transition`（5 万行下会直接掉帧）。禁止弹跳、缩放、视差、渐变流动。

---

## 2. 色彩体系

### 2.1 决策说明（为什么是这套色）

1. **底色从米黄（`#f5f2eb` / hue 38°）转向冷灰（hue 210°，低饱和）**。米黄在屏幕上是"纸"的隐喻，适合阅读型产品；本产品是仪表型产品，冷灰让青绿强调色更纯，也让细描边不再显脏。
2. **去掉 body 上的两层 `radial-gradient` 暖色晕染**。它是"模板感"最强的来源，且在笔记本屏幕上会造成大面积色带/色阶断层。
3. **面板用纯白 `#ffffff`，页面底用 `#f2f5f7`**。7 级灰阶太多，收敛到 4 级（底/面/凹/浮），靠 1px 描边而不是色差来分界——这是"克制"的技术含义。
4. **橙 `#e57c23` 从"辅助品牌色"降级为"数据/待处理语义色"**。它原本与 warning 语义冲突，且被用于 CTA 渐变按钮（`mode-switch-cta`），在同一个页面里和青绿争夺"我才是主操作"。本轮橙不再出现在任何按钮上。
5. **语义色与品牌青绿保持色相距离**：success `#157f3d`（hue 145°）vs accent `#0f7c6e`（hue 176°）。距离 31°，在 8px 圆点尺寸下可辨但仍有风险 → 强制规则见 §2.4。

### 2.2 中性色（灰阶承重层）

| 用途 | Token | HEX | 为什么选它 |
|---|---|---|---|
| 页面底色 | `--surface-app` | `#f2f5f7` | 冷灰、L\*≈96，与纯白面板有 1 级可辨差异，不刺眼 |
| 面板/卡片/输入框底 | `--surface-1` | `#ffffff` | 表格与表单在纯白上最锐利，抗锯齿效果最好 |
| 浮层（下拉/模态） | `--surface-raised` | `#ffffff` | 与面同色，靠 `--shadow-md` 区分，避免第 5 级灰 |
| 悬挂/凹面（表头、代码、禁用底） | `--surface-sunken` | `#f0f3f6` | 比页面底再深 1 级，让表头"贴"在内容之上 |
| 极小差异底（hover、ghost 悬停、斑马行） | `--surface-subtle` | `#f8fafb` | 约 1.03:1 对比白，只制造"可点"的心理暗示 |
| 斑马纹 | `--surface-stripe` | `#fafbfc` | 比 subtle 更淡；5 万行表格里靠它保住横向对位 |
| 行 hover | `--surface-hover` | `#eef3f5` | 带 3% 青绿倾向，与选中态同族但明显更浅 |
| 代码/JSON 编辑底 | `--surface-code` | `#fbfcfd` | 近乎白，长时间读 JSON 不产生底噪 |

### 2.3 描边与文字

| 用途 | Token | HEX | 对比度 / 说明 |
|---|---|---|---|
| 极淡分隔（行线、卡片内分隔） | `--border-subtle` | `#eaeef1` | 1.13:1，纯装饰，不承担可识别性 |
| 默认描边（卡片、面板、分栏） | `--border-default` | `#dde4ea` | 1.35:1，可见但不抢戏 |
| 强描边（hover、表头底线、分栏强调） | `--border-strong` | `#c6cfd8` | 1.75:1 |
| 表单控件描边 | `--border-input` | `#b9c3ce` | 2.0:1 —— 见风险 §9.3 |
| 焦点描边 | `--border-focus` | `#0f7c6e` | 4.6:1，达标 |
| 主文字 | `--text-primary` | `#1b2027` | 16.6:1 on white |
| 次文字（正文说明、标签） | `--text-secondary` | `#4f5963` | 7.1:1 |
| 三级文字（hint、单位、时间戳） | `--text-tertiary` | `#656f7c` | 5.1:1 白底 / 4.6:1 页面底 —— **两处底色都 ≥4.5:1**，这是 hint 的唯一下限 |
| 禁用文字 | `--text-disabled` | `#909ba7` | 2.5:1（依据见 §5.1「不可用 vs 进行中」） |
| 占位符文字 | `--text-placeholder` | `#9aa5b1` | 2.3:1，刻意比禁用态更浅，避免与真实值混淆 |
| 反白文字 | `--text-inverse` | `#ffffff` | — |
| 链接 | `--text-link` | `#0b5c52` | 8.2:1，不用品牌青绿本身（青绿太亮当正文会飘） |

### 2.4 强调色（品牌青绿，保留品牌识别）

| 用途 | Token | HEX | 说明 |
|---|---|---|---|
| 强调主体 | `--accent` | `#0f7c6e` | 品牌原色，白字 5.1:1，达标 |
| hover | `--accent-hover` | `#0c6b5f` | 白字 6.4:1 |
| active（按下） | `--accent-active` | `#0a574e` | 白字 8.0:1 |
| 极浅底（选中行、当前 tab） | `--accent-subtle` | `#e8f3f0` | 上放 `--accent-fg` 文字 |
| 浅底上的文字 | `--accent-fg` | `#0b5c52` | 7.3:1 on `--accent-subtle` |
| 浅描边 | `--accent-border` | `#a9d2c9` | 1.9:1，仅装饰 |
| 焦点环 | `--accent-ring` | `rgba(15,124,110,.20)` | 3px 外环，与 `--border-focus` 叠加 |

> **青绿使用白名单（只有这 4 类）**：① `.btn-primary` 填充 ② 当前 tab / 当前 stage / 选中行 ③ 输入框焦点 ④ "进行中"状态点。
> 白名单外不得出现青绿填充。**特别禁止**：`.app-header` 背景、面板标题、图标、表头。

### 2.5 语义色

| 语义 | fg（文字/图标） | bg | border | 对比度 |
|---|---|---|---|---|
| success 合格/成功 | `--success-fg` `#10602e` | `--success-bg` `#eaf5ee` | `--success-border` `#b3d9c1` | fg/白 8.1:1 |
| success 实心 | `--success` `#157f3d` | — | — | 白字 5.1:1 |
| warning 待处理/截断 | `--warning-fg` `#8a4f06` | `--warning-bg` `#fdf6e7` | `--warning-border` `#ecd39a` | fg/白 6.5:1 |
| warning 实心点 | `--warning` `#a8620a` | — | — | 白字 4.7:1（**不用于承载白字的按钮**） |
| danger 不合格/失败 | `--danger-fg` `#9a1f18` | `--danger-bg` `#fdf0ef` | `--danger-border` `#f2c0bc` | fg/白 9.0:1 |
| danger 实心（确认删除） | `--danger` `#b3261e` | — | — | 白字 6.5:1 |
| info 提示 | `--info-fg` `#164e94` | `--info-bg` `#eef4fc` | `--info-border` `#bcd2f0` | fg/白 8.1:1 |
| 数据橙（图表、待审核建议、未保存） | `--signal-2` `#b25c0a` | `--signal-2-subtle` `#fdf3e6` | `--signal-2-border` `#efd0a6` | 4.8:1 |

**硬规则（可访问性底线）**：语义色**永远不能单独承载含义**。`tr.bad` 必须同时有左侧 2px 色条 + 文字（"不合格"本身就是文字）；状态点必须带文字标签。理由：车间屏幕常有偏色，且约 8% 男性有红绿色觉差异；本产品的 success / danger 恰好是红绿对。

### 2.6 图表色板（用户可选/参考曲线预设）

`--chart-1 #0f7c6e` `--chart-2 #1f5fab` `--chart-3 #b25c0a` `--chart-4 #7a3f9c` `--chart-5 #4d7c0f` `--chart-6 #64748b`
按色相 60° 间隔排列，在灰度打印下仍可分辨明度。建议替换 Pickr 的默认 swatch 列表（`ref-color-trigger` 相关），让用户选出的参考曲线颜色自动落在同一体系内。

### 2.7 旧变量别名映射（必须存在，否则全站失色）

`static/styles.css` 890 行 + `workspace.css` 全靠 9 个旧变量，`tokens.css` 已逐一映射。**别名只做改名，不重新发明颜色**：

| 旧变量 | 指向的新 token | 最终值 | 旧规则里的典型用途 |
|---|---|---|---|
| `--bg` | `--surface-app` | `#f2f5f7` | `body` 背景（渐变已被移除） |
| `--panel` | `--surface-1` | `#ffffff` | `.panel`、`.tab-panel`、表头容器 |
| `--ink` | `--text-primary` | `#1b2027` | 正文、表格单元格、按钮文字 |
| `--muted` | `--text-secondary` | `#4f5963` | 说明文字、hint（旧规则）、`.no-data` |
| `--accent` | **（不重声明，直接在 §1.7 定义）** | `#0f7c6e` | 强调色、`.mode-btn.active`、链接 |
| `--accent-h` | `--accent-hover` | `#0c6b5f` | 主按钮 hover |
| `--accent-2` | `--signal-2` | `#b25c0a` | 原辅助橙（现降级为数据/待处理语义） |
| `--line` | `--border-default` | `#dde4ea` | 全站 1px 描边（17 处） |
| `--tab-h` | —— | `40px` | 全仓库无消费方，仅保留声明 |

**⚠ 一个必须避开的技术坑**：不能在别名块里写 `--accent: var(--accent)` 试图"保留原值"—— 这是自定义属性自引用循环，浏览器会把 `--accent` 视为计算值无效，所有 `var(--accent)` 回退为 unset，**全站按钮与选中态一起失色且控制台不报错**。`tokens.css` 中该行已被删除并加注释说明。
**另一条纪律**：新组件一律直接引用新 token（`--text-secondary` 而非 `--muted`）。原因是导出的独立报告 HTML 自带 `:root{--ink;--line;--muted}`，会覆盖旧别名 —— 只有新 token 是安全的。

---

## 3. 字体系统

### 3.1 字族（全部系统字体，零网络请求）

```css
--font-sans: system-ui, -apple-system, "Segoe UI", "PingFang SC",
             "Hiragino Sans GB", "Microsoft YaHei", "Source Han Sans SC",
             "Noto Sans CJK SC", sans-serif;
--font-mono: ui-monospace, "Cascadia Mono", "Consolas", "SF Mono",
             Menlo, "DejaVu Sans Mono", monospace;
```

**中英混排注意**：
- 中文不要把 `font-weight: 500` 用于强调。Windows 的微软雅黑只有 Regular / Bold（Light），500 会被合成，在 13px 下属实会糊。**中文层级用 400 / 600（= Bold）两档就够**；`500` 只给拉丁字母和数字。
- 中文不加负字距。`letter-spacing` 仅用于 11–12px 的表头/标签（`+0.02em`）与大标题（`-0.01em`）。
- 中英文之间靠表面间距自然分开，不在模板里加空格（不改文案）。
- 字号禁止低于 12px。**hint / 说明文字用 13px，不用 11–12px**：1366×768 笔记本上 12px 微软雅黑已经不易读，而本产品 hint 密度极高（`mes.html` 里有 9 处），压到 12px 等于把安全提示藏起来。

### 3.2 字号阶梯

| Token | 字号 / 行高 | 字重 | 用途 |
|---|---|---|---|
| `--text-2xs` | 11px / 16px | 600 | 表格内 badge、图表轴标签、键盘提示 |
| `--text-xs` | 12px / 18px | 400·600 | 表头文字、时间戳、单位、`version-tag`、字段标签、组标题 |
| `--text-sm` | 13px / 20px | 400 | 表格单元格、按钮文案、**hint / 规则文案**、聊天正文 |
| `--text-md` | 14px / 22px | 400 | **正文基准**：面板说明段、表单主字段、条目描述 |
| `--text-lg` | 16px / 24px | 600 | 面板标题（`.panel h2`）、区块标题（`h3`） |
| `--text-xl` | 18px / 26px | 600 | 入口页卡片标题（`.mode-card h3`） |
| `--text-2xl` | 22px / 30px | 600 | 主工具页 `h1`（在 1366 宽度下不换行） |
| `--text-3xl` | 28px / 36px | 600 | 入口页 `h1`（仅此一处） |
| `--text-metric` | 26px / 32px | 600 | MES 指标卡数值（`dashboard-block.metric strong`） |

### 3.2.1 五层文字层级（与 UX 的 DOM 分层一一对应）

MES 页"看着吵"的根因不是控件多，而是**规则说明和正文同级**（现状 `.hint`、`.mes-layout p` 共用 `--muted` + 同字号同字重）。本规范用「字号档 + 灰度 + 字重」三重区分，五层互不同时相同：

| 层 | 元素 | 字号/行高 | 字重 | 颜色 | 与上一层的差异手段 |
|---|---|---|---|---|---|
| L1 面板标题 | `.panel h2` | 16 / 24 | 600 | `--text-primary` | 字号 +2 |
| L2 组标题 | `.field-group__title`（新增） | 12 / 18 | 600 | `--text-secondary` + `letter-spacing:.04em` | **字号 −4 + 变灰 + 字距**，视觉上像"标签"而非"标题" |
| L3 字段标签 | 表单 `<label>` | 12 / 18 | 500 | `--text-secondary` | 同字号，靠 **L2 有字距、L3 无** + L2 有上边距/分隔线 区分 |
| L4 正文 / 状态结论 | `.panel p`、说明段、**`#forceSummary` `#connectionStatus` `#draftStatus` `#releaseStatus` `#chatScopeStatus` `#applicationBinding`** | 14 / 22 | 400 | `--text-primary`（说明段）/ `--text-secondary`（状态行） | 字号 +2 + 转为主/次文字色 |
| L5 hint / 规则 | `.hint`、`.upload-hint`、`.ref-help` | 13 / 20 | 400 | `--text-tertiary` | 字号 −1 + **降一级灰** |

**⚠ 归属修正（UX 交叉复核 `[中]` 项，已改）**：这 **6 个** JS 写入的元素最初被我错归进 L5，已全部移入 **L4**：

| 元素 | 实际内容（代码事实） | 为什么不是附注 |
|---|---|---|
| `#forceSummary` | 「原始 12 万行→去重 8.6 万；37 产品 / 41 测试 / 12 电流组」 | 读取结果的**唯一结论行** |
| `#connectionStatus` | 「Oracle 未配置」等 | **阻断性告警**，用 hint 灰会被直接跳过 |
| `#draftStatus` `#releaseStatus` `#chatScopeStatus` | 草稿/发布/作用域状态 | 执行状态，不是说明 |
| `#applicationBinding` | `应用 {app.id} ↔ 流水线 {app.pipeline_id} · 当前 v{version}`（`workspace.js:149`） | **每次选中应用/版本都重写的动态状态数据**，不是静态说明 |

> `#applicationBinding` 这条我最初判错的原因值得记下来：我依据的是 `mes.html` 里它**前面**那段静态文案（"一个看板应用绑定一条流水线……"），但那段文案是独立的 `<p>`，`#applicationBinding` 本身是个空容器、内容全由 JS 写。**判断层级要看 JS 实际写入什么，不能只看模板里它旁边写了什么。**

处置：L4 字号 14px + `--text-secondary` + `tabular-nums`；`#forceSummary` / `#connectionStatus` 额外加 `inset 2px` 左侧细条（`--border-strong`）做非颜色区分，且用 `:not(:empty)` 限定——**空容器不占位**，否则未执行时会永远有一条意义不明的竖线。`#applicationBinding` 不加细条（同样因为未选中时为空）。**五层结构不变，只改分组归属。**

**关键取舍**：L4 正文用 14px 而表格/控件用 13px。这样 hint（13）与正文（14）之间有明确一档落差，15 个字符就能读出"这是附注不是正文"；而如果把正文也压到 13px，就只能靠颜色区分，在劣质屏幕上会失效。
**关键取舍 2**：L2 组标题**不使用大写化**（中文无大写），改用 `letter-spacing` + 字号最小 + 上边距 20px / 已有 `border-top` 共存来建立"分组"感。它是全站唯一允许用 12px/600 的环境。

**对比度硬指标（回应 UX 第 4 条）**：`--text-tertiary #656f7c` 在纯白底 **5.1:1**、在页面底 `#f2f5f7` **4.6:1** —— 两种实际底色都 ≥4.5:1，因此 hint 无论放在面板内还是页面底都达标。**仍不允许放在 `--surface-sunken #f0f3f6` 或 `--accent-subtle` 之上**（4.2:1，低于 4.5）；凹面背景里只用 L4 正文或 `--text-secondary`。此约束已写入 `tokens.css` 注释。

### 3.3 数字与等宽场景

- **UI 数字**（金额、力值、计数、分页）：`font-family: var(--font-sans); font-variant-numeric: tabular-nums;`。用无衬线 + 等宽数字，比全等宽字族更贴合中文，且小数位对齐。
- **标识类**（单品码、图纸号、设备号、SHA/版本号、时间戳 `2024-11-08 14:22:31`）：`var(--font-mono)` + `font-size: 12px`。理由是逐字符比对，`0/O`、`1/l` 必须可辨。涉及 `#identity`、`.attachment-link`、`#forceTable` 前 3 列、`#ref-curve-table` 的色值列。
- **代码类**（`#sql`、`#stageEditor`、`#stageHelp`）：`var(--font-mono)` + 12.5px + `line-height:1.65` + `tab-size:2`。
- 负号用 U+2212（`−`）而不是 hyphen 的视觉对齐问题：不改数据，仅在 `.dash-preview` 等装饰处注意。

---

## 4. 间距、圆角、控件尺寸、宽度

### 4.1 间距阶梯（4px 基准）

`2 · 4 · 6 · 8 · 12 · 16 · 20 · 24 · 32 · 40 · 48 · 64`
Token：`--sp-1..--sp-12`。

语义用量（记住这 6 个就够）：

| 位置 | 值 |
|---|---|
| 图标与文字间距 | 6px |
| 同一行控件之间 | 8px |
| 表单字段组之间（label 上下） | 12px |
| 面板内边距 | 16px（表格式面板 12px） |
| 面板/区块之间 | 16px |
| 页面四周内边距 | 24px 桌面 / 16px ≤1100px |

**禁止**：`13px`、`18px`、`22px`、`14px` 这类魔法数字（现状 styles.css 里大量出现，是节奏不齐的根因）。

### 4.2 圆角阶梯

| Token | 值 | 用在哪 |
|---|---|---|
| `--r-xs` | 2px | 表格内 chip、进度条 |
| `--r-sm` | 4px | 输入框、选择器、文本域、badge、表格容器、tab 高亮条 |
| `--r-md` | 6px | 按钮、卡片、notice、code 块 |
| `--r-lg` | 8px | 面板、模态、下拉浮层 |
| `--r-full` | 999px | 仅状态点 / avatar / 模式 pill |

**为什么不是所有地方都用大圆角**：
1. 圆角会"吃掉"角上的可点区域观感；32px 高的控件配 14px 圆角等于半胶囊，在密集排布时（一行 8 个控件）会形成连续的波浪轮廓，看起来像营销页。
2. 嵌套圆角需要视觉收敛：外 8px 内 4px 是安全的同心关系；外 14px 内 3px 会显得外框笨重。
3. 大圆角 + 1px 硬描边在低 DPI 屏上会出现描边毛刺（圆角处抗锯齿发虚），这是本产品目标设备（1366×768 笔记本）的真实问题。
4. **经验公式：圆角 ≈ 高度 ÷ 5，且不超过 8px**。32px 控件 → 6px；28px → 4px；表格 32px 行 → 0（表格容器整体 4px）。

### 4.3 控件高度标准（必须统一）

| Token | 值 | 用途 |
|---|---|---|
| `--ctl-sm` | 28px | 表格内工具按钮、分页、紧凑型选择器（`#summary-page-size`） |
| `--ctl-md` | 32px | **默认**：输入框、选择器、按钮、多选列表头 |
| `--ctl-lg` | 36px | 表单主提交按钮（"登录"、"读取 MES 并生成看板"） |
| `--ctl-xl` | 40px | 入口页卡片 CTA 按钮 |

规则：**同一行内的输入框、选择器、按钮，高度必须完全相同**。这是"精密感"最廉价也最有效的来源，而现状（原生控件 + `padding:9px`）几乎每行都不一样高。
注意 `#forceStart`/`#forceEnd` 是 `datetime-local`，Chrome 下有内部 padding，需 `min-width:185px` + 统一 `height` 才能对齐。

### 4.4 内容宽度策略

| Token | 值 | 页面 |
|---|---|---|
| `--w-wide` | 1760px | MES 工作台（表格最宽，1920 屏吃满） |
| `--w-app` | 1440px | 主工具页（图表 + 表格） |
| `--w-narrow` | 960px | 入口页（只放卡片，不需要宽） |
| `--w-prose` | 768px | 长说明段落（`ref-help`、`stageHelp`）上限，超宽行读起来会丢行 |
| `--w-agent` | 360px | 右侧 Agent 侧栏固定宽（现状 345，偏挤，多选列表与附件预览要换行） |
| `--w-side` | 260px | 查询页左侧表列表 |

实现：`width: min(var(--w-app), 100% - 48px); margin-inline: auto;`
**不要**用 `max-width` + `padding` 混排（现状 `.app-layout{max-width:1320px;padding:20px 24px}` 会把内容实际宽度压到 1272，1920 屏上左右空 300px 却仍要横向滚动表格）。

### 4.5 断点与响应式（与 UX 的三档对齐）

现状 `mes_workspace/static/workspace.css` **零媒体查询**，`.mes-workbench{grid-template-columns:minmax(0,1fr) 345px}` 全分辨率写死 —— 这是"永远看不清 Agent 全貌"的直接原因。本规范采纳 UX 的三档，并补上高度断点（因为主战场是 1366×768，宽度够而**高度不够**）：

| 宽度断点 | 布局 | 侧栏宽 | 页面内边距 |
|---|---|---|---|
| `≥1440px` | 双列 | `--w-agent` 360px | 24px |
| `1024–1439px` | 双列 | 300px | 20px |
| `<1024px` | 单列，侧栏 `position: static`、`height:auto` | — | 16px |

**高度断点（本产品独有，必须加）**：`@media (max-height: 820px)` → 图表高度 430→320、`--chart-h-mes` 420→320、表格上限 `calc(100vh - 420px)`、Agent 侧栏 `height: calc(100vh - 24px)`。理由：1366×768 下浏览器可视高约 660–620px，任何 520px 的图表容器都会把主操作按钮推到首屏外。

三档同时作用于：`.mes-workbench`、`.mes-query`（`<1200px` 时左栏 260→220，`<1024px` 时上下堆叠）、`index.html` 的 `.main-bottom`、`select_mode` 的 `.mode-grid`（`auto-fit minmax(300px,1fr)` 天然自适应，无需断点）。

**⚠ 已知事实（不是本方案引入的）**：旧 `workspace.css` **并非零媒体查询** —— 它末尾有 `@media(max-width:1100px){…单列…}`（简报最初写"零媒体查询"是错的，`00-BRIEF.md` §3.5 已更正）。这个 1100 断点与本方案的 1023 断点在 **1024–1100px 这 76px 区间互相矛盾**，谁生效取决于 CSS 加载顺序，完全不确定。处置：`workspace.css` 由 fe-mes 整体重写，旧 1100 规则必须删除；本方案保留 1023 不动。**任何人排查这一区间的布局异常时，先确认 1100 规则是否已被移除。**

### 4.6 粗指针兜底（车间触摸屏）

`--ctl-md: 32px` 在鼠标下是对的（一屏多一行数据），但车间触摸屏的实际可用线是 44px。WCAG 2.2 AA 只要 24×24 —— 技术上达标，但"技术上达标"和"戴手套点得中"是两件事。

`tokens.css` 已补 `@media (pointer: coarse)`，实现纪律三条：
1. **只用 `min-height: 44px`，不碰 `height` / `padding` / 字号**。`min-height` 在布局上优先于 `height`，所以 32px 控件自动长到 44px，且不必用 `!important` 去跟兼容层 (0,6,1) 的选择器抢特异性。
2. **桌面密度零变化** —— 该媒体查询在鼠标设备上不匹配，1366×768 笔记本的行数一个不少。
3. **显式排除** `textarea` 与 `select[multiple]`（它们已有 72px / 96px 的 min-height，被 44 覆盖反而变矮）、`select[size]`（listbox）；`.btn-sm` 给 40px 而非 44（表格工具条里 44 会挤掉一行）；**表格行不加高**（行不是点击目标，加高只是白白浪费触屏可见行数）。

### 4.7 暗色模式：只作用外壳，图表保持浅色（决策）

**采用「暗色外壳 + 浅色数据卡片」，本阶段不激活。** 理由：服务端图表（Plotly / matplotlib）的坐标轴、网格线、背景色写在 Python `layout` 里，`{{ … | safe }}` 注入的 SVG 拿不到我们的 token；要做暗色图表必须改 Python（当前禁止）。与其等"一张纯白图表块砸在暗底上"，不如把它定义成设计语言的一部分 —— **暗色界面里的数据卡片就是浅色"纸"**。仪器类产品有先例（示波器、监护仪的读数窗常为亮底），可读性也不受损。

落地契约（已生效，与是否暗色无关）：`.plot` / `.force-plot` / `.mpl-chart-wrap` / `.mpl-chart` 一律 `background: var(--surface-1)`，**永不使用 `--surface-app`**。
激活前置条件（三条，缺一不可，已写入 `tokens.css` §2 注释）：
1. `styles.css` / `workspace.css` 硬编码颜色清零（当前仍有约 20 处 `#fff` / `#f2ede3`，硬开会得到"一半暗一半亮"的斑驳界面，比不做更糟）；
2. `<html>` 加 `color-scheme: light dark`；
3. 解除"图表容器钉 `#ffffff`"那条规则的注释（因为暗色下 `--surface-1` 会变成 `#1a1f24`）。

**不动的一处**：`index.html` 的 tab 显隐是内联 `style="display:none"` + `.tab-panel.active`，响应式规则里**绝不能**对 `.tab-panel` 写 `display`，否则会绕过 JS 的层级控制。

---

## 5. 组件视觉规范

> 状态命名统一：default / hover / active(pressed) / focus-visible / disabled / loading。
> 过渡统一：`transition: background-color var(--dur-2) var(--ease), border-color var(--dur-2) var(--ease), color var(--dur-2) var(--ease);`

### 5.1 按钮（三级 + 尺寸档）

**结构**：`display:inline-flex; align-items:center; justify-content:center; gap:6px;`
无图标时不占位；有图标时图标 14×14（`svg` 继承 `currentColor`，`stroke-width:1.75`）。

| 变体 | 默认 | hover | active | disabled |
|---|---|---|---|---|
| `.btn-primary` | bg `#0f7c6e`，字 `#fff`，border `1px #0c6b5f` | bg `#0c6b5f` | bg `#0a574e` | bg `#e2e8ee`，字 `#a7b1bc`，border 透明 |
| `.btn-secondary` | bg `#fff`，字 `--text-primary`，border `--border-default` | bg `--surface-subtle`，border `--border-strong` | bg `#eef1f4` | bg `--surface-sunken`，字 `--text-disabled` |
| `.btn-ghost` | bg 透明，border 透明，字 `--text-secondary` | bg `--surface-subtle`，字 `--text-primary` | bg `#eef1f4` | 字 `--text-disabled` |
| `.btn-danger` | bg `#fff`，字 `--danger-fg`，border `--danger-border` | bg `--danger-bg` | bg `#fbe3e0` | 同 secondary |

尺寸：`.btn-sm` 28px / `0 10px` / 12px 字；`.btn`（默认）32px / `0 12px` / 13px 字；`.btn-lg` 36px / `0 16px` / 14px 字。

**焦点态（所有按钮）**：`:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }` —— 明确、可见、不依赖颜色深浅。
**loading**：保留原文案、右侧加 12px 圆环 spinner（`border 2px` + 顶部色 `--accent`，`0.7s linear infinite`），`pointer-events:none`，容器 `min-width` 固定避免抖动。**不要**把按钮换成"加载中…"然后宽度跳变。

**三档视觉落差矩阵（回应"不能只差一点点边框深浅"）**
三档不是靠描边深浅区分，而是靠**三个不同的视觉通道**（填充 / 描边 / 文字色）分层，任两档之间至少 2 个通道不同：

| | 填充 | 描边 | 文字 | 与其他档的差异通道数 |
|---|---|---|---|---|
| `.btn-primary` | **实心青绿** `#0f7c6e` | 同色系深一档 | 反白 `#fff` | 对 secondary 3 个；对 ghost 3 个 |
| `.btn-secondary` | 白 `#fff` | 1px `--border-default` | `--text-primary` | 对 ghost 2 个（填充+描边） |
| `.btn-ghost` | **无填充**（透明） | **无描边** | 次级灰 `--text-secondary` | 基准 |
| `.btn-danger` | 白 `#fff` | 1px `--danger-border` | 红 `--danger-fg` | 与 primary 差 **色相**（唯一允许的第二种强色） |

配套纪律：`.btn-danger` **永远不与 `.btn-primary` 相邻**（同一 flex 行内至少隔 1 个元素或 1 条分隔线）。现状 `清除全部`（红橙渐变）与三个导出按钮并排、同权重、同视觉高度 —— 这是摘要栏最刺眼的一处，本轮必须消除。
另外：**前置条件不满足时必须 `disabled`，不能靠"点了再报错"**（示功面板的"导出/引用"在没有数据时点击必报错，应改为 `disabled` + 旁边常驻 hint 说明原因）。禁用不隐藏，保持布局稳定。

**「不可用」与「进行中」必须分开（回应 UX 第 4 条 + lead 的 handle() 事实）**

代码事实：`workspace.js` 的 `handle(element, event, action)` 是全站**唯一**交互入口（60+ 处调用），它在 `await action()` 期间把该表单/按钮下所有 `<button>` 设为 `disabled`，`finally` 再恢复 —— 即"执行中"**必然**是 `:disabled`。所以不能走"把 disabled 换成 aria-busy"那条路（会失去防重复提交，且 `pointer-events:none` 拦不住键盘 Enter 触发的 submit）。

**采纳方案：disabled 保留 + aria-busy 叠加，由 CSS 恢复配色。**

```js
// handle() 内，两处各加一行（纯增量，零行为变更）
buttons.forEach(b => { b.disabled = true;  b.setAttribute("aria-busy", "true"); });
// finally:
buttons.forEach(b => { b.disabled = false; b.removeAttribute("aria-busy"); });
```

| 状态 | 选择器 | 视觉 | 对比度 |
|---|---|---|---|
| 真不可用（前置条件不满足） | `:disabled` (0,2,0) | bg `--surface-sunken`，字 `--text-disabled #909ba7`，无描边，`opacity:1`（**不叠 opacity，避免双重衰减**），`cursor:not-allowed` | **2.5:1** —— 依据 WCAG 2.1 SC 1.4.3 对 inactive 控件文字的豁免。这里**刻意不做到 3:1**：一旦提亮到 3:1，"禁用"与"可用"就不再可辨，反而伤害可用性判断 |
| 执行中（60s 长任务） | `.btn-x[aria-busy="true"]:disabled` (0,3,0) | **恢复该变体正常配色** + 12px spinner（`currentColor`）+ `cursor:progress` | 完全可读（primary 白字 5.1:1、secondary 主文字 16.6:1） |
| 全局长任务 | `#busy-overlay` | 整页遮罩（§5.8），按钮不受影响 | — |

**优先级规则（`tokens.css` 已实现，四种变体各自恢复）**：
```css
.btn-primary[aria-busy="true"]:disabled { background: var(--accent); color: #fff; border-color: var(--accent-hover); }
.btn-secondary[aria-busy="true"]:disabled,
.btn[aria-busy="true"]:disabled          { background: #fff; color: var(--text-primary); border-color: var(--border-default); }
.btn-ghost[aria-busy="true"]:disabled    { background: transparent; color: var(--text-secondary); border-color: transparent; }
.btn-danger[aria-busy="true"]:disabled   { background: #fff; color: var(--danger-fg); border-color: var(--danger-border); }
/* MES 里大量无 class 的裸 <button> 同样要恢复（见 compat 层） */
```
这样"不可用 = 灰、进行中 = 原色 + 转圈"，两种状态在同一条横幅里同时出现也不会混淆。**给 UX 复核的结论**：禁用态 2.5:1 是刻意选择且已书面说明依据，不需要改色值。

**层级纪律（这是本次最重要的按钮改造）**：
- 一个视图（一个 panel / 一个 tab / 一个表单）内 **`primary` 最多 1 个**。
- 其余全部 `secondary`，并**优先降为 `ghost`**。现状主页面 `.btn-secondary` 出现 27 次、MES 里 20+ 个无 class 的 `<button>`，需要按"用户此刻真正想做什么"重新分档：
  - 主工具页：`开始分析` = primary；`追加到当前分析` = secondary；`导出 HTML/CSV/ZIP`、`画选中文件`、`删除选中`、`刷新当前图表`、`添加自定义列`、`固定首列`、`复制数据`、分页 = **ghost**（或 sm secondary）。
  - 主工具页 `清除全部` = `.btn-danger`（白底红字），**不再是红橙渐变**（现状它与导出按钮并排、还带彩色阴影，是最刺眼的问题）。
  - MES 查询页：`执行只读查询` = primary；`导出 CSV`/`交给 SQL 助手`/`查看字段`/`填入查询` = secondary/ghost。
  - MES 流水线页：`保存草稿` = primary；`运行并验证` = secondary；`发布` = secondary + 仅 admin 可见（有 `.admin-only` 的 `hidden` 机制，样式勿覆盖 `display`）。
- 图标字符（`▶ ＋ ⬇ ↕ ×`）跨平台字形不一致（Windows 会落到 Segoe UI Symbol，Linux 落到 DejaVu），**建议替换为内联 SVG**；若本轮不改 HTML，则统一 `font-family: var(--font-mono); font-size: 11px; opacity:.7`，弱化为符号而非图标。

### 5.2 输入框 / 选择器 / 文本域 / 复选框

| 控件 | 默认 | hover | focus | disabled |
|---|---|---|---|---|
| `.input` / `select` | h32，bg `#fff`，border 1px `--border-input`，r 4，pad `0 10px`，13px | border `--border-strong` | border `--border-focus` + `box-shadow: 0 0 0 3px var(--accent-ring)` | bg `--surface-sunken`，字 `--text-disabled`，cursor `not-allowed` |
| `.textarea` | 同上，pad `8px 10px`，`min-height:72px`，`resize:vertical`，`line-height:1.6` | 同 | 同 | 同 |
| `.textarea.code` | + `font-mono 12.5px`，`tab-size:2`，bg `--surface-code` | 同 | 同 | 同 |
| `select`（单选） | `appearance:none` + 内联 SVG chevron（data URI）+ `padding-right:28px` | 同 | 同 | 同 |
| `select[multiple]` | 用 listbox 视觉：h 由 `size` 决定，border 同，`option { padding: 4px 8px }`，`option:checked { background: --accent-subtle; color: --accent-fg }` | — | 同 | — |
| checkbox / radio | `accent-color: var(--accent); width:15px; height:15px` | — | `outline:2px solid var(--accent); outline-offset:1px` | `accent-color: #b9c3ce` |

**关于原生 checkbox**：本产品的 HTML 里 checkbox 直接嵌在 `<label>` 文案里（`<label><input id="accountActive" type="checkbox" checked>启用</label>`），没有包裹结构可做自定义控件。因此**统一用 `accent-color`**（纯 CSS、离线安全、Chrome 93+/Edge/Firefox 支持），而不是自绘。理由：自绘需要改 HTML 结构 + 大量伪元素，收益（更精致的勾）远低于风险（`#accountActive` 等状态读不到）。这是"约束换稳定"的取舍，明确记录。

**标签排向需要双保险（UX 复核结论）**：MES 表单 label 默认是「标签在上、控件在下」的竖排（`flex-direction: column`），但 4 个复选框标签（`#autoRefresh` `#accountActive` `#chatAutoScope` `#chatUseDraft`）必须横排，否则勾选框会叠在文字上方、这些密集表单字段高度翻倍。两条路**都要做**：
- `tokens.css` 已写 `.mes-layout label:has(input[type="checkbox"])` → 横排；
- 但 `:has()` 需 Chrome 105+ / Safari 15.4+ / Firefox 121+，企业环境锁旧版时会静默退化成竖排。因此**必须同时**给这 4 个 label 加 `class="label-inline"`（该类已在 `tokens.css` 提供同等规则）。加 4 个 class 的成本≈0，是唯一可靠的兜底。

**表单字段组织（MES 页的关键改造）**：
现状 `.mes-layout label { display:block; margin:10px 0 }` 让 20+ 控件各自独占一行，一屏只能看到 4 个字段。改为两级：
- `.actions`（已存在，flex）内的 `<label>` → **内联字段组**：`display:inline-flex; flex-direction:column; gap:4px; font-size:12px; color:--text-secondary;`，控件宽度按语义定（时间 185px / 下拉 180px / 文本 220px），**控件不设 `width:100%`**。
- 独立 `<label>`（如"看板名称"、"Oracle 11g SQL"）→ 块级字段：`display:block`，标签在上（12px 次级灰），控件占满容器。
- 字段组之间 16px，字段内 label↔控件 4px，同类字段 miss 时用 `grid` 而非 magic margin。

### 5.3 表格（本产品的胜负手）

**容器**：`.table-scroll` / `#datatable-wrap` / `#summary-table-wrap` → `border:1px solid var(--border-default); border-radius: var(--r-sm); background:#fff; overflow:auto; overscroll-behavior:contain;`

| 部位 | 规格 |
|---|---|
| `table` | `border-collapse: separate; border-spacing: 0; width:100%; font-size:13px;` |
| `thead th` | h 34，`bg --surface-sunken`，字 12px/600，`color --text-secondary`，`letter-spacing:.02em`，`padding: 0 10px`，`border-bottom:1px solid --border-default`，`position:sticky; top:0; z-index:2` |
| `tbody td` | h 32，`padding: 0 10px`，13px，`color --text-primary`，`white-space:nowrap`，`border-bottom:1px solid --border-subtle` |
| 斑马 | `tbody tr:nth-child(even) > td { background: var(--surface-stripe) }` |
| 行 hover | `tbody tr:hover > td { background: var(--surface-hover) }`（120ms，仅背景色） |
| 行选中 | `tr.is-selected > td { background: var(--accent-subtle) }` + 首列 `inset 2px 0 0 var(--accent)` |
| 判定失败行 | `tr.bad > td { background:#fdf6f5 }`，`tr.bad > td:first-child { box-shadow: inset 2px 0 0 var(--danger) }` |
| 数值列 | `text-align:right; font-variant-numeric: tabular-nums` |
| 粘性首列 | 见下方「十字冻结」专条 |

**十字冻结（sticky 表头 + sticky 首列）的实现纪律**（回应 UX 的表格要求）

冻结首列**不能**用 `background: inherit` —— `<tr>` 本身没有背景，`inherit` 得到 transparent，横向滚动时下层文字会透出来。正确做法是**让每条背景规则同时命中首列**，即：给 `td` 建立「默认白 → 斑马 → hover → 选中 → 失败行」五条有序规则，每条都作用于 `td`（而非 `tr`），这样 `td:first-child` 天然带着正确且不透明的底色，只需再补 `position: sticky; left: 0; z-index: 3`。

```css
/* 顺序即优先级（同特异性，后者胜），不可调换 */
.table tbody td                     { background: var(--surface-1); }      /* 1 默认 */
.table tbody tr:nth-child(even) td  { background: var(--surface-stripe); } /* 2 斑马 */
.table tbody tr:hover td            { background: var(--surface-hover); }  /* 3 悬浮 */
.table tbody tr.is-selected td      { background: var(--accent-subtle); }  /* 4 选中 */
.table tbody tr.bad td              { background: #fdf6f5; }               /* 5 失败行 */
.table tbody td:first-child { position: sticky; left: 0; z-index: 3;
  box-shadow: 1px 0 0 var(--border-default); }                             /* 仅定位，不抢背景 */
.table thead th             { position: sticky; top: 18px; z-index: 2; }   /* 18px 见下方细节 1 */
.table thead th:first-child { left: 0; z-index: 4; }                       /* 表头首列最高 */
```

**必须尊重既有的 `.pin-first-col` 开关**：`index.html` 有 `togglePinnedFirstCol()` 给表格加/删 `pin-first-col` class，所以**主工具页的冻结首列只能挂在 `.summary-table.pin-first-col` / `#data-table.pin-first-col` 上**，不能无条件开启，否则"固定首列：开/关"按钮失去意义。MES 的示功宽表（`#forceTable` 内 JS 生成的表）没有这个开关，可恒定冻结。

背景色细节：冻结首列**必须**是不透明纯色，且表头首列要用 `--surface-sunken`（不能沿用 `td` 的白色），否则横向滚动时表头首列会与表体首列出现色带断层。
| 空态 | `.no-data` 居中、13px `--text-tertiary`、`padding: 32px 0` |

**三个必须处理的实现细节**：

1. **粘性表头的偏移量**。现 `styles.css` 用 `top: 18px` 给 `#data-table thead th` 让位给 `.table-scroll-top-wrap`（14px 顶部滚动条 + 4px 间距）。这个机制必须原样保留 —— 新的表头规则要沿用 `top: 18px`，否则横向滚动条会盖住表头第一行。**改表格样式时不要动 `.table-scroll-top` 系列**。
2. **`border-collapse: separate` 是必要的**。`collapse` 模式下 Chrome 在 sticky 元素上会丢失 `border-bottom`（表头滚动时下缘线消失），改用 `separate` + 每格 `border-bottom` 可稳定绘制。
3. **数值列对齐：有 class 才精确对齐，无 class 宁可不对齐**（本条经前端验收后**推翻了初版方案**）。
   初版我用 `nth-child(n+4)` 推断 `#summary-table` 的数值列，**这是错的**。实测列序（`app.py:1709`，手写字符串拼接）：
   ```
   ① checkbox ② 文件名 ③ 阻尼力列（数量随 SUMMARY_DAMPING_COLS 可变）
   ④ 测试日期 ⑤ 原始数据行数 ⑥ 速度组数 ⑦ 特征曲线列数 ⑧ 自定义列
   ```
   - 第一个阻尼力列是**第 3 列** ⇒ `n+4` **漏掉它**；
   - 「测试日期」是**纯文本**且位置浮动（阻尼列只有 1 个时它就是第 4 列）⇒ **被右对齐**。
   - 换成 `n+3` 只是换个错法：多列阻尼时日期照样被右对齐。
   **结论**：在"列数可变 + td 无 class"的条件下，任何 `nth-child` 方案都是猜。该规则已从 `tokens.css` 删除。
   **现行做法**：prod 模式服务端有 class（`<th class="damping-col-header">` / `<td class="damping-col-cell">`），由 `styles.css` 的 class 选择器精确对齐；示功模式无 class，**不做右对齐**。宁可数字不齐，也不把「测试日期」右对齐这种错误呈现给用户。
   `#data-table` 的 `nth-child(n+2)` 同理有缺陷（prod 模式下 `prod_row` 的文本列会被误对齐），**已一并删除**。现状：两张表在 `tokens.css` 中均无数值列对齐规则；只有 prod 模式靠服务端 class 精确对齐。

**性能红线（5 万行）**：`tbody tr` 上**禁止** `transition` / `box-shadow` / `transform`；hover 只改 `background-color`。不要给行加 `:hover { box-shadow }`（每行一个绘制层）。不要用 `content-visibility:auto`（与 sticky 表头冲突，会出现空白行）。不要用 `backdrop-filter`（车间/远程桌面下会明显掉帧）。

### 5.4 卡片

**应用卡片**（`.mode-card`，入口页）：
`bg #fff; border 1px --border-default; r 8; padding 20px; display:flex; flex-direction:column; gap: 12px;`
- hover（仅当卡片整体可点）：`border-color: --border-strong` + `box-shadow: var(--shadow-sm)` + `translateY(-1px)`，160ms。
- **不可点的卡片禁止 hover 位移**（现状 MES `dashboard-block` 是 `<button>`，可点，但主工具页的 `.mode-card` 不可点，要区分）。
- 卡片高度在网格内一致：`grid` + `align-items: stretch`，`p` 区 `flex: 1`，**删掉 `.mode-card p { min-height:38px }` 这种硬撑**（多行中文会溢出）。

**看板块**（`.dashboard-block`，MES 已发布看板）：
`bg #fff; border 1px --border-default; r 8; padding 16px;`
- `h3` 12px/600 `--text-secondary`（不是 16px 大标题 —— 看板块的标题是"标签"不是"章节"）；
- `.metric strong`：26px/600 `--text-primary` + `tabular-nums`；
- `.table` / `.plot` 子块贴边：卡片 `padding: 12px 12px 0`，让表格左缘与卡片描边距 12px；
- `.dashboard-grid`：`grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px;`

### 5.5 Tab 导航（两套，不可统一）

**(A) MES 顶部模块切换**（`.mes-tabs`，4 个模块）+ **MES 阶段切换**（`.stage-tabs`，5 个步骤）→ **分段控件（segmented control）**
```
容器: bg --surface-sunken; border 1px --border-default; r 6; padding 3px; display:inline-flex; gap:2px
按钮: h 28; padding 0 12px; r 4; 13px/500; color --text-secondary; bg transparent; border 0
  hover → bg rgba(255,255,255,.6); color --text-primary
  .active → bg #fff; color --text-primary; font-weight 600; box-shadow: var(--shadow-xs); border 1px --border-default
```
理由：模块切换是"在几个互斥视图间切换"，分段控件是当下最无歧义的表达；现状是 4 个同样式的普通按钮 + `active` 只换背景色，看不出"当前在哪"。
**务必保留机制**：显隐靠 `hidden` 属性（`el.hidden = el.id !== id`），`.active` **只用于按钮高亮**。不要改成 `.active` 控制显隐。

`.stage-tabs` 是线性流程（1→5），额外加：`::before` 序号保留原文本（"1 数据读取"已带数字），激活态用 accent 文字 + 白底；**不要**给非激活阶段加禁用感（用户可自由跳转）。

**(B) 主工具横向标签页**（`.tabs-nav` / `.tab-btn`，5 个）→ **下划线式**
```
nav: border-bottom 1px --border-default; display:flex; gap: 4px; padding: 0 4px
btn: h 40; padding 0 12px; bg transparent; border 0; border-bottom 2px solid transparent;
     margin-bottom: -1px; 13px/500; color --text-secondary; r 0(顶部不需要圆角)
  hover → color --text-primary（不加背景色 —— 现状 #f5f0e8 的米色块是噪音）
  .active → color --text-primary; font-weight 600; border-bottom-color --accent
  :focus-visible → outline 2px accent, offset 2px
```
理由：tab 与下方内容共享一条边框（现状 `.tab-panel{border-top:none}` 已有此意图），必须做成"一条线切分"而不是"米色胶囊 + 下划线"混用。删掉 `border-radius:10px 10px 0 0` 和 `background:var(--panel)`。
配套：`.tab-panel` 紧接 nav 时 `border-top: 0; border-radius: 0 0 var(--r-lg) var(--r-lg)`；注意 `index.html` 的 tab 是 `class="tab-panel active panel"`（双类），`.panel` 的边框会叠上来 → 必须在 compat 层显式覆盖（已写入 tokens.css）。

### 5.6 Badge / 状态点 / Notice

**`.badge`**：`display:inline-flex; align-items:center; height:20px; padding:0 7px; r 4; font-size:11px; font-weight:600; letter-spacing:.02em;`
- 默认（青绿系）：bg `--accent-subtle`，字 `--accent-fg`，border 1px `--accent-border`
- `.badge--neutral`：bg `--surface-sunken`，字 `--text-secondary`，border `--border-default`（"Web 版"用这个，因为它不是状态）
- `.badge--warning / .badge--danger / .badge--success` 对应语义色（类名与 `tokens.css` 一致，`warning` 不缩写）。
**圆角用 4px 不用 999px**：pill 在密集文字行里会显得圆润幼稚；4px 与表格容器同一语汇。

**`.status-dot`**：`6px` 圆 + `border-radius:999px`，`margin-right:5px`，`vertical-align: middle`。
- 进行中：`background: --warning` + `box-shadow: 0 0 0 3px var(--warning-bg)`（不用脉冲动画，极易在低端屏闪烁）
- 已连接：`--success`；离线/未启动：`--text-disabled`
必须与文字同现（如"本地解密助手状态：已连接"）。

**`.notice` / `#notice` / `.alert`**（三处统一成一套视觉，保留三种语义）：
```
padding: 10px 12px; r 6; font-size: 13px; line-height: 1.55;
border: 1px solid <bg-border>; background: <bg>; color: <fg>;
左侧 3px 实心条（用 inset box-shadow 实现，避免影响内边距计算）
```
- 默认（neutral/info）：`--info-bg / --info-border / --info-fg`
- `.is-error` / `#notice.error` / `.alert` 走 warning 或 danger（`.alert` 是 flash 提示，用 warning）
- `#notice` **不要 `position: sticky`**（回应 UX 第 3 条，**选方案 (a)：占位式，参与文档流**）。它现在是 `sticky; top:0; z-index:10`，与 `.agent-panel{sticky; top:12px}` 打架，且会压住首行字段。改为页面流内的普通块（`margin: 0 0 12px`），`role="status" aria-live="polite"` 已足够提示。
  **为什么不选 (b) 调整侧栏偏移**：① 侧栏偏移会随通知出现/消失而变，sticky 元素跳动，破坏"侧栏始终贴着视口顶"的稳定性；② 通知是**必须被读到**的内容，让它覆盖任何可交互控件都会违反 WCAG 2.4.11（焦点不得被遮挡）—— 通知盖住侧栏第一行控件时，键盘用户 Tab 到那个控件会看不见焦点；③ 方案 (a) 让通知与内容互不影响，z-index 冲突彻底消失，也不需要给任何组件加补偿量。这是"少一个约束"而非"多一个规则"。
- **全站 z-index 阶梯（唯一权威，禁止各组件自造数值）**：

  | Token | 值 | 用途 |
  |---|---|---|
  | `--z-sticky` | 10 | 页面级 sticky 工具条、Agent 侧栏 |
  | `--z-table-head` | 20 | 表格 `thead th`（在 `.table-scroll` 内的局部层叠上下文里，不需要 1000 级） |
  | `--z-table-col` | 21 | 冻结首列 |
  | `--z-dropdown` | 100 | 原生/自定义下拉、Pickr 浮层 |
  | `--z-overlay` | 1000 | `#busy-overlay` |
  | `--z-toast` | 1100 | 未来 toast |

  注意：`#busy-overlay` 现状是 2000，降为 1000 后仍是最高层，但**必须**在 `.table-scroll`（`overflow:auto` 会自建层叠上下文）之类容器之外，否则会被裁剪 —— 它已经在 `body` 末尾，无风险。
- **不能只靠颜色区分成功/错误**（回应 UX 第 4 条末项）。消息正文由 JS `textContent` 写入，不含前缀。纯 CSS 方案是给 `.notice` 加一个视觉标签：`#notice.error::before { content: "错误"; }` / `#notice:not(.error)::before { content: "成功"; }`，渲染为 20px 高的 `.badge` 样式 chip（`display:inline-flex; height:18px; padding:0 6px; margin-right:8px; font-size:11px; font-weight:600; border-radius:2px`）。
  **风险**：CSS 生成内容对屏幕阅读器支持不一致，且若后端消息本身带"错误："会重复。→ 若前端本轮能改 JS，**优先在 JS 侧加前缀**（一行）；CSS 方案作为兜底，启用前请 grep 一遍后端消息，确认无自带前缀。
- `.local-agent-hint`、`.upload-hint`、`.ref-help`、`.hint`、`#forceSummary`、`#connectionStatus` 统一为 L5 层：13px / `--text-tertiary` / `line-height:1.6` / `margin: 6px 0 0`（**不再各自定义 font-size / color**）。这是消除"吵"的最大单点改动 —— MES 页有 9 处这类文案，目前它们和正文完全同级。

**`.tag`**：`height:22px; padding:0 8px; r 4; bg --surface-sunken; color --text-secondary; border 1px --border-subtle; font-size:12px` —— 用于"仅特征曲线"这类限定词。

### 5.7 折叠面板 `details / summary`

这是"不丢信息"的主要载体（现状 `mes.html` 有 5 处，主工具页 `rule-notes` 等也有）。

```css
details { border-top: 1px solid var(--border-subtle); padding-top: 12px; }
summary {
  list-style: none; cursor: pointer;
  display: flex; align-items: center; gap: 8px;
  padding: 6px 0; font-size: 13px; font-weight: 600; color: var(--text-secondary);
}
summary::-webkit-details-marker { display: none; }
summary::before {                     /* 内联 SVG chevron，data URI，零网络 */
  content: ""; width: 12px; height: 12px; flex: 0 0 12px;
  background: currentColor;
  mask: url("data:image/svg+xml,...") center/12px no-repeat;   /* 详见 tokens.css */
  transform: rotate(-90deg); transition: transform var(--dur-2) var(--ease);
}
details[open] > summary::before { transform: rotate(0deg); }
summary:hover { color: var(--text-primary); }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 2px; }
```
- 内容**不缩进**（内容里常放大表格，缩进会压缩可用宽度）。用 `padding: 4px 0 12px` 与 summary 分离。
- `details[open]` 的 `summary` 保持次级灰而不是变黑：打开是常态，不需要额外强调。
- **禁用** `details` 的默认三角（不同浏览器形态差异大）。

### 5.8 空状态与加载态

**空状态 `.empty-state`**：容器 `padding: 40px 16px; text-align:center;`
- 图形：24×24 内联 SVG 单线图标（无填充），`stroke: var(--border-strong)`；
- 主文案 13px/600 `--text-secondary`；副文案 13px `--text-tertiary`；
- **禁止**插画、彩色 emoji、"暂无数据"之外的卖萌文案。工程工具的空态写"当前筛选下没有记录"。
- 现有 `.no-data`（斜体）改为非斜体（中文斜体是伪斜体，很难看）。

**加载态**：
- 表格内：`thead` 正常渲染，`tbody` 内放 3 行"骨架条"（`height:12px; background:--surface-sunken; border-radius:2px`），**不做 shimmer 动画**（长任务 + 动画 = 卡顿，且 shimmer 是营销页语汇）。
- 全局：沿用 `#busy-overlay` / `.busy-card`，但改为 `background: rgba(27,32,39,.28)`、卡片 `bg #fff; r 8; box-shadow: var(--shadow-lg); padding: 16px 20px`，spinner 22px/2px 边框、顶色 accent、0.7s linear。**去掉模糊/毛玻璃**。

### 5.9 右侧 Agent 侧栏

结构问题优先于配色：现状整个 `.agent-panel` 是一个 `overflow:auto` 的 sticky 面板，**输入框会随滚动跑走**，而对话是无限增长的 → 用户写完长需求后找不到发送按钮。改为固定头/滚动中/固定尾：

```
.agent-panel {
  position: sticky; top: 16px;
  height: calc(100vh - 32px);
  display: flex; flex-direction: column; gap: 12px;
  padding: 14px 14px 12px;
  background: #fff; border: 1px solid var(--border-default);
  border-radius: var(--r-lg); overflow: hidden;   /* 由子元素滚动 */
}
.agent-panel #chat { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
.agent-panel #chatForm { flex: 0 0 auto; border-top: 1px solid var(--border-subtle); padding-top: 10px; }
```
（`min-height: 0` 是 flex 子元素能滚动的关键，漏了就不滚 —— 常见坑。）

其它规范：
- 面板标题 `h2` 降为 **12px/600 `--text-secondary` + 状态点**，不再与主区 `h2` 同级（现状主区与助手都是 `.panel` + 同样大的 `h2`，助手在抢注意力）。
- 作用域/引用等 6 个控件收进一个 `.agent-config` 分组（`bg --surface-subtle; r 6; padding 10px; gap 8px`），让"对话"成为视觉主体。
- **对话气泡 `.chat-message`**（JS 写入 `chat-message ${role}`）：
  - 通用：`padding: 8px 10px; r 6; font-size: 13px; line-height: 1.6; max-width: 100%; white-space: pre-wrap;`
  - `user` 侧：`bg --accent-subtle; border 1px --accent-border; color --text-primary;`（**不用反色青绿实心块**：长段中文反白在 13px 下阅读疲劳，且会让侧栏变成一条绿带）
  - 助手侧：`bg #fff; border 1px --border-default; color --text-primary;`
  - 系统/错误：`bg --surface-sunken; color --text-tertiary; font-size 12px;` 错误用 `--danger-bg/--danger-fg`。
  - 气泡之间 `gap: 8px`；同角色连续气泡合并间距为 4px（用 `+ .chat-message` 选择器做不到区分角色，故统一 8px 即可，不追求 IM 级细节）。
- **拖放区 `#chatDrop`**：`padding: 14px; border: 1px dashed var(--border-input); r 6; bg --surface-subtle; color: --text-tertiary; font-size 12.5px; text-align: center;` hover → `border-color: --accent; color: --accent-fg; bg: --accent-subtle;`；`:focus-visible` 聚焦环（它带 `tabindex="0"`，必须可见）。
- **附件预览**：`#chatPreviews img { width:72px; height:72px; object-fit:cover; border-radius: var(--r-sm); border:1px solid var(--border-default) }`；`.attachment-link` 改为 chip：`display:inline-flex; height:24px; padding:0 8px; r 4; bg --surface-sunken; font-family: var(--font-mono); font-size:11.5px; max-width: 100%; overflow:hidden; text-overflow:ellipsis;`。
- 多选列表 `#chatFiles` / `#chatReferences`（`multiple size=3/4`）：**不要**撑满宽度导致侧栏被压，`width:100%` 但 `height` 由 `size` 决定；`option` 行高 22px。
- `.agent-endpoint`（JS 生成）：复用 `.hint` 视觉 + `font-mono 11.5px`。

### 5.10 MES 页面内特殊块

- `#forceTable`（示功明细，6 列）：遵循 §5.3，`max-height: 520px`（与 `.table-scroll` 的 480 统一为一档，现状 3 个不同上限）。前 3 列（单品码/设备/电流）是标识类 → `font-mono 12px` + `bg --surface-sunken`（现状 `#faf9f4` 暖色底，改冷）。
- `#forcePlot` / `.plot`：`min-height: 420px`（现状 520，1366×768 下超出一屏）；图表外框 `border:1px solid --border-subtle; r 4; bg #fff`。
- `#forceWarnings`（标准化检查）：`max-height: 320px; overflow:auto;` + 判定行沿用 `.good/.bad`。
- `.table-scroll` 里嵌 `.table-scroll`（`#forceTable` 本身带 `table-scroll` class）→ 只允许外层滚动，内层 `overflow: visible`（现状 `styles.css` 已对 `#summary-table-wrap .table-scroll` 做了同样修正，需对新容器复制）。

### 5.11 Plotly / 服务端图表 HTML 的边界

`{{ main_curve_html | safe }}` 注入的 Plotly 图有自己的内联样式（字体、坐标轴、网格线颜色），**结构不可改**。纯 CSS 能做的只有三件事（已写入 tokens.css）：

```css
.js-plotly-plot .plotly text, .main-svg text { font-family: var(--font-sans) !important; }
.js-plotly-plot .main-svg { background: transparent !important; }
.mpl-chart { border: 1px solid var(--border-subtle); border-radius: var(--r-sm); background: #fff; }
```
坐标轴线色、网格线色在 Plotly layout 里（Python 侧），本轮不动。**后果**：图表内部灰度与新版 UI 有轻微色偏（Plotly 默认 `#444`/`#eee`），视觉上是可接受的。若后续要完全统一，需要 Python 侧改 `layout.font.color` / `xaxis.gridcolor`，属下一轮范围。

---

## 6. 三页布局方案

### 6.1 `select_mode.html` —— 入口：3 秒内选对

**视觉重心**：模式卡片网格必须落在 1366×768 的首屏内。

**现状问题**
1. `.app-header` 是带边框 + 渐变 + 14px 圆角的大盒子，视觉权重高于"选择"这个任务本身。
2. 「加密 Excel 支持」面板（3 个下载按钮 + 3 段技术说明 + 状态行）排在卡片**之前**，把主任务推到折叠线以下。这是低频功能抢占高频位置。
3. `.mode-card p { min-height:38px }` 硬撑高度，卡片仍不齐；按钮在卡片内位置不固定。
4. 页面内同级 `btn-primary` 有 3–4 个（3 个下载是 `btn-secondary`，但每张卡都有一个 primary），主次不分。
5. `mode-select-page` 最大宽 980px，单列堆叠。

**解法**
```
[ 顶部条 ]  阻尼力可视化工具  ·  v1.2.3            （h1 22px/600 + 版本 12px mono 次级灰，无边框无背景，下 1px 分隔线）
[ 提示条 ]  flash messages（如有）                （.notice，内联，不 sticky）
[ 卡片网格 ] grid: repeat(auto-fit, minmax(300px, 1fr)); gap 16px
   ┌────────────────────┐  ┌────────────────────┐  ┌────────────────────┐
   │ 内联SVG 20px 图标   │  │                    │  │                    │
   │ 标题 18/600         │  │ ...                │  │ ...                │
   │ 说明 13/次级 2–3 行 │  │                    │  │                    │
   │ 限定词 .tag         │  │                    │  │                    │
   │ ────────────────    │  │                    │  │                    │
   │ [ 进入 ] btn-lg     │  │                    │  │                    │
   └────────────────────┘  └────────────────────┘  └────────────────────┘
[ 折叠区 ]  details「加密 Excel 与本地助手」        （全部原文案保留在内部，含 3 个下载链接与状态行）
```
- 卡片：`display:flex; flex-direction:column;` 说明区 `flex:1`，按钮区 `margin-top:auto` + 顶部 1px 分隔线 → **卡片等高、按钮同行对齐**。
- 「当前已选择」：不用单独一行文字，改为卡片 `border-color: --accent-border` + 标题右侧 `.badge--success`「当前」。避免布局跳动。
- 页面宽 `--w-narrow`（960px），`padding: 32px 24px 48px`。
- 删掉 body 的暖色 radial-gradient；`decrypt-agent-panel` 保留全部内容但折叠。

### 6.2 `mes.html` —— 工作台：主区是数据，助手是副驾

**视觉重心**：主区表格/图表吃掉 75% 宽度和全部注意力；Agent 侧栏是"可选的第二只手"。

**现状问题**
1. **表单铺开**：`.mes-layout label{display:block;margin:10px 0}` + 控件 `padding:9px` → 每个字段独占一行，`forcePanel` 7 个字段 + 2 个 textarea + 3 个下拉 → 首屏（768 高）只看到 4–5 个控件，而"读取 MES 并生成看板"按钮在第 3 屏。
2. **三处同权容器**：header、主 `.panel`、`.agent-panel` 都是"1px 暖描边 + 12px 圆角 + 22px 内边距"，页面被切成三块等重色块。
3. `#notice` `position:sticky;top:0` + 大 padding → 一出现就压住首字段；success 绿底 `#e1f2e8` 与主色青绿同族，弱化了"这是系统提示"。
4. 表格上限不一致：`.table-scroll{max-height:480px}` vs `#forceTable{650px}` vs `#forceWarnings{320px}`。
5. `.mes-tabs button` 只有 `active` 换背景色，模块切换的"当前位置"极弱。
6. 主区与侧栏的 `h2` 字号相同（都受 `.panel h2` 或默认影响），助手标题和"只读查询"标题一样大。

**解法**
```
┌ 身份条 ────────────────────────────────────────────────────────────┐
│ GOLD MES  智能数据工作台（badge）          user·管理员  [改密][退出] │  h 48，下 1px 分隔线，无边框盒子
│ 只读数据 · 可审核 Agent 建议 · …（13px 次级灰，与标题同基线右侧对齐）  │
└────────────────────────────────────────────────────────────────────┘
┌ 模块分段控件（.mes-tabs → segmented）─────────────────────────────┐
│ 数据查询与导出 │ 流水线设计 │ 已发布看板 │ 管理与连接配置          │
└────────────────────────────────────────────────────────────────────┘
[ #notice 内联提示 ]
┌ 工作台 grid: 1fr 360px, gap 16px ──────────────────────────────────┐
│ ┌ 主区 (min-width:0) ──────────────────────┐ ┌ Agent 360 ───────┐ │
│ │ 查询条件区：.actions 内联字段组，2–3 行   │ │ 12px 标题+状态点  │ │
│ │ （时间 185 / 下拉 180 / 文本 220）        │ │ ─────────────    │ │
│ │ ─────────────────────────────────────     │ │ #chat (flex:1)   │ │
│ │ 操作条：[读取] [导出] [引用到助手]        │ │   气泡滚动区      │ │
│ │ ─────────────────────────────────────     │ │ ─────────────    │ │
│ │ #forcePlot h420 + .notice hint            │ │ #chatForm 固定底  │ │
│ │ #forceTable h520（sticky 表头）           │ │ [需求][附件][发送] │ │
│ │ details「标准化检查与溯源」               │ └──────────────────┘ │
│ └───────────────────────────────────────────┘                      │
└────────────────────────────────────────────────────────────────────┘
```
- 主区面板：`padding: 16px`，标题 `h2` 16px/600，紧跟的说明段 13px 次级灰（现状 `h2` 后直接一段长文案，层级不清）。
- **查询条件分两段**：第一段"筛选"（图纸号/设备/时间/重复测试），第二段"读取"（单品码 textarea + 主按钮）。用 `.field-row`（`display:flex; flex-wrap:wrap; gap:12px 16px`）承载，替代一列到底。
- 分段控件与主区面板之间的 8px 间距，用"分段控件悬在面板上方 8px"实现，**不给分段控件加边框盒子**。
- `#notice` 移到身份条下方、分段控件上方，内联，`max-width: 100%`，`margin: 0 0 12px`。
- 表格区域：主区内容 `display:flex; flex-direction:column; gap:12px`，表格 `flex:1; min-height:0`（在 1080 高屏上自动长高，768 屏上保 480 底）。
- `adminPanel` 内部多个 `details open`：默认改成**全收起**（除第一个），因为管理是低频任务；这能把这一个 panel 的首屏从"一屏 12 个控件"降到"3 个折叠标题"。**注意**：这属于 HTML 结构改动（`open` 属性），不涉及 id/class，安全。
- 左侧 `mes-query` 的 `aside`（表列表）宽 260px，`#tables`（`size=9`）`height: 260px`；`columnResult` 与 `queryResult` 都用 §5.3 表格规范。

### 6.3 `index.html` —— 主工具：曲线是主场，表格是证据

**视觉重心**：图表区最大化；一切管理性操作（导出/筛选/列设置）退到工具条。

**现状问题**
1. header 一个盒子塞了 4 类信息（标题 + badge + 描述 + 模式 pill + CTA 渐变按钮 + 版本号），且 `mode-switch-cta` 是**橙渐变 + 橙阴影**，是全页最抢眼的元素 —— 而它只是一个"返回上一页"的导航。
2. 上传面板里 `file-label` 是原生 `<input type="file">`，与旁边的 `.btn-primary`（渐变、10px 圆角）高度、圆角、字重全不一致。
3. `.summary-view-toggle`（有边框）里嵌 `.btn-secondary`（有边框）再嵌 `<select>`（有边框）→ 三层描边套娃。
4. `#summary-table-wrap { max-height: calc(100vh - 360px); min-height: 240px }`：1366×768 下 header+upload+summary toolbar 已超 360px，表格实际可视高度 < 240px，而这是"文件摘要"—— 用户最常看的东西。
5. `.tabs-nav` 2px 底线 + tab 10px 上圆角 + active 白底 = 胶囊与下划线混用。
6. `.btn-export`（蓝色渐变）与 `.btn-primary`（青绿渐变）与 `.btn-secondary`（白底）三套按钮语言，加上 `btn-danger` 橙红渐变，一共 4 套。
7. 字符图标 `▶ ＋ ⬇` 跨平台字形不一致。

**解法**
```
┌ 顶部条（单行，无盒子）───────────────────────────────────────────────┐
│ 阻尼力可视化工具 [Web版]      [当前模式：气弹簧] 切换数据类型   v1.2.3 │  h1 22 / pill / 链接 / mono 12
│ 上传数据文件并生成图表与报告（13px 次级灰，次行）                      │
└────────────────────────────────────────────────────────────────────┘
[ 上传工具条 ] 单行 flex： [选择数据文件 ▸file] [选择数据文件夹 ▸file] [预览 pill] ──▶ [开始分析] [追加]
                 `选择数据文件` 用 .btn-secondary 外观包裹隐藏的原生 input（label 已存在）
                 `图表后端：○Plotly ○Matplotlib` 13px 次级灰，同一行右侧
                hint 13px tertiary，工具条下方 8px
┌ 摘要工具条（sticky，紧贴 tab 之上）───────────────────────────────────┐
│ 已解析 128 个文件  ·  Plotly         [筛选框]  [固定首列][自定义列] …  │
│ 行操作片段（画选中/删除选中/刷新）→ .btn-ghost .btn-sm                  │
│ 导出组：[HTML][CSV][ZIP]（.btn-sm secondary）   [清除全部]（danger 白底）│
└────────────────────────────────────────────────────────────────────┘
| 主视图 | 特征曲线 | 位移-阻尼力 | 速度-阻尼力 | 数据表格 |   ← 下划线 tab，与 panel 共一条边
┌ tab-panel ───────────────────────────────────────────────────────────┐
│ 特征曲线 h3 13/600 次级灰 + 图 h430                                  │
│ 位移-阻尼力 / 速度-阻尼力（plotly 后端下已 stacked，保持）             │
└──────────────────────────────────────────────────────────────────────┘
```
- **模式切换 CTA 降级**：`mode-switch-cta` 改为 `.btn-secondary .btn-sm`，橙色阴影删除。理由：它是导航不是主操作；主操作是"开始分析"。
- **文件选择统一外观**：`.file-label` 改为"按钮外壳"——`display:inline-flex; height:32px; padding:0 12px; border:1px solid --border-default; border-radius:6px; background:#fff;`，内部 `input[type=file]` 用 `position:absolute; opacity:0; width:0; height:0;`（**注意**：不能 `display:none`，否则部分浏览器 `label for` 点击失效；用 `clip`/`opacity` 方案更稳）。已选文件数/文件夹预览用 `.tag` 显示。
- **描边套娃拆除**：`.summary-view-toggle` 去掉外框，改为两枚 `.btn-sm` 组成 segmented（共享一个 `--surface-sunken` 容器）；`.summary-list-controls` 去掉外框，直接 `inline-flex gap:6px` 摆放 select + 分页按钮（h28）。
- **表格高度重算**：`#summary-table-wrap { max-height: max(240px, calc(100vh - 420px)); }`，并把"摘要工具条 + tab + panel padding"实际测量后写死保守值；同时在 `≤820px` 高度下把 `--chart-h` 从 430 降到 320。
- **主视图**：`main-bottom` 在 matplotlib 后端为 1fr 1fr；plotly 后端已是 stacked（因为 Plotly 图自带高度），保留 `main-bottom-stacked` 逻辑不动。
- 数据表格 tab：`#datatable-wrap` 与 `#summary-table-wrap` 用同一套 `max-height`；toolbar 的 `h3` 13/600 + 右侧 `ghost` 按钮组。

### 6.4 三页一致性检查表（交付验收用）

| 项 | select_mode | mes | index |
|---|---|---|---|
| 页面底 `--surface-app` | ✓ | ✓ | ✓ |
| 顶部区无边框盒子 | ✓ | ✓ | ✓ |
| 每视图 primary ≤ 1 | ✓ | ✓ | ✓ |
| 所有控件 h32（sm 28） | ✓ | ✓ | ✓ |
| 表格容器 1px 描边 + 4px 圆角 | — | ✓ | ✓ |
| 描边矩形 ≤ 5 / 屏 | ✓ | ✓ | ✓ |
| `outline:none` 无 | ✓ | ✓ | ✓ |

---

## 7. 动效规范

| Token | 值 | 用途 |
|---|---|---|
| `--dur-1` | 120ms | 表格行 hover、按钮按下、badge 出现 |
| `--dur-2` | 160ms | 输入框聚焦、按钮 hover、tab 切换 |
| `--dur-3` | 220ms | 折叠展开、浮层出现（`opacity + translateY(-4px)`） |
| `--ease` | `cubic-bezier(0.2, 0, 0, 1)` | 全站唯一缓动曲线 |

**允许**：`background-color`、`border-color`、`color`、`opacity`、`box-shadow`（仅浮层与卡 hover）、`transform: translateY(-1px)`（仅卡 hover）、`transform: rotate()`（仅 chevron）。

**禁止**：
- `transition: all`（会连带 `width/height`，产生抖动）；
- 任何 `scale()` 放大（`>1.0` 会让文字重绘发虚）；
- 弹跳/回弹缓动（`cubic-bezier(.68,-.55,.27,1.55)` 一类）；
- 背景渐变位移、hover 时改变 `background-position`；
- 表格 `<tbody>` 内任何 transition（5 万行）；
- 骨架屏 shimmer（长任务下与主线程争抢）；
- 页面入场动画（工具不是演示）。

**无障碍**：`@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition-duration: .01ms !important; animation-duration: .01ms !important; animation-iteration-count: 1 !important; } }` —— 已在 tokens.css 提供。**例外**：loading spinner 保留旋转（它是状态指示，不是装饰），改为 `0.01ms` 会让它看起来像卡死，故 spinner 单独豁免。

---

## 8. 反模式清单（本轮明确不做）

| 不做 | 原因 |
|---|---|
| 按钮/表头/header 上的线性或径向渐变 | 与"精密仪器"冲突；低 DPI 屏出现色带；现状 4 套渐变按钮是"模板感"最大来源 |
| 任何彩色阴影（暖橙/青绿投影） | 彩色投影让界面显廉价，且在灰阶体系里成为唯一的"脏色" |
| 玻璃拟态 / `backdrop-filter: blur()` | 车间与远程桌面场景 GPU 弱，掉帧明显；且伤害 13px 中文可读性 |
| 全局 12–16px 大圆角 | 见 §4.2；密集控件下形成波浪轮廓 |
| 胶囊按钮（900px 圆角） | 一行 6 个控件时视觉噪音；本产品只有 badge/状态点可用 pill |
| 大留白（"呼吸感"式 40–64px 段落间距） | 数据工具的行数就是价值，留白等于减少信息 |
| 装饰性插画 / 空状态配图 / emoji 图标 | 零外链资源 + 与工业语境不符 |
| 图标按钮（只有图标无文字） | 工程师需要明确文案；也避免自造图标语义歧义 |
| 米黄/暖褐底与暖褐描边 | 换成冷灰，见 §2.1 |
| 暗色模式本轮实现 | 只在 tokens.css 预留变量结构；`styles.css` 尚有 ~20 处硬编码 `#fff`/`#f2ede3`，直接开启会得到斑驳界面 |
| 更换字体（含任何 Web Font） | 离线环境 + 加载失败会退回 Times |
| 为动效而动效（滚动视差、数字滚动动画） | 分散注意力，且数字滚动会妨碍用户读数 |
| 重排表格信息（合并列、隐藏列换美观） | 违反"不丢信息" |
| `outline: none` | 键盘用户失去焦点位置；这是唯一的可访问性红线 |
| 11px 的说明文字 | 1366×768 下不可读，等于丢弃安全提示 |

---

## 9. 落地说明与风险

### 9.1 加载顺序（重要）

```
<link styles.css>            ← 现有（逐步删掉视觉规则，保留结构）
<link workspace.css>         ← 现有（MES 结构）
<link tokens.css>            ← 新增，必须最后
```
`tokens.css` 放最后有两个作用：① 新原子类一定能覆盖同名旧规则（同特异性，后者胜）；② 文件尾部的「过渡兼容层」用 `#id` 级选择器重绑了 `#data-table th`、`.mes-layout th` 这类高特异性旧规则 —— 否则旧 ID 规则会赢，表格会保留旧表头色。

**若前端决定重写 `styles.css`**：则把 `tokens.css` 放在最前，并删除兼容层（文件里已用 `/* [COMPAT] */` 标记整段起点与终点）。两种方式都能跑通，但不能混着来。

### 9.2 `styles.css` 需删除的规则清单（与新体系直接冲突）

1. `body` 上的两层 `radial-gradient`（暖色晕染）。
2. `.app-header` 的 `linear-gradient(120deg,...)`。
3. `.btn-primary` / `.btn-export` / `.mode-btn.active` / `.mode-switch-cta` 的渐变与彩色 `box-shadow`。
4. `.summary-table thead th { background:#f2ede3 }`、`#data-table thead th { background:#f2ede3 }`、`.table-scroll-top-wrap { background:var(--panel) }` 的暖色（改 `--surface-sunken`）。
5. `.mode-card p { min-height:38px }`。
6. `.tab-btn { border-radius:10px 10px 0 0; bottom:-2px; background:var(--panel) }` 与 `.tab-btn:hover{background:#f5f0e8}`。
7. `.no-data { font-style: italic }`。
8. 所有 `border-radius: 14px` / `12px` / `10px`（按钮、面板、卡片）→ 收敛到 4/6/8。
9. `.summary-view-toggle`、`.summary-list-controls`、`.ref-curve-list li` 的外框（描边套娃）。
10. `mes_workspace/static/workspace.css` 里 `.mes-layout button{background:#f6f4ed}`、`.mes-layout th{background:#e8f1eb}`、`#notice{background:#e1f2e8;border-color:#a0cdb0}`、`.mes-layout input:not([type=checkbox]){padding:9px}` 全部重写。

### 9.2.1 三个会让功能静默失效的陷阱（必读）

**陷阱 1 · `[hidden]` 会被组件样式覆盖（最危险）**
本产品的显隐全部依赖 `hidden` 属性：MES 的 tab（`el.hidden = el.id !== id`）、`.admin-only`、`#loginPanel`、`#workspace`、`#notice`、`#forcePanel`、`#chatPreview` 等。UA 样式 `[hidden]{display:none}` 的优先级极低，一旦给按钮/面板写了 `display:inline-flex` / `display:grid`（分段控件、栅格化面板都要写），`hidden` 就会失效 → **tab 全显示、admin 面板对普通用户可见**。
对策：`tokens.css` 开头已强制 `[hidden]{display:none !important}`。**不要删这一行**，也不要在任何组件规则里对 `.admin-only` 写 `display`（00-BRIEF 2.1-4 红线）。

**陷阱 2 · `#data-table thead th` 这类 ID 规则会赢过一切新的类规则**
`styles.css` 用的是 `#data-table thead th { background:#f2ede3; position:sticky; top:18px }`（特异性 1,0,2）。任何 `.table thead th` 都盖不住它。要么删掉旧 ID 规则，要么在 compat 层用同 ID 覆盖（`tokens.css` 已做后者）。

**陷阱 3 · 内联 `style="display:none"` 无法被任何选择器覆盖（`!important` 除外）**
`index.html` 的 4 个非活动 tab 靠内联 style 隐藏（`id="tab-curve" style="display:none"`）。所以响应式与组件规则里**禁止**对 `.tab-panel` 写 `display`，也禁止为了"统一布局"把它们改成 grid —— `showTab()` 只切换 `.active`，不会清内联 style（除首次进入时由 JS 处理）。保持"标签页面板不参与任何 display 规则"是安全线。

**陷阱 4 · 自定义属性自引用会静默失效**
写别名时最容易踩：`--accent: var(--accent)` 构成自引用循环，浏览器把该属性视为计算值无效 → 所有 `var(--accent)` 回退为 unset，**全站按钮、选中态、焦点环一起失色**，且控制台不报错。正确做法是别名只做"改名映射"（`--accent-h: var(--accent-hover)`），同名不重复声明。本次交付的 `tokens.css` 已在 §3 注释中标注这一点。

**陷阱 5 · 兼容层选择器特异性会反过来压死新组件**
`.mes-layout button:not(...)` 这类为覆盖旧 `#f6f4ed` 而写的规则，特异性会飙到 (0,6,1)，连分段控件（`[data-tab]`）和看板卡（`.dashboard-block`）都会被误伤。`tokens.css` 已用 `:not(.dashboard-block):not([data-tab]):not([data-stage])` 逐类排除。**后续再加兼容规则时，务必先算一遍特异性，再决定要不要排除某类按钮。**

### 9.3 风险与异议（需要主理人知道的取舍）

1. **`--border-input: #b9c3ce` 的对比度只有 2.0:1，低于 WCAG 2.1 SC 1.4.11 要求的 3:1。** 这是"轻描边 + 高密度"与"严格无障碍"之间的真实冲突：达到 3:1 需要 `#8f9ba8`，那会让 20+ 个输入框在 MES 页面上变成一屏深色方框，视觉上沉重。**我的取舍**：控件用"白底 + 描边 + 常驻 12px 标签"三重可识别，焦点态用 4.6:1 的青绿描边 + 3px 环兜底。若客户有明确的 AA 审计要求，改 `tokens.css` 一行：`--border-input: #8f9ba8`。**建议由主理人与用户确认**。
2. **success 绿与品牌青绿存在混淆风险**（hue 145° vs 176°）。缓解：语义色永不单独承载含义（§2.5 硬规则）。但 MES 的"判定结果"列（合格/不合格）本质上是红/绿对，色觉障碍用户只能靠文字 —— 文字本来就在，故可接受。
3. **"不丢信息"与"降低视觉噪音"在本产品里是真的冲突**。MES 的 `forcePanel` 有 3 段长说明（表头说明、hint、details 摘要），每段都是工程约束（"超过 50000 行明确拒绝"、"空值不补零"、"不提供不完整文件"）。**我的处理**：不删任何一句，只做层级重排（首段留正文 13px 次级灰，最长的一段移入 `details`）。如果用户认为任何一段必须常驻可见，需要逐条确认位置 —— 这一条请 UX 与主理人对齐。
4. **【已知取舍 · 已裁定】数值列右对齐改为"class 驱动，无 class 不对齐"，代价是 siqi 模式数值列变左对齐。**

   **起因**：初版我用 `nth-child` 推断数值列（`#summary-table` 用 `n+4`、`#data-table` 用 `n+2`），被前端验收证实两条都错：
   - `#summary-table`（示功）：实测列序 `① checkbox ② 文件名 ③ 阻尼力列(数量可变) ④ 测试日期 ⑤ 原始行数 ⑥ 速度组数 ⑦ 特征曲线列数 ⑧ 自定义列` ⇒ `n+4` **漏掉首个阻尼列**、把纯文本的「测试日期」**误右对齐**；换 `n+3` 只是换个错法。
   - `#data-table`：siqi 模式第 2 列起全为曲线数值（成立），但 prod 模式列序为 `① 文件名 ② R_DF_* ③ C_DF_* ④ rest ⑤ prod_row 键（日期/编码/结果/产品图号）` ⇒ 第 ④⑤ 段文本列被**误右对齐**。两种模式是同一个 `<table id="data-table">`，无 mode class 可区分。
   两张表都是"**列数可变 + `<td>` 无 class**"（`app.py` 手写字符串拼接），因此任何 `nth-child` 方案都是猜。

   **处置**（主理人已裁定）：两条规则均从 `tokens.css` 删除。

   **唯一代价**：`siqi` 模式的「数据表格」标签页数值列、以及「文件摘要」表的阻尼力列，将**左对齐**（`tabular-nums` 仍在，数字宽度仍对齐，只是不靠右）。
   **换来的**：「测试日期 / 编码 / 结果 / 产品图号」不会被错误右对齐。按"宁可不对齐，也不能错对齐"的原则，这是正确的方向——错的对齐比不对齐更有害，因为它暗示了错误的数据类型。

   **未来若 app.py 能给这些数值 `<td>` 输出 class**（像 prod 模式的 `.damping-col-cell` / `.damping-col-header` 那样），应改回 **class 驱动**，**不要恢复 `nth-child`**。届时 `styles.css` 只需加一行同类选择器即可全部恢复右对齐。
5. **`--tab-h` 在全仓库无实际消费方**（仅声明 2 处、无引用）。`tokens.css` 保留为 `40px`（与新版 tab 高度一致），无风险。
6. **`XM昆仑_产线阻尼力分析.html`（仓库根目录）内嵌了一份旧 `:root`（`--tab-h` 等）**。它是导出的离线报告，不走 `tokens.css`，升级后与新版界面不一致。本轮不动（属导出产物），但记录在案。
7. **导出的 HTML 报告（`damping_batch/engine/build_report.py`）有独立的视觉体系**（`--card-radius:16px`、胶囊按钮 `--control-radius:999px`、蓝色 `#245e8a`）。它通过 `{{ ... | safe }}` **只在导出文件里出现**，不在实时页面中，因此不影响本次升级；但它和 live UI 会"看起来不像一个产品"。若用户在意，需要下一轮单独处理 —— 且那要改 Python（当前禁止）。
8. **Agent 侧栏的 flex 固定布局（§5.9）改变了滚动行为**。`#chat` 从"随面板滚动"变成"独立滚动"，若 `workspace.js` 里有 `chat.scrollTop = chat.scrollHeight`（自动滚到底），逻辑会正常工作且更好；但若有依赖面板整体滚动的逻辑需复查。**这是纯 CSS 改动，不改 DOM 与 JS**，风险低但需实测一次。
9. **`--border-input` 与禁用态的对比度是两处刻意"不达标"**（2.0:1 / 2.5:1），依据分别是"高密度场景的三重可识别"与 WCAG 1.4.3 inactive 豁免。这两条会在 UX 复核时被再次提出，**结论已固化在 §5.1 与本清单，不需要反复讨论**；若客户要求严格 AA，各改一行即可（`--border-input: #8f9ba8`、`--text-disabled: #78838f`），但会牺牲"禁用 vs 可用"的区分度。

---

## 10. 交付清单

| 文件 | 内容 | 规模 |
|---|---|---|
| `ui-upgrade/01-visual-direction.md` | 本文件：理念、色板、字体、间距、组件、三页布局、动效、反模式、落地风险 | 925 行 |
| `static/tokens.css` | 与 `ui-upgrade/tokens.css` **逐字节一致**（md5 相同），线上实际加载这一份；改动务必双写 | 2191 行 |
| `ui-upgrade/tokens.css` | `:root` 语义化 tokens（**130 个变量，无未定义引用、无循环引用**）+ 9 个旧变量别名 + 重置 + 原子类（.btn 四变体×四尺寸 / .input / .select / .textarea / .field 系列 / .badge / .tag / .card / .panel / .table / .hint / .notice / .details / .chat-message / .dashboard-block）+ 6 组媒体查询（1439 / 1023 / max-height 820 / 640 / prefers-reduced-motion / **pointer: coarse**）+ 过渡兼容层 | 2191 行 / 285 规则 |

**未做（按分工属于前端工程师）**：把兼容层拆解进 `styles.css` / `workspace.css`、改 HTML 结构与 class、删旧规则、实测回归。本文件与 `tokens.css` 是"规范与令牌"，不含业务代码。

---

## 11. Token 索引（供 UX 交叉复核用）

> 全部变量均已定义且互相引用闭合（已用脚本校验：括号平衡、无 undefined var、无自引用循环）。**文档与 `tokens.css` 的命名完全一致**，可直接比对。

| 组 | 变量 |
|---|---|
| 字族 | `--font-sans` `--font-mono` |
| 字号 | `--text-2xs` `--text-xs` `--text-sm` `--text-md` `--text-lg` `--text-xl` `--text-2xl` `--text-3xl` `--text-metric` |
| 行高 | `--lh-tight` `--lh-snug` `--lh-normal` `--lh-loose` `--lh-16` `--lh-18` `--lh-20` `--lh-22` `--lh-24` |
| 字重 | `--fw-regular` `--fw-medium` `--fw-semibold` `--fw-bold` |
| 表面 | `--surface-app` `--surface-1` `--surface-raised` `--surface-sunken` `--surface-subtle` `--surface-stripe` `--surface-hover` `--surface-code` |
| 描边 | `--border-subtle` `--border-default` `--border-strong` `--border-input` `--border-focus` |
| 文字 | `--text-primary` `--text-secondary` `--text-tertiary` `--text-disabled` `--text-placeholder` `--text-inverse` `--text-link` |
| 强调 | `--accent` `--accent-hover` `--accent-active` `--accent-subtle` `--accent-fg` `--accent-border` `--accent-ring` |
| 语义 | `--success` `--success-fg` `--success-bg` `--success-border` · `--warning*` · `--danger*` · `--info-fg` `--info-bg` `--info-border` |
| 数据橙 | `--signal-2` `--signal-2-subtle` `--signal-2-border` |
| 图表 | `--chart-1` … `--chart-6` |
| 间距 | `--sp-1`(2) `--sp-2`(4) `--sp-3`(6) `--sp-4`(8) `--sp-5`(12) `--sp-6`(16) `--sp-7`(20) `--sp-8`(24) `--sp-9`(32) `--sp-10`(40) `--sp-11`(48) `--sp-12`(64) |
| 圆角 | `--r-xs`(2) `--r-sm`(4) `--r-md`(6) `--r-lg`(8) `--r-full` |
| 控件高 | `--ctl-sm`(28) `--ctl-md`(32) `--ctl-lg`(36) `--ctl-xl`(40) |
| 阴影 | `--shadow-xs` `--shadow-sm` `--shadow-md` `--shadow-lg` |
| 动效 | `--dur-1`(120) `--dur-2`(160) `--dur-3`(220) `--ease` |
| 层叠 | `--z-sticky` `--z-table-head` `--z-table-col` `--z-dropdown` `--z-overlay` `--z-toast` |
| 宽度 | `--w-wide` `--w-app` `--w-narrow` `--w-prose` `--w-agent` `--w-side` |
| 尺寸 | `--row-h`(34) `--cell-h`(32) `--cell-px`(10) `--table-max-h` `--chart-h` `--chart-h-mes` |
| 旧别名 | `--bg` `--panel` `--ink` `--muted` `--accent` `--accent-h` `--accent-2` `--line` `--tab-h` |
