#!/usr/bin/env python3
"""句子视图与多词组装渲染 mixin（从 app.py 纯搬移，逻辑不变）。"""
import re
import threading
import time
import tkinter as tk
from tkinter import ttk

from minidict import ui as _ui
from minidict.dictlib import HAS_CJK, normalize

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
# 词性着色唯一色表：图例 / 句视图 token / 组合查询行标签共用一份。
# 名=蓝、动=绿、形/副=紫（#7c52c7 仅作形/副专用色，不用于其他词性）。
POS_COLOR = {"名": _ui.POS_NOUN, "动": _ui.POS_VERB,
             "形": _ui.POS_ADJ_ADV, "副": _ui.POS_ADJ_ADV}


class SentenceMixin:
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

    def _call_head_actions(self):
        """标题行尾插入发音/收藏（复用词条词头动作）；缺按钮/控件时静默跳过。"""
        fn = getattr(self, "_render_head_actions", None)
        if fn is None:
            return
        try:
            fn()
        except tk.TclError:
            pass

    def _render_assembly(self, word: str, rows, label: str = "组合查询"):
        """多词（2-4 词）未命中词条的**紧凑卡片**：查询只在灰色小标题出现一次，
        不放大标题（输入框已有原句）；行按原句顺序。"""
        n = len(re.findall(r"[A-Za-z][A-Za-z'-]*", word))
        self.text.insert("end", f"〔{label} · {n} 词〕 ", "dict")
        self.text.insert("end", f"{word}", ("asm_title", "word"))
        self.text.insert("end", "  不是词条，按原句顺序组装：", "dict")
        self._call_head_actions()                   # 标题行尾，不是整段末尾
        self.text.insert("end", "\n", "dict")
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
        self.text.tag_config("sv_hl", font=(_ui.FONT_FAMILY, 14, "bold"),
                             foreground=_ui.ACCENT_ORANGE)
        self.text.tag_config("sv_w", font=("Segoe UI", 14),
                             foreground=POS_COLOR["名"])
        self.text.tag_config("sv_v", font=("Segoe UI", 14),
                             foreground=POS_COLOR["动"])
        self.text.tag_config("sv_m", font=("Segoe UI", 14),
                             foreground=POS_COLOR["形"])
        self.text.tag_config("sv_stop", font=(_ui.FONT_FAMILY, 14),
                             foreground=_ui.INK_DISABLED)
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
        self._call_head_actions()                   # 标题行尾，不是注释行之后
        self.text.insert("end", "\n", "def")
        self._render_pos_legend()
        self._insert_hr("dict")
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
        items = [("名词", POS_COLOR["名"]), ("动词", POS_COLOR["动"]),
                 ("形/副", POS_COLOR["形"]),
                 ("词组", _ui.ACCENT_ORANGE), ("虚词", _ui.INK_DISABLED)]
        for i, (name, color) in enumerate(items):
            tag = f"lg{i}"
            self.text.tag_config(tag, font=_ui.F_SENT_SMALL, foreground=color)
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
                self.text.insert("end", " 〔词组〕", "dict")   # 词组保持灰色
            else:
                pos = self._pos_of_token(w)
                if pos:
                    # 名/动/形/副用统一色表着色，标签与句视图图例一一对应；
                    # 其他词性（介/代…）仍走灰色 dict，色表外的不挪用紫/蓝色。
                    if pos in POS_COLOR:
                        pos_tag = f"pos_{pos}"
                        try:
                            self.text.tag_config(
                                pos_tag, font=("Segoe UI", 10),
                                foreground=POS_COLOR[pos])
                        except tk.TclError:
                            pos_tag = "dict"
                        self.text.insert("end", f" 〔{pos}〕", pos_tag)
                    else:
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
        import time as _time
        _qlog_t0 = _time.perf_counter()
        rows = self._sentence_assembly(text)
        cleanup = getattr(self, "_rich_frames_cleanup", None)
        if cleanup:
            cleanup()                        # 先销毁嵌入的 HtmlFrame 再清 Text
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
            self._qlog_finish(text, kind, True, len(rows), [], _qlog_t0)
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
