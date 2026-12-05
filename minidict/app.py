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
from tkinter import ttk, messagebox

from minidict import ROOT
from minidict import ui as _ui
from minidict.dictlib import (
    SimpleDict, Entry, load_dict, load_csv, MyWords, History,
    normalize, word_forms, file_hash, HAS_CJK,
)
from minidict.snip import SnipMixin
from minidict.select import SelectMixin
from minidict.subwindows import SubwindowMixin
from minidict.render import RenderMixin
from minidict.sentence import SentenceMixin
from minidict.querylog import get_log
from minidict.practice import PracticeBook

ASSETS = os.path.join(ROOT, "assets")          # 随程序分发的数据文件
BUILTIN = os.path.join(ASSETS, "builtin.csv")
CONFIG = os.path.join(ROOT, "dicts.json")       # 用户运行时数据，放仓库根
MYWORDS = os.path.join(ROOT, "mywords.json")
PRACTICE = os.path.join(ROOT, "practice.json")
HISTORY = os.path.join(ROOT, "history.json")
HOTKEYS_CFG = os.path.join(ROOT, "hotkeys.json")   # 热键用户配置（可改键）
SETTINGS = os.path.join(ROOT, "settings.json")     # 通用设置（日志隐私开关等）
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


class MiniDictApp(SnipMixin, SelectMixin, SubwindowMixin, RenderMixin, SentenceMixin):
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MiniDict — 最小词典")
        self.root.geometry(f"{_ui.DEFAULT_W}x{_ui.DEFAULT_H}")
        self.root.minsize(_ui.MIN_W, _ui.MIN_H)
        # 回调异常兜底：pythonw 无控制台，按钮/热键里抛的异常默认无声消失
        # （主窗若已 withdraw 还会表现成「程序退出」）。改为落盘到日志。
        root.report_callback_exception = self._report_callback_exception

        self.dicts: list = []
        self._metas: list[dict] = []  # [{"path", "enabled"}]，与 self.dicts 一一对应
        self._load_dicts()

        self.mywords = MyWords(MYWORDS)
        self.practice = PracticeBook(PRACTICE)
        self._seed_mywords()

        self.history = History(HISTORY)

        # 通用设置（settings.json）：目前只有详细日志开关；损坏当默认值
        self._settings = self._read_settings()
        self._apply_log_settings()

        # 查询行为日志（SQLite，旁路；写失败不影响主流程）
        self.querylog = get_log()
        self._qlog_source = "entry"  # 本次查询来源，_qlog_finish 消费后复位

        self.current_word = ""  # 当前查到的词（供收藏）
        self._speak_after_id = None  # 发音去抖的 after 任务 id

        self._build_ui()
        self.entry.focus_set()

    def _report_callback_exception(self, exc, val, tb):
        """Tk 回调异常兜底：完整堆栈落盘；主窗若已隐藏则拉回，避免「假退出」；
        给用户一条不含堆栈的可行动提示（UI-08：错误不裸奔）。"""
        from minidict import sniplog
        sniplog.dump("".join(traceback.format_exception(exc, val, tb)))
        try:
            if self.root.state() == "withdrawn":
                self.root.deiconify()
            self.msg.config(text="操作出错：详情已写入 logs/ 日志，功能仍可继续使用",
                            foreground=_ui.DANGER)
        except Exception:
            pass

    # ---------- 词库管理 ----------
    def _read_saved_metas(self) -> list[tuple[str, bool]]:
        """读 dicts.json（兼容旧格式：纯路径字符串；新格式：{path, enabled}）。
        解析失败（写入中断留下的残文件等）把原文件改名 .corrupt-<时间戳> 保留，
        避免下次成功写入覆盖掉现场；返回空列表，用户重新导入即可。"""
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
            try:
                os.replace(CONFIG, "%s.corrupt-%d" % (CONFIG, int(time.time() * 1000)))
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
        # 原子写：先写 .tmp 再 os.replace，直接覆盖被中断（崩溃/断电）会让
        # dicts.json 成残文件、读取端静默返回空——用户以为导入的词库全丢了
        from minidict.dictlib import _atomic_save_json
        _atomic_save_json(CONFIG, self._metas, 2)

    def _read_settings(self) -> dict:
        """读 settings.json（通用设置）；缺失/损坏返回空 dict（全默认值）。"""
        try:
            with open(SETTINGS, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_settings(self):
        from minidict.dictlib import _atomic_save_json
        _atomic_save_json(SETTINGS, self._settings, 2)

    def _apply_log_settings(self):
        """把详细日志开关应用到 sellog/sniplog（划词/截图链路的本地敏感记录）。"""
        from minidict import sellog, sniplog
        on = bool(self._settings.get("detail_logs", True))
        sellog.set_enabled(on)
        sniplog.set_enabled(on)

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
                # 已存在但字节数不符（上次解包中断留下 0 字节残片）必须重解：
                # 跳过逻辑会把坏文件永久留住（实测 O8C.mdd 踩坑）
                if not os.path.exists(target) or \
                        os.path.getsize(target) != info.file_size:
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

    def _is_narrow_window(self) -> bool:
        """主窗是否 <=560 宽；窗口未映射（winfo_width()==1）时用 reqwidth 兜底。"""
        try:
            w = int(self.root.winfo_width())
        except (tk.TclError, ValueError):
            w = 0
        if w <= 1:
            try:
                w = int(self.root.winfo_reqwidth())
            except (tk.TclError, ValueError):
                w = 0
        return bool(w and w <= _ui.NARROW_W)

    def _render_head_actions(self, narrow: bool | None = None,
                             avail_width: int | None = None):
        """结果动作栏（UI-06 抽离）：发音/收藏在第二层 actionbar，不嵌入正文。

        布局纪律（本轮修正）：
        - 按钮先 pack（side=right）固定占位。此前对象名标签先 pack，长词头/
          整句会把右侧按钮挤出可视区（pack 先到先得，后 pack 的挨挤）。
        - 左侧只显示「动作对象」（current_word，组合查询时为词组行），
          不再重复「词条动作：」前缀——输入框与结果词头已经说清是什么词。
        - 对象名按可用宽度截断加省略号，完整文本进 tooltip。
        - 无当前词（空态/未找到/反查）时整层隐藏，发音不会读输入框残留文本。
        """
        if not self.current_word:
            self._hide_actionbar()
            return
        try:
            for w in self.actionbar.winfo_children():
                w.destroy()
            self.star_btn = ttk.Button(self.actionbar, text="☆ 加入我的单词",
                                       width=15, command=self._toggle_star)
            self.star_btn.pack(side="right")
            ttk.Button(self.actionbar, text="🔊 发音", width=7,
                       command=self._speak).pack(side="right", padx=(0, 6))
            obj = ttk.Label(self.actionbar, text=self.current_word,
                            foreground=_ui.INK_GRAY, anchor="w")
            obj.pack(side="left", fill="x", expand=True)
        except tk.TclError:
            return
        self._show_actionbar()
        # 先显示再量宽度：未映射时 winfo_width()==1，只能拿主窗宽兜底，
        # 显示后的实测宽度才是截断依据（首帧会先按兜底截断，不会溢出）
        self._fit_actionbar_label(obj)
        self._update_star()

    def _fit_actionbar_label(self, lbl):
        """动作对象名按动作栏可用宽度截断；完整文本挂 tooltip。

        宽窗下 pack 的 expand 已能给足空间，只有长句/连字符长词才触发
        截断；截断是兜底，不能反过来把按钮挤掉（按钮先 pack 保证）。
        """
        full = self.current_word
        try:
            lbl.update_idletasks()
            avail = int(self.actionbar.winfo_width())
            if avail <= 1:                    # 未映射：用主窗宽兜底
                avail = int(self.root.winfo_width()) - 28
            others = sum(w.winfo_reqwidth() + 6
                         for w in self.actionbar.winfo_children() if w is not lbl)
            room = max(48, avail - others - 8)
            import tkinter.font as tkfont
            f = tkfont.Font(font=lbl.cget("font"))
            text = full
            if f.measure(text) > room:
                while text and f.measure(text + "…") > room:
                    text = text[:-1]
                text = (text.rstrip() + "…") if text else "…"
            lbl.configure(text=text)
        except (tk.TclError, ValueError):
            pass
        if full:
            from minidict.tooltip import ToolTip
            ToolTip(lbl, full)               # 完整对象名（截断时靠它看全）

    # ---------- UI ----------
    def _build_ui(self):
        root = self.root

        # 样式：已收藏状态的按钮 + 窗体底色（窗口/中框 #f3f3f3，与白底结果区分层级）
        style = ttk.Style()
        style.configure("Starred.TButton", foreground=_ui.DANGER)
        try:
            for cls in ("TFrame", "TLabel"):
                style.configure(cls, background=_ui.BG_PAGE)
            # 快捷键窗的组合键显示框：白底描边（替代旧 tk groove 控件）
            style.configure("Hk.TLabel", background=_ui.BG_WHITE,
                            foreground=_ui.INK_SOFT, borderwidth=1, relief="solid")
            root.configure(background=_ui.BG_PAGE)
        except tk.TclError:
            pass

        # ---------- 主窗四层结构（UI-03）----------
        # 第一层 搜索与全局操作（top） / 第二层 结果操作栏（actionbar，随结果状态显隐）
        # 第三层 可滚动结果（mid，唯一 expand 区） / 第四层 状态与辅助入口（bottom）
        # 伸缩规则：top/actionbar/bottom 均 fill=x 固定高，垂直空间全部让给 mid；
        # bottom 最先 pack（side=bottom），保证窄高窗口下底栏不被挤出。
        bottom = ttk.Frame(root, padding=(14, 6, 14, 12))
        bottom.pack(fill="x", side="bottom")

        # 顶部：搜索
        top = ttk.Frame(root, padding=(14, 12, 14, 6))
        top.pack(fill="x", side="top")
        self.var = tk.StringVar()
        # 查词紧贴输入框（拍板第 4 条）：同一行。按钮先 pack（side=right）
        # 固定占位，输入框后 pack 抢剩余空间——窄窗下按钮不再被压成图标。
        entryrow = ttk.Frame(top)
        entryrow.pack(fill="x")
        self.entry = ttk.Entry(entryrow, textvariable=self.var, font=_ui.F_WELCOME)
        search_btn = ttk.Button(entryrow, text="查词", command=self._do_search, width=8)
        # 截图取词并入搜索行（次要视觉：小字号/弱前景色，区别于主按钮）
        try:
            style.configure("Snap.TButton", font=(_ui.FONT_FAMILY, 9),
                            foreground=_ui.INK_MUTED)
        except tk.TclError:
            pass
        snap_btn = ttk.Button(entryrow, text="📷 截图取词", style="Snap.TButton",
                              width=12, command=self._snip_capture)
        self.snap_btn = snap_btn          # 窄窗收成 📷：_sync_search_row 用
        snap_btn.pack(side="right")
        search_btn.pack(side="right", padx=(0, 6))
        # 清空（UI-04）：输入非空时可见；图标按钮配 tooltip 保证可发现
        self.clear_btn = ttk.Button(entryrow, text="✕", width=3,
                                    command=self._clear_query, style="Snap.TButton")
        self.clear_btn.pack(side="right", padx=(0, 6))
        self.var.trace_add("write", lambda *_: self._sync_clear_btn())
        self._sync_clear_btn()
        self.entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        # 图标型/次要按钮 tooltip（UI-04：可发现性）
        from minidict.tooltip import ToolTip
        ToolTip(self.clear_btn, "清空输入")
        ToolTip(snap_btn, "截图取词：框选屏幕文字，离线 OCR 后自动查词")
        ToolTip(search_btn, "查询当前输入（回车同效）")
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
        # Tab 序：输入框 → 查词 → 截图取词（同在 entryrow）→ 结果区（含词头动作）→ 底栏

        # 中部：结果（第三层，唯一 expand 区）
        self.mid = ttk.Frame(root, padding=(14, 6, 14, 6))
        self.mid.pack(fill="both", expand=True)
        mid = self.mid
        self.text = tk.Text(
            mid, wrap="word", font=_ui.F_ENTRY,
            bg=_ui.BG_WHITE, fg=_ui.INK, relief="solid", bd=1,
            padx=12, pady=10,
        )
        self.text.pack(fill="both", expand=True, side="left")
        scroll = ttk.Scrollbar(mid, command=self.text.yview)
        scroll.pack(fill="y", side="right")
        self.text.configure(yscrollcommand=scroll.set)
        # 词条分层排版（2026-12-03 规格；样式常量见 ui.py——UI-01 集中定义）：
        # 查询词 16 粗近黑 / 词典词头 14 粗 + 间隔点次要色 / 音标 12 灰 /
        # 词性句型 11 斜体灰 / 义项号 12 粗蓝 / 释义 12 / 中文独立灰行
        self.text.tag_config("head", font=_ui.F_TITLE,
                             foreground=_ui.INK)            # 查询词（主词头）
        self.text.tag_config("word", font=_ui.F_HEAD,
                             foreground=_ui.ACCENT)         # 可点词（词组行/反查/建议）
        self.text.tag_config("hw", font=_ui.F_HEAD,
                             foreground=_ui.INK)            # 词典词头（节内）
        self.text.tag_config("hw_sep", font=_ui.F_HEAD,
                             foreground=_ui.INK_SEP_DOT)     # 词头间隔点（次要色）
        self.text.tag_config("ipa", font=_ui.F_IPA,
                             foreground=_ui.INK_MUTED)      # 音标（Segoe UI 自带 IPA）
        self.text.tag_config("pos", font=_ui.F_POS,
                             foreground=_ui.INK_MUTED)      # 词性/句型/语法标注
        self.text.tag_config("dict", foreground=_ui.INK_GRAY, font=_ui.F_DICT)
        self.text.tag_config("def", foreground=_ui.INK_DEF, lmargin1=6, lmargin2=6)
        self.text.tag_config("asm_title", font=_ui.F_ASM,
                             foreground=_ui.ACCENT)
        self.text.tag_config("miss", foreground=_ui.DANGER)
        self.text.tag_config("sep", foreground=_ui.HAIRLINE)  # 词库节间分隔线
        # Oxford 式排版：义项 / 例句 / 译文
        self.text.tag_config("sen_num", font=_ui.F_ASM, foreground=_ui.ACCENT)
        self.text.tag_config("sen", lmargin1=6, lmargin2=28)
        self.text.tag_config("ex_mark", font=_ui.F_ASM, foreground=_ui.ACCENT_GREEN)
        self.text.tag_config("ex", lmargin1=26, lmargin2=26, foreground=_ui.INK_SOFT)
        self.text.tag_config("cn", lmargin1=26, lmargin2=26, foreground=_ui.INK_FAINT)
        # 纯中文行（前面没有英文正文可对齐）：与普通正文同边距，避免孤行中文悬空
        self.text.tag_config("cn_flat", lmargin1=6, lmargin2=6, foreground=_ui.INK_FAINT)
        self.text.tag_config("lbl", font=_ui.F_POS, foreground=_ui.ACCENT_ORANGE, lmargin1=26)
        self.text.tag_config("welcome_tip", font=_ui.F_WELCOME, foreground=_ui.INK_MUTED)
        self.text.configure(spacing1=2, spacing3=8)

        # 第二层：结果操作栏（UI-03 骨架，UI-06 填充词条动作控件）。
        # 独立层夹在 top 与 mid 之间：pack_forget 初始隐藏，不占垂直空间；
        # 显示时不挤压 mid（垂直方向 mid 是唯一 expand 区，操作栏只是固定行）。
        self.actionbar = ttk.Frame(root, padding=(14, 0, 14, 0))
        self._actionbar_shown = False

        # 底部栏分层（UI-05）：左侧长期状态（status）+ 瞬时反馈（msg）；
        # 右侧功能入口两级：词库管理（高频，一步可达）+ ☰ 工具菜单
        # （我的单词/历史/快捷键/日志，低频溢出收纳）+ 📌 固定（最右）。
        # 任何受支持宽度下功能都可达——不再依赖「隐藏提示腾位置」。
        self.status = ttk.Label(bottom, text="", foreground=_ui.INK_MUTED)
        self.status.pack(side="left")
        self.msg = ttk.Label(bottom, text="", foreground=_ui.INK_MUTED)
        self.msg.pack(side="left", padx=(14, 0))
        self.pin_btn = ttk.Button(bottom, text="📌 固定", width=8,
                                  command=self._toggle_pin)
        self.pin_btn.pack(side="right", padx=(8, 0))
        self.hint = ttk.Label(bottom, text="", foreground=_ui.ACCENT)
        self.hint.pack(side="right", padx=(0, 12))
        ttk.Button(bottom, text="词库管理", command=self._open_dictmgr).pack(
            side="right", padx=8)
        # ☰ 工具溢出菜单：低频入口收纳（键盘可 Tab 到达，菜单内方向键选择）
        self.tools_btn = ttk.Menubutton(bottom, text="☰ 工具", direction="above")
        tools_menu = tk.Menu(self.tools_btn, tearoff=0, font=(_ui.FONT_FAMILY, 10))
        tools_menu.add_command(label="我的单词", command=self._open_mywords)
        tools_menu.add_command(label="单词卡片练习", command=self._open_practice)
        tools_menu.add_command(label="历史", command=self._open_history)
        tools_menu.add_command(label="快捷键", command=self._open_hotkey_cfg)
        tools_menu.add_command(label="日志", command=self._open_log_settings)
        self.tools_btn.configure(menu=tools_menu)
        self.tools_btn.pack(side="right")
        # 窄窗底栏：随主窗尺寸隐藏/恢复热键提示（固定按钮切短文案）
        self.root.bind("<Configure>", self._sync_hint_visibility)
        self._sync_hint_visibility()
        self._refresh_status()

        # ---------- 快捷键（应用内 + 全局，借鉴欧路 HotkeyEngine） ----------
        # 必须先于 _show_welcome()：欢迎页热键提示从 _hk_config 动态生成，
        # 若顺序颠倒，首屏永远显示默认键位（用户改键后首屏不对）
        self.hotkeys = None
        self._setup_hotkeys()
        self._show_welcome()

    def _setup_hotkeys(self):
        """应用内快捷键（全平台）+ 全局热键（Windows，零依赖 ctypes）。
        热键来自 hotkeys.json 用户配置（默认 snip=Ctrl+Alt+S、show=Ctrl+Alt+M、
        select=Ctrl+Alt+D）。"""
        from minidict import hotkeys as hkmod
        self._pre_snip_visible = True
        self.hotkeys = None
        self._hk_seqs: list[str] = []          # 已注册的应用内 bind 序列，便于重绑
        self._hk_editing: str | None = None    # 设置对话框正在捕获键的动作
        self._hk_config = self._load_hk_config()
        self._apply_hotkeys(start_poll=True)
        # 启动即写底栏热键提示：此前只在改键后才刷新，默认窗口里槽位空白，
        # 用户看不到任何键位（空占位）
        self._update_hotkey_hint()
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
        # 原子写：hotkeys.json 残文件会让下次启动回退默认键位（用户改键丢失）
        from minidict.dictlib import _atomic_save_json
        try:
            _atomic_save_json(HOTKEYS_CFG, self._hk_config, 2)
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
                  foreground=_ui.INK_FAINT, justify="left", padding=(0, 8)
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
            lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
        self._update_hotkey_hint()
        _ = win

    def _capture_hotkey(self, action: str, lbl, win):
        """进入按键捕获模式：下一次「组合键」即为新热键（Esc 取消）。

        修复记录：
        - 修饰键（Ctrl/Alt/Shift 单独按下）只等待、不退出捕获——此前任何
          按键都会置 `_hk_editing = None`，用户按下 Ctrl 的瞬间捕获就结束，
          组合键永远无法完成（实测必失败）。
        - 进入捕获时注销全部全局热键：RegisterHotKey 会系统级吞掉已注册
          组合（F4/Ctrl+O 等），导致这些键既捕获不到、又会误触发动作。
          捕获结束（应用新键 / Esc / 关窗）统一经 `_apply_hotkeys` 恢复。
        """
        self._hk_editing = action
        lbl.configure(text="按下新组合键…", foreground=_ui.ACCENT_ORANGE)
        # 注销全局热键：捕获的按键才可能到达本窗口，也不会误触截图/划词
        try:
            if self.hotkeys is not None:
                self.hotkeys.stop()
        except Exception:
            pass

        def finish():
            """退出捕获模式并恢复全局热键注册。"""
            try:
                win.unbind("<KeyPress>")
            except Exception:
                pass
            if self._hk_editing == action:
                self._hk_editing = None
            self._apply_hotkeys()
            self._update_hotkey_hint()

        def on_key(e):
            if self._hk_editing != action:
                return
            # 修饰键按下属于组合键的中间态：保持捕获，等主键
            if e.keysym in ("Control_L", "Control_R", "Alt_L", "Alt_R",
                            "Shift_L", "Shift_R", "Meta_L", "Meta_R"):
                return "break"
            if e.keysym == "Escape":
                lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
                finish()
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
            if len(key) == 1 and key.isalpha():
                key = key.upper()          # 规范显示与存储（Ctrl+Alt+S 而非 Ctrl+Alt+s）
            spec = "+".join(mods + [key])
            from minidict import hotkeys as hkmod
            try:
                hkmod.parse_combo(spec)
            except hkmod.HotkeyError as ex:
                messagebox.showwarning("无效热键", str(ex), parent=win)
                lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
                finish()
                return "break"
            # 两个动作不能共用同一组合键
            other = [a for a, s in self._hk_config.items() if s == spec and a != action]
            if other:
                messagebox.showwarning("热键冲突",
                                       f"{spec} 已被「{hkmod.ACTION_NAMES[other[0]]}」使用",
                                       parent=win)
                lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
                finish()
                return "break"
            self._apply_new_hotkey(action, spec, lbl, old=self._hk_config.get(action),
                                   win=win, finish=finish)
            return "break"

        win.bind("<KeyPress>", on_key)

        def on_close(_e):
            if self._hk_editing == action:
                lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
                finish()
            return None

        # 用户没按键直接关窗：也要恢复全局热键
        win.bind("<Destroy>", on_close)
        win.focus_set()

    def _apply_new_hotkey(self, action: str, spec: str, lbl, old, win, finish=None):
        """保存新热键并重注册；全局注册失败（被占用）时回退旧值。
        finish：捕获模式的统一退出回调（解绑按键/复位标记/恢复全局热键）。"""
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
        lbl.configure(text=self._hk_config.get(action, "—"), foreground=_ui.INK_SOFT)
        if finish is not None:
            finish()
        else:
            self._update_hotkey_hint()

    def _welcome_tip(self) -> str:
        """欢迎页快捷键提示：从 hotkeys.json 当前配置动态生成，
        不再硬编码（此前写死 F4/Ctrl+O，与默认 Ctrl+Alt 组键位不符，
        用户改键后也不会跟着变）。"""
        from minidict import hotkeys as hkmod
        cfg = getattr(self, "_hk_config", None) or hkmod.DEFAULT_CONFIG
        parts = [f"{cfg.get(a, '—')} {name}"
                 for a, name in hkmod.ACTION_NAMES.items()]
        parts.append("Ctrl+F 聚焦输入")
        return " · ".join(parts) + "\n"

    def _update_hotkey_hint(self):
        """按当前配置刷新底栏热键提示（写 hint 槽，不覆盖词库统计）。

        底栏只有一行：>=860 用带动作名的压缩文案「Ctrl+Alt + S 截图 /
        M 唤回 / D 划词」；默认 720 窗四个入口+统计已占 530+px，改显
        「Ctrl+Alt S/M/D」，完整对应关系挂 hover 提示与空态第二行。
        改键后三动作前缀不一致时退回完整文案，由 _sync_hint_visibility
        按窗宽决定是否显示（不留空白标签）。
        """
        from minidict import hotkeys as hkmod
        bindings = hkmod.build_bindings(self._hk_config)
        verbose = self._window_width() >= 860
        text = (hkmod.compact_hint(bindings, verbose=verbose)
                or hkmod.status_hint(bindings))
        self.hint.config(
            text=f"　{text}",
            foreground=_ui.ACCENT if (self.hotkeys is not None
                                      and self.hotkeys.available)
            else _ui.INK_MUTED)
        # 完整说明挂 hover：窄窗只显示键位字母，动作名在这里补齐
        full = hkmod.status_hint(bindings)
        tip = getattr(self, "_hint_tip", None)
        try:
            if tip is None:
                from minidict.tooltip import ToolTip
                self._hint_tip = ToolTip(self.hint, full)
            else:
                tip.set_text(full)
        except tk.TclError:
            pass
        # 文本长度变了要重判显隐，但不在调用栈里同步改 pack（启动阶段
        # 窗口未映射，且 pack 变化会再触发 <Configure>）；排到空闲队列，
        # 由 _sync_hint_visibility 自己带重入保护执行。
        try:
            self.root.after_idle(self._sync_hint_visibility)
        except (tk.TclError, AttributeError):
            pass

    def _toggle_pin(self):
        """📌 固定/取消固定主窗：置顶（topmost）钉在当前位置，不被其他窗口
        覆盖——划词气泡、截图取词时主窗结果始终可见（GoldenDict 图钉语义）。"""
        pinned = not getattr(self, "_pinned", False)
        self._pinned = pinned
        try:
            self.root.attributes("-topmost", pinned)
        except tk.TclError:
            return
        btn = getattr(self, "pin_btn", None)
        if btn is not None:
            try:
                if self._is_narrow_window():     # 窄窗：图标表达状态
                    btn.config(text="📍" if pinned else "📌", width=3)
                else:
                    btn.config(text="📌 已固定" if pinned else "📌 固定", width=8)
            except tk.TclError:
                pass
        self.msg.config(text="主窗已固定置顶" if pinned else "主窗已取消固定",
                        foreground=_ui.INK_MUTED)

    def _sync_hint_visibility(self, *_):
        """按窗宽调节底栏次要提示与搜索行次要按钮。

        分档（默认 720 落在「hint 显示」档）：
        - <=NARROW_W(560)：hint 整槽隐藏、固定按钮切图标、截图按钮收成 📷；
        - NARROW_W..HINT_W(700)：hint 仍隐藏（统计+四个入口优先），
          但不留空白标签——槽位是 pack_forget 状态，不是空字符串；
        - >=HINT_W：hint 显示；整行放不下再隐藏，绝不挤四个入口。
        统计随窗宽切档，按钮本身不重排、不改写。

        重入保护：本函数绑在 <Configure> 上，内部任何 update_idletasks()
        或「pack→几何变化→再来一次」都会自激成无限刷新（实测刷出几千次
        Tk 回调异常），故只读 reqwidth、绝不在这里强制刷新布局。
        """
        if getattr(self, "_in_hint_sync", False):
            return
        self._in_hint_sync = True
        try:
            hint = getattr(self, "hint", None)
            status = getattr(self, "status", None)
            if hint is None or status is None:
                return
            if not hint.winfo_exists() or not status.winfo_exists():
                return
            mode = self._status_mode()
            if getattr(self, "_last_status_mode", None) != mode:
                self._last_status_mode = mode
                self._refresh_status()       # 统计随窗宽切档，先保四个按钮
                self._sync_pin_button_text()  # 📌 按钮窄窗切短文案
            narrow = self._is_narrow_window()
            self._sync_search_row(narrow)
            # 跨 860 档时切提示文案长短（720 只显 S/M/D，宽窗带动作名）。
            # _build_ui 首次同步早于 _setup_hotkeys，此时还没有 _hk_config，
            # 跳过——热键装载完会自己调一次 _update_hotkey_hint。
            verbose = self._window_width() >= 860
            if (hasattr(self, "_hk_config")
                    and verbose != getattr(self, "_hint_verbose", None)):
                self._hint_verbose = verbose
                self._update_hotkey_hint()   # 内部 after_idle 重判，不再递归
            if narrow or self._window_width() < _ui.HINT_W:
                hint.pack_forget()
            elif not hint.winfo_manager():
                # winfo_manager() 立即反映 pack 状态（不依赖 layout 完成，
                # winfo_ismapped() 在初始同步时机恒 0）。after=pin：side=right
                # 链中处理顺序在 pin 之后 = 显示在「固定」按钮左侧。
                hint.pack(side="right", padx=(0, 12), after=self.pin_btn)
            # 溢出兜底：hint 文本可能很长（用户改键后前缀不一致退回完整文案）。
            # 用 reqwidth 判断（不触发布局），放不下就收掉，宁可少提示
            # 也不挤掉功能入口。
            if hint.winfo_manager():
                others = sum(w.winfo_reqwidth() + 8
                             for w in status.master.winfo_children()
                             if w is not hint and w.winfo_manager())
                if others + hint.winfo_reqwidth() + 28 > self._window_width():
                    hint.pack_forget()
        except tk.TclError:
            pass
        finally:
            self._in_hint_sync = False

    def _sync_search_row(self, narrow: bool):
        """560 下截图按钮收成图标，把宽度让给输入框（四件套不挤）。

        只改文案与宽度，不重排按钮顺序（查词/清空的位置保持稳定，
        用户肌肉记忆不因窗宽变化而移动）。
        """
        btn = getattr(self, "snap_btn", None)
        if btn is None:
            return
        want_text, want_width = ("📷", 3) if narrow else ("📷 截图取词", 12)
        try:
            if not btn.winfo_exists():
                return
            if (btn.cget("text"), int(btn.cget("width"))) != (want_text, want_width):
                btn.config(text=want_text, width=want_width)
        except (tk.TclError, ValueError):
            pass

    def _window_width(self) -> int:
        """当前主窗宽度像素；未映射（winfo_width()<=1）时用 reqwidth 兜底。"""
        try:
            w = int(self.root.winfo_width())
            if w <= 1:
                w = int(self.root.winfo_reqwidth())
            return w
        except (tk.TclError, ValueError):
            return 0

    def _sync_pin_button_text(self):
        """📌 固定按钮随窗宽切换长短文案（窄窗只留图标）。"""
        btn = getattr(self, "pin_btn", None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            pinned = getattr(self, "_pinned", False)
            if self._is_narrow_window():
                btn.config(text="📍" if pinned else "📌", width=3)
            else:
                btn.config(text="📌 已固定" if pinned else "📌 固定", width=8)
        except tk.TclError:
            pass

    def _poll_hotkeys(self):
        if self.hotkeys is not None:
            self.hotkeys.poll(self._on_hotkey)
        self.root.after(100, self._poll_hotkeys)

    def _on_hotkey(self, action: str):
        if getattr(self, "_hk_editing", None):
            # 改键捕获期间忽略全局动作（防误触截图/划词）
            return
        if action == "snip":
            self._snip_capture()
        elif action == "show":
            self._show_main()
        elif action == "select":
            self._select_grab()

    def _show_main(self):
        """Ctrl+Alt+M：唤起主窗并聚焦输入框（对标欧路「划词/主窗」热键语义）。

        临时置顶 300ms 只为把窗口提到最前；到点必须回到「用户设定的钉住
        状态」，不能无条件取消——否则点过「📌 固定」的窗口被唤起后静默
        掉钉，按钮仍显示已固定（状态与行为不一致）。"""
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes(
            "-topmost", bool(getattr(self, "_pinned", False))))
        self._focus_entry()

    def _focus_entry(self):
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    def _restore_after_snip(self):
        """截图结束/取消后恢复主窗（对标欧路 showForSnipCapture）。"""
        if getattr(self, "_pre_snip_visible", True):
            self.root.deiconify()
        self._pre_snip_visible = True

    def _status_mode(self) -> str:
        """底栏统计的显示档位。四个按钮合计约 430px，完整统计约 400px，
        720 默认宽度下也会把按钮挤出，故按窗宽分三档。"""
        try:
            w = int(self.root.winfo_width())
        except (tk.TclError, ValueError):
            w = 0
        if w <= 1:
            try:
                w = int(self.root.winfo_reqwidth())
            except (tk.TclError, ValueError):
                w = 0
        if w and w <= 560:
            return "hidden"
        if w and w <= 900:
            return "short"
        return "full"

    def _refresh_status(self):
        total = sum(len(d) for d, m in zip(self.dicts, self._metas) if m.get("enabled", True))
        n_on = sum(1 for m in self._metas if m.get("enabled", True))
        mode = self._status_mode()
        if mode == "hidden":
            text = ""                       # 窄窗：整条统计让位给四个按钮
        elif mode == "short":
            text = f"{n_on}/{len(self._metas)} 库 · {total} 条"
        else:
            text = (f"词库 {n_on}/{len(self._metas)} 个启用 · 词条 {total} 条"
                    f" · 我的单词 {len(self.mywords)} 个")
        self.status.configure(text=text)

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
        # 词形候选全部落空：可选 simplemma 还原后直查一次（去重，缺库等价现状）
        try:
            from minidict import lemma
            lw = lemma.lemmatize(word)
        except Exception:
            lw = None
        if lw and normalize(lw) not in {normalize(w) for w in word_forms(word)}:
            for d in display:
                found = d.lookup(lw)
                if found:
                    gloss = self._plain_zh(found[0].definition)
                    if not HAS_CJK.search(gloss):   # 缩写等无中文词条：解析交叉引用
                        alt = self._resolve_shortform(word, found[0].definition, display)
                        if alt:
                            return lw, alt
                    return lw, gloss
        if " " in word:     # 多词：直查未命中时走词组匹配（feel like -> feel like sth）
            for d in display:
                ents = self._phrase_entries(d, word)
                if ents:
                    return word, self._plain_zh(ents[0].definition)
        return None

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
        self._qlog_source = "typing"   # 行为日志区分逐键 vs 显式查询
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
                self.tip_win, font=_ui.F_LIST, activestyle="none",
                bg=_ui.BG_WHITE, fg=_ui.INK, relief="solid", bd=1,
                highlightthickness=0, exportselection=False,
            )
            self.tip_list.pack(fill="both", expand=True)
            self.tip_list.bind("<ButtonRelease-1>", self._tip_click)
        self.tip_list.delete(0, "end")
        for text, _w in self._tip_items:
            self.tip_list.insert("end", text)
        self.tip_list.selection_clear(0, "end")
        self.tip_list.selection_set(0)
        # 宽度 clamp（UI-04）：字符数估宽不超过窗口右缘-24px 安全边距，
        # 中文联想条目（字符少但像素宽）否则会溢出窗口；高度 ≤8 条不遮底栏。
        chars = max(len(t) for t, _ in self._tip_items)
        avg_px = max(1, self.entry.winfo_width() // max(1, len(self.var.get()) or 1))
        est_px = chars * max(7, min(avg_px, 14))   # 字符像素宽经验区间 7..14
        max_px = max(200, self.root.winfo_width() - 24)
        self.tip_list.configure(width=max(28, min(chars, max_px // avg_px
                                                    if avg_px else chars)),
                                height=min(8, len(self._tip_items)))
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() + self.entry.winfo_height()
        self.tip_win.wm_geometry(f"+{x}+{y}")
        self.tip_win.deiconify()
        self.tip_win.lift()
        # 实际渲染后若仍超窗口右缘（CJK 像素宽），按实测宽度再收一次
        self.tip_win.after(10, lambda: self._clamp_tip_width(x))

    def _clamp_tip_width(self, x: int):
        """联想列表渲染后按实测宽度收窄/回拉位置，保证不出窗口右缘（UI-04）。"""
        if self.tip_win is None:
            return
        try:
            win_w = self.tip_win.winfo_reqwidth()
            right_edge = self.root.winfo_rootx() + self.root.winfo_width()
            if x + win_w > right_edge:
                # 超缘：按可用像素换算回 Listbox 字符宽
                avail = max(200, right_edge - x)
                char_px = max(1, win_w // max(1, int(self.tip_list.cget("width"))))
                self.tip_list.configure(width=max(20, avail // char_px))
        except tk.TclError:
            pass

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
        self._qlog_source = "suggest"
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

    def _show_actionbar(self):
        """显示第二层结果操作栏（UI-03/UI-06）：before=mid 保证插在搜索区之下、
        结果区之上；重复调用幂等。"""
        if not self._actionbar_shown:
            self.actionbar.pack(fill="x", side="top", before=self.mid)
            self._actionbar_shown = True

    def _hide_actionbar(self):
        """隐藏结果操作栏（欢迎页/清空结果时调用）；幂等。"""
        if self._actionbar_shown:
            self.actionbar.pack_forget()
            self._actionbar_shown = False

    def _sync_clear_btn(self):
        """输入非空时显示清空按钮（UI-04）；空输入时隐藏占位。"""
        try:
            if self.var.get():
                self.clear_btn.pack_info()   # 已 pack 则跳过
            else:
                self.clear_btn.pack_forget()
        except tk.TclError:
            pass
        if self.var.get() and not self.clear_btn.winfo_manager():
            self.clear_btn.pack(side="right", padx=(0, 6), before=self.entry)

    def _clear_query(self):
        """清空输入并回欢迎页（UI-04）：焦点留在输入框便于重新输入。"""
        self.var.set("")
        self._hide_tips()
        self._show_welcome()
        self.entry.focus_set()

    def _qlog_finish(self, word: str, kind: str, hit: bool, n_results: int,
                     dicts: list[str] | None, t0: float) -> None:
        """把一次查询写进行为日志（旁路，异常已在 QueryLog 内静默）。

        来源(self._qlog_source)消费后复位，避免影响下一次查询。
        """
        source = getattr(self, "_qlog_source", "entry") or "entry"
        self._qlog_source = "entry"
        try:
            elapsed = int((time.perf_counter() - t0) * 1000)
            self.querylog.record(
                word, kind=kind, source=source, hit=hit,
                n_results=n_results, dicts=dicts or [], elapsed_ms=elapsed)
        except Exception:
            pass

    def _render_results(self, word: str, record: bool = True, clear: bool = True):
        """查 word 并渲染结果；clear=False 时不清屏（句子模式下接在句视图后面）。"""
        import time as _time
        _qlog_t0 = _time.perf_counter()
        # 词库不可用状态（UI-08）：无已启用词库时给明确指引，而不是
        # 对任何输入都报「未找到」让用户以为查不到这个词
        if not self._active_dicts():
            if clear:
                self.text.delete("1.0", "end")
            self.current_word = ""
            self._update_star()
            self._hide_actionbar()
            self.text.insert("end", "还没有可用的词库\n", "head")
            self.text.insert("end", "点底栏「词库管理」导入 .mdx / .csv 词库；"
                                    "或先把词库勾选为启用。\n", "welcome_tip")
            self._qlog_finish(word, "miss", False, 0, [], _qlog_t0)
            return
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
                # 盲拆落空时再试可选 simplemma 词形还原（缺库则等价现状）
                try:
                    from minidict import lemma
                    extra = lemma.lemmatize(word)
                except Exception:
                    extra = None
                if extra and normalize(extra) not in {normalize(c) for c in alt_candidates}:
                    alt_candidates.append(extra)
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
            self._rich_frames_cleanup()      # 先销毁嵌入的 HtmlFrame 再清 Text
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
                # 标题行尾的发音/收藏以 current_word 为准，渲染前先定好对象
                self.current_word = self._assembly_current_word(assembly, word)
                self._update_star()
                if kind == "sentence":
                    tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", word)
                    self._render_sentence_view(word, tokens, assembly)
                else:
                    self._render_assembly(word, assembly)
                # 组装成功同样计入历史/收藏：收藏对象优先首个词组行
                #（无词组行时用查询原句），历史记录查询原句。
                if record:
                    self.history.add(word)
                self._qlog_finish(word, kind, True, len(assembly), [], _qlog_t0)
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
                self.text.insert(
                    "end",
                    "检查拼写或试试原形（单数/原形/现在时）；"
                    "也可到「词库管理」确认需要的词库已启用。\n", "dict")
                self.text.insert("end", "\n", "dict")
            self._hide_actionbar()   # 无结果：词条动作层随状态隐藏（UI-06）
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
            zh_kind = "zh" if HAS_CJK.search(word) else "miss"
            self._qlog_finish(word, zh_kind, bool(zh_hits), len(zh_hits),
                              [d for _w, _s, d in zh_hits], _qlog_t0)
            return

        self.current_word = word
        self._update_star()
        if record:
            self.history.add(word)  # 查词历史（仅 Enter / 查词按钮 / 联想选中 / 点击跳词时记录）
        self.text.insert("end", word, "head")
        narrow = self._is_narrow_window()
        if fallback_word:
            if narrow:
                # 窄窗：查询词独占一行，词形还原另起一行（不与按钮同排）
                self.text.insert("end", "\n")
            self.text.insert("end", f"  → 词形还原：{fallback_word}", "dict")
        self._render_head_actions(narrow=narrow)   # 发音/收藏嵌在标题行尾
        self.text.insert("end", "\n\n", "def")
        for idx, (dname, entries) in enumerate(results):
            if idx:
                # 词库节间分隔：每库一节，不放大后续库的词头
                self._insert_hr("sep")
            # 词库名由词条渲染层承载：Oxford 跟在词头行，非 Oxford 仍单独一行
            for e in entries:
                self._insert_entry(e.definition, dname, e)
                self.text.insert("end", "\n")
        self._qlog_finish(word, self._query_kind(word), True,
                          sum(len(entries) for _d, entries in results),
                          [d for d, _e in results], _qlog_t0)

    def _goto_word(self, word: str):
        # 从句视图点词进入详情：记住原句上下文，详情顶部给「← 返回整句」
        self._back_to_sent = getattr(self, "_sent_ctx", None)
        self.var.set(word)
        self.entry.focus_set()
        self._qlog_source = "click"
        self._do_search()

    def _render_back_link(self):
        """详情页顶部的返回链接：回退到点词前的整句查询。"""
        self.text.tag_config("back_sent", foreground=_ui.ACCENT,
                             font=_ui.F_LINK_SMALL)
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
    复用「唤起主窗」的 _show_main——窗口状态变更始终在属主进程内完成，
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
        app.hint.config(text=hint + "　", foreground=_ui.ACCENT)
    else:
        app.hint.config(text=hint + "　", foreground=_ui.INK_MUTED)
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
