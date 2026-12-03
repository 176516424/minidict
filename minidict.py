#!/usr/bin/env python3
"""
MiniDict — 最小词典：只有「查词」「导入词库」「我的单词」三个功能。
干净实现，不含任何原软件代码或专有词库数据。
"""
import csv
import json
import os
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from dictlib import (
    SimpleDict, Entry, load_dict, load_csv, MyWords, HAS_CJK,
)

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN = os.path.join(HERE, "builtin.csv")
CONFIG = os.path.join(HERE, "dicts.json")
MYWORDS = os.path.join(HERE, "mywords.json")
SEED = os.path.join(HERE, "我的生词表.csv")

# 离线发音：Windows SAPI TTS（优先选英文语音；零第三方依赖）
PS_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
TTS_SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$v = $s.GetInstalledVoices() | "
    "Where-Object { $_.VoiceInfo.Culture.Name -like 'en-*' } | Select-Object -First 1;"
    "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) };"
    "$s.Rate = -1;"
    "$s.Speak($env:MDICT_WORD)"
)

# Oxford 式释义的行分类：义项编号行 / 例句行 / SYN-OPP 标签行 / 中文译文行
SENSE_LINE = re.compile(r"^(\d+)[ ]+(★[ ]*)?(.*)$", re.S)
LABEL_LINE = ("SYN", "OPP", "PHRASAL", "SEE", "USAGE")
CN_GLYPH = re.compile(r"[\u4e00-\u9fff]")


class MiniDictApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MiniDict — 最小词典")
        self.root.geometry("720x560")
        self.root.minsize(560, 420)

        self.dicts: list = []
        self._metas: list[dict] = []  # [{"path", "enabled"}]，与 self.dicts 一一对应
        self._load_dicts()

        self.mywords = MyWords(MYWORDS)
        self._seed_mywords()

        self.current_word = ""  # 当前查到的词（供收藏）

        self._build_ui()
        self.entry.focus_set()

    # ---------- 词库管理 ----------
    def _read_saved_metas(self) -> list[tuple[str, bool]]:
        """读 dicts.json（兼容旧格式：纯路径字符串；新格式：{path, enabled}）。"""
        if not os.path.exists(CONFIG):
            return []
        out: list[tuple[str, bool]] = []
        try:
            with open(CONFIG, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data:
                if isinstance(item, dict):
                    path = item.get("path", "")
                    enabled = item.get("enabled", True)
                else:
                    path, enabled = str(item), True
                if path:
                    out.append((path, bool(enabled)))
        except Exception:
            pass
        return out

    def _load_dicts(self):
        """统一加载：内置词库在前，其次 dicts.json 记录的词库，启停状态持久化。"""
        saved = self._read_saved_metas()
        norm = lambda p: os.path.normcase(os.path.abspath(p))
        saved_enabled = {norm(p): e for p, e in saved}
        # 内置词库
        if os.path.exists(BUILTIN):
            en = saved_enabled.get(norm(BUILTIN), True)
            self._import_path(BUILTIN, silent=True, enabled=en)
        # 用户导入的词库
        for p, e in saved:
            if norm(p) != norm(BUILTIN):
                self._import_path(p, silent=True, enabled=e)

    def _save_paths(self):
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(self._metas, f, ensure_ascii=False, indent=2)

    def _import_path(self, path: str, silent: bool = False, enabled: bool = True) -> bool:
        try:
            d = load_dict(path)
        except Exception as e:
            if not silent:
                messagebox.showerror("导入失败", f"{path}\n\n{e}")
            return False
        # 去重：同名同大小不再重复导入
        key = (os.path.basename(path), os.path.getsize(path))
        if not hasattr(self, "_seen"):
            self._seen = set()
        if key in self._seen:
            return False
        self._seen.add(key)
        self.dicts.append(d)
        self._metas.append({"path": path, "enabled": bool(enabled)})
        self._save_paths()
        if not silent:
            messagebox.showinfo("导入成功", f"已导入：{d.name}\n词条数：{len(d)}")
            self._refresh_status()
            self._do_search()
        return True

    # ---------- 发音（离线 TTS） ----------
    def _speak(self):
        word = (self.current_word or self.var.get()).strip()
        if not word:
            return
        threading.Thread(target=self._speak_worker, args=(word,), daemon=True).start()

    def _speak_worker(self, word: str):
        try:
            env = dict(os.environ, MDICT_WORD=word)
            subprocess.run(
                [PS_EXE, "-NoProfile", "-NonInteractive", "-Command", TTS_SCRIPT],
                capture_output=True, timeout=30, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass  # 发音失败不打断查词

    # ---------- 我的单词 ----------
    def _seed_mywords(self):
        """首次运行时，把「我的生词表.csv」里的词预置进我的单词。"""
        if len(self.mywords) > 0 or not os.path.exists(SEED):
            return
        try:
            with open(SEED, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            if rows and rows[0] and rows[0][0].strip().lower() == "word":
                rows = rows[1:]  # 跳过表头
            for row in rows:
                if row and row[0].strip():
                    self.mywords.add(row[0].strip())
        except Exception:
            pass

    def _toggle_star(self):
        """收藏 / 取消收藏当前查的词。"""
        if not self.current_word:
            messagebox.showinfo("提示", "请先查到一个单词，再收藏。")
            return
        if self.current_word in self.mywords:
            self.mywords.remove(self.current_word)
        else:
            self.mywords.add(self.current_word)
        self._update_star()
        self._refresh_status()

    def _update_star(self):
        if self.current_word and self.current_word in self.mywords:
            self.star_btn.configure(text="★ 已在我的单词", style="Starred.TButton")
        else:
            self.star_btn.configure(text="☆ 加入我的单词", style="TButton")

    def _open_mywords(self):
        """我的单词管理窗口。"""
        win = tk.Toplevel(self.root)
        win.title("我的单词")
        win.geometry("420x480")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text=f"共 {len(self.mywords)} 个单词", padding=(12, 10, 12, 4)).pack(anchor="w")

        frame = ttk.Frame(win, padding=(12, 0, 12, 0))
        frame.pack(fill="both", expand=True)
        lb = tk.Listbox(frame, font=("Segoe UI", 13), activestyle="dotbox")
        lb.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(frame, command=lb.yview)
        sb.pack(fill="y", side="right")
        lb.configure(yscrollcommand=sb.set)
        for w in self.mywords.all():
            lb.insert("end", w)

        def lookup_sel():
            sel = lb.curselection()
            if sel:
                self.var.set(lb.get(sel[0]))
                self._do_search()
                win.destroy()

        def remove_sel():
            sel = lb.curselection()
            if not sel:
                return
            w = lb.get(sel[0])
            self.mywords.remove(w)
            lb.delete(sel[0])
            ttk.Label(win, text=f"共 {len(self.mywords)} 个单词").pack_forget()
            if self.current_word == w:
                self._update_star()
            self._refresh_status()

        btns = ttk.Frame(win, padding=(12, 8, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="查这个词", command=lookup_sel).pack(side="left")
        ttk.Button(btns, text="删除", command=remove_sel).pack(side="left", padx=8)
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")
        lb.bind("<Double-Button-1>", lambda e: lookup_sel())

    # ---------- UI ----------
    def _build_ui(self):
        root = self.root

        # 样式：已收藏状态的按钮
        style = ttk.Style()
        style.configure("Starred.TButton", foreground="#c01c28")

        # 先固定底部栏，再让中间区域占满剩余空间（避免 expand 把底栏挤出窗口）
        bottom = ttk.Frame(root, padding=(14, 6, 14, 12))
        bottom.pack(fill="x", side="bottom")

        # 顶部：搜索
        top = ttk.Frame(root, padding=(14, 12, 14, 6))
        top.pack(fill="x", side="top")
        self.var = tk.StringVar()
        self.entry = ttk.Entry(top, textvariable=self.var, font=("Segoe UI", 18))
        self.entry.pack(fill="x", ipady=6)
        self.entry.bind("<KeyRelease>", lambda e: self._do_search())
        self.entry.bind("<Return>", lambda e: self._do_search())
        btnrow = ttk.Frame(top)
        btnrow.pack(anchor="e", pady=(6, 0))
        ttk.Button(btnrow, text="🔊 发音", command=self._speak).pack(side="left")
        self.star_btn = ttk.Button(btnrow, text="☆ 加入我的单词", command=self._toggle_star)
        self.star_btn.pack(side="left", padx=(8, 0))
        ttk.Button(btnrow, text="查词", command=self._do_search).pack(side="left", padx=8)

        # 中部：结果
        mid = ttk.Frame(root, padding=(14, 6, 14, 6))
        mid.pack(fill="both", expand=True)
        self.text = tk.Text(
            mid, wrap="word", font=("Segoe UI", 12),
            bg="#ffffff", fg="#1a1a1a", relief="solid", bd=1,
            padx=12, pady=10,
        )
        self.text.pack(fill="both", expand=True, side="left")
        scroll = ttk.Scrollbar(mid, command=self.text.yview)
        scroll.pack(fill="y", side="right")
        self.text.configure(yscrollcommand=scroll.set)
        self.text.tag_config("word", font=("Segoe UI", 16, "bold"), foreground="#1a5fb4")
        self.text.tag_config("dict", foreground="#888888", font=("Segoe UI", 10))
        self.text.tag_config("def", foreground="#222222", lmargin1=6)
        self.text.tag_config("miss", foreground="#c01c28")
        # Oxford 式排版：义项 / 例句 / 译文
        self.text.tag_config("sen_num", font=("Segoe UI", 12, "bold"), foreground="#1a5fb4")
        self.text.tag_config("sen", lmargin1=6, lmargin2=28)
        self.text.tag_config("ex_mark", font=("Segoe UI", 12, "bold"), foreground="#26a269")
        self.text.tag_config("ex", lmargin1=26, lmargin2=26, foreground="#333333")
        self.text.tag_config("cn", lmargin1=26, lmargin2=26, foreground="#6a6a6a")
        self.text.tag_config("lbl", font=("Segoe UI", 11, "bold"), foreground="#b14500", lmargin1=26)
        self.text.configure(spacing1=2, spacing3=5)

        # 底部栏的状态与按钮（bottom 已在顶部创建并固定到底部）
        self.status = ttk.Label(bottom, text="", foreground="#555555")
        self.status.pack(side="left")
        ttk.Button(bottom, text="我的单词", command=self._open_mywords).pack(side="right")
        ttk.Button(bottom, text="词库管理", command=self._open_dictmgr).pack(side="right", padx=8)
        self._refresh_status()
        self._show_welcome()

    def _refresh_status(self):
        total = sum(len(d) for d, m in zip(self.dicts, self._metas) if m.get("enabled", True))
        n_on = sum(1 for m in self._metas if m.get("enabled", True))
        self.status.configure(
            text=f"词库 {n_on}/{len(self._metas)} 个启用 · 词条 {total} 条 · 我的单词 {len(self.mywords)} 个"
        )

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
                    ("词库文件", "*.csv *.tsv *.txt *.json *.ifo *.dic"),
                    ("StarDict 索引", "*.idx"),
                    ("所有文件", "*.*"),
                ],
            )
            if path:
                self._import_path(path)
                rebuild()

        ttk.Button(btns, text="导入词库…", command=do_import).pack(side="left")
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")

    def _show_welcome(self):
        self.current_word = ""
        self._update_star()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "MiniDict 最小词典\n\n", "word")
        self.text.insert("end", "功能：\n", "def")
        self.text.insert("end", "  1. 查词 —— 输入英文单词查释义；输入中文（如「词典」）可反查英文单词\n", "def")
        self.text.insert("end", "  2. 发音 —— 点「🔊 发音」离线朗读当前单词\n", "def")
        self.text.insert("end", "  3. 导入词库 —— 右下角「词库管理」→「导入词库…」\n", "def")
        self.text.insert("end", "  4. 我的单词 —— 查到词后点「☆ 加入我的单词」收藏\n\n", "def")
        self.text.insert("end", "内置词库已就绪，直接输入单词即可查词。\n", "dict")

    # ---------- 释义渲染 ----------
    @staticmethod
    def _split_cn(s: str) -> tuple[str, str]:
        """把行尾的中文释义切出来（前提：尾部中文段基本不含英文单词）。"""
        m = CN_GLYPH.search(s)
        if not m:
            return s, ""
        tail = s[m.start():]
        if re.findall(r"[A-Za-z]{3,}", tail):
            return s, ""  # 尾部混有大段英文（如例句内嵌括号说明），不切
        return s[:m.start()].rstrip(), tail.strip()

    def _insert_definition(self, defi: str):
        prev_ex = False
        for raw_line in defi.split("\n"):
            s = raw_line.strip()
            if not s:
                continue
            if s.startswith("◆"):  # 例句
                prev_ex = True
                en, cn = self._split_cn(s[1:].strip())
                self.text.insert("end", "◆ ", "ex_mark")
                self.text.insert("end", en + "\n", "ex")
                if cn:
                    self.text.insert("end", cn + "\n", "cn")
                continue
            if s.startswith(LABEL_LINE):  # SYN / OPP / PHRASAL…
                prev_ex = False
                self.text.insert("end", s + "\n", "lbl")
                continue
            m = SENSE_LINE.match(s)  # 义项编号行
            if m:
                prev_ex = False
                num, star, rest = m.group(1), m.group(2) or "", m.group(3)
                en, cn = self._split_cn(rest)
                self.text.insert("end", f"{num} ", "sen_num")
                if star:
                    self.text.insert("end", f"{star} ", "sen_num")
                self.text.insert("end", en + "\n", "sen")
                if cn:
                    self.text.insert("end", cn + "\n", "cn")
                continue
            if prev_ex and CN_GLYPH.search(s):  # 例句下一行的中文译文
                prev_ex = False
                self.text.insert("end", s + "\n", "cn")
                continue
            prev_ex = False
            self.text.insert("end", s + "\n", "def")

    def _do_search(self):
        word = self.var.get().strip()
        if not word:
            self._show_welcome()
            return
        results = []
        for d, meta in zip(self.dicts, self._metas):
            if not meta.get("enabled", True):
                continue
            found = d.lookup(word)
            if found:
                results.append((d.name, found))

        self.text.delete("1.0", "end")
        if not results:
            self.current_word = ""
            self._update_star()
            # 中文反查：释义含中文时，去反向索引里找英文词头
            zh_hits = []
            if HAS_CJK.search(word):
                seen = set()
                for d, meta in zip(self.dicts, self._metas):
                    if not meta.get("enabled", True):
                        continue
                    for w, seg in d.search_zh(word, 40):
                        if w.lower() not in seen:
                            seen.add(w.lower())
                            zh_hits.append((w, seg, d.name))
            self.text.insert("end", f"未找到 “{word}”\n\n", "miss")
            if zh_hits:
                self.text.insert("end", f"中文反查（释义含「{word}」的英文词，点击查词）：\n", "dict")
                for w, seg, dname in zh_hits[:40]:
                    tag = f"zh{len(zh_hits)}_{w}"
                    self.text.insert("end", f"  {w}", (tag, "word"))
                    self.text.insert("end", f"  —  {seg}", "def")
                    self.text.insert("end", "\n")
                    self.text.tag_bind(tag, "<Button-1>", lambda e, ww=w: self._goto_word(ww))
                    self.text.tag_bind(tag, "<Enter>", lambda e: self.text.config(cursor="hand2"))
                    self.text.tag_bind(tag, "<Leave>", lambda e: self.text.config(cursor=""))
                self.text.insert("end", "\n")
            # 给前缀提示
            sugg = []
            for d, meta in zip(self.dicts, self._metas):
                if meta.get("enabled", True):
                    sugg.extend(d.prefix(word, 8))
            sugg = sorted(set(sugg))[:10]
            if sugg:
                self.text.insert("end", "相似单词：", "dict")
                self.text.insert("end", "  ".join(sugg) + "\n", "def")
            return

        self.current_word = word
        self._update_star()
        self.text.insert("end", word, "word")
        self.text.insert("end", f"\n\n", "def")
        for dname, entries in results:
            self.text.insert("end", f"〔{dname}〕\n", "dict")
            for e in entries:
                self._insert_definition(e.definition)
                self.text.insert("end", "\n")

    def _goto_word(self, word: str):
        self.var.set(word)
        self.entry.focus_set()
        self._do_search()

def main():
    root = tk.Tk()
    app = MiniDictApp(root)
    # 命令行查词：python minidict.py [word]
    if len(sys.argv) > 1 and sys.argv[1].strip():
        app.var.set(sys.argv[1].strip())
        root.after(200, app._do_search)
    root.mainloop()


if __name__ == "__main__":
    main()
