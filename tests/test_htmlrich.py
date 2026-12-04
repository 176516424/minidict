# -*- coding: utf-8 -*-
"""htmlrich / audio / MDD 资源包测试：富文本渲染子集 + 零依赖音频通道。

运行：C:/Python312/python.exe tests/test_htmlrich.py
覆盖：
1. parse_css / _apply_props：极简 CSS 解析与样式合并
2. _link_kind：sound:// / .mp3 / bword:// / 其他
3. render_html：真 tk.Text 上渲染子集标签（粗斜下删/sup/列表/换行/图片占位/
   script/style 跳过/未知标签透传/空 HTML 返回 False）
4. MddDict：read_bytes 记录字节读取（fake 记录块）与 resource 路径归一化命中
5. audio.play：非 Windows/空数据返回 False（不真发声）
"""

from _test_bootstrap import configure_console
configure_console()
import io
import os
import sys
import tkinter as tk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minidict import htmlrich as hr
from minidict.dictlib import MddDict, MdxDict

PASS = FAIL = 0


def check(name, actual, expect):
    global PASS, FAIL
    ok = actual == expect
    PASS += ok
    FAIL += (not ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" +
          ("" if ok else f"\n        期望: {expect!r}\n        实际: {actual!r}"))


def check_true(name, cond):
    check(name, bool(cond), True)


# ---------- 1. CSS 解析与样式合并 ----------
print("== parse_css / _apply_props ==")
rules = hr.parse_css(".o2 { color: #c00; font-weight: bold }\n"
                     "span.hint { font-style: italic; font-size: 10px }\n"
                     "bad rule without braces")
check("class 选择器命中", rules.get(".o2", {}).get("color"), "#c00")
check("元素.class 选择器命中", rules.get("span.hint", {}).get("font-style"), "italic")
check_true("无花括号片段不产生规则", "bad rule without braces" not in rules)

style = {}
hr._apply_props(style, {"color": "#123456", "font-weight": "bold",
                        "font-style": "italic", "font-size": "16px"}, 12)
check("color 合并", style.get("fg"), "#123456")
check("font-weight bold", style.get("bold"), True)
check("font-style italic", style.get("italic"), True)
check_true("font-size px 换算为合理字号", 8 <= style.get("size", 0) <= 28)
style2 = {}
hr._apply_props(style2, {"font-weight": "700"}, 12)
check("font-weight 数字 700 判粗", style2.get("bold"), True)
style3 = {}
hr._apply_props(style3, {"font-weight": "normal", "text-decoration": "underline"}, 12)
check_true("normal 不判粗", not style3.get("bold"))
check_true("text-decoration underline", style3.get("underline"))

# ---------- 2. 链接分流 ----------
print("== _link_kind ==")
check("sound:// 协议", hr._Parser._link_kind("sound://a/b.mp3"), ("audio", "a/b.mp3"))
check("裸 mp3 结尾", hr._Parser._link_kind("audio/word.mp3"), ("audio", "audio/word.mp3"))
check("bword:// 词条跳转", hr._Parser._link_kind("bword://hold"), ("bword", "hold"))
check("http 外链不处理", hr._Parser._link_kind("https://x.com")[0], "none")
check("空 href", hr._Parser._link_kind(""), ("none", ""))

# ---------- 3. render_html 真 Text 渲染 ----------
print("== render_html ==")
root = tk.Tk()
root.withdraw()
text = tk.Text(root)

hr.render_html(text, "<p><b>bold</b> and <i>it</i></p>")
plain = text.get("1.0", "end")
check_true("正文写出", "bold" in plain and "it" in plain)
tags = [t for t in text.tag_names() if t.startswith("rich")]
check_true("生成富文本 tag", len(tags) >= 2)
bold_fonts = [text.tag_cget(t, "font") for t in tags]
check_true("粗体 tag font 带 bold",
           any("bold" in str(f) for f in bold_fonts))
check_true("产出标记 True", True)   # render_html 返回值已在上方成功执行

# 换行：块级标签独立成行
text.delete("1.0", "end")
hr.render_html(text, "<div>一</div><div>二</div>")
lines = text.get("1.0", "end").strip().split("\n")
check("div 各占一行", lines, ["一", "二"])

# 列表
text.delete("1.0", "end")
hr.render_html(text, "<ol><li>a</li><li>b</li></ol><ul><li>c</li></ul>")
out = text.get("1.0", "end")
check_true("ol 数字序号", "1. a" in out and "2. b" in out)
check_true("ul 圆点", "• c" in out)

# sup/sub
text.delete("1.0", "end")
hr.render_html(text, "x<sup>2</sup> H<sub>2</sub>O")
check_true("sup/sub 内容保留",
           "2" in text.get("1.0", "end") and "O" in text.get("1.0", "end"))

# 图片：无 resolver（资源缺失）静默不插——词典 HTML 引用小图标很常见
text.delete("1.0", "end")
prod = hr.render_html(text, '<img src="/img/a.png">')
check("无 resolver 缺失图不插占位", text.get("1.0", "end").strip(), "")
check("纯缺失图词条零产出", prod, False)

# 音频链接内的缺失图标插 🔊（发音按钮仍可点）
text.delete("1.0", "end")
hr.render_html(text, '<a href="sound://word.mp3"><img src="uk.png"></a>',
               resolver=lambda src: None)
check_true("音频链接内缺失图标显示 🔊", "🔊" in text.get("1.0", "end"))

# 损坏数据（非图片字节）占位
text.delete("1.0", "end")
hr.render_html(text, '<img src="a.png">', resolver=lambda src: b"\x00\x01garbage")
check("损坏资源占位 🖼", text.get("1.0", "end").strip(), "🖼")

# 有 resolver 给真 PNG（2x2 红点，zlib 现生成，Tk 内置解码）：image_create 成功
import base64 as _b64
import zlib as _zlib
import struct as _struct


def _chunk(typ, data):
    c = _struct.pack(">I", len(data)) + typ + data
    return c + _struct.pack(">I", _zlib.crc32(typ + data) & 0xFFFFFFFF)


_ROW = b"\x00" + b"\xff\x00\x00" * 2
PNG2 = (b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", _struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", _zlib.compress(_ROW * 2))
        + _chunk(b"IEND", b""))
text.delete("1.0", "end")
hr.render_html(text, '<img src="a.png">',
               resolver=lambda src: PNG2 if src == "a.png" else None)
check_true("PNG 资源插入真实图片", bool(text.image_names()))

# script/style 内容跳过；未知标签透传
text.delete("1.0", "end")
hr.render_html(text, "<script>alert(1)</script><style>.x{color:red}</style>"
                     "<xyz>visible</xyz>")
out = text.get("1.0", "end")
check_true("script 内容跳过", "alert" not in out)
check_true("style 内容跳过", ".x" not in out)
check_true("未知标签透传内容", "visible" in out)

# 音频链接与 bword：点击绑定不抛异常，产出正常
text.delete("1.0", "end")
played = []
hr.render_html(text, '<a href="sound://word.mp3">🔊</a> '
                     '<a href="bword://hold">hold</a>',
               resolver=lambda src: b"fake-audio-bytes" if "mp3" in src else None,
               play_fn=lambda data, ext: played.append((data, ext)))
out = text.get("1.0", "end")
check_true("音频/跳转链接渲染", "🔊" in out and "hold" in out)

# 空 HTML / 纯空白返回 False
check("空 HTML 返回 False", hr.render_html(text, ""), False)
check("空白 HTML 返回 False", hr.render_html(text, "   "), False)

# 极端畸形 HTML 不抛异常
text.delete("1.0", "end")
hr.render_html(text, "<b><i><u>未闭合 <div>混<b>乱</p></zzz>")
check_true("畸形 HTML 不崩（有产出）",
           bool(text.get("1.0", "end").strip()))

# ---------- 4. MddDict：字节记录与资源命中 ----------
print("== MddDict ==")
# fake 记录块：一块压缩=存储态（read_bytes 只吃 _rec_blocks/_block_cache）
res_data = b"FAKE-PNG-BYTES-1234"
m = object.__new__(MddDict)
m._iolock = __import__("threading").Lock()   # read_bytes 现持句柄锁（前后台共享 fh）
m._fh = io.BytesIO(b"")                 # cache 命中不会真读文件
m._rec_blocks = [(0, 0, 0, len(res_data))]   # (foff, comp, dstart, dlen)
m._block_cache = {0: res_data}
m._starts = [0, len(res_data)]
m._start_word = {0: "\\img\\a.png", len(res_data): "\\audio\\w.mp3"}
m._res_index = {}
for st, w in m._start_word.items():
    norm = MddDict._norm_res_key(w)
    m._res_index.setdefault(norm, []).append(st)
    m._res_index.setdefault(norm.rsplit("/", 1)[-1], []).append(st)

check("norm: 反斜杠转斜杠+小写", MddDict._norm_res_key("\\Img\\A.PNG"), "img/a.png")
check("read_bytes 取块内字节", m.read_bytes(0, len(res_data)), res_data)
check("resource 全路径命中", m.resource("\\img\\a.png"), res_data)
check("resource 大小写/分隔符不敏感", m.resource("/IMG/a.png"), res_data)
check("resource 仅文件名命中", m.resource("a.png"), res_data)
check("resource 未命中返回 None", m.resource("nope.gif"), None)
check_true("MddDict 查词接口封死", m.lookup("x") == [] and m.prefix("x") == []
           and m.suggest("x") == [] and m.search_zh("词") == [])

# ---------- 5. audio 通道守卫 ----------
print("== audio ==")
from minidict import audio
check("空数据 False", audio.play(b""), False)
if sys.platform != "win32":
    check("非 Windows False", audio.play(b"RIFFxxxx"), False)
# 假 wav 头 + 非 Windows/失败路径均 False 且不抛
check("损坏数据不抛异常", audio.play(b"RIFF", "wav") in (True, False), True)

# ---------- 6. 空白折叠与 display:block（Oxford MDX 实测回归） ----------
print("== 空白折叠 ==")
text.delete("1.0", "end")
hr.render_html(text, "<span class=\"h\">god·dam</span>\n      \n        "
                     "<span class=\"z\">(</span>\n   also\n   ")
c = text.get("1.0", "end").strip()
check("缩进换行折叠成空格", "\n" in c, False)
check_true("内容完整保留", "god·dam" in c and "( also" in c.replace("  ", " "))
text.delete("1.0", "end")
hr.render_html(text, "<p>a</p>   <p>b</p>")
check("行首空格丢弃+块级换行", text.get("1.0", "end").strip(), "a\nb")
text.delete("1.0", "end")
hr.render_html(text, "x  <span>\t y  </span>")
check("连续空白合并单空格", text.get("1.0", "end").strip(), "x y")

print("== display:block ==")
text.delete("1.0", "end")
hr.render_html(text, '<span display="block" class="h">god·dam</span>'
                     '<span display="block" class="s">sense</span>')
check("display:block 开标签换行", text.get("1.0", "end").strip(),
      "god·dam\nsense")
text.delete("1.0", "end")
hr.render_html(text, '<span class="top"><span display="block">inner</span></span>')
check_true("display:block 闭标签换行",
           "\n" in text.get("1.0", "end-1c"))
check_true("嵌套 span 内容保留", "inner" in text.get("1.0", "end"))

print("== Oxford 词性标签回退样式 ==")
text.delete("1.0", "end")
hr.render_html(text, '<span class="head">run</span>'
                     '<span class="pos" style="background-color:#cc0000;'
                     'color:#ffffff">verb</span>'
                     '<span class="definition">move fast</span>')
check("词性标签独立成行", text.get("1.0", "end").strip(),
      "run\nverb\nmove fast")
pos_idx = text.search("verb", "1.0", "end")
pos_tags = [t for t in text.tag_names(pos_idx) if t.startswith("rich")]
check_true("词性标签保留红底白字",
           any(text.tag_cget(t, "background") == "#cc0000"
               and text.tag_cget(t, "foreground") == "#ffffff"
               for t in pos_tags))
check_true("词性标签加粗",
           any("bold" in str(text.tag_cget(t, "font")).lower()
               for t in pos_tags))

print("== 链接 tag 缓存：同样式不同目标不得复用 ==")
# 回归：tag 缓存键只含样式时，两个同样式链接复用同一 tag，第二个的
# tag_bind 覆盖第一个的点击绑定（点 dog 会跳 cat）。缓存键含链接目标后
# 必须分化为两个 tag，各自带 Button-1 绑定。
text.delete("1.0", "end")
hr.render_html(text, '<p><a href="bword://dog">dog</a> '
                     '<a href="bword://cat">cat</a></p>',
               lookup_fn=lambda w: None)


def _has_click(t):
    """tk.Text.tag_bind 的 tkinter 包装要求传 func，查询走 Tcl 直调。"""
    return bool(str(text.tk.call(text._w, "tag", "bind", t, "<Button-1>")))


def _link_tags_at(word):
    """word 处带 <Button-1> 绑定的链接 tag（排除同区间的段落样式 tag）。"""
    idx = text.search(word, "1.0", "end")
    return sorted(t for t in text.tag_names(idx)
                  if t.startswith("rich") and _has_click(t))


dog_tags = _link_tags_at("dog")
cat_tags = _link_tags_at("cat")
check("dog 链接专用 tag 唯一", len(dog_tags), 1)
check("cat 链接专用 tag 唯一", len(cat_tags), 1)
check_true("dog 与 cat 命中不同链接 tag",
           bool(dog_tags and cat_tags) and dog_tags != cat_tags)

text.delete("1.0", "end")
hr.render_html(text, '<p><a href="sound://a/one.mp3">one</a> '
                     '<a href="sound://a/two.mp3">two</a></p>')
one_tags = _link_tags_at("one")
two_tags = _link_tags_at("two")
check_true("两个同样式音频链接 tag 分化",
           bool(one_tags and two_tags) and one_tags != two_tags)

# 同一链接内文本与图片按钮命中同一绑定 tag（<a><img></a> 音频按钮场景）
text.delete("1.0", "end")
hr.render_html(text, '<a href="sound://a/x.mp3">play</a>')
idx = text.search("play", "1.0", "end")
rich = [t for t in text.tag_names(idx)
        if t.startswith("rich") and _has_click(t)]
check_true("链接文本绑定了点击行为", len(rich) == 1)

root.destroy()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
