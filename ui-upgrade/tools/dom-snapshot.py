#!/usr/bin/env python3
"""DOM 契约快照工具 —— GOLD MES 工作台结构指纹导出与比对。

为什么需要它：grep 只能证明「某个 id 字符串还在文件里」，无法证明
「它还是同一个标签」「还挂在同一个父级下」「没被套进 hidden 容器」。
而 workspace.js 的 688 行全部依赖这三件事。本工具把这三件事变成可比对的指纹。

用法（在仓库根目录执行）：

    python ui-upgrade/tools/dom-snapshot.py snapshot            # 生成当前快照
    python ui-upgrade/tools/dom-snapshot.py snapshot -o base.json
    python ui-upgrade/tools/dom-snapshot.py diff ui-upgrade/baseline-dom.json
    python ui-upgrade/tools/dom-snapshot.py assert              # 内置契约断言

退出码：0 = 通过，1 = 发现破坏性变更（可直接用于 CI / 交付前自查）。
仅用标准库，无第三方依赖，适配离线环境。
"""

from __future__ import annotations

import argparse
import json
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MES_HTML = ROOT / "mes_workspace" / "templates" / "mes.html"
DEFAULT_BASELINE = ROOT / "ui-upgrade" / "baseline-dom.json"

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}

# 只记录与 JS 契约相关的属性，其余（style 等）不参与比对，避免视觉改动误报
WATCHED_ATTRS = {
    "class", "type", "multiple", "size", "readonly", "required", "pattern",
    "minlength", "maxlength", "placeholder", "aria-label", "aria-live",
    "aria-describedby", "role", "name", "hidden", "disabled", "open",
    "data-tab", "data-stage", "for", "accept", "autocomplete",
}

# workspace.js 对这四类元素的能力假设
CAPS_BY_TAG = {
    "select": ["options", "value", "selectedOptions", "append(Option)"],
    "input": ["value"],
    "textarea": ["value"],
    "button": ["textContent", "disabled"],
    "form": ["submit", "querySelectorAll(button)"],
    "pre": ["textContent"],
    "a": ["href"],
    "img": ["src", "alt"],
}

# 结构敏感元素：位置变化即视为破坏（见 02-ux-spec.md §R）
CRITICAL = {
    "publishedForceHost": "R-01：必须是 publishedPanel 的直接后代，否则整个 IIFE 抛错",
    "forcePanel": "R-02/R-03/R-04：不得成为 .tab-panel、不得带 data-tab、不得有 hidden 祖先",
    "publishedPanel": "R-02：必须仍在 .tab-panel 集合内",
    "releaseResult": "R-10：示功以外的结果写入目标",
    "releaseStatus": "R-10",
    "applicationCards": "R-10：需保留 dashboard-grid 类",
    "chatFiles": "R-08：必须仍是 <select multiple>",
    "chatReferences": "R-08：必须仍是 <select multiple>",
    "stageHelp": "R-09：必须是 <pre> 且仍在 details 内",
    "notice": "R-12：notice() 全局依赖",
    "chat": "R-08：aria-live 容器",
    "agentProposals": "建议按钮注入点",
}


class Rec:
    __slots__ = ("tag", "attrs", "parent_id", "ancestors", "panel",
                 "hidden_ancestor", "admin_only", "closed_details")

    def __init__(self, tag, attrs, parent_id, ancestors, panel,
                 hidden_ancestor, admin_only, closed_details=""):
        self.tag = tag
        self.attrs = attrs
        self.parent_id = parent_id
        self.ancestors = ancestors
        self.panel = panel
        self.hidden_ancestor = hidden_ancestor
        self.admin_only = admin_only
        self.closed_details = closed_details


class Fingerprint(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[Rec] = []
        self.ids: dict[str, dict] = {}
        self.duplicate_ids: list[str] = []
        self.data_tabs: list[dict] = []
        self.data_stages: list[dict] = []
        self.forms: list[dict] = []

    # -- helpers ---------------------------------------------------------
    def _classes(self, attrs) -> list[str]:
        raw = attrs.get("class") or ""
        return [c for c in raw.split() if c]

    def _ctx(self):
        parent_id = ""
        panel = ""
        hidden_ancestor = ""
        admin_only = False
        closed_details = ""
        for rec in reversed(self.stack):
            cls = self._classes(rec.attrs)
            if not parent_id and rec.attrs.get("id"):
                parent_id = rec.attrs["id"]
            if not panel and "tab-panel" in cls:
                panel = rec.attrs.get("id") or "<unnamed tab-panel>"
            if not hidden_ancestor and "hidden" in rec.attrs:
                hidden_ancestor = rec.attrs.get("id") or rec.tag
            # <details> 未带 open ⇒ 内容不渲染。hidden 属性检测抓不到这种「软隐藏」，
            # 但 forcePanel 若被套进去就永远不会出现（R-04 的第二个变体）。
            if not closed_details and rec.tag == "details" and "open" not in rec.attrs:
                closed_details = rec.attrs.get("id") or "<details>"
            if "admin-only" in cls:
                admin_only = True
        return parent_id, panel, hidden_ancestor, admin_only, closed_details

    def handle_starttag(self, tag, attrs_list):
        attrs = {k: (v if v is not None else "") for k, v in attrs_list}
        parent_id, panel, hidden_ancestor, admin_only, closed_details = self._ctx()
        rec = Rec(tag, attrs, parent_id,
                  [r.attrs["id"] for r in self.stack if r.attrs.get("id")],
                  panel, hidden_ancestor, admin_only, closed_details)

        if attrs.get("data-tab") is not None:
            self.data_tabs.append({"value": attrs["data-tab"], "tag": tag,
                                   "id": attrs.get("id", "")})
        if attrs.get("data-stage") is not None:
            self.data_stages.append({"value": attrs["data-stage"], "tag": tag,
                                     "id": attrs.get("id", "")})
        if tag == "form":
            self.forms.append({"id": attrs.get("id", ""), "action": attrs.get("action", ""),
                               "onsubmit": "yes" if "onsubmit" in attrs else "no"})

        ident = attrs.get("id")
        if ident:
            if ident in self.ids:
                self.duplicate_ids.append(ident)
            cls = self._classes(attrs)
            caps = list(CAPS_BY_TAG.get(tag, ["textContent"]))
            if tag == "input":
                typ = (attrs.get("type") or "text").lower()
                if typ in ("checkbox", "radio"):
                    caps.append("checked")
                if typ == "file":
                    caps.append("files")
                if typ == "number":
                    caps.append("valueAsNumber")
            self.ids[ident] = {
                "tag": tag,
                "parent_id": parent_id,
                "ancestors": rec.ancestors,
                "panel": panel,
                "self_hidden": "hidden" in attrs,
                "hidden_ancestor": hidden_ancestor,
                "closed_details_ancestor": closed_details,
                "admin_only": admin_only or "admin-only" in cls,
                "is_tab_panel": "tab-panel" in cls,
                "classes": sorted(c for c in cls),
                "caps": sorted(caps),
                "attrs": {k: v for k, v in sorted(attrs.items()) if k in WATCHED_ATTRS},
            }

        if tag not in VOID:
            self.stack.append(rec)

    def handle_startendtag(self, tag, attrs_list):
        # 自闭合写法（<input />），入栈前就结束，不产生父子关系
        self.handle_starttag(tag, attrs_list)
        if tag not in VOID and self.stack and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    # -- output ----------------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "source": "mes_workspace/templates/mes.html",
            "note": "结构指纹基线。字段含义见 ui-upgrade/tools/dom-snapshot.py。",
            "summary": {
                "id_count": len(self.ids),
                "tab_panels": sorted(i for i, v in self.ids.items() if v["is_tab_panel"]),
                "data_tab_values": sorted(t["value"] for t in self.data_tabs),
                "data_stage_values": sorted(t["value"] for t in self.data_stages),
                "admin_only_ids": sorted(i for i, v in self.ids.items() if v["admin_only"]),
                "duplicate_ids": sorted(self.duplicate_ids),
            },
            "data_tabs": self.data_tabs,
            "data_stages": self.data_stages,
            "forms": self.forms,
            "ids": dict(sorted(self.ids.items())),
        }


def load_snapshot(path: Path = MES_HTML) -> dict:
    fp = Fingerprint()
    fp.feed(path.read_text(encoding="utf-8"))
    fp.close()
    return fp.snapshot()


# ---------------------------------------------------------------------------
# 比对
# ---------------------------------------------------------------------------

# 位置敏感字段的严重度：parent/panel/hidden 变化一律视为高
SEVERE_FIELDS = ("tag", "caps", "panel", "hidden_ancestor", "parent_id")


def diff(baseline: dict, current: dict) -> tuple[list[str], list[str]]:
    fatal: list[str] = []
    warn: list[str] = []
    # 连锁变化归并：某个根节点一旦变成/不再是 tab-panel 或 hidden 壳，
    # 它的整棵子树都会改变 panel / hidden_ancestor。逐条报会淹掉真正的根因。
    cascades: dict[tuple[str, str, str], list[str]] = {}

    base_ids = baseline.get("ids", {})
    cur_ids = current.get("ids", {})

    for ident in sorted(set(base_ids) - set(cur_ids)):
        tag = "（结构敏感）" if ident in CRITICAL else ""
        fatal.append(f"ID 丢失: #{ident} {tag} —— JS 会抛 TypeError 或静默失效")

    for ident in sorted(set(cur_ids) - set(base_ids)):
        warn.append(f"新增 ID: #{ident}（确认命名未与 JS 全局函数冲突）")

    for ident in sorted(set(base_ids) & set(cur_ids)):
        b, c = base_ids[ident], cur_ids[ident]
        hard = ident in CRITICAL

        for field in ("tag", "caps"):
            if b.get(field) != c.get(field):
                suffix = f"  ← {CRITICAL[ident]}" if hard else ""
                fatal.append(f"#{ident} 的 {field} 变了: {b.get(field)!r} → "
                             f"{c.get(field)!r}{suffix}")

        for field in ("panel", "hidden_ancestor", "closed_details_ancestor"):
            if b.get(field) != c.get(field):
                if hard:
                    fatal.append(f"#{ident} 的 {field} 变了: {b.get(field)!r} → {c.get(field)!r}"
                                 f"  ← {CRITICAL[ident]}")
                else:
                    cascades.setdefault((field, str(b.get(field)), str(c.get(field))), []).append(ident)

        if b.get("parent_id") != c.get("parent_id"):
            msg = f"#{ident} 的父级变了: {b.get('parent_id')!r} → {c.get('parent_id')!r}"
            (fatal if hard else warn).append(msg + (f"  ← {CRITICAL[ident]}" if hard else ""))

        if b.get("self_hidden") != c.get("self_hidden"):
            (fatal if ident == "forcePanel" else warn).append(
                f"#{ident} 的 hidden 属性变了: {b['self_hidden']} → {c['self_hidden']}")

        if b.get("classes") != c.get("classes"):
            lost = sorted(set(b["classes"]) - set(c["classes"]))
            added = sorted(set(c["classes"]) - set(b["classes"]))
            STRUCTURAL = {"tab-panel", "admin-only", "dashboard-grid", "table-scroll"}
            severe = bool(set(lost) & STRUCTURAL or set(added) & STRUCTURAL)
            msg = f"#{ident} 的 class 变化｜丢失 {lost or '无'}｜新增 {added or '无'}"
            (fatal if severe else warn).append(msg)

        if b["attrs"].get("data-tab") != c["attrs"].get("data-tab"):
            fatal.append(f"#{ident} 的 data-tab 从 {b['attrs'].get('data-tab')!r} 变成 "
                         f"{c['attrs'].get('data-tab')!r} —— tab 目标失配（点击会白屏）")
        if b["attrs"].get("data-stage") != c["attrs"].get("data-stage"):
            fatal.append(f"#{ident} 的 data-stage 从 {b['attrs'].get('data-stage')!r} 变成 "
                         f"{c['attrs'].get('data-stage')!r}")

    for (field, old, new), members in sorted(cascades.items()):
        head = "、".join("#" + m for m in members[:4])
        more = f" 等 {len(members)} 个" if len(members) > 4 else ""
        fatal.append(f"{field} 连锁变化 {old!r} → {new!r}，影响 {head}{more}"
                     f"（根因见上面的 class / parent 变更；整棵子树被换到了别的容器）")

    for key in ("data_tab_values", "data_stage_values", "tab_panels"):
        bs, cs = baseline["summary"][key], current["summary"][key]
        if bs != cs:
            lost = sorted(set(bs) - set(cs))
            (fatal if lost else warn).append(
                f"{key} 变化: {bs} → {cs}" + (f"；丢失 {lost}" if lost else ""))

    return fatal, warn


# ---------------------------------------------------------------------------
# 内置断言（R-01 ~ R-12 的结构部分）
# ---------------------------------------------------------------------------

def assertions(snap: dict) -> list[tuple[bool, str]]:
    """静态结构断言。

    注意两个「静态快照 ≠ 运行时状态」的事实，断言必须尊重它们：
    1. `forcePanel` 在源码里**不在** publishedPanel 内 —— 它是 workspace.js:18
       运行时 `append` 进去的。所以静态位置只要求「不在错误的 tab-panel 里」。
    2. `#workspace` / `#loginPanel` / `#passwordPanel` 自身带 `hidden` 且由 JS 控制，
       它们的所有后代都会命中「有 hidden 祖先」。R-04 只应抓**其余**折叠壳。
    """
    ids = snap["ids"]
    out: list[tuple[bool, str]] = []
    JS_SHELLS = {"workspace", "loginPanel", "passwordPanel"}

    def has(ident):
        return ident in ids

    def note(ok, invariant, actual):
        out.append((ok, f"{invariant}｜实际：{actual}"))

    # R-01 —— 运行时搬移目标必须是 publishedPanel 的后代（这条是真正的红线）
    if has("publishedForceHost"):
        v = ids["publishedForceHost"]
        note(v["tag"] == "div", "R-01 #publishedForceHost 应为 div", v["tag"])
        note(v["panel"] == "publishedPanel",
             "R-01 #publishedForceHost 必须是 .tab-panel=publishedPanel 的后代（否则 forcePanel 会在所有 tab 可见）",
             v["panel"] or "不在任何 tab-panel 内")
    else:
        out.append((False, "R-01 #publishedForceHost 不存在 —— workspace.js:18 会抛错，整个工作台失效"))

    # R-02 / R-03 / R-04
    if has("forcePanel"):
        v = ids["forcePanel"]
        note(not v["is_tab_panel"],
             "R-02 #forcePanel 不得带 .tab-panel 类", "带 .tab-panel" if v["is_tab_panel"] else "未带")
        note("data-tab" not in v["attrs"],
             "R-03 #forcePanel 不得带 data-tab 属性", v["attrs"].get("data-tab", "未带"))
        # 静态位置：允许「不在任何 tab-panel 内」（当前）或「已在 publishedPanel 内」（有人直接挪进 HTML）
        ok_panel = v["panel"] in ("", "publishedPanel")
        note(ok_panel,
             "R-02/04 #forcePanel 静态位置只能是「不在 tab-panel 内」或「已在 publishedPanel 内」",
             v["panel"] or "不在任何 tab-panel 内")
        # R-04：排除 JS 控制的三个显隐壳后，不得还有别的 hidden 祖先
        chain = [a for a in v["ancestors"] if a not in JS_SHELLS]
        hidden_others = [a for a in chain if ids.get(a, {}).get("self_hidden")]
        note(not hidden_others,
             "R-04 #forcePanel 不得有 hidden 祖先（折叠壳会让面板永不显示）",
             f"hidden 祖先：{hidden_others}" if hidden_others else "无")
        note(not v.get("closed_details_ancestor"),
             "R-04 #forcePanel 不得被未展开的 <details> 包住（JS 只切它自身的 hidden）",
             f"<details> 祖先：{v.get('closed_details_ancestor')}" if v.get("closed_details_ancestor") else "无")
        note(v["self_hidden"] is True,
             "#forcePanel 初始应带 hidden 属性（避免无 JS 时闪现一大片空表单）",
             "hidden" if v["self_hidden"] else "缺少 hidden")
    else:
        out.append((False, "#forcePanel 不存在"))

    # R-05 两套 tab 机制的静态部分
    panels = snap["summary"]["tab_panels"]
    expect = ["adminPanel", "pipelinePanel", "publishedPanel", "queryPanel"]
    note(panels == expect, f".tab-panel 集合应为 {expect}", panels)
    tabs = snap["summary"]["data_tab_values"]
    note(tabs == expect,
         f"[data-tab] 目标应为 {expect}（多一个会点出白屏，少一个会点不动）", tabs)
    note(snap["summary"]["data_stage_values"] ==
         ["check", "clean", "dashboard", "read", "transform"],
         "[data-stage] 应为 5 个阶段", snap["summary"]["data_stage_values"])

    # R-08 多选控件类型
    for ident in ("chatFiles", "chatReferences"):
        if has(ident):
            v = ids[ident]
            actual = f"<{v['tag']}{' multiple' if 'multiple' in v['attrs'] else ''}>"
            note(v["tag"] == "select" and "multiple" in v["attrs"],
                 f"R-08 #{ident} 必须是 select[multiple]", actual)
        else:
            out.append((False, f"R-08 #{ident} 不存在"))

    # R-09 / R-10 / R-12
    if has("stageHelp"):
        note(ids["stageHelp"]["tag"] == "pre", "R-09 #stageHelp 应为 pre", ids["stageHelp"]["tag"])
    for ident in ("releaseResult", "releaseStatus", "applicationCards"):
        out.append((has(ident), f"R-10 #{ident} 存在"))
    if has("applicationCards"):
        note("dashboard-grid" in ids["applicationCards"]["classes"],
             "R-10 #applicationCards 应保留 dashboard-grid 类", ids["applicationCards"]["classes"])
    out.append((has("notice"), "R-12 #notice 存在（notice() 全局依赖）"))

    dup = snap["summary"]["duplicate_ids"]
    note(not dup, "不得有重复 id", dup or "无")

    return out



# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["snapshot", "diff", "assert"])
    ap.add_argument("baseline", nargs="?", default=str(DEFAULT_BASELINE))
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("-f", "--file", default=str(MES_HTML),
                    help="待分析的 HTML（默认 mes.html；可用于对改造后的副本做预检）")
    args = ap.parse_args()

    cur = load_snapshot(Path(args.file))

    if args.mode == "snapshot":
        target = Path(args.out) if args.out else (DEFAULT_BASELINE if args.baseline == str(DEFAULT_BASELINE) else Path(args.baseline))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        s = cur["summary"]
        print(f"已导出快照 → {target}")
        print(f"  id={s['id_count']}  tab-panel={s['tab_panels']}")
        print(f"  data-tab={s['data_tab_values']}")
        return 0

    if args.mode == "assert":
        results = assertions(cur)
        bad = [m for ok, m in results if not ok]
        for ok, msg in results:
            print(("  PASS  " if ok else "  FAIL  ") + msg)
        print(f"\n{len(results) - len(bad)}/{len(results)} 项通过")
        return 1 if bad else 0

    base_path = Path(args.baseline)
    if not base_path.exists():
        print(f"基线不存在：{base_path}\n先跑：python {Path(__file__).name} snapshot", file=sys.stderr)
        return 2
    base = json.loads(base_path.read_text(encoding="utf-8"))
    fatal, warn = diff(base, cur)

    for m in fatal:
        print("  FATAL  " + m)
    for m in warn:
        print("  warn   " + m)
    if not fatal and not warn:
        print("  无差异")
    print(f"\n破坏性变更 {len(fatal)} 项 / 提示 {len(warn)} 项")
    return 1 if fatal else 0


if __name__ == "__main__":
    raise SystemExit(main())
