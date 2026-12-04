# -*- coding: utf-8 -*-
"""MDX 富文本词条渲染：把词条 HTML 子集渲染进 tk.Text（对标 GoldenDict/
MDict 的文章视图，零第三方依赖）。

范围与纪律（有意取舍）：
- 支持：块级换行（p/div/br/tr/li/h1-h6）、列表（ul/ol）、粗斜下删、
  sup/sub、font/span style 内联样式、极简 CSS（.class / 元素选择器的
  color/background/font-weight/font-style/font-size/text-decoration）、
  <img>（MDD 资源：PNG/GIF 用 Tk 内置解码，JPEG 走可选 Pillow）、
  音频链接（sound:// 或 .mp3/.wav 结尾，点击播放，零依赖 MCI/winsound）、
  bword:// 词条内跳转（点击回主窗查词）。
- 不支持（静默忽略）：script/style/table 布局细节、浮动定位、伪类。
  未知标签一律当透明容器透传内容——绝不抛异常，单元素失败跳过，
  这样渲染层可以放心先试富文本、失败回退纯文本管线。

与现有设计的关系：纯文本仍是主口径（definition 不变，句视图/中文反查/
气泡/收藏全部照旧）；富文本只是 MDX 词条在主窗结果区的可选增强渲染层。
"""
import base64
import re
import tkinter as tk
from html.parser import HTMLParser
from tkinter import font as tkfont

from minidict import ui as _ui

# ---- 极简 CSS：只认 color/background(-color)/font-weight/font-style/
# font-size/text-decoration；选择器只认 .class 与元素名 ----
_CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")

_BLOCK = {"p", "div", "tr", "table", "ul", "ol", "h1", "h2", "h3",
          "h4", "h5", "h6", "blockquote", "hr"}
_SOUND_SUFFIX = (".mp3", ".wav", ".mid", ".m4a", ".ogg")
_WS_RE = re.compile(r"[ \t\n\f\v]+")

_FONT_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(px|pt)?")

_IMAGES_ATTR = {"src", "alt"}           # img 关心的属性（其余忽略）


def parse_css(css_text: str) -> dict[str, dict[str, str]]:
    """极简 CSS 解析：selector -> props（全部小写）。失败返回空表。"""
    out: dict[str, dict[str, str]] = {}
    try:
        for sel, body in _CSS_RULE.findall(css_text or ""):
            props = {}
            for decl in body.split(";"):
                if ":" not in decl:
                    continue
                k, v = decl.split(":", 1)
                k = k.strip().lower()
                if k:
                    props[k] = v.strip().lower()
            for s in sel.split(","):
                s = s.strip().lower()
                if s:
                    out[s] = props
    except Exception:
        pass
    return out


def _apply_props(style: dict, props: dict, base_size: int) -> None:
    """把 CSS/inline 样式属性合并进当前样式状态（就地修改）。"""
    for k, v in props.items():
        if not v:
            continue
        if k in ("color", "foreground"):
            style["fg"] = v
        elif k in ("background", "background-color"):
            style["bg"] = v
        elif k == "font-weight":
            w = v.strip()
            style["bold"] = bool(w == "bold" or (w.isdigit() and int(w) >= 600))
        elif k == "font-style":
            style["italic"] = "italic" in v or "oblique" in v
        elif k == "font-size":
            m = _FONT_SIZE.search(v)
            if m:
                n = float(m.group(1))
                if m.group(2) == "pt":
                    n *= 1.333                # pt -> px 统一算
                style["size"] = max(7, min(28, round(n * 0.75 * base_size / 12.0)))
        elif k == "text-decoration":
            style["underline"] = "underline" in v
            style["overstrike"] = "line-through" in v


class _Sink:
    """tk.Text 渲染槽：维护样式栈、tag 缓存与块级换行，不抛异常。"""

    def __init__(self, text: tk.Text, resolver, css: str, play_fn, lookup_fn):
        self.text = text
        self.resolver = resolver
        self.play_fn = play_fn
        self.lookup_fn = lookup_fn
        self.rules = parse_css(css)
        self.stack: list[dict] = [{}]         # 样式栈：栈底为默认
        self.tag_cache: dict[tuple, str] = {}
        self._tag_n = 0
        if not hasattr(text, "_rich_images"):
            text._rich_images = {}            # PhotoImage 持引用防 GC
        self.images = text._rich_images
        self._img_n = 0
        # 基线字体（从 Text 实际字体取 family/size）；取不到时退回设计令牌，
        # 不写死 family/size 字面量（样式收口：唯一来源是 ui.py）
        try:
            f = tkfont.Font(font=text.cget("font"))
            self.family, self.base_size = f.actual("family"), f.actual("size")
        except Exception:
            self.family, self.base_size = _ui.F_ENTRY[0], _ui.F_ENTRY[1]
        self.list_n = 0                       # ol 计数
        self._at_bol = True                   # 光标是否在行首（显式维护，比
        self._ends_ws = False                 # index 推断可靠：end-1c lineend
        self.output = False                   # 与 end-1c 恒相等，推断全失效）

    # ----- 样式合并与 Tk tag -----
    def cur_style(self) -> dict:
        merged: dict = {}
        for s in self.stack:
            merged.update({k: v for k, v in s.items()
                           if v is not None and not k.startswith("_")})
        # 链接激活期间注入目标指纹：tag 缓存键必须区分链接目标——否则两个
        # 同样式链接复用同一个 tag，后者的 tag_bind 会覆盖前者的点击绑定
        # （Tk 同 tag 同序列是替换语义），点第一个链接会触发第二个的行为
        pl = getattr(self, "_pending_link", None)
        if pl and pl[0] != "none":
            merged["_link_key"] = pl
        return merged

    def _tag_for(self, style: dict) -> str | None:
        key = tuple(sorted(style.items()))
        if key in self.tag_cache:
            return self.tag_cache[key] or None
        name = f"rich{self._tag_n}"
        self._tag_n += 1
        try:
            size = style.get("size") or self.base_size
            bits = []
            if style.get("bold"):
                bits.append("bold")
            if style.get("italic"):
                bits.append("italic")
            font = (self.family, size, *bits) if bits else (self.family, size)
            opts = {"font": font}
            if style.get("fg"):
                opts["foreground"] = style["fg"]
            if style.get("bg"):
                opts["background"] = style["bg"]
            if style.get("underline"):
                opts["underline"] = True
            if style.get("overstrike"):
                opts["overstrike"] = True
            off = 3 if style.get("sup") else (-2 if style.get("sub") else 0)
            if off:
                opts["offset"] = off
            if style.get("link"):
                opts["foreground"] = style.get("fg") or _ui.ACCENT
                opts["underline"] = True
            self.text.tag_config(name, **opts)
        except Exception:
            self.tag_cache[key] = ""
            return None
        self.tag_cache[key] = name
        return name

    # ----- 内容写入 -----
    def newline(self, force: bool = False) -> None:
        """块级换行：已在行首（新开/刚换过）则不重复插，避免空行堆积。"""
        if force or not self._at_bol:
            try:
                self.text.insert("end", "\n", self._tag_for(self.cur_style()))
            except Exception:
                pass
            self._at_bol = True
            self._ends_ws = False

    def write(self, data: str) -> None:
        if not data:
            return
        # HTML 空白折叠：源码里的换行缩进是排版噪音，不是内容——
        # 连续空白合并为单个空格；行首空格丢弃（防止满屏空行，实测
        # Oxford MDX 5990B 词条被缩进撕成 98 行碎片）
        data = _WS_RE.sub(" ", data.replace("\r", ""))
        if self._at_bol:
            data = data.lstrip(" ")
        elif self._ends_ws and data.startswith(" "):
            data = data[1:]                   # 上一段结尾空白 + 本段开头空白，只留一个
        if not data:
            return
        tag = self._tag_for(self.cur_style())
        try:
            self.text.insert("end", data, tag) if tag else \
                self.text.insert("end", data)
            self.output = True
            self._at_bol = False
            self._ends_ws = data.endswith(" ")
        except Exception:
            pass

    def image(self, src: str) -> None:
        """插入图片：resolver 取字节 -> Tk 解码。资源缺失静默不插（词典
        HTML 引用小图标很常见，🖼 占位会满屏噪音）；音频链接内的缺失图标
        插 🔊（发音按钮仍可点）；解码失败的损坏资源插占位。"""
        data = None
        if self.resolver and src:
            try:
                data = self.resolver(src)
            except Exception:
                data = None
        if not data:
            if getattr(self, "_pending_link", (None, None))[0] == "audio":
                self.write("🔊")
            return
        ext = (src.rsplit(".", 1)[-1] if "." in src else "").lower()
        ph = None
        try:
            if ext in ("png", "gif") or data[:8] == b"\x89PNG\r\n\x1a\n":
                ph = tk.PhotoImage(data=base64.b64encode(data))
            elif ext == "jpg" or ext == "jpeg" or data[:3] == b"\xff\xd8\xff":
                ph = self._photo_from_jpeg(data)
            elif ext == "bmp" or data[:2] == b"BM":
                ph = tk.PhotoImage(data=base64.b64encode(data), format="bmp")
        except Exception:
            import os as _os, sys as _sys, traceback as _tb
            if _os.environ.get("MINIDICT_RICH_DEBUG"):
                _tb.print_exc(file=_sys.stderr)
            ph = None
        if ph is None:
            self.write("🖼")     # 解码失败（损坏/不支持格式）：占位标明
            return
        self._img_n += 1
        key = f"richimg{self._img_n}"
        self.images[key] = ph
        try:
            self.text.image_create("end", image=ph)   # image_create 不支持 tags
            tag = self._tag_for(self.cur_style())
            if tag:
                idx = self.text.index("end-1c")       # 图片占 1 字符位
                self.text.tag_add(tag, idx)
            self.output = True
            self._at_bol = False
        except Exception:
            import os as _os, sys as _sys, traceback as _tb
            if _os.environ.get("MINIDICT_RICH_DEBUG"):
                _tb.print_exc(file=_sys.stderr)
            self.write("🖼")

    def _photo_from_jpeg(self, data: bytes):
        """JPEG：Tk 不内置解码，可选 Pillow 转 PNG；没装则 None（占位）。"""
        try:
            import io
            from PIL import Image            # 可选依赖，缺则占位
            buf = io.BytesIO(data)
            img = Image.open(buf)
            out = io.BytesIO()
            img.save(out, "PNG")
            return tk.PhotoImage(data=base64.b64encode(out.getvalue()))
        except Exception:
            return None

    # ----- 链接（音频 / bword 词条跳转） -----
    def bind_link(self, kind: str, target: str) -> None:
        tag = self._tag_for(self.cur_style())
        if not tag:
            return
        try:
            if kind == "audio":
                def _play(t=target):
                    data = None
                    if self.resolver:
                        try:
                            data = self.resolver(t)
                        except Exception:
                            data = None
                    if data and self.play_fn:
                        self.play_fn(data, t.rsplit(".", 1)[-1])
                self.text.tag_bind(tag, "<Button-1>", _play)
                self.text.tag_bind(tag, "<Enter>",
                                   lambda e: self.text.config(cursor="hand2"))
                self.text.tag_bind(tag, "<Leave>",
                                   lambda e: self.text.config(cursor="arrow"))
            elif kind == "bword" and self.lookup_fn:
                word = target
                self.text.tag_bind(tag, "<Button-1>",
                                   lambda e: self.lookup_fn(word))
                self.text.tag_bind(tag, "<Enter>",
                                   lambda e: self.text.config(cursor="hand2"))
                self.text.tag_bind(tag, "<Leave>",
                                   lambda e: self.text.config(cursor="arrow"))
        except Exception:
            pass


class _Parser(HTMLParser):
    """HTML 子集解析：驱动 _Sink。任何单元素异常吞掉继续。"""

    _VOID = {"br", "img", "hr", "input", "meta", "link"}

    def __init__(self, sink: _Sink):
        super().__init__(convert_charrefs=True)
        self.sink = sink
        self.skip_depth = 0                   # script/style 内容跳过

    def _attrs(self, attrs) -> dict[str, str]:
        return {k.lower(): (v or "") for k, v in attrs if k}

    def _inline_props(self, style_attr: str) -> dict:
        props = {}
        for decl in (style_attr or "").split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                props[k.strip().lower()] = v.strip().lower()
        return props

    def _open(self, tag: str, attrs: dict[str, str]) -> None:
        s = self.sink
        if tag in ("br", "hr"):
            s.newline(force=(tag == "hr"))
            return
        if tag == "img":
            # <a><img></a> 音频按钮：样式继承栈顶（a 已带 link），点图即播放
            s.image(attrs.get("src", ""))
            return

        style = dict(s.cur_style())
        style["_tag"] = tag
        # 极简 CSS：tag.class / .class / 元素名 三种选择器
        css_props: dict = {}
        classes = [c for c in attrs.get("class", "").split() if c]
        for c in classes:
            css_props.update(s.rules.get(f"{tag}.{c}", {}))
            css_props.update(s.rules.get("." + c, {}))
        css_props.update(s.rules.get(tag, {}))
        _apply_props(style, css_props, s.base_size)
        _apply_props(style, self._inline_props(attrs.get("style", "")), s.base_size)
        # display:block：Oxford 等 MDX 全用 <span display="block"> 做块级
        # 分层（不认识它整篇会挤成一行）；CSS 规则里的 display 也认
        disp = (attrs.get("display") or css_props.get("display") or "").lower()
        if disp == "block" and tag not in _BLOCK:
            s.newline()
            style["_block"] = True

        # Oxford 词性标签（verb/noun/adj 等短标签，常带背景色）：强制换行并加粗，
        # 避免红色方块贴在一起或错位。常见 class：pos / gram / label / fayin 等
        pos_like = any(c in ("pos", "gram", "label", "posg", "inflections") or
                       c in ("verb", "noun", "adjective", "adverb") for c in classes)
        if pos_like or (style.get("bg") and tag in ("span", "div", "b", "i") and
                        len(attrs.get("class", "")) < 20):
            if not s._at_bol:
                s.newline()
            style["bold"] = True
            style["_block"] = True

        if tag in ("b", "strong"):
            style["bold"] = True
        elif tag in ("i", "em", "var", "cite"):
            style["italic"] = True
        elif tag == "u":
            style["underline"] = True
        elif tag in ("s", "strike", "del"):
            style["overstrike"] = True
        elif tag == "sup":
            style["sup"] = True
        elif tag == "sub":
            style["sub"] = True
        elif tag in ("code", "tt"):
            style["fg"] = style.get("fg") or _ui.LINK_DARK_RED
        elif tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
            s.newline()
            style["bold"] = True
            style["size"] = s.base_size + max(1, 5 - int(tag[1]))
        elif tag == "li":
            s.newline()
            if any(st.get("_ol") for st in s.stack):
                s.list_n += 1
                s.write(f"{s.list_n}. ")
            else:
                s.write("• ")
        elif tag == "ol":
            style["_ol"] = True
            s.list_n = 0
        elif tag in ("td", "th"):
            s.write("　")
            if tag == "th":
                style["bold"] = True
        elif tag == "a":
            href = attrs.get("href", "") or attrs.get("sound", "")
            kind, target = self._link_kind(href)
            s._pending_link = (kind, target)
            if kind != "none":
                style["link"] = True
                style.pop("fg", None)         # 链接色由 _tag_for 统一给

        s.stack.append(style)
        if tag == "a" and s._pending_link and s._pending_link[0] != "none":
            # 栈已带上 link 样式：立即生成 tag 并绑定点击行为，
            # 后续写入的文本/图片会命中同一 tag，点击即触发
            s.bind_link(s._pending_link[0], s._pending_link[1])

    @staticmethod
    def _link_kind(href: str) -> tuple[str, str]:
        h = (href or "").strip()
        low = h.lower()
        if low.startswith("sound://"):
            return "audio", h[8:]
        if low.endswith(_SOUND_SUFFIX):
            return "audio", h
        if low.startswith("bword://"):
            return "bword", h[8:]
        return "none", h

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip_depth += 1
            return
        try:
            self._open(tag, self._attrs(attrs))
        except Exception:
            pass                              # 单元素失败跳过，绝不让整条词条崩

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)      # _open 对 br/img/hr 不 push

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("script", "style"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        self._close_tag(tag)

    def _close_tag(self, tag: str) -> None:
        s = self.sink
        try:
            if tag == "a":
                s._pending_link = None
            if tag in ("p", "div", "tr", "table", "h1", "h2", "h3", "h4",
                       "h5", "h6", "blockquote", "li", "ul", "ol"):
                s.newline()
            # 栈回退：找到最近的同名开标签（容忍未闭合标签）；找不到弹一层
            for i in range(len(s.stack) - 1, 0, -1):
                if s.stack[i].get("_tag") == tag:
                    was_block = any(st.get("_block") for st in s.stack[i:])
                    del s.stack[i:]
                    if was_block:
                        s.newline()       # display:block 元素闭合时换行
                    return
            if len(s.stack) > 1:
                s.stack.pop()
        except Exception:
            pass

    def handle_data(self, data):
        if self.skip_depth:
            return
        try:
            self.sink.write(data)
        except Exception:
            pass


def render_html(text: tk.Text, html: str, resolver=None, css: str = "",
                play_fn=None, lookup_fn=None) -> bool:
    """把 HTML 渲染进 tk.Text。返回是否产出了可见内容。

    设计为不抛异常：内部所有异常吞掉。产出为空（HTML 无正文，如纯
    @@@LINK 残片）时调用方回退纯文本管线。"""
    if not html or not html.strip():
        return False
    sink = _Sink(text, resolver, css, play_fn, lookup_fn)
    parser = _Parser(sink)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        pass
    return sink.output
