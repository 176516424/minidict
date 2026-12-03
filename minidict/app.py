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
import time
import traceback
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

# 离线发音：Windows SAPI TTS（按词语言选语音；零第三方依赖）
PS_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
TTS_SCRIPT = (
    "Add-Type -AssemblyName System.Speech;"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$p = $env:MDICT_VOICE_PATTERN;"
    "if (-not $p) { $p = 'en-*' };"
    "$v = $s.GetInstalledVoices() | "
    "Where-Object { $_.VoiceInfo.Culture.Name -like $p } | Select-Object -First 1;"
    "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) };"
    "$s.Rate = -1;"
    "$s.Speak($env:MDICT_WORD)"
)

# Oxford 式释义的行分类：义项编号行 / 例句行 / SYN-OPP 标签行 / 中文译文行
SENSE_LINE = re.compile(r"^(\d+)[ ]+(★[ ]*)?(.*)$", re.S)
LABEL_LINE = ("SYN", "OPP", "PHRASAL", "SEE", "USAGE")
CN_GLYPH = re.compile(r"[\u4e00-\u9fff]")
# 词性标记行（整行就是词性缩写）：n. / v. / vi. / adj. / phr v. 等。
# 渲染时若同一数据行尾部带中文释义，则同行合并（「n. 资源」）而非折成两行
POS_WORD = re.compile(
    r"(?:phr(?:ase)?\s*v(?:erb)?|adj|adv|conj|pron|interj|prep|art|aux|abbr"
    r"|pl|sing|num|vi|vt|n|v|u|c)\.?", re.I)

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

# 词性识别（句子视图着色 + 注释行小标签）：从词条头部解析，零推断、只用词库数据。
# Oxford 全词（noun/verb/adjective…）与缩写（n./v./adj.…）两种形态都收；
# 映射到中文类别。解析只看词条头（首个换行前 ~160 字符），避免释义正文
# 里的普通单词（如 "the verbs be, do"）造成误判。
_POS_EN = {
    "noun": "名", "verb": "动", "adjective": "形", "adverb": "副",
    "preposition": "介", "pronoun": "代", "conjunction": "连",
    "determiner": "限", "exclamation": "叹", "interjection": "叹",
    "modal verb": "动", "number": "数", "prefix": "前缀", "suffix": "后缀",
}
_POS_ABBR = {
    "n": "名", "v": "动", "vi": "动", "vt": "动", "adj": "形", "adv": "副",
    "prep": "介", "pron": "代", "conj": "连", "det": "限", "num": "数",
    "int": "叹", "excl": "叹", "interj": "叹", "aux": "动",
}
_POS_EN_RE = re.compile(
    r"\b(noun|verb|adjective|adverb|preposition|pronoun|conjunction"
    r"|determiner|exclamation|interjection|modal\s+verb|number|prefix|suffix)\b",
    re.I)
_POS_ABBR_RE = re.compile(
    r"(?<![A-Za-z])(n|vt|vi|v|adj|adv|prep|pron|conj|det|num|int|excl|interj|aux)"
    r"\.(?![A-Za-z])", re.I)
# 句子视图词性着色（沿用现有蓝绿灰色板）：名=蓝(默认实词色)、动=绿、形/副=紫
POS_COLOR = {"动": "#26a269", "形": "#7c52c7", "副": "#7c52c7"}


class MiniDictApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MiniDict — 最小词典")
        self.root.geometry("720x560")
        self.root.minsize(560, 420)
        # 回调异常兜底：pythonw 无控制台，按钮/热键里抛的异常默认无声消失
        # （主窗若已 withdraw 还会表现成「程序退出」）。改为落盘到日志。
        root.report_callback_exception = self._report_callback_exception

        self.dicts: list = []
        self._metas: list[dict] = []  # [{"path", "enabled"}]，与 self.dicts 一一对应
        self._load_dicts()

        self.mywords = MyWords(MYWORDS)
        self._seed_mywords()

        self.history = History(HISTORY)

        self.current_word = ""  # 当前查到的词（供收藏）
        self._speak_after_id = None  # 发音去抖的 after 任务 id

        self._build_ui()
        self.entry.focus_set()

    def _report_callback_exception(self, exc, val, tb):
        """Tk 回调异常兜底：完整堆栈落盘；主窗若已隐藏则拉回，避免「假退出」。"""
        from minidict import sniplog
        sniplog.dump("".join(traceback.format_exception(exc, val, tb)))
        try:
            if self.root.state() == "withdrawn":
                self.root.deiconify()
        except Exception:
            pass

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
        word = (self.current_word or "").strip()   # 只读当前词；无当前词不读输入框残留
        if not word:
            if self._speak_after_id is not None:
                self.root.after_cancel(self._speak_after_id)
                self._speak_after_id = None
            return
        if self._speak_after_id is not None:
            self.root.after_cancel(self._speak_after_id)

        def fire():
            self._speak_after_id = None
            w = (self.current_word or "").strip()   # 到点重读，只发最后一次
            if not w:
                return
            threading.Thread(target=self._speak_worker, args=(w,), daemon=True).start()

        self._speak_after_id = self.root.after(500, fire)

    def _speak_worker(self, word: str):
        try:
            pattern = "zh-*" if HAS_CJK.search(word) else "en-*"
            env = dict(os.environ, MDICT_WORD=word, MDICT_VOICE_PATTERN=pattern)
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
        star_btn = getattr(self, "star_btn", None)
        if star_btn is None or not star_btn.winfo_exists():
            return                                  # 空态/未找到：词头动作不存在
        if self.current_word and self.current_word in self.mywords:
            star_btn.configure(text="★ 已在我的单词", style="Starred.TButton")
        else:
            star_btn.configure(text="☆ 加入我的单词", style="TButton")

    def _render_head_actions(self):
        """结果词头动作（发音/收藏，拍板第 4 条）：嵌入查询词行尾。
        无当前词（空态/未找到/反查）不出现——按钮自然不可点，
        发音也不会再读输入框里的残留文本。"""
        if not self.current_word:
            return
        bar = ttk.Frame(self.text)
        ttk.Button(bar, text="🔊 发音", width=7, command=self._speak).pack(side="left")
        self.star_btn = ttk.Button(bar, text="☆ 加入我的单词", width=15,
                                   command=self._toggle_star)
        self.star_btn.pack(side="left", padx=(6, 0))
        self._update_star()
        self.text.insert("end", "  ", "def")
        self.text.window_create("end", window=bar)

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
                          foreground="#888888", padding=12, justify="center"
                          ).pack(fill="both", expand=True)
                return
            lb = tk.Listbox(body, font=("Segoe UI", 13), activestyle="dotbox")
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

    # ---------- UI ----------
    def _build_ui(self):
        root = self.root

        # 样式：已收藏状态的按钮 + 窗体底色（窗口/中框 #f3f3f3，与白底结果区分层级）
        style = ttk.Style()
        style.configure("Starred.TButton", foreground="#c01c28")
        try:
            for cls in ("TFrame", "TLabel"):
                style.configure(cls, background="#f3f3f3")
            # 快捷键窗的组合键显示框：白底描边（替代旧 tk groove 控件）
            style.configure("Hk.TLabel", background="#ffffff",
                            foreground="#333333", borderwidth=1, relief="solid")
            root.configure(background="#f3f3f3")
        except tk.TclError:
            pass

        # 先固定底部栏，再让中间区域占满剩余空间（避免 expand 把底栏挤出窗口）
        bottom = ttk.Frame(root, padding=(14, 6, 14, 12))
        bottom.pack(fill="x", side="bottom")

        # 顶部：搜索
        top = ttk.Frame(root, padding=(14, 12, 14, 6))
        top.pack(fill="x", side="top")
        self.var = tk.StringVar()
        # 查词紧贴输入框（拍板第 4 条）：同一行，输入框占满、按钮右贴
        entryrow = ttk.Frame(top)
        entryrow.pack(fill="x")
        self.entry = ttk.Entry(entryrow, textvariable=self.var, font=("Segoe UI", 18))
        self.entry.pack(fill="x", expand=True, ipady=6, side="left")
        search_btn = ttk.Button(entryrow, text="查词", command=self._do_search, width=8)
        search_btn.pack(side="left", padx=(8, 0))
        # 输入联想（借鉴欧路 DicLibs::addNormalizedSuggestionList）
        self.tip_win = None
        self.tip_list = None
        self._tip_items: list[tuple[str, str]] = []  # (显示文本, 选中后填入的词)
        self._debounce_id = None  # 逐键查询防抖的 after 任务 id
        self.entry.bind("<KeyRelease>", self._on_entry_key)
        self.entry.bind("<Return>", self._on_entry_return)
        self.entry.bind("<Up>", lambda e: (self._tip_move(-1), "break")[1])
        self.entry.bind("<Down>", lambda e: (self._tip_move(1), "break")[1])
        self.entry.bind("<Escape>", lambda e: self._hide_tips())
        self.entry.bind("<FocusOut>", lambda e: self.root.after(180, self._hide_tips))
        # 工具区：截图取词（发音/收藏已移到结果词头，见 _render_head_actions）
        toolrow = ttk.Frame(top)
        toolrow.pack(fill="x", pady=(6, 0))
        snap_btn = ttk.Button(toolrow, text="📷 截图取词", command=self._snip_capture)
        snap_btn.pack(side="left")
        # Tab 序：输入框 → 查词 → 截图取词 → 结果区（含词头动作）→ 底栏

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
        # 词条分层排版（2026-12-03 规格）：
        # 查询词 18 粗近黑 / 词典词头 14 粗 + 间隔点次要色 / 音标 12 灰 /
        # 词性句型 11 斜体灰 / 义项号 12 粗蓝 / 释义 12 / 中文独立灰行
        self.text.tag_config("head", font=("Segoe UI", 18, "bold"),
                             foreground="#1a1a1a")            # 查询词（主词头）
        self.text.tag_config("word", font=("Segoe UI", 14, "bold"),
                             foreground="#1a5fb4")            # 可点词（词组行/反查/建议）
        self.text.tag_config("hw", font=("Segoe UI", 14, "bold"),
                             foreground="#1a1a1a")            # 词典词头（节内）
        self.text.tag_config("hw_sep", font=("Segoe UI", 14, "bold"),
                             foreground="#9a9a9a")            # 词头间隔点（次要色）
        self.text.tag_config("ipa", font=("Segoe UI", 12),
                             foreground="#555555")            # 音标（Segoe UI 自带 IPA）
        self.text.tag_config("pos", font=("Segoe UI", 11, "italic"),
                             foreground="#555555")            # 词性/句型/语法标注
        self.text.tag_config("dict", foreground="#888888", font=("Segoe UI", 10))
        self.text.tag_config("def", foreground="#222222", lmargin1=6, lmargin2=6)
        self.text.tag_config("asm_title", font=("Segoe UI", 12, "bold"),
                             foreground="#1a5fb4")
        self.text.tag_config("miss", foreground="#c01c28")
        self.text.tag_config("sep", foreground="#e0e0e0")     # 词库节间分隔线
        # Oxford 式排版：义项 / 例句 / 译文
        self.text.tag_config("sen_num", font=("Segoe UI", 12, "bold"), foreground="#1a5fb4")
        self.text.tag_config("sen", lmargin1=6, lmargin2=28)
        self.text.tag_config("ex_mark", font=("Segoe UI", 12, "bold"), foreground="#26a269")
        self.text.tag_config("ex", lmargin1=26, lmargin2=26, foreground="#333333")
        self.text.tag_config("cn", lmargin1=26, lmargin2=26, foreground="#6a6a6a")
        # 纯中文行（前面没有英文正文可对齐）：与普通正文同边距，避免孤行中文悬空
        self.text.tag_config("cn_flat", lmargin1=6, lmargin2=6, foreground="#6a6a6a")
        self.text.tag_config("lbl", font=("Segoe UI", 11, "bold"), foreground="#b14500", lmargin1=26)
        self.text.tag_config("welcome_tip", font=("Segoe UI", 14), foreground="#555555")
        self.text.configure(spacing1=2, spacing3=8)

        # 底部栏三段并存（拍板：状态栏互不覆盖）：
        # status=词库/词条/生词统计；msg=截图识别等瞬时消息；hint=全局热键提示
        self.status = ttk.Label(bottom, text="", foreground="#555555")
        self.status.pack(side="left")
        self.msg = ttk.Label(bottom, text="", foreground="#555555")
        self.msg.pack(side="left", padx=(14, 0))
        ttk.Button(bottom, text="历史", command=self._open_history).pack(side="right")
        ttk.Button(bottom, text="快捷键", command=self._open_hotkey_cfg).pack(side="right", padx=8)
        ttk.Button(bottom, text="我的单词", command=self._open_mywords).pack(side="right")
        ttk.Button(bottom, text="词库管理", command=self._open_dictmgr).pack(side="right", padx=8)
        self.hint = ttk.Label(bottom, text="", foreground="#1a5fb4")
        self.hint.pack(side="right", padx=(0, 12))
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
        # 与另外三个副窗统一用 ttk 控件
        ttk.Label(win, text="点「修改」后直接按下新组合键\n（需含 Ctrl/Alt/Win 修饰键，或为 F1-F24）",
                  foreground="#666666", justify="left", padding=(0, 8)
                  ).pack(anchor="w", padx=14, pady=(12, 4))
        rows: dict[str, tuple] = {}
        for action in hkmod.ACTION_NAMES:
            f = ttk.Frame(win)
            f.pack(fill="x", padx=14, pady=4)
            ttk.Label(f, text=hkmod.ACTION_NAMES[action], width=11,
                      anchor="w").pack(side="left")
            lbl = ttk.Label(f, text=self._hk_config.get(action, "—"), width=15,
                            anchor="center", style="Hk.TLabel")
            lbl.pack(side="left", padx=(8, 0), ipady=2)
            btn = ttk.Button(f, text="修改", width=6, cursor="hand2",
                             command=lambda a=action, l=lbl: self._capture_hotkey(a, l, win))
            btn.pack(side="left", padx=8)
            rows[action] = (lbl, btn)
        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=14, pady=(10, 12))
        ttk.Button(btns, text="恢复默认", cursor="hand2",
                   command=lambda: self._reset_hotkeys(rows, win)).pack(side="left")
        ttk.Button(btns, text="关闭", cursor="hand2",
                   command=win.destroy).pack(side="right")
        win.grab_set()
        return win

    def _reset_hotkeys(self, rows, win):
        from minidict import hotkeys as hkmod
        self._hk_config = dict(hkmod.DEFAULT_CONFIG)
        self._save_hk_config()
        self._apply_hotkeys()
        for action, (lbl, _btn) in rows.items():
            lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
        self._update_hotkey_hint()
        _ = win

    def _capture_hotkey(self, action: str, lbl, win):
        """进入按键捕获模式：下一次按键即为新热键（Esc 取消）。"""
        self._hk_editing = action
        lbl.configure(text="按下新组合键…", foreground="#b14500")

        def on_key(e):
            if self._hk_editing != action:
                return
            win.unbind("<KeyPress>")
            self._hk_editing = None
            if e.keysym == "Escape":
                lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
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
                lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
                return "break"
            spec = "+".join(mods + [key])
            from minidict import hotkeys as hkmod
            try:
                hkmod.parse_combo(spec)
            except hkmod.HotkeyError as ex:
                messagebox.showwarning("无效热键", str(ex), parent=win)
                lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
                return "break"
            # 两个动作不能共用同一组合键
            other = [a for a, s in self._hk_config.items() if s == spec and a != action]
            if other:
                messagebox.showwarning("热键冲突",
                                       f"{spec} 已被「{hkmod.ACTION_NAMES[other[0]]}」使用",
                                       parent=win)
                lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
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
        lbl.configure(text=self._hk_config.get(action, "—"), foreground="#333333")
        self._update_hotkey_hint()

    def _update_hotkey_hint(self):
        """按当前配置刷新状态栏热键提示（写 hint 槽，不覆盖词库统计）。"""
        from minidict import hotkeys as hkmod
        if self.hotkeys is not None and self.hotkeys.available:
            self.hint.config(
                text=hkmod.status_hint(hkmod.build_bindings(self._hk_config)) + "　",
                foreground="#1a5fb4")
        else:
            self.hint.config(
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
            if not self.dicts:
                # 空态：没有任何已导入词库（含内置）
                empty = ttk.Label(frame, text="暂无已导入词库\n\n点下方「导入词库…」添加",
                                  foreground="#888888", padding=12, justify="center")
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
                ttk.Label(body, text="暂无查词历史", foreground="#888888",
                          padding=12, justify="center").pack(fill="both", expand=True)
                return
            lb = tk.Listbox(body, font=("Segoe UI", 12), activestyle="dotbox")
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

    def _show_welcome(self):
        """短空态：两行提示（不写成功能说明书）。"""
        self.current_word = ""
        self._update_star()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "输入单词，或输入中文反查英文词\n", "welcome_tip")
        self.text.insert("end", "F4 截图取词 · Ctrl+O 唤起主窗 · Ctrl+F 聚焦输入\n", "dict")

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

    # ---------- Oxford 扁平条目分层解析（词头/音标/词性/义项/中文/例句） ----------
    # Oxford8.csv 是单行扁平文本；O8C.mdx 导出更碎（一 token 一行）。
    # 两者统一重组为扁平文本后按结构切块渲染；尾部重复词形+音标清理。
    _HEAD_IPA = re.compile(
        r"^(?P<hw>[A-Za-z·][A-Za-z·'\-]*)\s+/(?P<ipa>[^/]+)/(?P<rest>.*)$", re.S)
    _INLINE_SENSE = re.compile(r"(?:^|\s)(?P<num>\d+)\s+(?=[A-Za-z('（])")
    _POS_TAIL_REGION = re.compile(
        r"^(?P<pos>.*?\(\s*(?:NAmE|BrE)\s*\))\s+(?P<rest>.+)$", re.S)
    _SENSE_LABEL = re.compile(
        r"^(?P<label>[A-Za-z][A-Za-z'\-]*\s*\([^)]*\))\s+(?P<rest>.+)$", re.S)
    _POS_WORDS = {"noun", "verb", "adjective", "adj", "adverb", "adv",
                  "preposition", "conjunction", "pronoun", "exclamation",
                  "determiner", "modal", "auxiliary", "phrase", "prefix",
                  "suffix", "number", "linking", "see", "also"}
    # 尾部重复段：词形表 + 重复词头 + 重复音标（如
    # "credential credentials cre·den·tial / krəˈdenʃl ; NAmE krəˈdenʃl /"）
    # 词头 token 含间隔点 ·（cre·den·tial），缺失会让尾部清理回溯失败
    _TAIL_REPEAT = re.compile(
        r"(?:\s+[A-Za-z·][A-Za-z·'\-]*){1,8}\s+/[^/]+/\s*$")

    @staticmethod
    def _is_oxford_ipa(ipa: str) -> bool:
        """Oxford 音标特征：UK/US 分号或 NAmE/BrE 标注。"""
        return ";" in ipa or "NAmE" in ipa or "BrE" in ipa

    @classmethod
    def _rejoin_fragment(cls, defi: str) -> str:
        """MDX 碎片条目（一 token 一行，第 2 行是孤立的 "/"）重组为扁平文本。
        先剥离来源标记行——它占着首行会让 lines[1] != "/"，判定失败
        词条退回一词一行碎行。"""
        lines = [l.strip() for l in cls._split_source_marker(defi)[1].split("\n")
                 if l.strip()]
        if len(lines) < 4 or lines[1] != "/":
            return "\n".join(lines)
        return " ".join(lines)

    # 条目正文里的来源标记行（(O8C) 等）：现网两份词库均未出现，防御性支持
    _SOURCE_LINE = re.compile(r"^\(([A-Za-z][A-Za-z0-9]{0,11})\)$")

    @classmethod
    def _split_source_marker(cls, defi: str) -> tuple[str, str]:
        """提取首/尾来源标记行（如 (O8C)），返回 (标记名, 剩余正文)。
        来源已由〔词库名〕节标题表达；正文里再出现只会在重组判定
        与分层渲染之间打碎条目，必须先收掉。"""
        lines = [l.strip() for l in defi.split("\n")]
        src = ""
        for idx in ([0, len(lines) - 1] if len(lines) > 1 else [0]):
            if lines[idx] and cls._SOURCE_LINE.match(lines[idx]):
                src = lines[idx][1:-1]
                lines.pop(idx)
                break
        return src, "\n".join(lines)

    @classmethod
    def _is_oxford_entry(cls, defi: str) -> bool:
        """Oxford 扁平形态：开头是「词头 + /音标/」且音标带 Oxford 特征。"""
        first = cls._rejoin_fragment(defi).split("◆", 1)[0].strip()
        m = cls._HEAD_IPA.match(first)
        return bool(m and cls._is_oxford_ipa(m.group("ipa")))

    @classmethod
    def _strip_tail_repeat(cls, line: str) -> str:
        """删尾部重复段（词形表+重复词头+重复音标），避免「同一内容两遍」。"""
        m = re.search(r"/([^/]+)/\s*$", line)
        if m and cls._is_oxford_ipa(m.group(1)):
            return cls._TAIL_REPEAT.sub("", line).rstrip()
        return line

    def _insert_entry(self, defi: str, dname: str = ""):
        """词条渲染分发：Oxford 扁平条目走分层解析，其余走逐行渲染。
        来源标记行（(O8C) 等）先剥离：与词库名相同直接吞掉（节标题已表达），
        不同则渲染为灰色小标签，绝不让它挡住分层路径。"""
        src, defi = self._split_source_marker(defi)
        if src and src.casefold() != (dname or "").casefold():
            self.text.insert("end", f"〔来源 {src}〕\n", "dict")
        if self._is_oxford_entry(defi):
            self._insert_oxford_definition(defi)
        else:
            self._insert_definition(defi)

    def _insert_headword(self, hw: str):
        """词头渲染：间隔点用次要色（cre·den·tial）。"""
        for p in re.split(r"(·)", hw):
            if not p:
                continue
            self.text.insert("end", p, "hw_sep" if p == "·" else "hw")

    def _insert_oxford_definition(self, defi: str):
        """Oxford 条目分层渲染。◆ 分段：首段是主段（词头/音标/词性/义项），
        其余段为例句或被 ◆ 隔开的后续义项（Oxford 导出里义项 2 常跟在
        例句后面）。"""
        text = self._rejoin_fragment(defi)
        segments = [seg.strip() for seg in text.split("◆") if seg.strip()]
        for si, seg in enumerate(segments):
            if si == 0:
                self._insert_oxford_main(seg)
            elif re.match(r"^\d+\s+[A-Za-z('（]", seg):
                # 被 ◆ 隔开的后续义项段（含尾部重复，先清理）
                self._insert_inline_sense(self._strip_tail_repeat(seg))
            else:
                self._insert_example_segment(seg)

    def _insert_oxford_main(self, seg: str):
        """主段：词头 + 音标 + 词性/句型 + 若干 inline 义项。"""
        seg = self._strip_tail_repeat(seg)
        m = self._HEAD_IPA.match(seg)
        rest = seg
        if m and self._is_oxford_ipa(m.group("ipa")):
            self._insert_headword(m.group("hw"))
            self.text.insert("end", " ", "hw")
            self.text.insert("end", "/" + m.group("ipa").strip() + "/", "ipa")
            self.text.insert("end", "\n")
            rest = m.group("rest").strip()
        senses = list(self._INLINE_SENSE.finditer(rest))
        pos_part = rest[:senses[0].start()].strip() if senses else rest.strip()
        if pos_part:
            self._insert_pos_and_def(pos_part)
        for s in senses:
            self._insert_inline_sense(rest[s.start():].strip())

    def _insert_pos_and_def(self, part: str):
        """紧缩条目的词性/句型段：拆成 词性行 + 英文释义行 + 中文行。
        「verb credential sb ( NAmE) to provide sb with credentials 提供证明书」
        → 词性行 / 释义行 / 中文行，不再整段黏住。"""
        m = self._POS_TAIL_REGION.match(part)
        if m:                                   # 区域标注收尾：其后是释义
            self.text.insert("end", m.group("pos") + "\n", "pos")
            def_en, def_cn = self._split_cn(m.group("rest"))
            self.text.insert("end", def_en + "\n", "def")
            if def_cn:
                self.text.insert("end", def_cn + "\n", "cn_flat")
            return
        en, cn = self._split_cn(part)
        # 纯词性/标注段（noun [plural ] 等）或无区域标注的词性+模板
        self.text.insert("end", en + "\n", "pos")
        if cn:
            self.text.insert("end", cn + "\n", "cn_flat")

    def _insert_inline_sense(self, seg: str):
        """inline 义项段：「1 credentials (as/for sth) the qualities… 资格；资历」。"""
        m = re.match(r"^(\d+)\s+(.*)$", seg, re.S)
        if not m:
            return
        num, rest = m.group(1), m.group(2)
        en, cn = self._split_cn(rest)
        lab = None
        ml = self._SENSE_LABEL.match(en)
        if ml:
            lab, en = ml.group("label"), ml.group("rest")
        self.text.insert("end", f"{num} ", "sen_num")
        if lab:
            self.text.insert("end", lab + " ", "pos")
        self.text.insert("end", en + "\n", "sen")
        if cn:
            self.text.insert("end", cn + "\n", "cn")

    def _insert_example_segment(self, seg: str):
        """例句段：「He has all the credentials for the job. 他做这项工作完全够格。」"""
        en, cn = self._split_cn(seg)
        self.text.insert("end", "◆ ", "ex_mark")
        self.text.insert("end", en + "\n", "ex")
        if cn:
            self.text.insert("end", cn + "\n", "cn")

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
            if not en and cn:
                # 纯中文行（无英文正文可对齐）：不套 26px 缩进，与普通正文对齐，
                # 避免「资源」这类孤行中文悬空缩进（cn 的 26px 是给义项/例句下方的译文用的）
                self.text.insert("end", cn + "\n", "cn_flat")
                continue
            if cn and POS_WORD.fullmatch(en):
                # 词性标记行（n. / v. / adj. …）直接跟中文：同行渲染「n. 资源」，
                # 不再把中文甩到下一行 26px 缩进处（那里没有英文正文可对齐）
                self.text.insert("end", en + " ", "def")
                self.text.insert("end", cn + "\n", "cn")
                continue
            self.text.insert("end", en + "\n", "def")
            if cn:
                self.text.insert("end", cn + "\n", "cn")

    # ---------- 截图取词（借鉴欧路 SnipCapture，OCR 用开源 RapidOCR 离线识别） ----------

    def _snip_capture(self):
        """入口：全屏遮罩选区 -> 抓图 -> 离线 OCR -> 进查词管线。
        截图前隐藏主窗（对标欧路 DICT/HideMainWindowOnSnipCapture），防止截到词典自身。"""
        from minidict import ocr as ocrmod
        from minidict import sniplog
        # 重入保护：从入口起覆盖「请求→遮罩→选区→OCR→回填」全链路。
        # 绝不 withdraw 主窗——否则用户会看到「程序消失」，且 sniplog.begin()
        # 会把在飞的 run 顶成悬空 run。
        if getattr(self, "_snip_inflight", 0) > 0:
            sniplog.log("capture_ignored", reason="ocr in flight",
                        inflight=self._snip_inflight)
            self.msg.config(text="正在识别，请稍候…", foreground="#b14500")
            return
        # 先占住 in-flight 再 withdraw：期间 update()/事件循环处理 pending 的 F4 也不会重入
        self._snip_inflight = 1
        self._snip_run = sniplog.begin()
        sniplog.log("capture_enter", mainwin_visible=self.root.state() != "withdrawn")
        self._pre_snip_visible = self.root.state() != "withdrawn"
        self.root.withdraw()
        self.root.update()
        t0 = time.perf_counter()
        ok = ocrmod.ensure_runtime()
        sniplog.log("runtime", ok=ok, first_load=f"{time.perf_counter() - t0:.3f}s")
        if not ok:
            sniplog.end("runtime unavailable")
            self._snip_inflight = 0
            self._restore_after_snip()
            self.msg.config(
                text="OCR 运行库不可用：需 Windows Python 3.11–3.13，或 pip install rapidocr-onnxruntime pillow",
                foreground="#c01c28")
            return
        self.msg.config(text="拖拽框选要识别的区域，Esc 取消", foreground="#b14500")
        # 先拍全屏快照：遮罩显示"冻结的屏幕"而非黑底（对标主流截图工具）
        try:
            self._snip_screen_img = ocrmod.grab_screen(None)
            _size = getattr(self._snip_screen_img, "size", None)
            sniplog.log("snapshot_ok",
                        size=f"{_size[0]}x{_size[1]}" if _size
                        else repr(self._snip_screen_img))
        except Exception as e:
            self._snip_screen_img = None
            sniplog.error("snapshot_fail", exc=e)
            sniplog.end("snapshot fail")
            self._snip_inflight = 0
            self._restore_after_snip()
            self.msg.config(text="全屏快照失败，请重试", foreground="#c01c28")
            return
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
        from minidict import sniplog
        vx, vy, vw, vh = self._virtual_screen()
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw, vh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # DPI 缩放：1 英寸对应的像素数 / 96（100% 缩放时 = 1.0）
        try:
            dpi_scale = round(self.root.winfo_fpixels("1i") / 96, 3)
        except Exception:
            dpi_scale = 1.0
        sniplog.log("overlay", virtual=f"({vx},{vy}) {vw}x{vh}", dpi_scale=dpi_scale)
        ov = tk.Toplevel(self.root)
        ov.wm_overrideredirect(True)
        ov.wm_geometry(f"{vw}x{vh}+{vx}+{vy}")   # 覆盖全部显示器（负坐标也能铺到左侧屏）
        cv = tk.Canvas(ov, bg="black", cursor="crosshair", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        state = {"x0": 0, "y0": 0, "rect": None}
        # 背景：全屏快照（PIL Image，覆盖虚拟桌面）；抓图失败则退化为半透明遮罩
        img = getattr(self, "_snip_screen_img", None)
        bg_ok = False
        if img is not None and hasattr(img, "resize"):
            try:
                from PIL import Image, ImageTk   # Image: LANCZOS 常量所在模块
                # LANCZOS 高质量降采样：默认 BICUBIC 缩 1.5x 后文字边缘发糊，
                # 配合 Windows 回拉伸整体观感"变模糊"；LANCZOS 明显更锐
                # （7680x2160 -> 5120x1440 实测 0.22s，不构成卡顿）
                state["bg"] = ImageTk.PhotoImage(
                    img.resize((vw, vh), Image.LANCZOS))  # 引用防 GC
                cv.create_image(0, 0, image=state["bg"], anchor="nw")
                bg_ok = True
            except Exception:
                pass
        if not bg_ok:
            # 背景图生成失败绝不能留死黑屏：降级半透明遮罩（Esc 已在下方绑定）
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
            sniplog.log("select", canvas_bbox=bbox)
            if bbox[2] - bbox[0] < 4 or bbox[3] - bbox[1] < 4:
                sniplog.end("selection too small")
                self._snip_inflight = 0
                self.msg.config(text="", foreground="#555555")
                return
            img = getattr(self, "_snip_screen_img", None)
            if img is not None and hasattr(img, "crop"):
                # 画布坐标 -> 快照坐标：快照覆盖整个虚拟桌面，线性映射（兼容高 DPI 与多屏）
                sx = img.width / vw
                sy = img.height / vh
                crop_box = (int(bbox[0] * sx), int(bbox[1] * sy),
                            int(bbox[2] * sx), int(bbox[3] * sy))
                sniplog.log("crop_from_snapshot",
                            scale=f"sx={sx:.4f},sy={sy:.4f}", crop_box=crop_box)
                crop = img.crop(crop_box)
                self._snip_screen_img = None
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                sniplog.log("ocr_scheduled", screen_bbox=bbox_screen, delay_ms=100)
                self.root.after(100, lambda: self._snip_ocr(bbox_screen, crop))
            else:
                bbox_screen = (bbox[0] + vx, bbox[1] + vy, bbox[2] + vx, bbox[3] + vy)
                sniplog.log("regrab_scheduled", screen_bbox=bbox_screen, delay_ms=150,
                            reason="no snapshot, re-grab after overlay closes")
                self.root.after(150, lambda: self._snip_ocr(bbox_screen))  # 等遮罩消失再抓屏

        cv.bind("<ButtonPress-1>", on_press)
        cv.bind("<B1-Motion>", on_move)
        cv.bind("<ButtonRelease-1>", lambda e: finish(state["x0"], state["y0"], e.x, e.y))

        def _cancel(e=None):
            ov.destroy()
            self.root.unbind_all("<Escape>")
            self._snip_screen_img = None
            self._snip_inflight = 0
            sniplog.end("cancelled")
            self._restore_after_snip()
            self.msg.config(text="", foreground="#555555")
        # bind_all：无论焦点在哪（含遮罩外的窗口），Esc 都能取消遮罩
        self.root.bind_all("<Escape>", _cancel, add="+")
        ov.bind("<Escape>", _cancel)

    def _snip_ocr(self, bbox, img=None):
        """异步入口（签名不变，遮罩层 finish 回调依赖它）。

        UI 线程只画 busy 浮窗 + 启动 worker，然后立刻返回；
        grab_screen/ocr_text 全在后台线程跑，主线程 _snip_poll 轮询回填。
        seq 序号保证连续触发时旧结果丢弃，不覆盖新查询。"""
        from minidict import ocr as ocrmod
        from minidict import sniplog
        sniplog.log("ocr_begin", has_prefetched=img is not None)
        busy = None
        if bbox:
            # 识别期间的「正在识别…」浮窗（贴选区中心），避免空白假死
            try:
                busy = tk.Toplevel(self.root)
                busy.wm_overrideredirect(True)
                try:
                    busy.attributes("-topmost", True)
                except Exception:
                    pass
                tk.Label(busy, text="正在识别…", bg="#ffffff", fg="#555555",
                         font=("Segoe UI", 12), padx=14, pady=8,
                         relief="solid", bd=1).pack()
                busy.wm_geometry(f"+{(bbox[0] + bbox[2]) // 2 - 55}"
                                 f"+{(bbox[1] + bbox[3]) // 2 - 20}")
                busy.update_idletasks()   # 只刷空闲绘制，不处理 pending 的 F4 等事件
            except Exception:
                busy = None
        self._snip_seq = getattr(self, "_snip_seq", 0) + 1
        seq = self._snip_seq
        # 线程安全：worker 只 append 普通 list（GIL 原子），零 Tk 接触；
        # 不在 worker 里调 root.after——非主线程向 Tcl 注册回调会 RuntimeError。
        self._snip_results = getattr(self, "_snip_results", [])
        # 幂等置位：入口 _snip_capture 已置 1，这里只保证直调场景也有在飞标记，绝不再 +1
        self._snip_inflight = max(1, getattr(self, "_snip_inflight", 0))
        if not getattr(self, "_snip_polling", False):
            self._snip_polling = True
            self.root.after(60, self._snip_poll)

        def _worker():
            try:
                shot = img if img is not None else ocrmod.grab_screen(bbox)
                text = ocrmod.ocr_text(shot)
                err = None
            except Exception as e:
                sniplog.error("ocr_fail", exc=e)   # 纯文本写入，允许在 worker
                text, err = None, e
            self._snip_results.append((seq, bbox, text, err, busy))

        threading.Thread(target=_worker, daemon=True).start()

    def _snip_poll(self):
        """主线程轮询：取后台 OCR 结果逐个回填；还有在飞的继续排下一拍。"""
        results = getattr(self, "_snip_results", [])
        self._snip_results = []
        for item in results:
            self._snip_finish(*item)
        if getattr(self, "_snip_inflight", 0) > 0:
            self.root.after(60, self._snip_poll)
        else:
            self._snip_polling = False

    def _snip_finish(self, seq, bbox, text, err, busy):
        """OCR 结果回填（主线程执行）：busy 必销毁，过期结果丢弃，其余沿用原业务。"""
        from minidict import sniplog
        if busy is not None:
            try:
                if busy.winfo_exists():
                    busy.destroy()
            except Exception:
                pass
        # 唯一的结果侧清零点：异常/无文本/过期/成功都先销毁 busy 再减 1
        self._snip_inflight = max(0, getattr(self, "_snip_inflight", 1) - 1)
        if seq != getattr(self, "_snip_seq", 0):
            sniplog.log("ocr_stale", seq=seq, current=getattr(self, "_snip_seq", 0))
            return
        if err is not None:
            sniplog.end("ocr error")
            self._restore_after_snip()
            self.msg.config(text=f"识别失败：{err}", foreground="#c01c28")
            return
        if not text:
            sniplog.end("no text")
            self._restore_after_snip()
            self.msg.config(text="未识别出文字", foreground="#c01c28")
            return
        # 英文整句（≥3 词）走句子模式：词组优先 + 逐词可点；单词/短语直查首词
        tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
        if HAS_CJK.search(text):
            mode = "cjk"
            query = text
        elif len(tokens) >= 3:
            mode = "sentence"
            query = ""
        else:
            mode = "word"
            query = tokens[0] if tokens else ""
        sniplog.log("decision", mode=mode, n_tokens=len(tokens), tokens=tokens,
                    query=query, raw=text)
        if mode == "sentence":
            sniplog.end("sentence view")
            self._restore_after_snip()
            self.msg.config(text=f"识别到句子：{text[:40]}", foreground="#555555")
            self._show_sentence(text, tokens)
            self._snip_popup(bbox, text, tokens)
            return
        if not query:
            sniplog.end("no token")
            self._restore_after_snip()
            self.msg.config(text=f"识别到：{text[:40]}", foreground="#555555")
            return
        self.msg.config(text=f"识别到：{text[:40]}", foreground="#555555")
        # 输入框完整回填识别原文；查询对象仍是首词（单词/短语模式）
        self.var.set(text)
        self._render_results(query, record=True)
        self._restore_after_snip()
        sniplog.end("done")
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

        # 词性前缀从过滤后的文本取（HELP/◆/See 行已剔除）——否则 on 的
        # 「prep.\nHELP 」这类残头会被当成词性带出
        first_cjk = re.search(r"[\u4e00-\u9fff]", "\n".join(raw for raw, _ in lines_parts))
        prefix = ""
        if first_cjk:
            head = "\n".join(raw for raw, _ in lines_parts)[: first_cjk.start()].strip()
            # 词性缩写恒含句点（n. / v./n. / adj.），据此排除 See 等普通英文词
            if head and len(head) <= 12 and "." in head and re.fullmatch(r"[A-Za-z./&\s]+", head):
                prefix = head + " "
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
        t = re.sub(r"\s+", " ", t).strip()   # 英文兜底也用已清洗文本（无音标/HTML/NAmE）
        if len(t) > 70:
            cut = t[:70]
            i = cut.rfind(" ")
            t = (cut[:i] if i > 20 else cut) + "…"
        return t

    def _resolve_shortform(self, word: str, definition: str, display) -> str | None:
        """无中文词条的交叉引用解析：it's = 'short form 1 it is 2 it has'、
        can't = 'short form cannot' 这类词条本身没有中文释义，解出指向词，
        逐级（全短语 → 前 2 词 → 首 1 词）兜底查到中文为止。
        返回短释义（多指向词 ' / ' 连接），解不出返回 None。"""
        t = re.sub(r"/[^/\n]{1,60}/", " ", definition)      # 去音标
        t = re.sub(r"<[^>]+>", " ", t)                       # 剥 HTML
        m = re.search(r"short form\s+(.+)$", t, re.I) or re.search(r"\b=\s*(.+)$", t)
        if not m:
            return None
        wnorm = word.casefold().replace("'", "")
        out: list[str] = []
        for ref in re.split(r"\s+\d+\s+|/|;", m.group(1)):
            # 指向词里去掉与词头重复的部分（'it has it's' → 'it has'）
            toks = [tk for tk in re.findall(r"[A-Za-z']+", ref)
                    if tk.casefold().replace("'", "") != wnorm]
            if not toks:
                continue
            for cand in (" ".join(toks[:2]), toks[0]):
                if not cand:
                    continue
                for d in display:
                    ents = d.lookup(cand)
                    if ents:
                        gloss = self._plain_zh(ents[0].definition)
                        if HAS_CJK.search(gloss) and gloss not in out:
                            out.append(gloss)
                        break                       # 命中该候选即不再查下一个词库
                if len(out) >= 2:
                    break
            if len(out) >= 2:
                break
        return " / ".join(out) if out else None

    def _lookup_zh(self, word: str) -> tuple[str, str] | None:
        """快速取释义：显示词库直查 -> 词形还原兜底 -> 多词走词组词条。返回 (实际命中的词, 中文释义)。"""
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        for w in word_forms(word):
            for d in display:
                found = d.lookup(w)
                if found:
                    gloss = self._plain_zh(found[0].definition)
                    if not HAS_CJK.search(gloss):   # 缩写等无中文词条：解析交叉引用
                        alt = self._resolve_shortform(word, found[0].definition, display)
                        if alt:
                            return w, alt
                    return w, gloss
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
        pop.configure(background="#ffffff")
        try:
            pop.attributes("-topmost", True)
        except Exception:
            pass
        frm = tk.Frame(pop, bg="#ffffff", padx=10, pady=8)
        frm.pack(fill="both", expand=True)

        # 顶部：识别原文 + 复制按钮
        head = tk.Frame(frm, bg="#ffffff")
        head.pack(fill="x")
        tk.Label(head, text="📷 ", bg="#ffffff").pack(side="left")
        raw = text if len(text) <= 48 else text[:48] + "…"
        tk.Label(head, text=raw, bg="#ffffff", fg="#333333",
                 font=("Segoe UI", 11, "bold"), wraplength=380, justify="left"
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
            line = tk.Frame(frm, bg="#ffffff")
            line.pack(fill="x", pady=(5, 0))
            tk.Label(line, text=w, bg="#ffffff", fg="#1a5fb4",
                     font=("Segoe UI", 13, "bold")).pack(side="left")
            tk.Label(line, text=zh, bg="#ffffff", fg="#444444",
                     font=("Microsoft YaHei", 11), wraplength=340,
                     justify="left", anchor="w").pack(side="left", fill="x",
                                                      expand=True, padx=(8, 0))

        # 底部操作
        foot = tk.Frame(frm, bg="#ffffff")
        foot.pack(fill="x", pady=(8, 0))

        def open_main():
            close()
            self._show_main()
            self._do_search()

        tk.Button(foot, text="主窗查看完整释义", command=open_main, relief="flat",
                  bg="#eef3fb", fg="#1a5fb4", font=("Segoe UI", 9),
                  cursor="hand2").pack(side="left")
        tk.Label(foot, text="Esc 关闭", bg="#ffffff", fg="#999999",
                 font=("Segoe UI", 9)).pack(side="right")

        # 定位：框选区域下方；放不下则上方；按选区所在屏幕钳制在屏内
        # （选区在主屏 → 钳到主屏；在副屏 → 钳到整个虚拟屏，
        #   避免双屏下弹窗被拉离副屏选区或伸出虚拟屏外）
        vx, vy, vw, vh = self._virtual_screen()
        mw = self.root.winfo_screenwidth()
        mh = self.root.winfo_screenheight()
        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        if 0 <= cx < mw and 0 <= cy < mh:      # 主屏选区
            bx, by, bw, bh = 0, 0, mw, mh
        else:                                   # 副屏选区
            bx, by, bw, bh = vx, vy, vw, vh
        x = max(bx + 4, min(bbox[0], bx + bw - pw - 4))
        y = bbox[3] + 8
        if y + ph > by + bh - 4:
            y = max(by + 4, bbox[1] - ph - 8)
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
        # 连续击键只安排一次查询（200ms 防抖），联想与查询合并到同一节拍
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
        self._debounce_id = self.root.after(200, self._debounced_search)

    def _debounced_search(self):
        self._debounce_id = None
        # 逐键输入只做即时查询，不写历史（避免 study 拆成 s/st/stu/stud/study 五条）
        self._do_search(record=False)
        self._refresh_tips()

    def _on_entry_return(self, event):
        # 立即查询：先取消 pending，避免随后的防抖回调覆盖本次结果
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
            self._debounce_id = None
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

    # ---------- 查词主流程（形态分发：word / multi / sentence / zh） ----------

    def _active_dicts(self):
        return [d for d, m in zip(self.dicts, self._metas) if m.get("enabled", True)]

    def _do_search(self, record: bool = True):
        # 显式查询先取消 pending 防抖，避免随后的防抖回调覆盖本次结果
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
            self._debounce_id = None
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
            # 从句视图点词进来：顶部给返回链接（渲染后即消费，防残留）
            back = getattr(self, "_back_to_sent", None)
            self._back_to_sent = None
            if back:
                self._render_back_link()
        if not results:
            self.current_word = ""
            self._update_star()
            # 多词/整句落空 → 按形态分发：multi 走紧凑卡片，sentence 走句子视图
            assembly = None
            if " " in word and not HAS_CJK.search(word):
                assembly = self._sentence_assembly(word)
            if assembly:
                kind = self._query_kind(word)
                if kind == "sentence":
                    tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", word)
                    self._render_sentence_view(word, tokens, assembly)
                else:
                    self._render_assembly(word, assembly)
                # 组装成功同样计入历史/收藏：收藏对象优先首个词组行
                #（无词组行时用查询原句），历史记录查询原句。
                self.current_word = self._assembly_current_word(assembly, word)
                self._update_star()
                if record:
                    self.history.add(word)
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
            if zh_hits:
                # 中文反查：顶上不再是红字「未找到」（反查命中即有结果）
                self.text.insert("end", "未作为词头命中，下面是反查结果：\n", "dict")
                for w, seg, dname in zh_hits[:40]:
                    tag = f"zh{len(zh_hits)}_{w}"
                    self.text.insert("end", f"  {w}", (tag, "word"))
                    self.text.insert("end", f"  —  {seg}", "def")
                    self.text.insert("end", "\n")
                    self.text.tag_bind(tag, "<Button-1>", lambda e, ww=w: self._goto_word(ww))
                    self.text.tag_bind(tag, "<Enter>", lambda e: self.text.config(cursor="hand2"))
                    self.text.tag_bind(tag, "<Leave>", lambda e: self.text.config(cursor=""))
                self.text.insert("end", "\n")
            elif HAS_CJK.search(word):
                self.text.insert("end", "反查无命中，换一个词试试\n", "miss")
            else:
                self.text.insert("end", f"未找到 “{word}”\n\n", "miss")
            # 拼写建议（借鉴欧路 SuggestMgr：编辑距离近似）+ 前缀提示
            sugg: list[str] = []
            for d in self._active_dicts():
                sugg.extend(d.suggest(word, 5))
            if not sugg:
                for d in self._active_dicts():
                    sugg.extend(d.prefix(word, 8))
            sugg = sorted(dict.fromkeys(sugg), key=lambda s: (len(s), s))[:10]
            if sugg:
                # 拼写建议做成可点击词，不连成一句普通正文
                self.text.insert("end", "是不是想查：", "dict")
                for i, sg in enumerate(sugg):
                    if i:
                        self.text.insert("end", "　")
                    tg = f"sugg{i}"
                    self.text.insert("end", sg, (tg, "word"))
                    self.text.tag_bind(tg, "<Button-1>", lambda e, ww=sg: self._goto_word(ww))
                    self.text.tag_bind(tg, "<Enter>", lambda e: self.text.config(cursor="hand2"))
                    self.text.tag_bind(tg, "<Leave>", lambda e: self.text.config(cursor=""))
                self.text.insert("end", "\n")
            # 中文输入并列可选「中→英整句译文」层（任务 B 双向扩展），
            # 放在反查/建议之后，与英文句视图的译文层位置一致
            if HAS_CJK.search(word):
                self._render_mt_block(word)
            return

        self.current_word = word
        self._update_star()
        if record:
            self.history.add(word)  # 查词历史（仅 Enter / 查词按钮 / 联想选中 / 点击跳词时记录）
        self.text.insert("end", word, "head")
        if fallback_word:
            self.text.insert("end", f"  → 词形还原：{fallback_word}", "dict")
        self._render_head_actions()                 # 发音/收藏嵌在词头行尾
        self.text.insert("end", "\n\n", "def")
        for idx, (dname, entries) in enumerate(results):
            if idx:
                # 词库节间分隔：每库一节，不放大后续库的词头
                self.text.insert("end", "─" * 64 + "\n", "sep")
            self.text.insert("end", f"〔{dname}〕\n", "dict")
            for e in entries:
                self._insert_entry(e.definition, dname)
                self.text.insert("end", "\n")

    def _goto_word(self, word: str):
        # 从句视图点词进入详情：记住原句上下文，详情顶部给「← 返回整句」
        self._back_to_sent = getattr(self, "_sent_ctx", None)
        self.var.set(word)
        self.entry.focus_set()
        self._do_search()

    def _render_back_link(self):
        """详情页顶部的返回链接：回退到点词前的整句查询。"""
        self.text.tag_config("back_sent", foreground="#1a5fb4",
                             font=("Segoe UI", 10, "underline"))
        self.text.insert("end", "← 返回整句", "back_sent")
        self.text.tag_bind("back_sent", "<Button-1>",
                           lambda e: self._back_to_sentence())
        self.text.tag_bind("back_sent", "<Enter>",
                           lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind("back_sent", "<Leave>",
                           lambda e: self.text.config(cursor=""))
        self.text.insert("end", "\n\n", "def")

    def _back_to_sentence(self):
        ctx = getattr(self, "_sent_ctx", None)
        if ctx:
            self._show_sentence(ctx[0], ctx[1])

    # ---------- 组装查询：整句不是词条时，按词组+单词分行组装 ----------
    # 借鉴截图整句路径的词组优先策略，但用于输入框：
    # 'please on hold' → 命中词组 on hold（推迟/电话等候两义项都带上），
    # 再补单词 please。明确标注这是组装推断，不是现成释义。

    def _sentence_assembly(self, word: str):
        """整句查询落空时的组装行：[(词, '词组'|'词', 短释义)]，按原句位置排序。
        组装不出任何行返回 None（走通用未找到视图）。"""
        spans = [(m.group(0), m.start())
                 for m in re.finditer(r"[A-Za-z][A-Za-z'-]*", word)]
        tokens = [t for t, _ in spans]
        if len(tokens) < 2:
            return None
        phrase = self._phrase_query(tokens)     # 最长已有词组优先（n 从 len→2）
        phrase_set = set(phrase.casefold().split()) if phrase else set()
        # 词组按其在原句中的位置排（不提前）；记录其覆盖的 token 下标
        phrase_pos = -1
        phrase_idx: set[int] = set()
        if phrase:
            pl = phrase.casefold().split()
            for i in range(len(tokens) - len(pl) + 1):
                if [t.casefold() for t in tokens[i:i + len(pl)]] == pl:
                    phrase_pos = spans[i][1]
                    phrase_idx = set(range(i, i + len(pl)))
                    break
        rows: list[tuple[int, str, str, str]] = []   # (位置, 词, 类别, 短释义)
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
                rows.append((phrase_pos, phrase, "词组", gloss))
        seen = set(phrase_set)
        for i, (t, pos) in enumerate(spans):
            if len(rows) >= 10:      # 组装行上限：整句实词多时不截腰
                break
            if i in phrase_idx or t.lower() in STOPWORDS or t.casefold() in seen:
                continue
            hit = self._lookup_zh(t)
            if hit:
                seen.add(hit[0].casefold())
                rows.append((pos, hit[0], "词", hit[1]))
        rows.sort(key=lambda r: r[0])
        return [(w, k, g) for _, w, k, g in rows] or None

    @staticmethod
    def _query_kind(word: str) -> str:
        """输入形态分类：'zh' 中文反查 / 'word' 单词 / 'multi' 多词(2-4) /
        'sentence' 句子(≥5)。单词与整串命中的词组走完整词条视图，
        multi/sentence 分别有专门的组装卡片与句子视图。"""
        if HAS_CJK.search(word):
            return "zh"
        n = len(re.findall(r"[A-Za-z][A-Za-z'-]*", word))
        if n >= 5:
            return "sentence"
        if n >= 2:
            return "multi"
        return "word"

    @staticmethod
    def _assembly_current_word(rows, word: str) -> str:
        """收藏/星标对象：优先首个词组行（如 on hold），否则整句。"""
        for w, kind, _ in rows:
            if kind == "词组":
                return w
        return word

    @staticmethod
    def _pos_from_definition(defi: str) -> str:
        """从词条头部解析词性类别（名/动/形/副/…），解析不出返回 ''。
        只扫首个换行前 ~160 字符：词性标记总在词条头；Oxford 全词
        （verb [often passive] / noun ( plural …)）与缩写（n. 书）都认。"""
        head = defi.split("\n", 1)[0][:160]
        m_en = _POS_EN_RE.search(head)
        m_ab = _POS_ABBR_RE.search(head)
        if m_en and (not m_ab or m_en.start() <= m_ab.start()):
            return _POS_EN.get(m_en.group(0).lower().replace("  ", " "),
                               _POS_EN.get(re.sub(r"\s+", " ",
                                                  m_en.group(0).lower()), ""))
        if m_ab:
            return _POS_ABBR.get(m_ab.group(1).lower(), "")
        return ""

    def _pos_of_token(self, token: str) -> str:
        """token 的词性类别（带缓存）：经 _lookup_zh 做词形还原后查词库头。
        未命中/无词性标记返回 ''（渲染时走默认实词色）。"""
        key = token.lower()
        cache = getattr(self, "_pos_cache", None)
        if cache is None:
            cache = self._pos_cache = {}
        if key in cache:
            return cache[key]
        pos = ""
        try:
            hit = self._lookup_zh(token)
            word = hit[0] if hit else token
            for d in self._active_dicts():
                for cand in dict.fromkeys([word, token]):
                    for e in d.lookup(cand)[:3]:
                        pos = self._pos_from_definition(e.definition)
                        if pos:
                            break
                    if pos:
                        break
                if pos:
                    break
        except Exception:
            pos = ""
        cache[key] = pos
        return pos

    def _render_assembly(self, word: str, rows, label: str = "组合查询"):
        """多词（2-4 词）未命中词条的**紧凑卡片**：查询只在灰色小标题出现一次，
        不放大标题（输入框已有原句）；行按原句顺序。"""
        n = len(re.findall(r"[A-Za-z][A-Za-z'-]*", word))
        self.text.insert("end", f"〔{label} · {n} 词〕 ", "dict")
        self.text.insert("end", f"{word}", ("asm_title", "word"))
        self.text.insert("end", "  不是词条，按原句顺序组装：\n", "dict")
        self._render_assembly_rows(rows, mt_source=word)

    def _render_sentence_view(self, text: str, tokens: list[str], rows,
                              label: str = "句子"):
        """句子（≥5 词）的**专门视图**：
        - 原句作主标题，只出现一次：词组高亮、虚词置灰、实词可点击；
        - 注释行按原句位置排序并编号；
        - 虚词/未命中词在覆盖行里交代；
        - 底部并列可选整句译文层。"""
        # 记录句上下文：句内点词进详情后，详情页可「← 返回整句」回退
        self._sent_ctx = (text, tokens)
        n = len(tokens)
        self.text.insert("end", f"〔{label} · {n} 词〕\n", "dict")
        # 标题：逐 token 上色——词组橙高亮、虚词灰、实词按词性着色（可点击）：
        # 名词蓝（默认实词色）、动词绿、形容/副词紫；色标见标题下的图例行
        phrase = next((w for w, k, _ in rows if k == "词组"), "")
        phr_words = set(phrase.casefold().split()) if phrase else set()
        self.text.tag_config("sv_hl", font=("Segoe UI", 15, "bold"),
                             foreground="#b14500")
        self.text.tag_config("sv_w", font=("Segoe UI", 15),
                             foreground="#1a5fb4")
        self.text.tag_config("sv_v", font=("Segoe UI", 15),
                             foreground="#26a269")
        self.text.tag_config("sv_m", font=("Segoe UI", 15),
                             foreground="#7c52c7")
        self.text.tag_config("sv_stop", font=("Segoe UI", 15),
                             foreground="#b0b0b0")
        for m in re.finditer(r"[A-Za-z][A-Za-z'-]*", text):
            t = m.group(0)
            start = f"sv{m.start()}"
            if t.casefold() in phr_words:
                self.text.insert("end", t, (start, "sv_hl"))
                self.text.tag_bind(start, "<Button-1>",
                                   lambda e: self._goto_word(phrase))
                self.text.tag_bind(start, "<Enter>",
                                   lambda e: self.text.config(cursor="hand2"))
                self.text.tag_bind(start, "<Leave>",
                                   lambda e: self.text.config(cursor=""))
            elif t.lower() in STOPWORDS:
                self.text.insert("end", t, "sv_stop")
            else:
                pos = self._pos_of_token(t)
                body_tag = ("sv_v" if pos == "动"
                            else "sv_m" if pos in ("形", "副") else "sv_w")
                self.text.insert("end", t, (start, body_tag))
                self.text.tag_bind(start, "<Button-1>",
                                   lambda e, ww=t: self._goto_word(ww))
                self.text.tag_bind(start, "<Enter>",
                                   lambda e: self.text.config(cursor="hand2"))
                self.text.tag_bind(start, "<Leave>",
                                   lambda e: self.text.config(cursor=""))
            self.text.insert("end", " ")
        self.text.insert("end", "\n", "def")
        self._render_pos_legend()
        self.text.insert("end", "─" * 56 + "\n", "dict")
        self.text.insert("end", "整句不是词条；按原句顺序逐词注释"
                                "（点击任意一行查完整词条）：\n", "dict")
        self._render_assembly_rows(rows, numbered=True)
        # 覆盖行：交代未注释的词（虚词 + 没查到的实词），置于译文层之上
        glossed = {w.casefold() for w, _, _ in rows}
        glossed |= phr_words
        missed = [t for t in tokens
                  if t.casefold() not in glossed and t.lower() not in STOPWORDS]
        stops = [t for t in tokens if t.lower() in STOPWORDS]
        note = []
        if stops:
            note.append("虚词 " + " ".join(stops))
        if missed:
            note.append("词库未命中 " + " ".join(dict.fromkeys(missed)))
        if note:
            self.text.insert("end", "未注释：" + "；".join(note) + "\n\n", "dict")
        self._render_mt_block(text)

    def _render_pos_legend(self):
        """词性色标图例（句视图标题下）：每个类别用自身颜色渲染一次。"""
        items = [("名词", "#1a5fb4"), ("动词", "#26a269"),
                 ("形/副", "#7c52c7"), ("词组", "#b14500"), ("虚词", "#b0b0b0")]
        for i, (name, color) in enumerate(items):
            tag = f"lg{i}"
            self.text.tag_config(tag, font=("Segoe UI", 10), foreground=color)
            if i:
                self.text.insert("end", " · ", "dict")
            self.text.insert("end", name, tag)
        self.text.insert("end", "\n", "dict")

    def _render_assembly_rows(self, rows, mt_source: str | None = None,
                              numbered: bool = False):
        """组装行渲染：每行一个词组/单词 + 短释义，点击查完整词条。
        输入框组合查询与句子视图共用同一套行结构；
        单词行带词性小标签（〔名〕〔动〕…，来自词条头解析）；
        mt_source 非空时其下追加可选离线整句译文层。"""
        for i, (w, kind, gloss) in enumerate(rows):
            tag = f"asm{i}"
            if numbered:
                self.text.insert("end", f"  {i + 1}. ", "dict")
            else:
                self.text.insert("end", "  ", "def")
            self.text.insert("end", w, (tag, "word"))
            if kind == "词组":
                self.text.insert("end", " 〔词组〕", "dict")
            else:
                pos = self._pos_of_token(w)
                if pos:
                    self.text.insert("end", f" 〔{pos}〕", "dict")
            self.text.insert("end", f"  —  {gloss}\n", "def")
            self.text.tag_bind(tag, "<Button-1>", lambda e, ww=w: self._goto_word(ww))
            self.text.tag_bind(tag, "<Enter>", lambda e: self.text.config(cursor="hand2"))
            self.text.tag_bind(tag, "<Leave>", lambda e: self.text.config(cursor=""))
        self.text.insert("end", "\n")
        if mt_source:
            self._render_mt_block(mt_source)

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
        """最长连续 n-gram 优先（n 从全部 token 向下到 2），返回首个命中
        显示词库的词组。夹具/词库里若有四词词头，四词句应命中该四词组，
        而不是先被其中的两词组截走；含 Oxford 式占位符尾巴容忍
        （如 'I really feel like having' 提出 feel like → feel like sth）。"""
        display = [d for d in self._active_dicts() if getattr(d, "_mgr", None) is None]
        if not display:
            return ""
        for n in range(len(tokens), 1, -1):
            for i in range(len(tokens) - n + 1):
                gram = " ".join(tokens[i:i + n])
                for d in display:
                    if self._phrase_entries(d, gram):
                        return gram
        return ""

    def _show_sentence(self, text: str, tokens: list[str]):
        """截图整句入口：与输入框同一套形态分发——multi 紧凑卡片 /
        sentence 句子视图（原句标题 + 位置序编号行 + 覆盖行 + 译文层）。
        组装不出任何行时退化为逐词可点 + 自动查首词。"""
        rows = self._sentence_assembly(text)
        self.text.delete("1.0", "end")
        if rows:
            # 历史/收藏行为与输入框一致：收藏对象优先首个词组行，
            # 历史记原句；输入框回填完整识别原文（查询/收藏对象另算）。
            self.current_word = self._assembly_current_word(rows, text)
            self._update_star()
            self.var.set(text)
            self.history.add(text)
            kind = self._query_kind(text)
            if kind == "sentence":
                self._render_sentence_view(text, tokens, rows, label="截图整句")
            else:
                self._render_assembly(text, rows, label="截图词组")
            return
        phrase = self._phrase_query(tokens)
        phrase_set = set(phrase.casefold().split()) if phrase else set()
        content = [t for t in tokens
                   if t.lower() not in STOPWORDS and t.casefold() not in phrase_set]
        auto = phrase or (content[0] if content else (tokens[0] if tokens else ""))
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
            self.var.set(text)          # 输入框显示完整原句
            self._render_results(auto, record=True, clear=False)

    # ---------- 离线整句译文层（可选 · 异步，任务 B） ----------
    # 与词库组装并列的独立一层：offline_mt 提供 CT2/OPUS-MT 推理，
    # 本节只负责 UI 协作——占位符、轮询回填、过期丢弃。模型缺失整块不出现。

    def _render_mt_block(self, text: str):
        """整句译文层：组装/句视图注释行之下的单独一块。
        **异步**：UI 线程只画「正在翻译…」占位符，translate 在后台线程跑
        （首次含模型加载，之后是 CPU 推理），算完轮询回主线程回填。
        模型或推理库缺失时整块不显示；两层并列，互不覆盖注释行。
        seq 序号丢过期结果：连续查句时旧译文不得盖住新查询。"""
        try:
            from minidict import offline_mt
        except Exception:
            return
        try:
            if not offline_mt.model_dirs():
                return               # 无模型：整块不出现（与同步版行为一致）
        except Exception:
            return
        self._mt_seq = getattr(self, "_mt_seq", 0) + 1
        seq = self._mt_seq
        try:
            direction = {"en>zh": "英→中", "zh>en": "中→英"}.get(
                offline_mt.detect_direction(text), "")
        except Exception:
            direction = ""
        hdr = ("整句译文（离线模型"
               f"{('，' + direction) if direction else ''}，仅供参考）\n")
        ph_tag = f"mt_ph{seq}"       # 占位符与标题同 tag：失败时整块可一次删净
        self.text.insert("end", hdr, ("dict", ph_tag))
        self.text.insert("end", "  正在翻译…\n\n", ("mt_ph", ph_tag, "def"))
        # 线程安全设计：worker 只往普通 list append（GIL 原子），对 Tk 零接触；
        # 主线程 _mt_poll 轮询取结果回填。不在 worker 里调 root.after——
        # 那会从非主线程向 Tcl 注册回调，mainloop 未运行时直接 RuntimeError。
        self._mt_results = getattr(self, "_mt_results", [])
        self._mt_inflight = getattr(self, "_mt_inflight", 0) + 1
        if not getattr(self, "_mt_polling", False):
            self._mt_polling = True
            self.root.after(60, self._mt_poll)

        def _worker():
            try:
                out = offline_mt.translate(text)
            except Exception:
                out = None
            self._mt_results.append((seq, ph_tag, direction, out))
            self._mt_inflight -= 1

        threading.Thread(target=_worker, daemon=True).start()

    def _mt_poll(self):
        """主线程轮询：取后台译文结果逐个回填；还有在飞的就继续排下一拍。"""
        results = getattr(self, "_mt_results", [])
        self._mt_results = []
        for item in results:
            self._mt_finished(*item)
        if getattr(self, "_mt_inflight", 0) > 0:
            self.root.after(60, self._mt_poll)
        else:
            self._mt_polling = False

    def _mt_finished(self, seq: int, ph_tag: str, direction: str,
                     out: str | None):
        """译文后台完成回调（主线程执行）：过期结果只清残留占位符；
        现役结果就地回填，失败/无输出时整块消失（与同步版行为一致）。"""
        ranges = self.text.tag_ranges(ph_tag)
        if not ranges:               # 屏已清空/占位符已被新渲染移走
            return
        start = str(ranges[0])
        self.text.delete(ranges[0], f"{ranges[-1]}+1c")
        if seq != getattr(self, "_mt_seq", 0) or not out:
            return                   # 过期或失败：块整体不出现
        hdr = ("整句译文（离线模型"
               f"{('，' + direction) if direction else ''}，仅供参考）")
        self.text.insert(start, hdr + "\n", "dict")
        self.text.insert(f"{start}+1line", f"  {out}\n\n", "def")

# 单实例互斥量 / 恢复事件（Windows 命名内核对象；进程存活期间持有）
_MUTEX_NAME = "MiniDict_SingleInstance_Mutex"
_EVENT_NAME = "MiniDict_Restore_Event"


def _single_instance_check() -> bool:
    """Windows 单实例守卫：已有实例在跑时，给它发恢复信号并返回 True
    （调用方应立即退出，不再开新窗口）。第二次点击图标/再跑一次
    minidict.cmd → 已有窗口被唤回前台，而不是重复启动。

    设 MINIDICT_ALLOW_MULTI=1 可绕过（自动化测试/调试用）。
    非 Windows 平台不做单实例限制。
    """
    if sys.platform != "win32" or os.environ.get("MINIDICT_ALLOW_MULTI"):
        return False
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW(None, False, _MUTEX_NAME)
    if ctypes.GetLastError() != 183:         # ERROR_ALREADY_EXISTS
        return False                         # 我是第一个实例，正常启动
    evt = k32.OpenEventW(0x0002, False, _EVENT_NAME)   # EVENT_MODIFY_STATE
    if evt:
        k32.SetEvent(evt)                    # 通知已有实例唤回主窗
    return True


def _start_restore_listener(root, app):
    """已有实例侧：轮询单实例恢复事件（auto-reset），收到即唤回主窗。
    复用 Ctrl+O 的 _show_main——窗口状态变更始终在属主进程内完成，
    第二个进程只发信号，不跨进程操作任何控件。"""
    if sys.platform != "win32" or os.environ.get("MINIDICT_ALLOW_MULTI"):
        return
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.CreateEventW(None, False, False, _EVENT_NAME)   # auto-reset
    if not h:
        return

    def _poll():
        try:
            if k32.WaitForSingleObject(h, 0) == 0:       # WAIT_OBJECT_0
                app._show_main()
        except Exception:
            pass
        root.after(400, _poll)

    root.after(400, _poll)


def main():
    if _single_instance_check():
        return
    root = tk.Tk()
    app = MiniDictApp(root)
    _start_restore_listener(root, app)
    # 命令行查词：python -m minidict [word]
    if len(sys.argv) > 1 and sys.argv[1].strip():
        app.var.set(sys.argv[1].strip())
        root.after(200, app._do_search)
    # 快捷键提示（全局热键仅在 Windows 生效；应用内快捷键全平台有效）
    from minidict import hotkeys as hkmod
    hint = hkmod.status_hint(hkmod.build_bindings(app._hk_config))
    if app.hotkeys is not None and app.hotkeys.available:
        app.hint.config(text=hint + "　", foreground="#1a5fb4")
    else:
        app.hint.config(text=hint + "　", foreground="#555555")
    # 空闲预加载默认方向（en>zh）模型：后台线程付掉首次查句的加载成本；
    # 失败/无模型静默，不影响零依赖核心。只预载一个方向——
    # 两方向都常驻会多一份模型内存（zh>en 仍在首次使用时懒加载）。
    def _preload_mt():
        time.sleep(1.5)              # 等首帧画完再占 CPU
        try:
            from minidict import offline_mt
            offline_mt.preload("en>zh")
        except Exception:
            pass
    threading.Thread(target=_preload_mt, daemon=True).start()

    # 中文反查索引预热：SimpleDict 大字符串 / MdxDict 解码缓存都只构建一次，
    # 后台先建好，首次中文查询就不再付构建成本（构建全程不碰控件，线程安全）
    def _warm_zh():
        time.sleep(2.5)
        try:
            for d in app._active_dicts():
                d.warm_zh()
        except Exception:
            pass
    threading.Thread(target=_warm_zh, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
