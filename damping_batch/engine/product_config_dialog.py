"""Startup and product-configuration dialogs (tkinter, Windows-first)."""

from __future__ import annotations

import sys
from pathlib import Path

from force_limits import algebraic_store, force_bounds

CURRENTS = ("0.03A", "1.1A", "1.9A")
SPEEDS = (0.052, 0.131, 0.262, 0.393, 0.524, 1.048)
SLOTS = ("front-left", "front-right", "rear-left", "rear-right")
SLOT_LABELS = {"front-left": "前左", "front-right": "前右", "rear-left": "后左", "rear-right": "后右"}


def _safe_float(text):
    text = str(text or "").strip()
    if text == "":
        return None
    return float(text)


def available() -> bool:
    if sys.platform != "win32":
        # Allow manual use on Linux when a display exists, but startup skips off-screen.
        return False
    try:
        import tkinter  # noqa: F401
        return True
    except Exception:
        return False


def _read_form(name_var, id_var, slot_forms):
    from product_catalog import empty_limits

    drawings = []
    for slot, form in slot_forms.items():
        codes = [part.strip() for part in form["codes"].get().replace("，", ",").split(",") if part.strip()]
        limits = empty_limits()
        for current in CURRENTS:
            items = []
            for direction in ("R", "C"):
                for speed in SPEEDS:
                    lower = _safe_float(form["entries"][current][direction][speed]["lsl"].get())
                    upper = _safe_float(form["entries"][current][direction][speed]["usl"].get())
                    lsl, usl = algebraic_store(lower, upper)
                    items.append({"direction": direction, "speed": speed, "lsl": lsl, "usl": usl})
            limits[current] = items
        drawings.append({"slot": slot, "codes": codes, "limits": limits})
    return {"id": (id_var.get() or "").strip(), "name": (name_var.get() or "").strip(), "drawings": drawings}


def _fill_form(product, name_var, id_var, slot_forms):
    name_var.set(product.get("name") or "")
    id_var.set(product.get("id") or "")
    by_slot = {item["slot"]: item for item in product.get("drawings") or []}
    for slot, form in slot_forms.items():
        drawing = by_slot.get(slot) or {}
        form["codes"].set(", ".join(drawing.get("codes") or []))
        limits = drawing.get("limits") or {}
        for current in CURRENTS:
            lookup = {(item["direction"], float(item["speed"])): item for item in limits.get(current, [])}
            for direction in ("R", "C"):
                for speed in SPEEDS:
                    item = lookup.get((direction, float(speed)), {})
                    form["entries"][current][direction][speed]["lsl"].delete(0, "end")
                    form["entries"][current][direction][speed]["usl"].delete(0, "end")
                    upper, lower = force_bounds(item.get("lsl"), item.get("usl"))
                    if lower is not None:
                        form["entries"][current][direction][speed]["lsl"].insert(0, str(lower))
                    if upper is not None:
                        form["entries"][current][direction][speed]["usl"].insert(0, str(upper))


def open_editor(parent=None, product=None, on_saved=None, title="产品配置"):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    import product_catalog as pc

    own_root = parent is None
    root = parent or tk.Tk()
    if own_root:
        root.title(title)
        root.geometry("1080x760")
        try:
            root.minsize(900, 600)
        except Exception:
            pass
    else:
        root = tk.Toplevel(parent)
        root.title(title)
        root.geometry("1080x760")
        root.transient(parent)
        root.grab_set()

    name_var = tk.StringVar()
    id_var = tk.StringVar()
    top = ttk.Frame(root, padding=12)
    top.pack(fill="x")
    ttk.Label(top, text="产品名称").pack(side="left")
    ttk.Entry(top, textvariable=name_var, width=28).pack(side="left", padx=8)
    ttk.Label(top, text="配置编号").pack(side="left")
    id_entry = ttk.Entry(top, textvariable=id_var, width=20)
    id_entry.pack(side="left", padx=8)
    ttk.Label(top, text="留空则自动生成；已有配置请勿随意改编号。", foreground="#666").pack(side="left")

    hint = ttk.Label(root, text="图号规则：先分前减 / 后减，再分左 / 右。同一位置可填多个图号，用逗号分隔。上下限单位为 N。按绝对值：Upper 是绝对值更大的一侧（压缩更负），Lower 是更靠近 0 的一侧。压缩一般为负数。", padding=(12, 0))
    hint.pack(fill="x")

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=12, pady=8)
    slot_forms = {}
    for slot in SLOTS:
        page = ttk.Frame(notebook)
        notebook.add(page, text=SLOT_LABELS[slot])
        bar = ttk.Frame(page, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text="图号").pack(side="left")
        codes_var = tk.StringVar()
        ttk.Entry(bar, textvariable=codes_var, width=60).pack(side="left", padx=8, fill="x", expand=True)
        canvas = tk.Canvas(page, highlightthickness=0)
        scroll = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
        scroll.pack(side="right", fill="y")
        entries = {}
        for current in CURRENTS:
            box = ttk.LabelFrame(inner, text=current, padding=6)
            box.pack(fill="x", padx=8, pady=6)
            ttk.Label(box, text="方向").grid(row=0, column=0, padx=4, pady=2)
            ttk.Label(box, text="速度 m/s").grid(row=0, column=1, padx=4, pady=2)
            ttk.Label(box, text="上限 Upper").grid(row=0, column=2, padx=4, pady=2)
            ttk.Label(box, text="下限 Lower").grid(row=0, column=3, padx=4, pady=2)
            entries[current] = {"R": {}, "C": {}}
            row = 1
            for direction, label in (("R", "复原"), ("C", "压缩")):
                for speed in SPEEDS:
                    ttk.Label(box, text=label).grid(row=row, column=0, padx=4, sticky="w")
                    ttk.Label(box, text=str(speed)).grid(row=row, column=1, padx=4)
                    e_lo = ttk.Entry(box, width=12)
                    e_hi = ttk.Entry(box, width=12)
                    e_hi.grid(row=row, column=2, padx=4, pady=1)
                    e_lo.grid(row=row, column=3, padx=4, pady=1)
                    entries[current][direction][speed] = {"lsl": e_lo, "usl": e_hi}
                    row += 1
        slot_forms[slot] = {"codes": codes_var, "entries": entries}

    def do_save():
        try:
            payload = _read_form(name_var, id_var, slot_forms)
            if not payload["name"]:
                messagebox.showerror("产品配置", "请填写产品名称。", parent=root)
                return
            has_code = any(item["codes"] for item in payload["drawings"])
            if not has_code:
                messagebox.showerror("产品配置", "请至少填写一个图号。", parent=root)
                return
            saved = pc.upsert_product(payload)
            id_var.set(saved["id"])
            messagebox.showinfo("产品配置", f"已保存「{saved['name']}」。之后分析将按图号匹配这套上下限。", parent=root)
            if on_saved:
                on_saved(saved)
        except Exception as exc:
            messagebox.showerror("产品配置", str(exc), parent=root)

    def do_import():
        path = filedialog.askopenfilename(
            parent=root,
            title="导入规格 Excel",
            filetypes=[("Excel 文件", "*.xlsx *.xlsm"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            imported = pc.import_specs_from_workbook(Path(path).read_bytes(), product_name=name_var.get().strip() or None)
            imported["id"] = id_var.get().strip()
            _fill_form(imported, name_var, id_var, slot_forms)
            messagebox.showinfo("产品配置", "已从 Excel 读入规格，请核对后点保存。", parent=root)
        except Exception as exc:
            messagebox.showerror("产品配置", str(exc), parent=root)

    def do_export():
        path = filedialog.asksaveasfilename(
            parent=root,
            title="导出规格模板",
            defaultextension=".xlsx",
            filetypes=[("Excel 文件", "*.xlsx")],
            initialfile=f"{name_var.get() or '产品规格'}.xlsx",
        )
        if not path:
            return
        try:
            payload = _read_form(name_var, id_var, slot_forms)
            Path(path).write_bytes(pc.build_spec_template_bytes(payload))
            messagebox.showinfo("产品配置", "规格表已导出。", parent=root)
        except Exception as exc:
            messagebox.showerror("产品配置", str(exc), parent=root)

    def copy_from():
        src = simple = None
        win = tk.Toplevel(root)
        win.title("复制规格")
        ttk.Label(win, text="把哪个位置的上下限复制到当前页？").pack(padx=12, pady=8)
        src_var = tk.StringVar(value="front-left")
        for slot in SLOTS:
            ttk.Radiobutton(win, text=SLOT_LABELS[slot], variable=src_var, value=slot).pack(anchor="w", padx=16)
        def apply():
            src = src_var.get()
            dest = SLOTS[notebook.index(notebook.select())]
            if src == dest:
                win.destroy()
                return
            src_form, dest_form = slot_forms[src], slot_forms[dest]
            for current in CURRENTS:
                for direction in ("R", "C"):
                    for speed in SPEEDS:
                        for key in ("lsl", "usl"):
                            dest_form["entries"][current][direction][speed][key].delete(0, "end")
                            dest_form["entries"][current][direction][speed][key].insert(0, src_form["entries"][current][direction][speed][key].get())
            win.destroy()
        ttk.Button(win, text="复制", command=apply).pack(pady=8)

    bottom = ttk.Frame(root, padding=12)
    bottom.pack(fill="x")
    ttk.Button(bottom, text="从 Excel 导入", command=do_import).pack(side="left")
    ttk.Button(bottom, text="导出规格表", command=do_export).pack(side="left", padx=6)
    ttk.Button(bottom, text="复制位置规格", command=copy_from).pack(side="left")
    ttk.Button(bottom, text="保存", command=do_save).pack(side="right")
    ttk.Button(bottom, text="关闭", command=root.destroy).pack(side="right", padx=6)

    if product:
        _fill_form(product, name_var, id_var, slot_forms)
        if product.get("builtin"):
            id_entry.state(["disabled"])
    if own_root:
        root.mainloop()
    return root


def open_manager(parent=None):
    import tkinter as tk
    from tkinter import messagebox, ttk
    import product_catalog as pc

    own_root = parent is None
    root = parent or tk.Tk()
    if own_root:
        root.title("管理产品配置")
        root.geometry("640x420")
    else:
        root = tk.Toplevel(parent)
        root.title("管理产品配置")
        root.geometry("640x420")
        root.transient(parent)
        root.grab_set()

    columns = ("name", "id", "codes")
    tree = ttk.Treeview(root, columns=columns, show="headings", height=12)
    tree.heading("name", text="产品")
    tree.heading("id", text="编号")
    tree.heading("codes", text="图号")
    tree.column("name", width=140)
    tree.column("id", width=120)
    tree.column("codes", width=320)
    tree.pack(fill="both", expand=True, padx=12, pady=12)

    def refresh():
        tree.delete(*tree.get_children())
        for product in pc.list_products():
            codes = []
            for drawing in product["drawings"]:
                if drawing["codes"]:
                    codes.append(f"{drawing['label']}: {' / '.join(drawing['codes'])}")
            tree.insert("", "end", iid=product["id"], values=(product["name"], product["id"], "；".join(codes)))

    def selected_id():
        sel = tree.selection()
        return sel[0] if sel else None

    def do_new():
        open_editor(root, product=None, on_saved=lambda _p: refresh(), title="新增产品配置")

    def do_edit():
        pid = selected_id()
        if not pid:
            messagebox.showinfo("产品配置", "请先选择一个产品。", parent=root)
            return
        open_editor(root, product=pc.get_product(pid), on_saved=lambda _p: refresh(), title="编辑产品配置")

    def do_delete():
        pid = selected_id()
        if not pid:
            return
        if not messagebox.askyesno("产品配置", "确定删除该产品配置？分析时将不再使用这套图号和上下限。", parent=root):
            return
        try:
            pc.delete_product(pid)
            refresh()
        except Exception as exc:
            messagebox.showerror("产品配置", str(exc), parent=root)

    def do_reset():
        if not messagebox.askyesno("产品配置", "把「小米」恢复为出厂上下限和图号？", parent=root):
            return
        try:
            pc.reset_xiaomi()
            refresh()
        except Exception as exc:
            messagebox.showerror("产品配置", str(exc), parent=root)

    bar = ttk.Frame(root, padding=12)
    bar.pack(fill="x")
    ttk.Button(bar, text="新增", command=do_new).pack(side="left")
    ttk.Button(bar, text="编辑", command=do_edit).pack(side="left", padx=6)
    ttk.Button(bar, text="删除", command=do_delete).pack(side="left")
    ttk.Button(bar, text="恢复小米出厂配置", command=do_reset).pack(side="left", padx=6)
    ttk.Button(bar, text="关闭", command=root.destroy).pack(side="right")
    refresh()
    if own_root:
        root.mainloop()
    return root


def run_startup_dialog() -> str:
    """Ask once at launch. Returns 'config' or 'skip'; the in-app 产品配置 page is the only editor."""
    import tkinter as tk
    from tkinter import ttk

    result = {"choice": "skip"}
    root = tk.Tk()
    root.title("阻尼力数据分析")
    root.resizable(False, False)
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="是否打开产品配置？", font=("Microsoft YaHei", 14, "bold")).pack(anchor="w")
    ttk.Label(
        frame,
        text="产品配置在程序内统一维护：按前减 / 后减填写 Upper、Nominal、Lower，同一轴左右图号共用一套标准。选择「打开产品配置」会进入该页面；选择「进入程序」或关闭窗口，则直接读取数据。",
        wraplength=460,
        justify="left",
    ).pack(anchor="w", pady=(8, 18))

    def choose(value):
        result["choice"] = value
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="打开产品配置", command=lambda: choose("config")).pack(side="left")
    ttk.Button(buttons, text="进入程序", command=lambda: choose("skip")).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", lambda: choose("skip"))
    root.update_idletasks()
    w, h = 520, 220
    x = max(0, (root.winfo_screenwidth() - w) // 2)
    y = max(0, (root.winfo_screenheight() - h) // 3)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.mainloop()
    return result["choice"]


if __name__ == "__main__":
    run_startup_dialog()
