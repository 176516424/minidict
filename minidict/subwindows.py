"""MiniDict 副窗管理：从 app.py 纯搬移出的 SubwindowMixin。

方法体与原 app.py 保持一致，仅将所需 import 作用域调整到本模块。
"""
import os
import json
import shutil
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from minidict import ui as _ui
from minidict import ROOT


class SubwindowMixin:
    def _open_mywords(self):
        """我的单词管理窗口。"""
        win = tk.Toplevel(self.root)
        win.title("我的单词")
        win.geometry("420x480")
        win.transient(self.root)
        win.grab_set()

        count_label = ttk.Label(win, text=f"共 {len(self.mywords)} 个单词",
                                padding=(12, 10, 12, 4))
        count_label.pack(anchor="w")
        body = ttk.Frame(win, padding=(12, 0, 12, 0))
        body.pack(fill="both", expand=True)

        def rebuild():
            """按当前收藏重建列表区：删到空自动切空态文案。"""
            for c in body.winfo_children():
                c.destroy()
            count_label.configure(text=f"共 {len(self.mywords)} 个单词")
            words = list(self.mywords.all())
            if not words:
                ttk.Label(body, text="还没有收藏的单词\n\n查到词后点「☆ 加入我的单词」收藏",
                          foreground=_ui.INK_GRAY, padding=12, justify="center"
                          ).pack(fill="both", expand=True)
                return
            lb = tk.Listbox(body, font=(_ui.FONT_FAMILY, 13), activestyle="dotbox")
            lb.pack(fill="both", expand=True, side="left")
            sb = ttk.Scrollbar(body, command=lb.yview)
            sb.pack(fill="y", side="right")
            lb.configure(yscrollcommand=sb.set)
            for w in words:
                lb.insert("end", w)
            lb.bind("<Double-Button-1>", lambda e: lookup_sel())

        def _current_lb():
            kids = body.winfo_children()
            return kids[0] if kids and isinstance(kids[0], tk.Listbox) else None

        def lookup_sel():
            lb = _current_lb()
            if lb is None:                   # 空态：没有列表可点
                return
            sel = lb.curselection()
            if sel:
                self.var.set(lb.get(sel[0]))
                self._do_search()
                win.destroy()

        def remove_sel():
            lb = _current_lb()
            if lb is None:
                return
            sel = lb.curselection()
            if not sel:
                return
            w = lb.get(sel[0])
            self.mywords.remove(w)
            if self.current_word == w:
                self._update_star()
            self._refresh_status()
            rebuild()

        rebuild()
        btns = ttk.Frame(win, padding=(12, 8, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="查这个词", command=lookup_sel).pack(side="left")
        ttk.Button(btns, text="删除", command=remove_sel).pack(side="left", padx=8)
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")
        return win

    # ---------- 词库管理 ----------
    def _open_dictmgr(self):
        win = tk.Toplevel(self.root)
        win.title("词库管理")
        win.geometry("560x380")
        win.transient(self.root)

        ttk.Label(win, text="勾选启用，取消勾选停用；查询只使用已启用的词库。", padding=(12, 10, 12, 4)).pack(anchor="w")

        frame = ttk.Frame(win, padding=(12, 0, 12, 0))
        frame.pack(fill="both", expand=True)

        rows: list[ttk.Frame] = []

        def rebuild():
            for r in rows:
                r.destroy()
            rows.clear()
            if not self.dicts:
                # 空态：没有任何已导入词库（含内置）
                empty = ttk.Label(frame, text="暂无已导入词库\n\n点下方「导入词库…」添加",
                                  foreground=_ui.INK_GRAY, padding=12, justify="center")
                empty.pack(fill="both", expand=True)
                rows.append(empty)      # 占位，rebuild 时统一销毁
                return
            for i, (d, meta) in enumerate(list(zip(self.dicts, self._metas))):
                row = ttk.Frame(frame)
                row.pack(fill="x", pady=2)
                var = tk.BooleanVar(value=bool(meta.get("enabled", True)))

                def on_toggle(i=i, v=var):
                    self._metas[i]["enabled"] = bool(v.get())
                    self._save_paths()
                    self._refresh_status()
                    self._do_search()

                name = f"{d.name}（{len(d)} 条）" + ("" if var.get() else "  [已停用]")
                ttk.Checkbutton(row, text=name, variable=var, command=on_toggle).pack(side="left")

                def on_del(i=i):
                    path = self._metas[i]["path"]
                    if not messagebox.askyesno("删除词库", f"从词库列表移除？\n\n{path}\n\n（只移除引用，不删除文件）"):
                        return
                    self.dicts[i].close()
                    self._metas.pop(i)
                    self.dicts.pop(i)
                    self._save_paths()
                    self._refresh_status()
                    self._do_search()
                    rebuild()

                ttk.Button(row, text="移除", width=6, command=on_del).pack(side="right")
                rows.append(row)

        rebuild()
        btns = ttk.Frame(win, padding=(12, 8, 12, 12))
        btns.pack(fill="x")

        def do_import():
            path = filedialog.askopenfilename(
                title="选择词库文件",
                filetypes=[
                    ("词库文件", "*.csv *.tsv *.txt *.json *.ifo *.dic *.mdx"),
                    ("MDX 词典包", "*.zip *.mdx"),
                    ("StarDict 索引", "*.idx"),
                    ("所有文件", "*.*"),
                ],
            )
            if path:
                self._import_path(path)
                rebuild()

        ttk.Button(btns, text="导入词库…", command=do_import).pack(side="left")
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")
        return win

    def _open_history(self):
        """查词历史窗口：双击或「查这个词」回到主窗口查词。"""
        win = tk.Toplevel(self.root)
        win.title("查词历史")
        win.geometry("460x480")
        win.transient(self.root)
        win.grab_set()

        count_label = ttk.Label(win, text=f"最近 {len(self.history)} 条（最多保留 1000 条）", padding=(12, 10, 12, 4))
        count_label.pack(anchor="w")

        body = ttk.Frame(win, padding=(12, 0, 12, 0))
        body.pack(fill="both", expand=True)

        def rebuild():
            """按当前历史重建列表区：清空后自动切空态文案。"""
            for c in body.winfo_children():
                c.destroy()
            count_label.configure(text=f"最近 {len(self.history)} 条（最多保留 1000 条）")
            items = self.history.recent(200)
            if not items:
                ttk.Label(body, text="暂无查词历史", foreground=_ui.INK_GRAY,
                          padding=12, justify="center").pack(fill="both", expand=True)
                return
            lb = tk.Listbox(body, font=(_ui.FONT_FAMILY, 12), activestyle="dotbox")
            lb.pack(fill="both", expand=True, side="left")
            sb = ttk.Scrollbar(body, command=lb.yview)
            sb.pack(fill="y", side="right")
            lb.configure(yscrollcommand=sb.set)
            for it in items:
                lb.insert("end", f"{it['word']}   ({it['time']})")
            lb.bind("<Double-Button-1>", lambda e: lookup_sel())

        def _current_lb():
            kids = body.winfo_children()
            return kids[0] if kids and isinstance(kids[0], tk.Listbox) else None

        def lookup_sel():
            lb = _current_lb()
            if lb is None:                   # 空态：没有列表可点
                return
            sel = lb.curselection()
            if sel:
                self.var.set(lb.get(sel[0]).rsplit("   (", 1)[0])
                self._do_search()
                win.destroy()

        def clear_all():
            if not len(self.history):
                return
            if messagebox.askyesno("清空历史", "确定清空全部查词历史？"):
                self.history.clear()
                rebuild()

        btns = ttk.Frame(win, padding=(12, 8, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="查这个词", command=lookup_sel).pack(side="left")
        ttk.Button(btns, text="清空", command=clear_all).pack(side="left", padx=8)
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")
        rebuild()
        return win

    def _open_log_settings(self):
        """本地日志隐私窗口：明文日志含查询原文/划词预览/OCR 文本与选区图，
        全部只存本机；这里提供显式的开关与清理入口。"""
        from minidict import querylog as qlogmod
        from minidict import sellog, sniplog

        win = tk.Toplevel(self.root)
        win.title("本地日志与隐私")
        win.geometry("520x360")
        win.transient(self.root)
        win.grab_set()

        body = ttk.Frame(win, padding=(14, 12))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=(
            "以下日志只保存在本机、从不上传：\n"
            "· 查询日志 queries.db —— 每次查询的词与结果统计\n"
            "· 划词日志 logs/select —— 剪贴板文本预览、取词过程\n"
            "· 截图日志 logs/snip —— OCR 识别文本、选区截图（保留 20 张）"
        ), wraplength=480, justify="left", foreground=_ui.INK_MUTED).pack(anchor="w")

        var_detail = tk.BooleanVar(value=bool(self._settings.get("detail_logs", True)))
        ttk.Checkbutton(
            body, variable=var_detail,
            text="记录划词/截图详细日志（关闭后划词与截图仍正常，只是不落日志）",
            command=self._toggle_detail_logs
        ).pack(anchor="w", pady=(14, 4))
        # command 回调在变量翻转后触发，从 var 读当前值写回设置
        self._detail_log_var = var_detail

        qcount = ttk.Label(body, text="", foreground=_ui.INK_MUTED)
        qcount.pack(anchor="w", pady=(16, 4))

        def refresh_count():
            qcount.configure(text=f"查询日志现有 {self.querylog.count()} 条记录")

        def clear_queries():
            if self.querylog.count() and messagebox.askyesno(
                    "清空查询日志", "确定清空全部查询日志？此操作不可恢复。"):
                self.querylog.clear()
                refresh_count()

        def clear_text_logs():
            n = sellog.clear_files() + sniplog.clear_files()
            messagebox.showinfo("清除完成",
                                f"已删除 {n} 个日志文件（划词日志 + 截图日志/选区图）。")

        ttk.Button(body, text="清空查询日志", command=clear_queries).pack(anchor="w")
        ttk.Button(body, text="删除划词/截图日志文件", command=clear_text_logs).pack(anchor="w", pady=(6, 0))
        refresh_count()

        ttk.Button(win, text="关闭", command=win.destroy).pack(anchor="e", padx=14, pady=10)
        return win

    def _toggle_detail_logs(self):
        """详细日志开关翻转：应用到 sellog/sniplog 并持久化 settings.json。"""
        on = bool(self._detail_log_var.get())
        self._settings["detail_logs"] = on
        self._apply_log_settings()
        self._save_settings()

    def _show_welcome(self):
        """短空态：两行提示（不写成功能说明书）。"""
        self.current_word = ""
        self._update_star()
        self._hide_actionbar()   # 空态：词条动作层隐藏（UI-06）
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "输入单词，或输入中文反查英文词\n", "welcome_tip")
        self.text.insert("end", self._welcome_tip(), "dict")
