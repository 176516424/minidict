# -*- coding: utf-8 -*-
"""全局热键（借鉴欧路 HotkeyEngine::hotkeyActivated 的分发模式）。

- Windows：ctypes 直接调 user32.RegisterHotKey + GetMessageW 消息循环，
  零第三方依赖、零安装；热键线程独立运行，动作经队列转交 Tk 主线程。
- Linux / macOS：系统级热键无统一 API，降级为不可用（应用内快捷键仍有效）。

默认热键（可在 hotkeys.py 顶部修改）：
    F4            截图取词
    Ctrl+Alt+M    唤起主窗并聚焦输入框（查询）
"""

import os
import queue
import sys
import threading

# ---- 默认热键配置（VK 虚拟键码 + 修饰键） ----
VK_F4 = 0x73
VK_M = 0x4D
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

# (动作名, 修饰键, 虚拟键码, 展示文本)
DEFAULT_BINDINGS = [
    ("snip", MOD_NOREPEAT, VK_F4, "F4 截图取词"),
    ("show", MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_M, "Ctrl+Alt+M 唤起主窗"),
]

WM_HOTKEY = 0x0312


class HotkeyManager:
    """跨平台全局热键管理器。动作经 queue 交给 Tk 主线程轮询分发。"""

    def __init__(self, bindings=None):
        self.bindings = bindings or DEFAULT_BINDINGS
        self.q: "queue.Queue[str]" = queue.Queue()
        self.available = False
        self._thread = None
        self._hwnd_set = False
        if sys.platform == "win32":
            try:
                import ctypes.wintypes  # noqa: F401
                self._user32 = None
                self._start_win32()
                self.available = True
            except Exception:
                self.available = False

    # ---------- Windows 实现 ----------

    def _start_win32(self):
        import ctypes
        self._user32 = ctypes.windll.user32
        self._thread = threading.Thread(target=self._win32_worker, daemon=True,
                                        name="minidict-hotkeys")
        self._thread.start()

    def _win32_worker(self):
        import ctypes
        user32 = self._user32
        # id -> 动作名；注册在当前线程（GetMessage 属线程私有队列）
        id_map: dict[int, str] = {}
        for i, (action, mods, vk, _label) in enumerate(self.bindings, start=1):
            if user32.RegisterHotKey(None, i, mods, vk):
                id_map[i] = action
        msg = None
        import ctypes.wintypes as wt
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                action = id_map.get(int(msg.wParam))
                if action:
                    self.q.put(action)
        for i in id_map:
            user32.UnregisterHotKey(None, i)

    # ---------- 分发 ----------

    def poll(self, handler) -> None:
        """由 Tk 主线程以 root.after(100, ...) 周期调用；逐条分发排队动作。"""
        try:
            while True:
                action = self.q.get_nowait()
                handler(action)
        except queue.Empty:
            pass

    def dispatch_test(self, action: str) -> None:
        """测试辅助：模拟一条热键动作入队。"""
        self.q.put(action)

    @staticmethod
    def labels() -> list[str]:
        return [label for _a, _m, _v, label in DEFAULT_BINDINGS]


# ---------- 说明文案（状态栏启动提示用） ----------

def status_hint() -> str:
    if sys.platform == "win32":
        return "全局热键：" + " | ".join(HotkeyManager.labels())
    return "应用内快捷键：F4 截图取词 | Ctrl+F 聚焦输入框"
