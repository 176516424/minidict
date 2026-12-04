#!/usr/bin/env python3
"""词条排版渲染 mixin（从 app.py 纯搬移，方法体未改动）。"""
import re
import tkinter as tk

# Oxford 式释义的行分类：义项编号行 / 例句行 / SYN-OPP 标签行 / 中文译文行
SENSE_LINE = re.compile(r"^(\d+)[ ]+(★[ ]*)?(.*)$", re.S)
LABEL_LINE = ("SYN", "OPP", "PHRASAL", "SEE", "USAGE")
CN_GLYPH = re.compile(r"[\u4e00-\u9fff]")
# 词性标记行（整行就是词性缩写）：n. / v. / vi. / adj. / phr v. 等。
# 渲染时若同一数据行尾部带中文释义，则同行合并（「n. 资源」）而非折成两行
POS_WORD = re.compile(
    r"(?:phr(?:ase)?\s*v(?:erb)?|adj|adv|conj|pron|interj|prep|art|aux|abbr"
    r"|pl|sing|num|vi|vt|n|v|u|c)\.?", re.I)


class RenderMixin:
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
        r"^(?P<hw>[A-Za-z·][A-Za-z·'\-]*)\s+(?:★\s*)?/(?P<ipa>[^/]+)/(?P<rest>.*)$", re.S)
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

    @staticmethod
    def _split_ipa(raw: str) -> list[str]:
        """音标分段：`krəˈdenʃl ; NAmE krəˈdenʃl` →
        ['/krəˈdenʃl/', 'NAmE /krəˈdenʃl/']。每段各自包 /…/，
        NAmE/BrE 标签留在对应段前；只有一个音标时直接 /…/。"""
        out: list[str] = []
        for part in (raw or "").split(";"):
            seg = part.strip()
            if not seg:
                continue
            label = ""
            m = re.match(r"^(NAmE|BrE)\b\s*(.*)$", seg, re.I | re.S)
            if m:
                label, seg = m.group(1), m.group(2).strip()
            if seg:
                out.append(f"{label + ' ' if label else ''}/{seg}/")
        return out

    # rest 段首的词性词，可带紧随的 [plural ] / ( NAmE) / [often passive ] 标注
    _HEAD_POS = re.compile(
        r"^\s*([A-Za-z]+)((?:\s+(?:\[[^\]]*\]|\([^)]*\)))*)\s*(.*)$", re.S)

    @classmethod
    def _pop_head_pos(cls, rest: str) -> tuple[str, str]:
        """从 rest 段首抽出英文词性（连同紧随标注），返回 (词性, 剩余释义)。
        抽不出词性时原样退回，剩余释义继续走 _insert_pos_and_def。"""
        m = cls._HEAD_POS.match(rest or "")
        if not m or m.group(1).lower() not in cls._POS_WORDS:
            return "", (rest or "").strip()
        pos = (m.group(1) + " " + m.group(2).strip()).strip()
        return pos, m.group(3).strip()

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

    def _insert_entry(self, defi: str, dname: str = "", entry=None):
        """词条渲染分发：MDX 词条优先富文本（HTML 文章视图，失败/无产出
        自动回退）；其余走纯文本分层渲染。Oxford 扁平条目走分层解析，
        其余走逐行渲染。来源标记行（(O8C) 等）先剥离：与词库名相同直接
        吞掉（节标题已表达），不同则渲染为灰色小标签。"""
        if entry is not None:
            html = (getattr(entry, "extra", None) or {}).get("html")
            if html and self._insert_rich_entry(html, dname):
                return
        src, defi = self._split_source_marker(defi)
        oxford = self._is_oxford_entry(defi)
        # 词库名：Oxford 条目由词头行承载；非 Oxford 条目仍需保留，不能丢
        if not oxford and dname:
            self.text.insert("end", f"〔{dname}〕\n", "dict")
        if src and src.casefold() != (dname or "").casefold():
            self.text.insert("end", f"〔来源 {src}〕\n", "dict")
        if oxford:
            self._insert_oxford_definition(defi, dname)
        else:
            self._insert_definition(defi)

    def _insert_rich_entry(self, html: str, dname: str) -> bool:
        """MDX 词条富文本渲染，三级引擎回退：
        ① tkinterweb（Tkhtml3 内核，MDict 同款，HTML4+CSS2.1 全兼容）；
        ② 自研 htmlrich（HTML 子集）；
        ③ 返回 False → 调用方回退纯文本管线。
        """
        if not hasattr(self, "text"):
            return False
        if not (html or "").strip():
            return False                     # 空 HTML 直接回退纯文本，不弹空 frame
        d = None
        try:
            for cand in self._active_dicts():
                if cand.name == dname:
                    d = cand
                    break
        except Exception:
            d = None
        resolver = getattr(d, "resource", None) if d is not None else None

        # ① Tkhtml 引擎（可用即用——CSS/表格/列表/图片全支持）
        from minidict import richweb
        if richweb.available():
            try:
                return self._insert_web_entry(html, dname, d, resolver)
            except Exception:
                pass

        # ② 自研子集渲染
        css = getattr(d, "css", "") or ""
        from minidict import audio as _audio
        from minidict import htmlrich as _hr
        try:
            if dname:
                self.text.insert("end", f"〔{dname}〕\n", "dict")

            def _goto(word: str):
                """bword:// 跳转：回主窗查词（复用句视图的 _goto_word 语义）。"""
                goto = getattr(self, "_goto_word", None)
                if goto:
                    goto(word)

            produced = _hr.render_html(self.text, html, resolver=resolver,
                                       css=css, play_fn=_audio.play,
                                       lookup_fn=_goto)
        except Exception:
            return False
        return bool(produced)

    def _rich_frames_cleanup(self):
        """销毁此前嵌入结果区的 HtmlFrame（Text.delete 只移除显示不销毁 widget）。"""
        for f in getattr(self, "_rich_frames", []):
            try:
                f.destroy()
            except tk.TclError:
                pass
        self._rich_frames = []

    def _insert_web_entry(self, html: str, dname: str, d, resolver) -> bool:
        """Tkhtml 引擎渲染：HtmlFrame(shrink) 嵌入 Text，宽度随结果区同步。"""
        from minidict import richweb

        def _on_sound(path: str):
            data = None
            if resolver is not None:
                try:
                    data = resolver(path)
                except Exception:
                    data = None
            if data:
                from minidict import audio
                audio.play(data)

        def _goto(word: str):
            goto = getattr(self, "_goto_word", None)
            if goto:
                goto(word)

        if not hasattr(self, "_rich_frames"):
            self._rich_frames = []
        if dname:
            self.text.insert("end", f"〔{dname}〕\n", "dict")
        # 渲染前资源体检：数据包里不存在的图就地降级（发音图标→♪，
        # 缺失插图删除），避免 Tkhtml 把 alt 里的资源路径当正文显示
        html = richweb.preprocess_html(html, resolver)
        frame = richweb.create(self.text, resolver=resolver,
                               on_sound=_on_sound, on_lookup=_goto)
        self._rich_frames.append(frame)
        # 固定宽度包裹层：Oxford 嵌套 span 无宽度约束不换行；
        # textwrap=True（richweb.create 内已设）+ width 层双保险
        try:
            w = self.text.winfo_width() or self.text.winfo_reqwidth() or 760
        except tk.TclError:
            w = 760
        inner_w = max(320, w - 24)
        richweb.load_html(frame, f'<div style="width:{inner_w}px">{html}</div>')
        self.text.window_create("end", window=frame)
        self.text.insert("end", "\n")
        # 宽度跟随结果区（绑一次；全部 rich frames 一起同步）
        if not getattr(self, "_rich_width_bound", False):
            self._rich_width_bound = True

            def _sync(_e=None, self=self):
                try:
                    tw = self.text.winfo_width() - 24
                except tk.TclError:
                    return
                if tw < 320:
                    return
                for f in getattr(self, "_rich_frames", []):
                    try:
                        f.configure(width=max(320, tw))
                    except tk.TclError:
                        pass
            self.text.bind("<Configure>", _sync, add=True)
        return True

    def _insert_headword(self, hw: str):
        """词头渲染：间隔点用次要色（cre·den·tial）。"""
        for p in re.split(r"(·)", hw):
            if not p:
                continue
            self.text.insert("end", p, "hw_sep" if p == "·" else "hw")

    def _insert_hr(self, tag: str = "sep"):
        """插入与结果区当前宽度等长的水平分隔线。

        固定字符数在不同窗宽/字体 fallback 下或长或短（实测 1000px 下
        64 个 ─ 只画到 60%）；这里按 ─ 的实测像素宽换算字符数，
        winfo_width 取不到（withdrawn/早期）时回退 64。
        """
        import tkinter.font as tkfont
        try:
            char_w = tkfont.Font(font=self.text.cget("font")).measure("─") or 16
            width = int(self.text.winfo_width() or self.text.winfo_reqwidth() or 0)
            n = max(20, width // int(char_w)) if width > 1 else 64
        except tk.TclError:
            n = 64
        self.text.insert("end", "─" * n + "\n", tag)

    def _insert_oxford_definition(self, defi: str, dname: str = ""):
        """Oxford 条目分层渲染。◆ 分段：首段是主段（词头/音标/词性/义项），
        其余段为例句或被 ◆ 隔开的后续义项（Oxford 导出里义项 2 常跟在
        例句后面）。"""
        text = self._rejoin_fragment(defi)
        segments = [seg.strip() for seg in text.split("◆") if seg.strip()]
        for si, seg in enumerate(segments):
            if si == 0:
                self._insert_oxford_main(seg, dname)
            elif re.match(r"^\d+\s+(?:★\s*)?[A-Za-z('（]", seg):
                # 被 ◆ 隔开的后续义项段（含尾部重复，先清理；★ 词频标容许出现）
                self._insert_inline_sense(self._strip_tail_repeat(seg))
            else:
                self._insert_example_segment(seg)

    def _insert_oxford_main(self, seg: str, dname: str = ""):
        """主段：词头行（词头 + 词性 + 词库名）／音标行／义项分层。
        词性从 rest 段首抽出，剩余释义仍走原有 _insert_pos_and_def /
        _insert_inline_sense，义项号、例句与中文分层不动。"""
        seg = self._strip_tail_repeat(seg)
        m = self._HEAD_IPA.match(seg)
        rest = seg
        if m and self._is_oxford_ipa(m.group("ipa")):
            self._insert_headword(m.group("hw"))
            pos, rest = self._pop_head_pos(m.group("rest").strip())
            if pos:
                self.text.insert("end", "   ", "hw")
                self.text.insert("end", pos, "pos")
            if dname:
                self.text.insert("end", "    ", "dict")
                self.text.insert("end", f"〔{dname}〕", "dict")
            self.text.insert("end", "\n")
            # 音标独占一行；UK/NAmE 按 ; 拆段后各自包 /…/
            for i, ipa_seg in enumerate(self._split_ipa(m.group("ipa"))):
                if i:
                    self.text.insert("end", "    ", "dict")
                self.text.insert("end", ipa_seg, "ipa")
            self.text.insert("end", "\n")
        senses = list(self._INLINE_SENSE.finditer(rest))
        pos_part = rest[:senses[0].start()].strip() if senses else rest.strip()
        if pos_part:
            # 词头词性段残留清理：「, adjective noun ★ [uncountable ]」→
            # 剥词频星标与 [uncountable ] 类标签、去首尾标点，只留词性本身
            pos_part = re.sub(r"★|\[[^\]]*\]", "", pos_part).strip(" ,;")
        if pos_part:
            self._insert_pos_and_def(pos_part)
        for s in senses:
            # 义项号后紧邻的词频星标剥离（1 ★ the action… → 1 the action…）
            self._insert_inline_sense(
                re.sub(r"^(\d+)\s+★\s*", r"\1 ", rest[s.start():].strip()))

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
        # 义项号后紧邻的词频星标统一在此剥离（词头/主段/◆ 隔开段三条路径共用）
        num, rest = m.group(1), re.sub(r"^★\s*", "", m.group(2))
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
        """例句段：「He has all the credentials for the job. 他做这项工作完全够格。」
        Oxford 导出会把无 ◆ 前缀的下一义项拼在段尾
        （「running shoes 跑鞋\\n2 ★ the activity…」），逐行分派：
        义项行交给 _insert_inline_sense，避免星标/编号混进例句行。"""
        lines = [l.strip() for l in seg.split("\n") if l.strip()]
        for j, line in enumerate(lines):
            if j and re.match(r"^\d+\s+(?:★\s*)?[A-Za-z('（]", line):
                self._insert_inline_sense(line)
                continue
            en, cn = self._split_cn(line)
            if j == 0:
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

