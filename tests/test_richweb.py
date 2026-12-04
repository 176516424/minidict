"""richweb（tkinterweb/Tkhtml3 富文本引擎）测试。

覆盖：可用性判定、真实渲染（HTML+CSS+图片资源解析）、链接分发、
render 集成三级回退（Tkhtml → htmlrich → 纯文本）、frame 清理。
真实 Oxford O8C 词典在 tests 不可用时用合成 MdxDict stub。
"""

from _test_bootstrap import configure_console
configure_console()
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += not ok
    print(("PASS" if ok else "FAIL"), name,
          "" if ok else f"-> {got!r} (want {want!r})")


def check_true(name, cond):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("PASS" if cond else "FAIL"), name,
          "" if cond else "-> False (want True)")


from minidict import richweb

print("== available ==")
HAVE_TKHTML = richweb.available()
if sys.platform == "win32":
    check("Windows wheel bundle enables Tkhtml3", HAVE_TKHTML, True)
if HAVE_TKHTML:
    check("tkinterweb + Tkhtml 二进制可用", True, True)
    # 二次调用走缓存
    check("available 幂等", richweb.available(), True)
else:
    # Windows wheel 缺失会在上方断言失败；其他平台没有随仓库打包的 Tkhtml 二进制。
    print("  跳过：当前平台 Tkhtml 不可用，只跑纯逻辑段")
    check_true("available 幂等（连续两次一致）",
               richweb.available() == richweb.available())

import tkinter as tk
root = tk.Tk()
root.withdraw()

print("== 渲染基础 ==")
if not HAVE_TKHTML:
    print("  跳过：需要 Tkhtml")
else:
    f = richweb.create(root, resolver=None, on_sound=lambda p: None,
                       on_lookup=lambda w: None)
    check_true("create 返回 HtmlFrame", f is not None)
    richweb.load_html(f, '<html><body><p>hello <b>rich</b> world</p></body></html>')
    import time
    for _ in range(20):
        root.update(); time.sleep(0.03)
    check_true("HTML 渲染产出内容尺寸",
               f.winfo_reqwidth() > 50 and f.winfo_reqheight() > 10)
    check_true("load_html 后 base_url 生效",
               (f.base_url or "").startswith("http://minidict.local"))

print("== 资源解析（request_func 拦截） ==")
HITS = {}
def _resolver(path):
    HITS[path] = HITS.get(path, 0) + 1
    if path.lower().endswith(".css"):
        return b".h{font-weight:bold;color:#1a3c6e;}"
    if path.lower().endswith(".png"):
        # 2x2 红色 PNG（Tk/PIL 均可解码）
        import base64, struct as _st, zlib as _z
        def _chunk(t, d):
            c = _st.pack(">I", len(d)) + t + d
            return c + _st.pack(">I", _z.crc32(t + d) & 0xFFFFFFFF)
        row = b"\x00" + b"\xff\x00\x00" * 2
        return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", _st.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
                + _chunk(b"IDAT", _z.compress(row * 2)) + _chunk(b"IEND", b""))
    return None

f2 = richweb.create(root, resolver=_resolver,
                    on_sound=lambda p: None, on_lookup=lambda w: None) if HAVE_TKHTML else None
if HAVE_TKHTML:
    richweb.load_html(f2, '<html><head><link rel="stylesheet" href="O8C.css">'
                          '</head><body><img src="uk_pron.png">'
                          '<span class="h">god·dam</span></body></html>')
    for _ in range(25):
        root.update(); time.sleep(0.03)
    check_true("CSS 请求经 request_func 命中 resolver",
               any(k.lower().endswith(".css") for k in HITS))
    check_true("图片请求经 request_func 命中 resolver",
               any(k.lower().endswith(".png") for k in HITS))
else:
    print("  跳过：request_func 真实渲染段（需要 Tkhtml）")
# 锚点剥离与文本/二进制返回类型：直测 resolve_resource
check("锚点剥离命中", richweb.resolve_resource("http://minidict.local/a.css#frag",
                                               lambda p: b"x" if p == "a.css" else None),
      ("http://minidict.local/a.css#frag", "x", "text/css", 200))
check("二进制图片返回 bytes",
      richweb.resolve_resource("http://minidict.local/a.png",
                               lambda p: b"\x89PNG" if p == "a.png" else None)[1],
      b"\x89PNG")
check("未命中 404", richweb.resolve_resource("http://minidict.local/no.gif", None)[3], 404)
check("外部 URL 不拦截",
      richweb.resolve_resource("http://other.site/a.png", lambda p: b"x")[3], 404)

print("== 链接分发（sound:// 与 bword://） ==")
SOUND, LOOKUP = [], []
richweb.dispatch_link("sound://us/x.wav", SOUND.append, LOOKUP.append)
richweb.dispatch_link("bword://test", SOUND.append, LOOKUP.append)
richweb.dispatch_link("http://example.com", SOUND.append, LOOKUP.append)
richweb.dispatch_link("", SOUND.append, LOOKUP.append)
check("sound:// 分发（去锚点）", SOUND, ["us/x.wav"])
check("bword:// 分发", LOOKUP, ["test"])
check("http/空链接忽略", len(SOUND) + len(LOOKUP), 2)

print("== render 集成：三级回退 ==")
import tkinter as tkt
from minidict.dictlib import Entry
root2 = tkt.Tk(); root2.withdraw()

class _R:
    """渲染宿主 stub：提供 text/_goto_word。"""
    _goto_word = None

R = _R()
R.text = tkt.Text(root2)
R._rich_frames = []
HW = "testword"

def _insert_rich(html, dname, dictobj):
    """复刻 render.RenderMixin._insert_rich_entry 的引擎选择逻辑。"""
    from minidict import richweb, htmlrich
    resolver = getattr(dictobj, "resource", None)
    if richweb.available():
        try:
            frame = richweb.create(R.text, resolver=resolver)
            if not hasattr(R, "_rich_frames"):
                R._rich_frames = []
            R._rich_frames.append(frame)
            richweb.load_html(frame, f'<div style="width:700px">{html}</div>')
            R.text.window_create("end", window=frame)
            R.text.insert("end", "\n")
            return True
        except Exception:
            pass
    return bool(htmlrich.render_html(R.text, html, resolver=resolver))

class _D:
    name = "FAKE"
    css = ""
    def resource(self, path):
        return b"fake"

html = '<html><body><span class="h">god·dam</span><span display="block">sense</span></body></html>'
if HAVE_TKHTML:
    ok = _insert_rich(html, "FAKE", _D())
    check_true("① Tkhtml 引擎渲染成功", ok)
    check("rich frames 记录", len(R._rich_frames), 1)
else:
    print("  跳过：① Tkhtml 引擎段（需要 Tkhtml）")

# 清理
for f in R._rich_frames:
    f.destroy()
R._rich_frames = []

# ② 回退自研：patch available=False
from minidict import richweb as _rw
_real_avail = _rw.available
_rw.available = lambda: False
ok2 = _insert_rich(html, "FAKE", _D())
check_true("② available=False 回退 htmlrich", ok2)
check_true("自研回退也产出内容", "god·dam" in R.text.get("1.0", "end"))
_rw.available = _real_avail

root2.destroy()

print("== preprocess_html：缺失图片渲染前降级 ==")
def _res(path):
    low = path.lower().lstrip("/")
    return b"PNG" if low == "uk_pron.png" else None

_html = ('<a href="sound://uk/apple__gb_1.spx">'
         '<img src="uk_pron.png" class="fayin"/></a>'
         '<a href="sound://us/apple__us_1.spx">'
         '<img src="us_pron.png" class="fayin"/></a>'
         '<img src="/thumb/apple.jpg" alt="/thumb/apple.jpg" '
         'width="720" height="540"/>')
out = richweb.preprocess_html(_html, _res)
check_true("命中的发音图标原样保留", 'src="uk_pron.png"' in out)
check("缺失发音图标降级为 ♪（外层 <a> 保留可点发音）", out.count("♪"), 1)
check_true("缺失插图的 img 整体删除", "<img" not in out.split("uk_pron.png", 1)[1])
check_true("alt 里的资源路径不再当正文显示", "thumb/apple.jpg" not in out)
check("缺失发音图标的外层 sound:// 链接保留", out.count("sound://"), 2)


def _boom(path):
    raise RuntimeError("resolver boom")


check("resolver 抛异常按缺失处理",
      richweb.preprocess_html('<img src="x.png" class="fayin"/>', _boom), "♪")
check("无 resolver：全部 img 降级/删除",
      richweb.preprocess_html(_html, None).count("♪"), 2)
check("无 src 的 img 原样保留",
      richweb.preprocess_html('<img class="weird"/>', None), '<img class="weird"/>')
check("无 img 的 HTML 原样返回",
      richweb.preprocess_html("<p>plain</p>", None), "<p>plain</p>")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
