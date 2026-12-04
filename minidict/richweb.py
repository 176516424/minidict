"""tkinterweb 富文本引擎：Tkhtml3 内核（MDict PC 版同款）渲染 MDX 词条 HTML。

可选增强（兼容现有设计的关键路径）：
- vendor/wheels 提供 tkinterweb（纯 Python）+ tkinterweb_tkhtml（win_amd64
  Tkhtml 二进制），经 minidict.optional.ensure_module 按需加载；
- 不可用时调用方回退自研 htmlrich，再回退纯文本——零依赖底线不破坏。

渲染方式：HtmlFrame(shrink=True) 内容高度自适应，经 tk.Text.window_create
嵌入结果区（Text 滚动带动，与纯文本词条混排）；宽度由调用方在 Text
<Configure> 时同步（sync_width）。

资源与链接（全部走官方公开回调，不碰私有方法）：
- request_func：词典资源解析。base_url 设 http://minidict.local/，
  HTML 里的相对 URL（uk_pron.png、O8C.css、{gb}/g/go/... 音频）经
  resolve_url 归一化后在这里按路径查 MDD（resolver 不区分大小写与
  分隔符、带 basename 回退）；未命中返回 404，Tkhtml 显示占位。
- on_link_click：sound:// 走音频播放（mp3/wav；.spx 等 Speex 零依赖
  解不了，静默不响），bword:// 走主窗查词，其余忽略。
"""
from __future__ import annotations

import os
import re

_BASE_URL = "http://minidict.local/"

_MIME = {
    "png": "image/png", "gif": "image/gif", "jpg": "image/jpeg",
    "jpeg": "image/jpeg", "bmp": "image/bmp", "ico": "image/x-icon",
    "css": "text/css", "html": "text/html", "htm": "text/html",
    "js": "text/javascript", "wav": "audio/x-wav", "mp3": "audio/mpeg",
    "spx": "audio/speex", "ogg": "audio/ogg",
}

_check_state: bool | None = None   # available() 判定缓存（测试可重置）


def available() -> bool:
    """tkinterweb + Tkhtml 二进制是否可用（vendor wheels 或 pip 环境）。"""
    global _check_state
    if _check_state is None:
        try:
            from minidict.optional import ensure_module
            _check_state = (ensure_module("tkinterweb-tkhtml", "tkinterweb_tkhtml")
                            and ensure_module("tkinterweb", "tkinterweb"))
        except Exception:
            _check_state = False
    return _check_state


def reset() -> None:
    """清空可用性判定缓存（仅供测试隔离）。"""
    global _check_state
    _check_state = None


def create(master, resolver=None, on_sound=None, on_lookup=None):
    """创建词典资源感知的 HtmlFrame。

    resolver: dict.resource(path)->bytes|None（MDD/挂载 CSS）
    on_sound: fn(path)->None（sound:// 链接）
    on_lookup: fn(word)->None（bword:// 链接）
    """
    available()                       # 确保已 ensure（幂等）
    from tkinterweb import HtmlFrame

    frame = HtmlFrame(master, shrink=True, textwrap=True,
                      request_func=lambda url, *a: resolve_resource(url, resolver),
                      on_link_click=lambda url: dispatch_link(url, on_sound, on_lookup),
                      images_enabled=True, stylesheets_enabled=True,
                      javascript_enabled=False, caches_enabled=False,
                      crash_prevention_enabled=True)
    return frame


def resolve_resource(url: str, resolver) -> tuple:
    """tkinterweb 官方 request_func 实现：拦截本 host 资源查词典数据。

    返回 (url, data, filetype, code)——文本类型（css/html/js）返回 str
    （tkinterweb 内部按 str 处理，bytes 会炸），二进制返回 bytes；
    未命中 404（Tkhtml 按 ignore_invalid_images 显示占位/忽略）。
    """
    path = url
    if url.startswith(_BASE_URL):
        path = url[len(_BASE_URL):]
    else:
        # 非词典资源 host（外链图等）：不查词典，404 交 Tkhtml 处理
        return url, b"", "text/plain", 404
    path = path.split("#", 1)[0]              # 去锚点（goddam#_gb_1.spx）
    if resolver and path:
        try:
            data = resolver(path)
        except Exception:
            data = None
        if data:
            ext = os.path.splitext(path)[1].lstrip(".").lower()
            mime = _MIME.get(ext, "application/octet-stream")
            if mime.startswith("text/") or ext in ("js",):
                try:
                    data = data.decode("utf-8", errors="replace")
                except Exception:
                    data = str(data)
            return url, data, mime, 200
    return url, b"", "text/plain", 404


def dispatch_link(url: str, on_sound, on_lookup) -> None:
    """链接分发：sound:// 播音频、bword:// 查词、其余忽略（词典内无意义）。"""
    low = (url or "").lower()
    if low.startswith("sound://"):
        path = url[8:].split("#", 1)[0]
        if on_sound:
            try:
                on_sound(path)
            except Exception:
                pass
    elif low.startswith("bword://"):
        word = url[8:].split("#", 1)[0]
        if on_lookup:
            try:
                on_lookup(word)
            except Exception:
                pass


def load_html(frame, html: str) -> None:
    """装载词条 HTML（base_url 指向词典资源 host，相对 URL 走 request_func）。"""
    frame.load_html(html, base_url=_BASE_URL)


# ---------- 渲染前资源体检 ----------

_IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
_IMG_SRC_RE = re.compile(r"""src\s*=\s*["']([^"']+)["']""", re.I)
# 发音图标特征（uk_pron.png / us_pron.png / class="fayin"）：缺失时降级为
# 可点击的 ♪ 文本（外层 <a href="sound://..."> 保留，点 ♪ 仍能发音）
_PRON_HINT_RE = re.compile(r"(?:uk|us)_pron|fayin", re.I)


def preprocess_html(html: str, resolver) -> str:
    """Tkhtml 渲染前的 img 体检：资源包里不存在的图片就地降级。

    Tkhtml 对加载失败的 img 会把 alt 属性（常是 /thumb/apple.jpg 这类
    资源路径）当正文显示，观感极差。这里在装载前逐 img 试探 resolver：
    - 命中 → 原样保留；
    - 未命中且是发音图标（uk_pron/us_pron/fayin）→ 替换为 ♪ 文本
      （外层 <a> 不动，点击仍走 sound:// 播放）；
    - 未命中的其他图（词条插图等）→ 整个 img 删除（数据包里没有的图，
      显示路径文字或破图标都无意义）。
    """
    def _sub(m: re.Match) -> str:
        tag = m.group(0)
        sm = _IMG_SRC_RE.search(tag)
        if not sm:
            return tag
        data = None
        if resolver is not None:
            try:
                data = resolver(sm.group(1))
            except Exception:
                data = None
        if data:
            return tag
        if _PRON_HINT_RE.search(tag):
            return "♪"
        return ""

    return _IMG_RE.sub(_sub, html)
