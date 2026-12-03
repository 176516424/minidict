#!/usr/bin/env python3
"""
MiniDict — 最小词典：只有「查词」「导入词库」「我的单词」三个功能。
干净实现，不含任何原软件代码或专有词库数据。
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from minidict import ROOT
from minidict.dictlib import (
    SimpleDict, Entry, load_dict, load_csv, MyWords, History,
    normalize, word_forms, file_hash, HAS_CJK,
)

ASSETS = os.path.join(ROOT, "assets")          # 随程序分发的数据文件
BUILTIN = os.path.join(ASSETS, "builtin.csv")
CONFIG = os.path.join(ROOT, "dicts.json")       # 用户运行时数据，放仓库根
MYWORDS = os.path.join(ROOT, "mywords.json")
HISTORY = os.path.join(ROOT, "history.json")
HOTKEYS_CFG = os.path.join(ROOT, "hotkeys.json")   # 热键用户配置（可改键）
SEED = os.path.join(ASSETS, "我的生词表.csv")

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

# 截图整句模式：虚词淡化（不作为自动主查询，但仍可点击查词）
STOPWORDS = {
    "i", "me", "my", "we", "us", "our", "you", "your", "he", "him", "his",
    "she", "her", "it", "its", "they", "them", "their", "a", "an", "the",
    "and", "or", "but", "so", "if", "of", "to", "in", "on", "at", "by",
    "for", "with", "from", "is", "am", "are", "was", "were", "be", "been",
    "being", "do", "does", "did", "that", "this", "these", "those", "there",
}

# 词组匹配：Oxford 词头里的占位符与标点（feel like sth / feel like sth/like doing sth）
PHRASE_FILLER = {
    "sth", "sb", "sbf", "doing", "like", "your", "one's", "it", "that",
    "to", "up", "down", "in", "on", "off", "out", "away", "back", "each", "other",
}
PHRASE_PUNCT = set("()/\\….,;:-—' ")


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

        self.history = History(HISTORY)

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

    @staticmethod
    def _zip_dict_files(path: str) -> list[str]:
        """zip 词库包：把内含的词典文件解到 dicts/<包名>/ 下，返回可加载的词典路径。
        词典格式（.mdx/.ifo）返回加载，.mdd/.css 等资源文件一并解出备用。"""
        import zipfile
        out: list[str] = []
        dest = os.path.join(ROOT, "dicts", os.path.splitext(os.path.basename(path))[0])
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                base = os.path.basename(info.filename)
                if not base or base.startswith("._"):     # 跳过目录与 macOS 元数据
                    continue
                ext = os.path.splitext(base)[1].lower()
                if ext not in (".mdx", ".ifo", ".mdd", ".css"):
                    continue
                os.makedirs(dest, exist_ok=True)
                target = os.path.join(dest, base)
                if not os.path.exists(target):
                    with z.open(info) as src, open(target, "wb") as f:
                        shutil.copyfileobj(src, f)
                if ext in (".mdx", ".ifo"):
                    out.append(target)
        return out

    def _import_path(self, path: str, silent: bool = False, enabled: bool = True) -> bool:
        # zip 词库包（如 Oxford_mdict.zip：mdx + mdd + css）：解包后逐个导入
        if path.lower().endswith(".zip"):
            files = self._zip_dict_files(path)
            if not files:
                if not silent:
                    messagebox.showerror("导入失败", f"{path}\n\n压缩包里没有找到词典文件（.mdx/.ifo）")
                return False
            ok = sum(self._import_path(p, silent=True, enabled=enabled) for p in files)
            if not silent:
                if ok:
                    messagebox.showinfo("导入成功", f"已从压缩包导入 {ok} 个词库")
                    self._refresh_status()
                    self._do_search()
                else:
                    messagebox.showinfo("已存在", "压缩包内的词库都已导入过")
            return ok > 0
        # 内容哈希判重（借鉴欧路 DicInfo：按文件 SHA-256 识别，改名/搬家不重复导入）
        try:
            fhash = file_hash(path)
        except OSError as e:
            if not silent:
                messagebox.showerror("导入失败", f"{path}\n\n{e}")
            return False
        if not hasattr(self, "_hashes"):
            self._hashes = {}
        if fhash in self._hashes and not silent:
            messagebox.showinfo("已存在", f"该词库已导入过（{self._hashes[fhash]}）\n{os.path.basename(path)}")
            return False
        try:
            d = load_dict(path)
        except Exception as e:
            if not silent:
                messagebox.showerror("导入失败", f"{path}\n\n{e}")
            return False
        self._hashes[fhash] = d.name
        self.dicts.append(d)
        self._metas.append({"path": path, "enabled": bool(enabled), "sha256": fhash})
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
        # 输入联想（借鉴欧路 DicLibs::addNormalizedSuggestionList）
        self.tip_win = None
        self.tip_list = None
        self._tip_items: list[tuple[str, str]] = []  # (显示文本, 选中后填入的词)
        self.entry.bind("<KeyRelease>", self._on_entry_key)
        self.entry.bind("<Return>", self._on_entry_return)
        self.entry.bind("<Up>", lambda e: (self._tip_move(-1), "break")[1])
        self.entry.bind("<Down>", lambda e: (self._tip_move(1), "break")[1])
        self.entry.bind("<Escape>", lambda e: self._hide_tips())
        self.entry.bind("<FocusOut>", lambda e: self.root.after(180, self._hide_tips))
        btnrow = ttk.Frame(top)
        btnrow.pack(anchor="e", pady=(6, 0))
        ttk.Button(btnrow, text="🔊 发音", command=self._speak).pack(side="left")
        self.star_btn = ttk.Button(btnrow, text="☆ 加入我的单词", command=self._toggle_star)
        self.star_btn.pack(side="left", padx=(8, 0))
        ttk.Button(btnrow, text="查词", command=self._do_search).pack(side="left", padx=8)
        ttk.Button(btnrow, text="📷 截图取词", command=self._snip_capture).pack(side="left")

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
        ttk.Button(bottom, text="历史", command=self._open_history).pack(side="right")
        ttk.Button(bottom, text="快捷键", command=self._open_hotkey_cfg).pack(side="right", padx=8)
        ttk.Button(bottom, text="我的单词", command=self._open_mywords).pack(side="right")
        ttk.Button(bottom, text="词库管理", command=self._open_dictmgr).pack(side="right", padx=8)
        self._refresh_status()
        self._show_welcome()

        # ---------- 快捷键（应用内 + 全局，借鉴欧路 HotkeyEngine） ----------
        self.hotkeys = None
        self._setup_hotkeys()

    def _setup_hotkeys(self):
        """应用内快捷键（全平台）+ 全局热键（Windows，零依赖 ctypes）。
        热键来自 hotkeys.json 用户配置（默认 snip=F4、show=Ctrl+O）。"""
        from minidict import hotkeys as hkmod
        self._pre_snip_visible = True
        self.hotkeys = None
        self._hk_seqs: list[str] = []          # 已注册的应用内 bind 序列，便于重绑
        self._hk_editing: str | None = None    # 设置对话框正在捕获键的动作
        self._hk_config = self._load_hk_config()
        self._apply_hotkeys(start_poll=True)
        # 应用内固定快捷键：Ctrl+F 聚焦输入框（不参与配置）
        self.root.bind_all("<Control-f>", lambda e: (self._focus_entry(), "break")[1])
        self.root.bind_all("<Control-F>", lambda e: (self._focus_entry(), "break")[1])

    def _load_hk_config(self) -> dict:
        from minidict import hotkeys as hkmod
        cfg = dict(hkmod.DEFAULT_CONFIG)
        try:
            with open(HOTKEYS_CFG, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
        return {k: v for k, v in cfg.items() if k in hkmod.ACTION_NAMES}

    def _save_hk_config(self):
        try:
            with open(HOTKEYS_CFG, "w", encoding="utf-8") as f:
                json.dump(self._hk_config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _apply_hotkeys(self, start_poll: bool = False):
        """按 _hk_config 应用热键：重绑应用内按键 + 重注册全局热键。"""
        from minidict import hotkeys as hkmod
        # 解除旧的应用内绑定
        for seq in self._hk_seqs:
            for w in (self.root, self.entry):
                try:
                    w.unbind(seq)
                except Exception:
                    pass
        self._hk_seqs = []
        # 应用内绑定（跟随配置）
        for action, spec in self._hk_config.items():
            if action not in hkmod.ACTION_NAMES:
                continue
            for seq in hkmod.tk_sequences(spec):
                try:
                    self.root.bind(seq, lambda e, a=action: self._on_hotkey(a))
                    self.entry.bind(seq, lambda e, a=action: self._on_hotkey(a))
                    self._hk_seqs.append(seq)
                except Exception:
                    pass
        # 全局热键：重启热键线程（旧线程经 WM_QUIT 退出并注销旧键）
        bindings = hkmod.build_bindings(self._hk_config)
        if self.hotkeys is not None:
            self.hotkeys.restart(bindings)
        else:
            try:
                self.hotkeys = hkmod.HotkeyManager(bindings)
            except Exception:
                self.hotkeys = None
        if start_poll and self.hotkeys is not None and self.hotkeys.available:
            self.root.after(100, self._poll_hotkeys)

    # ---------- 快捷键设置对话框 ----------

    def _open_hotkey_cfg(self):
        from minidict import hotkeys as hkmod
        win = tk.Toplevel(self.root)
        win.title("快捷键设置")
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text="点「修改」后直接按下新组合键\n（需含 Ctrl/Alt/Win 修饰键，或为 F1-F24）",
                 fg="#666666", justify="left").pack(anchor="w", padx=14, pady=(12, 4))
        rows: dict[str, tuple] = {}
        for action in hkmod.ACTION_NAMES:
            f = tk.Frame(win)
            f.pack(fill="x", padx=14, pady=4)
            tk.Label(f, text=hkmod.ACTION_NAMES[action], width=9,
                     anchor="w").pack(side="left")
            lbl = tk.Label(f, text=self._hk_config.get(action, "—"), width=14,
                           relief="groove", anchor="center")
            lbl.pack(side="left", padx=(8, 0))
            btn = tk.Button(f, text="修改", width=6, cursor="hand2",
                            command=lambda a=action, l=lbl: self._capture_hotkey(a, l, win))
            btn.pack(side="left", padx=8)
            rows[action] = (lbl, btn)
        btns = tk.Frame(win)
        btns.pack(fill="x", padx=14, pady=(10, 12))
        tk.Button(btns, text="恢复默认", relief="flat", cursor="hand2",
                  command=lambda: self._reset_hotkeys(rows, win)).pack(side="left")
        tk.Button(btns, text="关闭", relief="flat", cursor="hand2",
                  command=win.destroy).pack(side="right")
        win.grab_set()

    def _reset_hotkeys(self, rows, win):
        from minidict import hotkeys as hkmod
        self._hk_config = dict(hkmod.DEFAULT_CONFIG)
        self._save_hk_config()
        self._apply_hotkeys()
        for action, (lbl, _btn) in rows.items():
            lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
        self._update_hotkey_hint()
        _ = win

    def _capture_hotkey(self, action: str, lbl, win):
        """进入按键捕获模式：下一次按键即为新热键（Esc 取消）。"""
        self._hk_editing = action
        lbl.config(text="按下新组合键…", fg="#b14500")

        def on_key(e):
            if self._hk_editing != action:
                return
            win.unbind("<KeyPress>")
            self._hk_editing = None
            if e.keysym == "Escape":
                lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
                return "break"
            # 从事件还原组合键：state 位 Windows Tk 掩码 Shift=0x1 Control=0x4，
            # Alt 在 Windows 上是 0x20000（X11 Mod1 为 0x8，一并兼容）
            mods = []
            if e.state & 0x0004:
                mods.append("Ctrl")
            if e.state & (0x0008 | 0x20000):
                mods.append("Alt")
            if e.state & 0x0001:
                mods.append("Shift")
            key = e.keysym
            if key in ("Control_L", "Control_R", "Alt_L", "Alt_R",
                       "Shift_L", "Shift_R", "Meta_L", "Meta_R"):
                lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
                return "break"
            spec = "+".join(mods + [key])
            from minidict import hotkeys as hkmod
            try:
                hkmod.parse_combo(spec)
            except hkmod.HotkeyError as ex:
                messagebox.showwarning("无效热键", str(ex), parent=win)
                lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
                return "break"
            # 两个动作不能共用同一组合键
            other = [a for a, s in self._hk_config.items() if s == spec and a != action]
            if other:
                messagebox.showwarning("热键冲突",
                                       f"{spec} 已被「{hkmod.ACTION_NAMES[other[0]]}」使用",
                                       parent=win)
                lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
                return "break"
            self._apply_new_hotkey(action, spec, lbl, old=self._hk_config.get(action), win=win)
            return "break"

        win.bind("<KeyPress>", on_key)
        win.focus_set()

    def _apply_new_hotkey(self, action: str, spec: str, lbl, old, win):
        """保存新热键并重注册；全局注册失败（被占用）时回退旧值。"""
        from minidict import hotkeys as hkmod
        self._hk_config[action] = spec
        self._save_hk_config()
        self._apply_hotkeys()
        hk = self.hotkeys
        if hk is not None and sys.platform == "win32" and action not in hk.registered:
            messagebox.showwarning(
                "注册失败",
                f"{spec} 可能已被其他程序占用，全局热键未生效。\n已回退为 {old or '默认值'}。",
                parent=win)
            if old:
                self._hk_config[action] = old
            self._save_hk_config()
            self._apply_hotkeys()
        lbl.config(text=self._hk_config.get(action, "—"), fg="#333333")
        self._update_hotkey_hint()

    def _update_hotkey_hint(self):
        """按当前配置刷新状态栏热键提示。"""
        from minidict import hotkeys as hkmod
        if self.hotkeys is not None and self.hotkeys.available:
            self.status.config(
                text=hkmod.status_hint(hkmod.build_bindings(self._hk_config)) + "　",
                foreground="#1a5fb4")
        else:
            self.status.config(
                text=hkmod.status_hint(hkmod.build_bindings(self._hk_config)) + "　",
                foreground="#555555")

    def _poll_hotkeys(self):
        if self.hotkeys is not None:
            self.hotkeys.poll(self._on_hotkey)
        self.root.after(100, self._poll_hotkeys)

    def _on_hotkey(self, action: str):
        if action == "snip":
            self._snip_capture()
        elif action == "show":
            self._show_main()

    def _show_main(self):
        """Ctrl+Alt+M：唤起主窗并聚焦输入框（对标欧路「划词/主窗」热键语义）。"""
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self._focus_entry()

    def _focus_entry(self):
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    def _restore_after_snip(self):
        """截图结束/取消后恢复主窗（对标欧路 showForSnipCapture）。"""
        if getattr(self, "_pre_snip_visible", True):
            self.root.deiconify()
        self._pre_snip_visible = True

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

    def _open_history(self):
        """查词历史窗口：双击或「查这个词」回到主窗口查词。"""
        win = tk.Toplevel(self.root)
        win.title("查词历史")
        win.geometry("460x480")
        win.transient(self.root)
        win.grab_set()

        count_label = ttk.Label(win, text=f"最近 {len(self.history)} 条（最多保留 1000 条）", padding=(12, 10, 12, 4))
        count_label.pack(anchor="w")

        frame = ttk.Frame(win, padding=(12, 0, 12, 0))
        frame.pack(fill="both", expand=True)
        lb = tk.Listbox(frame, font=("Segoe UI", 12), activestyle="dotbox")
        lb.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(frame, command=lb.yview)
        sb.pack(fill="y", side="right")
        lb.configure(yscrollcommand=sb.set)
        items = self.history.recent(200)
        for it in items:
            lb.insert("end", f"{it['word']}   ({it['time']})")

        def lookup_sel():
            sel = lb.curselection()
            if sel:
                self.var.set(items[sel[0]]["word"])
                self._do_search()
                win.destroy()

        def clear_all():
            if messagebox.askyesno("清空历史", "确定清空全部查词历史？"):
                self.history.clear()
                lb.delete(0, "end")
                count_label.configure(text="最近 0 条（最多保留 1000 条）")

        btns = ttk.Frame(win, padding=(12, 8, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="查这个词", command=lookup_sel).pack(side="left")
        ttk.Button(btns, text="清空", command=clear_all).pack(side="left", padx=8)
        ttk.Button(btns, text="关闭", command=win.destroy).pack(side="right")
        lb.bind("<Double-Button-1>", lambda e: lookup_sel())

    def _show_welcome(self):
        self.current_word = ""
        self._update_star()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "MiniDict 最小词典\n\n", "word")
        self.text.insert("end", "功能：\n", "def")
        self.text.insert("end", "  1. 查词 —— 输入英文单词查释义；输入中文（如「词典」）可反查英文单词\n", "def")
        self.text.insert("end", "  2. 词形还原 —— 查 running 也能找到 run；支持 * ? 通配符（如 app*）\n", "def")
        self.text.insert("end", "  3. 发音 —— 点「🔊 发音」离线朗读当前单词\n", "def")
        self.text.insert("end", "  4. 导入词库 —— 「词库管理」→「导入词库…」，支持 CSV/TSV/JSON/TXT/StarDict/MDX\n", "def")
        self.text.insert("end", "  5. 我的单词 —— 查到词后点「☆ 加入我的单词」收藏\n", "def")
        self.text.insert("end", "  6. 历史 —— 底部「历史」查看最近查过的词\n\n", "def")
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
            en, cn = self._split_cn(s)  # 普通行也尝试拆行尾中文（词组释义整行的情况）
            self.text.insert("end", en + "\n", "def")
            if cn:
                self.text.insert("end", cn + "\n", "cn")

    # ---------- 截图取词（借鉴欧路 SnipCapture，OCR 用开源 RapidOCR 离线识别） ----------

    def _snip_capture(self):
        """入口：全屏遮罩选区 -> 抓图 -> 离线 OCR -> 进查词管线。
        截图前隐藏主窗（对标欧路 DICT/HideMainWindowOnSnipCapture），防止截到词典自身。"""
        from minidict import ocr as ocrmod
        self._pre_snip_visible = self.root.state() != "withdrawn"
        self.root.withdraw()
        self.root.update()
        if not ocrmod.ensure_runtime():
            self._restore_after_snip()
            self.status.config(
                text="OCR 运行库不可用：需 Windows Python 3.11–3.13，或 pip install rapidocr-onnxruntime pillow",
                foreground="#c01c28")
            return
        self.status.config(text="拖拽框选要识别的区域，Esc 取消", foreground="#b14500")
        # 先拍全屏快照：遮罩显示"冻结的屏幕"而非黑底（对标主流截图工具）
        try:
            self._snip_screen_img = ocrmod.grab_screen(None)
        except Exception:
            self._snip_screen_img = None
        self._snip_overlay()

    @staticmethod
    def _virtual_screen():
        """整个虚拟桌面（多显示器）的几何：(x, y, w, h)。Windows 用 GetSystemMetrics，
        其他平台退回主屏。快照（ImageGrab all_screens=True）与该区域一一对应。"""
        if sys.platform == "win32":
            try:
                import ctypes
                u = ctypes.windll.user32
                x, y = u.GetSystemMetrics(76), u.GetSystemMetrics(77)   # SM_X/YPVIRTUALSCREEN
                w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)   # SM_CX/CYVIRTUALSCREEN
                if w > 0 and h > 0:
                    return x, y, w, h
            except Exception:
                pass
        return 0, 0, 0, 0

    def _snip_overlay(self):
        vx, vy, vw, vh = self._virtual_screen()
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw, vh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        ov = tk.Toplevel(self.root)
        ov.wm_overrideredirect(True)
        ov.wm_geometry(f"{vw}x{vh}+{vx}+{vy}")   # 覆盖全部显示器（负坐标也能铺到左侧屏）
        cv = tk.Canvas(ov, bg="black", cursor="crosshair", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        state = {"x0": 0, "y0": 0, "rect": None}
        # 背景：全屏快照（PIL Image，覆盖虚拟桌面）；抓图失败则退化为半透明遮罩
        img = getattr(self, "_snip_screen_img", None)
        if img is not None and hasattr(img, "resize"):
            from PIL import ImageTk
            state["bg"] = ImageTk.PhotoImage(img.resize((vw, vh)))  # 引用防 GC
            cv.create_image(0, 0, image=state["bg"], anchor="nw")
        else:
            self._snip_screen_img = None
            try:
                ov.attributes("-alpha", 0.35)
            except Exception:
                pass
        # 提示条（深色衬底保证任意背景下可读）
        cv.create_rectangle(vw // 2 - 230, 24, vw // 2 + 230, 58,
                            fill="#000000", outline="", stipple="gray50")
        cv.create_text(vw // 2, 41, text="拖拽框选要识别的区域（Esc 取消）",
                       fill="#ffffff", font=("Segoe UI", 14))
        ov.lift()
        ov.focus_force()
        ov.grab_set()
        cv.focus_set()

        def on_press(e):
            state["x0"], state["y0"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#ff3333", width=2)

        def on_move(e):
            if state["rect"] is not None:
                cv.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def finish(x1, y1, x2, y2):
            ov.destroy()
            self.root.unbind_all("<Escape>")
            bbox = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            if bbox[2] - bbox[0] < 4 or bbox[3] - bbox[1] < 4:
                self.status.config(text="", foreground="#555555")
                return
            img = getattr(self, "_snip_screen_img", None)
            if img is not None and hasattr(img, "crop"):
                # 画布坐标 -> 快照坐标：快照覆盖整个虚拟桌面，线性映射（兼容高 DPI 与多屏）
                sx = img.width / vw
                sy = img.height / vh
                crop = img.crop((int(bbox[0] * sx), int(bbox[1] * sy),
                                 int(bbox[2] * sx), int(bbox[3] * sy)))
                self._snip_screen_img = None
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                self.root.after(100, lambda: self._snip_ocr(bbox_screen, crop))
            else:
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                self.root.after(150, lambda: self._snip_ocr(bbox_screen))  # 等遮罩消失再抓屏

        cv.bind("<ButtonPress-1>", on_press)
        cv.bind("<B1-Motion>", on_move)
        cv.bind("<ButtonRelease-1>", lambda e: finish(state["x0"], state["y0"], e.x, e.y))

        def _cancel(e=None):
            ov.destroy()
            self.root.unbind_all("<Escape>")
            self._snip_screen_img = None
            self._restore_after_snip()
            self.status.config(text="", foreground="#555555")
        # bind_all：无论焦点在哪（含遮罩外的窗口），Esc 都能取消遮罩
        self.root.bind_all("<Escape>", _cancel, add="+")
        ov.bind("<Escape>", _cancel)

    def _snip_ocr(self, bbox, img=None):
        from minidict import ocr as ocrmod
        try:
            if img is None:
                img = ocrmod.grab_screen(bbox)
            text = ocrmod.ocr_text(img)
        except Exception as e:
            self._restore_after_snip()
            self.status.config(text=f"识别失败：{e}", foreground="#c01c28")
            return
        if not text:
            self._restore_after_snip()
            self.status.config(text="未识别出文字", foreground="#c01c28")
            return
        # 英文整句（≥3 词）走句子模式：词组优先 + 逐词可点；单词/短语直查首词
        import re as _re
        tokens = _re.findall(r"[A-Za-z][A-Za-z'-]*", text)
        if HAS_CJK.search(text):
            query = text
        elif len(tokens) >= 3:
            self._restore_after_snip()
            self.status.config(text=f"识别到句子：{text[:40]}", foreground="#555555")
            self._show_sentence(text, tokens)
            self._snip_popup(bbox, text, tokens)
            return
        else:
            query = tokens[0] if tokens else ""
        if not query:
            self._restore_after_snip()
            self.status.config(text=f"识别到：{text[:40]}", foreground="#555555")
            return
        self.status.config(text=f"识别到：{text[:40]}", foreground="#555555")
        self.var.set(query)
        self._do_search()
        self._restore_after_snip()
        # 取词弹窗：框选位置原地显示识别原文 + 各词中文释义（对标欧路 CaptureGrabWnd::nativeShow）
        self._snip_popup(bbox, text, tokens)

    # ---------- 截图取词弹窗（借鉴欧路 CaptureGrabWnd::nativeShow） ----------

    # 短释义用的中文 run：比反向索引的 CJK_RUN 更宽——允许 …、顿号、
    # 全角括号等出现在 run 内，保证「在…上」「（电话接通后）等某人接电话」
    # 不被标点拆碎（拆碎后单字 run 被丢，会错抓 HELP 帮助文本）
    GLOSS_RUN = re.compile(r"[（\u4e00-\u9fff][\u4e00-\u9fff、，；。！？·（）()…]*")
    # 义项边界：行首/句中的 "1 ★ english…" / " 2 if a person…"（数字后跟英文
    # 才算；例句译文里 "page 5 第…" 数字后跟中文，不会误切）
    SENSE_HEAD = re.compile(r"^\d+\s+(?:★\s+)?[A-Za-z('[（]")
    # 例句行：以英文完整句开头（大写字母开头、句末有句读），其后是例句译文；
    # 无义项词条遇到该行即停——例句译文不进短释义（n. / v. 等词性行不受影响）
    EXAMPLE_LINE = re.compile(r"\(?[A-Z][A-Za-z' ,\-]*[.?!…]")

    @classmethod
    def _clean_gloss_seg(cls, raw: str | None) -> str | None:
        """清洗短释义段：去义项后的补充说明括号、收尾标点；不可靠返回 None。

        「（覆盖、附着）在…上（意指…一部份）」→「（覆盖、附着）在…上」（去尾括号）
        「（电话接通后）等某人接电话」原样保留（前导语境括号有价值）。
        """
        if not raw:
            return None
        seg = raw
        while seg.endswith("）"):
            open_i = seg.rfind("（")
            if open_i <= 0:
                break
            stripped = seg[:open_i]
            if re.search(r"[\u4e00-\u9fff]", stripped):
                seg = stripped
            else:
                break
        seg = seg.rstrip("、，；。！？·")
        return seg if len(seg) >= 2 else None    # 单字残段（如被 … 拆碎）不可靠

    @classmethod
    def _plain_zh(cls, definition: str) -> str:
        """抽取词条释义里的中文短释义（弹窗/组合查询/取词弹窗共用）。

        规则：
        - HELP 使用说明行、◆ 例句行、See 重定向行不参与抽取
        （否则 on 会抽到「在短语动词中的特殊用法见有关动词词条」这类帮助文本）
        - 有义项编号的词条：每个义项取首个中文段，" / " 分隔——
        on hold 能同时带上「推迟；中断」和「（电话接通后）等某人接电话」两个义项
        - 无义项编号：沿用旧行为，取前几个中文段拼接
        - 无中文退英文（词边界截断，不切半词）
        """
        t = re.sub(r"<[^>]+>", " ", definition)             # 剥 HTML 标签（MDX 转 CSV 常见）
        t = re.sub(r"/[^/\n]{1,60}/", " ", t)               # 去音标 /ˈriːəli/
        t = re.sub(r"\b(NAmE|BrE)\b", " ", t)
        first_cjk = re.search(r"[\u4e00-\u9fff]", t)
        prefix = ""
        if first_cjk:
            head = t[: first_cjk.start()].strip()
            # 词性缩写恒含句点（n. / v./n. / adj.），据此排除 See 等普通英文词
            if head and len(head) <= 12 and "." in head and re.fullmatch(r"[A-Za-z./&\s]+", head):
                prefix = head + " "

        # 单行词条（短语词条转换时整条一行）：在中文句后的英文例句处断行，
        # 使义项/例句各成一行，才能逐行判定
        if "\n" not in t:
            t = re.sub(r"(?<=[\u4e00-\u9fff。！？；])\s+(?=[A-Za-z\"'])", "\n", t)

        # 两遍扫描：先判定是否为义项结构（单行短语词条的义项编号在行中部，
        # 不能只看行首），再按结构取短释义
        lines_parts: list[tuple[str, list[tuple[bool, str]]]] = []
        for ln in t.split("\n"):
            s = ln.strip()
            if not s or s.startswith("◆") or "HELP" in s:
                continue
            if s.startswith("See ") or "See 见词条" in s[:100]:
                continue
            parts: list[tuple[bool, str]] = []
            for part in re.split(r"\s+(?=\d+\s+(?:★\s+)?[A-Za-z('[（])", s):
                parts.append((bool(cls.SENSE_HEAD.match(part.strip())),
                              part.strip()))
            lines_parts.append((s, parts))
        structured = any(is_s and cls.GLOSS_RUN.search(p)
                         for _, line in lines_parts for is_s, p in line)

        senses: list[str] = []          # 有义项结构：每义项一个短释义
        runs_flat: list[str] = []       # 无义项结构：逐行收集，最多 3 段
        for raw, parts in lines_parts:
            if not structured:
                if runs_flat or cls.EXAMPLE_LINE.match(raw):
                    break               # 例句行开始（或其后），译文不进短释义
                for _, p in parts:
                    for m in cls.GLOSS_RUN.finditer(p):
                        seg = cls._clean_gloss_seg(m.group(0))
                        if seg and seg not in runs_flat:
                            runs_flat.append(seg)
                        if len(runs_flat) >= 3:
                            break
                    if len(runs_flat) >= 3:
                        break
            else:
                for is_s, p in parts:
                    if is_s:
                        m = cls.GLOSS_RUN.search(p)
                        seg = cls._clean_gloss_seg(m.group(0) if m else None)
                        if seg and seg not in senses:
                            senses.append(seg)
        runs = senses if structured else runs_flat[:3]
        if runs:
            sep = " / " if structured else "；"
            out = prefix + sep.join(runs[:3])
            if len(out) > 40:                                # 优先在分隔处截断
                cut = out[:40]
                i = max(cut.rfind("；"), cut.rfind(" / "))
                out = (cut[:i].rstrip(" ；/") if i > 10 else cut) + "…"
            return out
        t = re.sub(r"\s+", " ", definition).strip()
        if len(t) > 70:
            cut = t[:70]
            i = cut.rfind(" ")
            t = (cut[:i] if i > 20 else cut) + "…"
        return t

    def _lookup_zh(self, word: str) -> tuple[str, str] | None:
        """快速取释义：显示词库直查 -> 词形还原兜底 -> 多词走词组词条。返回 (实际命中的词, 中文释义)。"""
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        for w in word_forms(word):
            for d in display:
                found = d.lookup(w)
                if found:
                    return w, self._plain_zh(found[0].definition)
        if " " in word:     # 多词：直查未命中时走词组匹配（feel like -> feel like sth）
            for d in display:
                ents = self._phrase_entries(d, word)
                if ents:
                    return word, self._plain_zh(ents[0].definition)
        return None

    def _snip_popup(self, bbox, text: str, tokens: list[str]):
        """在框选位置附近弹出取词结果小窗：原文+复制+逐词中文释义。"""
        # 收集各词释义（多单词逐个查，去重、上限 6 个）
        rows: list[tuple[str, str]] = []
        if HAS_CJK.search(text):
            for d in self._active_dicts():
                zh = getattr(d, "search_zh", None)
                if zh is None:
                    continue
                for w, seg in zh(text, 4):
                    if w.lower() not in [r[0].lower() for r in rows]:
                        rows.append((w, seg[:80]))
                if rows:
                    break
        else:
            seen: set[str] = set()
            # 词组优先：n-gram 命中的词组（feel like 等）整行置顶，语义比拆词准确
            phrase = self._phrase_query(tokens)
            if phrase:
                for d in self._active_dicts():
                    if getattr(d, "_mgr", None) is not None:
                        continue
                    ents = self._phrase_entries(d, phrase)
                    if ents:
                        rows.append((f"{phrase} 〔词组〕",
                                     self._plain_zh(ents[0].definition)))
                        break
                seen.update(w.casefold() for w in phrase.split())
            for w in tokens:
                if len(rows) >= 5:
                    break
                key = w.casefold()
                if key in seen or w.lower() in STOPWORDS:
                    continue
                seen.add(key)
                hit = self._lookup_zh(w)
                if hit:
                    rows.append(hit)

        pop = tk.Toplevel(self.root)
        pop.wm_overrideredirect(True)
        pop.configure(background="#fffff0")
        try:
            pop.attributes("-topmost", True)
        except Exception:
            pass
        frm = tk.Frame(pop, bg="#fffff0", padx=10, pady=8)
        frm.pack(fill="both", expand=True)

        # 顶部：识别原文 + 复制按钮
        head = tk.Frame(frm, bg="#fffff0")
        head.pack(fill="x")
        tk.Label(head, text="📷 ", bg="#fffff0").pack(side="left")
        raw = text if len(text) <= 48 else text[:48] + "…"
        tk.Label(head, text=raw, bg="#fffff0", fg="#333333",
                 font=("Segoe UI", 11, "bold"), wraplength=360, justify="left"
                 ).pack(side="left", fill="x", expand=True)

        def copy_text():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            copy_btn.configure(text="✓ 已复制", foreground="#26a269")
            pop.after(1200, lambda: (copy_btn.configure(text="复制原文",
                                                     foreground="#1a5fb4"), None))

        copy_btn = tk.Button(head, text="复制原文", command=copy_text,
                             relief="flat", bg="#eef3fb", fg="#1a5fb4",
                             font=("Segoe UI", 9), cursor="hand2")
        copy_btn.pack(side="right", padx=(6, 0))

        # 逐词释义
        for w, zh in rows[:6]:
            line = tk.Frame(frm, bg="#fffff0")
            line.pack(fill="x", pady=(5, 0))
            tk.Label(line, text=w, bg="#fffff0", fg="#1a5fb4",
                     font=("Segoe UI", 12, "bold")).pack(side="left")
            tk.Label(line, text=zh, bg="#fffff0", fg="#444444",
                     font=("Microsoft YaHei", 11), wraplength=330,
                     justify="left", anchor="w").pack(side="left", fill="x",
                                                      expand=True, padx=(8, 0))

        # 底部操作
        foot = tk.Frame(frm, bg="#fffff0")
        foot.pack(fill="x", pady=(8, 0))

        def open_main():
            close()
            self._show_main()
            self._do_search()

        tk.Button(foot, text="主窗查看完整释义", command=open_main, relief="flat",
                  bg="#eef3fb", fg="#1a5fb4", font=("Segoe UI", 9),
                  cursor="hand2").pack(side="left")
        tk.Label(foot, text="Esc 关闭", bg="#fffff0", fg="#999999",
                 font=("Segoe UI", 9)).pack(side="right")

        # 定位：框选区域下方；放不下则上方；水平钳制在屏幕内
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        x = max(4, min(bbox[0], sw - pw - 4))
        y = bbox[3] + 8
        if y + ph > sh - 4:
            y = max(4, bbox[1] - ph - 8)
        pop.wm_geometry(f"+{x}+{y}")
        pop.deiconify()

        def close(*_a):
            if pop.winfo_exists():
                try:
                    pop.grab_release()
                except Exception:
                    pass
                pop.destroy()
                try:
                    self.root.unbind_all("<Escape-popup>")
                except Exception:
                    pass

        # Esc 关闭（绑定到 popup 与全局），点击主窗等其他位置（失焦）自动关闭，15s 超时兜底
        pop.bind("<Escape>", close)
        try:
            self.root.bind_all("<Escape-popup>", close)
        except Exception:
            pass
        pop.bind("<FocusOut>", lambda e: pop.after(200, close))
        pop.after(15000, close)
        try:
            pop.grab_set()
            pop.focus_force()
        except Exception:
            pass
        return pop

    # ---------- 输入联想（借鉴欧路 DicLibs::addNormalizedSuggestionList） ----------
    # ASCII 输入 → 各词库前缀联想；中文输入 → 释义联想（search_zh 反查英文词头）

    def _on_entry_key(self, event):
        if event.keysym in ("Return", "Escape", "Up", "Down", "Tab", "Shift_L", "Shift_R"):
            return
        # 逐键输入只做即时查询，不写历史（避免 study 拆成 s/st/stu/stud/study 五条）
        self._do_search(record=False)
        self._refresh_tips()

    def _on_entry_return(self, event):
        if self.tip_win is not None and self.tip_list is not None and self.tip_list.curselection():
            self._tip_accept()
            return
        self._hide_tips()
        self._do_search()

    def _refresh_tips(self):
        word = self.var.get().strip()
        # 联想候选只取显示词库（借鉴欧路：Hunspell 拼写字典只做词形还原，不参与联想）
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        if not word or not display:
            self._hide_tips()
            return
        items: list[tuple[str, str]] = []
        if HAS_CJK.search(word):
            # 中文释义联想：释义含该中文的英文词（输入「学习」联想出 study）
            seen: set[str] = set()
            for d in display:
                zh = getattr(d, "search_zh", None)
                if zh is None:
                    continue
                for w, seg in zh(word, 8):
                    if w.lower() not in seen:
                        seen.add(w.lower())
                        items.append((f"{w}  —  {seg}", w))
        else:
            seen = set()
            for d in display:
                for w in d.prefix(word, 8):
                    if w not in seen:
                        seen.add(w)
                        items.append((w, w))
        # 跨库聚合后统一「短词优先 + 字母序」（借鉴 DBIndex::Comparor_Rating）
        items.sort(key=lambda t: (len(t[1]), t[1]))
        items = items[:8]
        if not items or (len(items) == 1 and items[0][1].lower() == word.lower()):
            self._hide_tips()
            return
        self._tip_items = items
        self._show_tip()

    def _show_tip(self):
        if self.tip_win is None:
            self.tip_win = tk.Toplevel(self.root)
            self.tip_win.wm_overrideredirect(True)
            self.tip_list = tk.Listbox(
                self.tip_win, font=("Segoe UI", 12), activestyle="none",
                bg="#ffffff", fg="#1a1a1a", relief="solid", bd=1,
                highlightthickness=0, exportselection=False,
            )
            self.tip_list.pack(fill="both", expand=True)
            self.tip_list.bind("<ButtonRelease-1>", self._tip_click)
        self.tip_list.delete(0, "end")
        for text, _w in self._tip_items:
            self.tip_list.insert("end", text)
        self.tip_list.selection_clear(0, "end")
        self.tip_list.selection_set(0)
        self.tip_list.configure(width=max(28, max(len(t) for t, _ in self._tip_items)))
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() + self.entry.winfo_height()
        self.tip_win.wm_geometry(f"+{x}+{y}")
        self.tip_win.deiconify()
        self.tip_win.lift()

    def _tip_move(self, delta: int):
        if self.tip_win is None or not self.tip_list.size():
            return
        cur = self.tip_list.curselection()
        idx = (cur[0] + delta) if cur else 0
        idx = max(0, min(idx, self.tip_list.size() - 1))
        self.tip_list.selection_clear(0, "end")
        self.tip_list.selection_set(idx)
        self.tip_list.see(idx)

    def _tip_accept(self):
        cur = self.tip_list.curselection()
        if not cur:
            return
        word = self._tip_items[cur[0]][1]
        self._hide_tips()
        self.var.set(word)
        self._do_search()

    def _tip_click(self, event):
        idx = self.tip_list.nearest(event.y)
        if idx >= 0:
            self.tip_list.selection_clear(0, "end")
            self.tip_list.selection_set(idx)
            self._tip_accept()

    def _hide_tips(self):
        if self.tip_win is not None:
            self.tip_win.destroy()
            self.tip_win = None
            self.tip_list = None
            self._tip_items = []

    def _active_dicts(self):
        return [d for d, m in zip(self.dicts, self._metas) if m.get("enabled", True)]

    def _do_search(self, record: bool = True):
        word = self.var.get().strip()
        if not word:
            self._show_welcome()
            return
        self._render_results(word, record=record)

    def _render_results(self, word: str, record: bool = True, clear: bool = True):
        """查 word 并渲染结果；clear=False 时不清屏（句子模式下接在句视图后面）。"""
        # 查找顺序（借鉴欧路：显示词库吃词根，Hunspell 词缀库兜底）：
        # 1) 显示词库直查  2) 词缀引擎还原词根后回查显示词库
        # 3) 盲拆规则兜底  4) 词缀库自身的词形还原/词族展示
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        affix_dicts = [d for d in self._active_dicts()
                       if getattr(d, "_mgr", None) is not None
                       and hasattr(d._mgr, "analyze")]
        results = []
        for d in display:
            found = d.lookup(word)
            if not found and " " in word:
                found = self._phrase_entries(d, word)  # 词组占位符匹配
            if found:
                results.append((d.name, found))

        fallback_word = ""
        alt_candidates: list[str] = []
        if not results and not HAS_CJK.search(word):
            for d in affix_dicts:
                alt_candidates.extend(d._mgr.analyze(word))
            if not alt_candidates:
                alt_candidates = word_forms(word)[1:]  # 无词缀库时退回盲拆
            for alt in alt_candidates:
                for d in display + affix_dicts:
                    found = d.lookup(alt)
                    if found:
                        results.append((d.name, found))
                if results:
                    fallback_word = alt
                    break

        # 全部落空：展示词缀库的词形还原/词族（如查 studies 给出 → study 词族）
        if not results and alt_candidates:
            for d in affix_dicts:
                found = d.lookup(word)
                if found:
                    results.append((d.name, found))

        if clear:
            self.text.delete("1.0", "end")
        if not results:
            self.current_word = ""
            self._update_star()
            # 多词整句落空 → 组装查询：最长已有词组 + 剩余实词，分行展示
            assembly = None
            if " " in word and not HAS_CJK.search(word):
                assembly = self._sentence_assembly(word)
            if assembly:
                self._render_assembly(word, assembly)
                return
            # 中文反查：释义含中文时，去反向索引里找英文词头
            zh_hits = []
            if HAS_CJK.search(word):
                seen = set()
                for d in self._active_dicts():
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
            # 拼写建议（借鉴欧路 SuggestMgr：编辑距离近似）+ 前缀提示
            sugg: list[str] = []
            for d in self._active_dicts():
                sugg.extend(d.suggest(word, 5))
            if not sugg:
                for d in self._active_dicts():
                    sugg.extend(d.prefix(word, 8))
            sugg = sorted(dict.fromkeys(sugg), key=lambda s: (len(s), s))[:10]
            if sugg:
                self.text.insert("end", "是不是想查：", "dict")
                self.text.insert("end", "  ".join(sugg) + "\n", "def")
            return

        self.current_word = word
        self._update_star()
        if record:
            self.history.add(word)  # 查词历史（仅 Enter / 查词按钮 / 联想选中 / 点击跳词时记录）
        if fallback_word:
            self.text.insert("end", word, "word")
            self.text.insert("end", f"  → 词形还原：{fallback_word}\n\n", "dict")
        else:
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

    # ---------- 组装查询：整句不是词条时，按词组+单词分行组装 ----------
    # 借鉴截图整句路径的词组优先策略，但用于输入框：
    # 'please on hold' → 命中词组 on hold（推迟/电话等候两义项都带上），
    # 再补单词 please。明确标注这是组装推断，不是现成释义。

    def _sentence_assembly(self, word: str):
        """整句查询落空时的组装行：[(词, '词组'|'词', 短释义)]。
        组装不出任何行返回 None（走通用未找到视图）。"""
        tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", word)
        if len(tokens) < 2:
            return None
        phrase = self._phrase_query(tokens)     # 3-gram → 2-gram，最长已有词组优先
        phrase_set = set(phrase.casefold().split()) if phrase else set()
        rows: list[tuple[str, str, str]] = []
        if phrase:
            gloss = ""
            for d in self._active_dicts():
                if getattr(d, "_mgr", None) is not None:
                    continue
                ents = self._phrase_entries(d, phrase)
                if ents:
                    gloss = self._plain_zh(ents[0].definition)
                    break
            if gloss:
                rows.append((phrase, "词组", gloss))
        seen = phrase_set if phrase else set()
        for t in tokens:
            if len(rows) >= 5:
                break
            if t.lower() in STOPWORDS or t.casefold() in seen:
                continue
            hit = self._lookup_zh(t)
            if hit:
                seen.add(hit[0].casefold())
                rows.append((hit[0], "词", hit[1]))
        return rows or None

    def _render_assembly(self, word: str, rows):
        """渲染组装查询：每行一个词组/单词，点击查完整词条。"""
        self.text.insert("end", "〔组合查询〕\n", "dict")
        self.text.insert("end", f"{word}\n\n", "word")
        self.text.insert(
            "end",
            f"“{word}” 本身不是词典词条；以下是按词组 + 单词组装的推断"
            f"（点击任意一行查看完整词条）：\n\n",
            "dict")
        for i, (w, kind, gloss) in enumerate(rows):
            tag = f"asm{i}"
            self.text.insert("end", f"  {w}", (tag, "word"))
            if kind == "词组":
                self.text.insert("end", " 〔词组〕", "dict")
            self.text.insert("end", f"  —  {gloss}\n", "def")
            self.text.tag_bind(tag, "<Button-1>", lambda e, ww=w: self._goto_word(ww))
            self.text.tag_bind(tag, "<Enter>", lambda e: self.text.config(cursor="hand2"))
            self.text.tag_bind(tag, "<Leave>", lambda e: self.text.config(cursor=""))
        self.text.insert("end", "\n")

    # ---------- 截图整句模式（词组优先 + 逐词可点） ----------

    @staticmethod
    def _fmt_phrase_def(defi: str) -> str:
        """词组词条（如 feel like sth）无义项编号，转换时整条是一行——
        在'中文段之后的英文例句'处断行，行级渲染器才能拆出灰色译文行。"""
        if "\n" in defi:
            return defi
        return re.sub(r"(?<=[\u4e00-\u9fff。！？；])\s+(?=[A-Za-z\"'])", "\n", defi)

    def _fmt_phrase_entries(self, entries):
        for e in entries:
            e.definition = self._fmt_phrase_def(e.definition)
        return entries

    def _phrase_entries(self, d, gram: str):
        """单词库的词组查询：精确命中 → Oxford 式占位符尾巴匹配。
        如 'feel like' 命中词头 'feel like sth'（尾部全是 sth/like doing 等占位符）。
        重定向行（定义开头含 'See 见词条'）排后，跨候选词头优先取实质释义。"""

        def _is_redirect(defn: str) -> bool:
            return defn.startswith("See ") or "See 见词条" in defn[:100]

        found = d.lookup(gram)
        real = [e for e in found if not _is_redirect(e.definition)]
        if real:
            return self._fmt_phrase_entries(real)
        g = normalize(gram)
        if " " not in g:
            return []
        cand: list[str] = []
        for k in d.prefix(g, 30):
            if not k.startswith(g + " "):
                continue
            rest = k[len(g):]
            toks = re.findall(r"[A-Za-z']+|[^\sA-Za-z']+", rest)
            if all(t.lower() in PHRASE_FILLER or set(t) <= PHRASE_PUNCT for t in toks):
                cand.append(k)
        entries: list = []
        for k in cand:
            entries.extend(e for e in d.lookup(k) if not _is_redirect(e.definition))
        if entries:
            return self._fmt_phrase_entries(entries)
        return self._fmt_phrase_entries(d.lookup(cand[0])) if cand else []

    def _phrase_query(self, tokens: list[str]) -> str:
        """n-gram 词组优先：3 词 → 2 词连续组合，返回首个命中显示词库的词组。
        如 'I really feel like having' 里提出 feel like（Oxford 有独立词条）。"""
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        if not display:
            return ""
        for n in (3, 2):
            for i in range(len(tokens) - n + 1):
                gram = " ".join(tokens[i:i + n])
                for d in display:
                    if self._phrase_entries(d, gram):
                        return gram
        return ""

    def _show_sentence(self, text: str, tokens: list[str]):
        """句子模式视图：原句 + 一行可点查词（词组置顶）+ 自动查主查询。"""
        phrase = self._phrase_query(tokens)
        phrase_set = set(phrase.casefold().split()) if phrase else set()
        content = [t for t in tokens
                   if t.lower() not in STOPWORDS and t.casefold() not in phrase_set]
        auto = phrase or (content[0] if content else (tokens[0] if tokens else ""))
        self.text.delete("1.0", "end")
        self.text.insert("end", "〔截图整句〕\n", "dict")
        self.text.insert("end", f"{text}\n\n", "word")
        self.text.insert("end", "点击查词：", "dict")
        if phrase:
            self.text.insert("end", "【词组】", "dict")
            self.text.insert("end", phrase, ("phr_hit", "word"))
            self.text.tag_bind("phr_hit", "<Button-1>", lambda e: self._goto_word(phrase))
            self.text.tag_bind("phr_hit", "<Enter>", lambda e: self.text.config(cursor="hand2"))
            self.text.tag_bind("phr_hit", "<Leave>", lambda e: self.text.config(cursor=""))
            if content:
                self.text.insert("end", "　", "def")
        show = content[:12]
        for j, w in enumerate(show):
            tag = f"sentw{j}"
            self.text.insert("end", w, (tag, "word"))
            self.text.tag_bind(tag, "<Button-1>", lambda e, ww=w: self._goto_word(ww))
            self.text.tag_bind(tag, "<Enter>", lambda e: self.text.config(cursor="hand2"))
            self.text.tag_bind(tag, "<Leave>", lambda e: self.text.config(cursor=""))
            if j < len(show) - 1:
                self.text.insert("end", "  ", "def")
        self.text.insert("end", "\n\n", "def")
        if auto:
            self.var.set(auto)
            self._render_results(auto, record=True, clear=False)

def main():
    root = tk.Tk()
    app = MiniDictApp(root)
    # 命令行查词：python -m minidict [word]
    if len(sys.argv) > 1 and sys.argv[1].strip():
        app.var.set(sys.argv[1].strip())
        root.after(200, app._do_search)
    # 快捷键提示（全局热键仅在 Windows 生效；应用内快捷键全平台有效）
    from minidict import hotkeys as hkmod
    hint = hkmod.status_hint(hkmod.build_bindings(app._hk_config))
    if app.hotkeys is not None and app.hotkeys.available:
        app.status.config(text=hint + "　", foreground="#1a5fb4")
    else:
        app.status.config(text=hint + "　", foreground="#555555")
    root.mainloop()


if __name__ == "__main__":
    main()
