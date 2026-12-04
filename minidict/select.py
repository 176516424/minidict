# -*- coding: utf-8 -*-
"""划词查词：在任意程序里选中文字 → 按全局快捷键（默认 Ctrl+Alt+D）→ MiniDict 查词。

实现方式（零第三方依赖，与 snip/hotkeys 同一纪律）：
1. 记录当前剪贴板文本与序列号（GetClipboardSequenceNumber，可能为空 / 非文本）；
2. 等物理修饰键（Ctrl/Alt/Shift/Win）松开——热键在 keydown 即触发，此刻用户
   手指多半还按着组合键，立即 SendInput Ctrl+C 会被目标程序当成
   Ctrl+Alt+C / Alt+C 菜单键吞掉（实测踩坑，划词「没反应」的主因）；
3. ctypes SendInput 模拟 Ctrl+C，让目标程序把选中内容复制进剪贴板；
4. 主线程 after() 轮询（每 100ms，至多 1.2s）等剪贴板变化：文本不同、
   或序列号变化（同文本重新复制也可识别）即视为取词成功；
5. 取到文本后立即恢复原剪贴板内容（只恢复文本格式：图片/文件等
   一旦被目标程序的复制覆盖，任何工具都无法凭空还原，见 README 局限性）；
6. 文本进查词管线：短文本直接查（含短语整体查询），长句进句子视图。

与截图取词（snip）的差异：不隐藏主窗、无 OCR、无选区弹窗；
查完把主窗提到前台让用户直接看结果（对标 Lingoes「光标翻译」的交互结果）。

已知局限（有意取舍，见 README）：
- 目标程序必须响应 Ctrl+C 复制（极少数终端 / 只读查看器不支持）；
- 目标程序以管理员权限运行而 MiniDict 不是时，SendInput 被 UIPI 拦截，取不到；
- 触发即模拟复制，用户的剪贴板历史工具会看到一次额外复制事件。
"""
import ctypes
import re
import sys
import tkinter as tk

from minidict import sellog
from minidict.dictlib import HAS_CJK

# 轮询参数：目标程序响应 Ctrl+C 通常 <300ms，留到 1.2s 兜底慢程序
_POLL_MS = 100
_POLL_DEADLINE_MS = 1200
# 等物理修饰键松开：热键 keydown 即触发，人手松键通常 <200ms，600ms 兜底
_MODS_POLL_MS = 30
_MODS_WAIT_MS = 600


def _win_input_structs():
    """构造 SendInput 所需结构体。

    注意：union 必须包含 MOUSEINPUT——Windows 校验 cbSize 恰好等于
    完整 INPUT 的字节数（x64=40），只放 KEYBDINPUT 会得到 32 字节，
    SendInput 直接拒收（实测踩坑）。
    """
    import ctypes
    from ctypes import wintypes

    ULONG_PTR = ctypes.POINTER(wintypes.ULONG)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG), ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR),
        ]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    return INPUT, KEYBDINPUT


# SendInput 的 cbSize 必须与 Windows 侧 INPUT 完全一致：x64=40，x86=28
INPUT_SIZE = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28


def send_ctrl_c() -> bool:
    """零依赖模拟 Ctrl+C（SendInput，投递到当前前台窗口）。

    Returns: True=已投递；False=非 Windows 或投递失败。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002
        VK_CONTROL, VK_C = 0x11, 0x43

        INPUT, KEYBDINPUT = _win_input_structs()

        def key(vk: int, up: bool = False) -> INPUT:
            i = INPUT()
            i.type = INPUT_KEYBOARD
            i.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, None)
            return i

        seq = [key(VK_CONTROL), key(VK_C), key(VK_C, up=True), key(VK_CONTROL, up=True)]
        arr = (INPUT * len(seq))(*seq)
        sent = user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))
        return sent == len(arr)
    except Exception:
        return False


# 触发热键时用户手指还按着的修饰键——不等到松开就发 Ctrl+C，
# 目标程序收到的是 Ctrl+Alt+C / Alt+C（菜单助记键），复制不会发生
_MOD_VKS = (0x11, 0x12, 0x10, 0x5B, 0x5C)  # Ctrl, Alt, Shift, LWin, RWin


def mods_held() -> bool:
    """任一物理修饰键（Ctrl/Alt/Shift/Win）仍被按住时为 True（仅 Windows）。"""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MOD_VKS)
    except Exception:
        return False


def clipboard_seq() -> int | None:
    """当前剪贴板序列号（每次写剪贴板单调 +1）；非 Windows / 失败返回 None。

    用途：选中文本与剪贴板原有文本相同时，文本对比无法区分「已复制」，
    序列号变化即可精确判定目标程序确实执行了复制。
    """
    if sys.platform != "win32":
        return None
    try:
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except Exception:
        return None


def foreground_title() -> str:
    """当前前台窗口标题（排障日志用；失败返回空串）。"""
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 256)
        return buf.value
    except Exception:
        return ""


def _clip_preview(text: str | None, limit: int = 30) -> str:
    """剪贴板文本的日志预览：截断 + 换行折叠，None/空标注清楚。"""
    if text is None:
        return "<non-text>"
    if not text:
        return "<empty>"
    return repr(text[:limit]) + ("…" if len(text) > limit else "")


def classify(text: str) -> tuple[str, str]:
    """把选中文本分流为 (模式, 查询对象)。

    - sentence：含句末标点且 ≥3 词，或 ≥8 词（长句进句子视图）；
    - word：单词 / 短语（1–2 词整体查询；中文无空格即整段查询，走中文反查）。
    """
    text = (text or "").strip()
    tokens = [t for t in re.split(r"\s+", text) if t]
    has_end_punct = any(p in text for p in ".!?;。！？；…")
    if tokens and (len(tokens) >= 8 or (len(tokens) >= 3 and has_end_punct)):
        return "sentence", text
    return "word", text


class SelectMixin:
    """划词查词链路（仿 SnipMixin：入口 → 抓取 → 分流 → 查词管线）。"""

    # ---------- 入口 ----------

    def _select_grab(self):
        """入口：模拟 Ctrl+C 抓取前台程序选中的文字，回填查词。
        主窗不隐藏（划词时 MiniDict 本来就在后台）；重入保护同 snip。
        特例：MiniDict 自己在前台时没有选中文本可取，退化为唤起主窗
        （对标 Ctrl+Alt+M 语义，避免报「未取到」误导用户）。"""
        if getattr(self, "_select_inflight", 0) > 0:
            self.msg.config(text="正在划词，请稍候…", foreground="#b14500")
            return
        fg = foreground_title()
        if fg and fg.strip() == str(self.root.title()).strip():
            sellog.begin()
            sellog.log("grab", own_window=True, fg=fg)
            sellog.end("own-window")
            self._show_main()
            self.msg.config(text="已在 MiniDict 前台：到其他程序选中文字再按划词键",
                            foreground="#555555")
            return
        self._select_inflight = 1
        # 记录原剪贴板文本与序列号（只记文本；非文本内容不触碰、不破坏）
        try:
            self._select_prev_clip: str | None = self.root.clipboard_get()
        except Exception:
            self._select_prev_clip = None
        self._select_prev_seq = clipboard_seq()
        self._select_wait_ms = 0
        sellog.begin()
        sellog.log("grab", prev=_clip_preview(self._select_prev_clip),
                   prev_seq=self._select_prev_seq)
        self._select_send_when_ready()

    def _select_send_when_ready(self):
        """等物理修饰键松开后再模拟 Ctrl+C（_select_wait_ms 兜底，不永久等待）。"""
        if getattr(self, "_select_inflight", 0) <= 0:
            return
        if mods_held():
            self._select_wait_ms += _MODS_POLL_MS
            if self._select_wait_ms < _MODS_WAIT_MS:
                self.root.after(_MODS_POLL_MS, self._select_send_when_ready)
                return
            sellog.log("mods_wait_timeout", ms=self._select_wait_ms,
                       fg=foreground_title())   # 600ms 兜底：仍按着也发送
        if self._select_wait_ms:
            sellog.log("mods_wait_done", ms=self._select_wait_ms)
        sent = send_ctrl_c()
        sellog.log("send_ctrl_c", ok=sent, fg=foreground_title())
        if not sent:
            self._select_inflight = 0
            sellog.end("platform-unsupported")
            self._select_show("当前平台不支持划词（仅 Windows）", ok=False)
            return
        self._select_deadline = 0
        self.root.after(_POLL_MS, self._select_poll)

    # ---------- 轮询 ----------

    def _select_read_clip(self) -> str | None:
        """读剪贴板文本；空 / 非文本返回 None。"""
        try:
            t = self.root.clipboard_get()
            return t if t else None
        except Exception:
            return None

    def _select_poll(self):
        """等目标程序把选中文字写进剪贴板；文本变化或序列号变化即用，超时即报。"""
        cur = self._select_read_clip()
        prev = getattr(self, "_select_prev_clip", None)
        prev_seq = getattr(self, "_select_prev_seq", None)
        seq = clipboard_seq()
        # 同文本重新复制（cur==prev）时靠序列号判定「确实复制过」
        seq_changed = (seq is not None and prev_seq is not None and seq != prev_seq)
        changed = cur is not None and cur.strip() and (cur != prev or seq_changed)
        if changed:
            text = cur.strip()
            sellog.log("got_text", len=len(text),
                       text=_clip_preview(text), seq_changed=seq_changed)
            sellog.end("ok")
            self._select_restore()
            self._select_inflight = 0
            self._select_use_text(text)
            return
        self._select_deadline += _POLL_MS
        if self._select_deadline >= _POLL_DEADLINE_MS:
            self._select_inflight = 0
            sellog.log("timeout", cur=_clip_preview(cur), seq_changed=seq_changed,
                       prev_seq=prev_seq, seq=seq, fg=foreground_title())
            sellog.end("timeout")
            self._select_show("未取到选中文本（目标程序可能不支持 Ctrl+C 复制，"
                              "或以管理员权限运行）", ok=False)
            return
        self.root.after(_POLL_MS, self._select_poll)

    def _select_restore(self):
        """恢复原剪贴板文本（划词不应破坏用户的剪贴板）。"""
        try:
            prev = getattr(self, "_select_prev_clip", None)
            self.root.clipboard_clear()
            if prev:
                self.root.clipboard_append(prev)
        except Exception:
            pass

    # ---------- 结果分流 ----------

    def _select_use_text(self, text: str):
        """选中文本进查词管线：主窗提亮到前台，词/短语直接查，长句进句视图。"""
        mode, query = classify(text)
        shown = text if len(text) <= 40 else text[:40] + "…"
        self._select_show(f"划词：{shown}", ok=True)
        # 主窗提到前台（结果直接可见；对标 GoldenDict 划词弹窗的即时反馈）
        try:
            self.root.deiconify()
            self.root.lift()
            self._focus_entry()
        except tk.TclError:
            pass
        self._qlog_source = "select"
        if mode == "sentence":
            tokens = [t for t in re.split(r"\s+", text) if t]
            self._show_sentence(text, tokens)
        else:
            # 单词 / 短语整体查询：输入框完整回填（与 snip 同口径）
            self.var.set(text)
            self._render_results(query, record=True)

    def _select_show(self, text: str, ok: bool):
        """状态栏反馈；主窗隐藏时也提亮，保证用户能看到结果或错误。"""
        self.msg.config(text=text, foreground="#555555" if ok else "#c01c28")
        try:
            if self.root.state() == "withdrawn":
                self.root.deiconify()
                self.root.lift()
        except tk.TclError:
            pass
