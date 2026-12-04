# -*- coding: utf-8 -*-
"""全局热键（可配置）。

- Windows：ctypes 直接调 user32.RegisterHotKey + GetMessageW 消息循环，
  零第三方依赖、零安装；热键线程独立运行，动作经队列转交 Tk 主线程。
- Linux / macOS：系统级热键无统一 API，降级为不可用（应用内快捷键仍有效）。

热键配置：
- 默认 DEFAULT_CONFIG：snip=Ctrl+Alt+S（截图取词）、show=Ctrl+Alt+M（唤起主窗）、
  select=Ctrl+Alt+D（划词查词，D=Dictionary；原 Ctrl+Alt+Q 与常见截图
  工具热键冲突，2026-12-04 改换）。刻意避开单键与常见应用组合
  （F4 关标签、Ctrl+O 打开文件、Ctrl+Q 退出——全局热键会整组吞掉这些键）
- 用户配置为字符串（如 "Ctrl+O"、"F4"），由应用层持久化到 hotkeys.json
- 支持修饰键 Ctrl/Alt/Shift/Win + 主键 A-Z、0-9、F1-F24；
  全局热键必须带修饰键或为功能键（避免抢占普通打字键）
"""

import queue
import sys
import threading

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312

_MODS = {
    "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN, "super": MOD_WIN, "meta": MOD_WIN,
}
_MOD_ORDER = [("ctrl", "Ctrl"), ("alt", "Alt"), ("shift", "Shift"), ("win", "Win")]

# 动作名 -> 中文名（设置界面与状态栏提示用）
ACTION_NAMES = {"snip": "截图取词", "show": "唤起主窗", "select": "划词查词"}

# 默认热键配置 {动作: 键描述}——统一 Ctrl+Alt 组，低冲突
DEFAULT_CONFIG = {"snip": "Ctrl+Alt+S", "show": "Ctrl+Alt+M", "select": "Ctrl+Alt+D"}


class HotkeyError(ValueError):
    """无效热键描述。"""


def parse_combo(spec: str) -> tuple[int, int, str]:
    """把 "Ctrl+O" / "F4" 解析为 (修饰键|NOREPEAT, 虚拟键码, 规范化文本)。

    Returns: (mods, vk, label)，label 如 "Ctrl+O"、"F4"。
    Raises: HotkeyError —— 空描述、缺主键、多个主键、不支持按键、
            缺修饰键（非功能键的全局热键必须带 Ctrl/Alt/Shift/Win）。
    """
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError(f"空热键描述: {spec!r}")
    mods = 0
    key = None
    for p in parts:
        low = p.lower()
        if low in _MODS:
            if key is not None:
                raise HotkeyError(f"修饰键必须写在主键之前: {spec!r}")
            mods |= _MODS[low]
        elif key is None:
            key = p
        else:
            raise HotkeyError(f"多个主键: {spec!r}")
    if key is None:
        raise HotkeyError(f"缺少主键: {spec!r}")
    k = key.upper()
    is_func = len(k) >= 2 and k[0] == "F" and k[1:].isdigit()
    if is_func:
        n = int(k[1:])
        if not 1 <= n <= 24:
            raise HotkeyError(f"功能键超出范围 F1-F24: {key!r}")
        vk = 0x70 + n - 1
        label = k
    elif len(k) == 1 and k.isalnum():
        vk = ord(k)
        label = k
    else:
        raise HotkeyError(f"暂不支持按键 {key!r}（支持 A-Z、0-9、F1-F24）")
    if not (mods or is_func):
        raise HotkeyError(f"全局热键需要 Ctrl/Alt/Shift/Win 修饰键或 F1-F24: {spec!r}")
    names = [name for low, name in _MOD_ORDER if mods & _MODS[low]]
    return (mods | MOD_NOREPEAT), vk, "+".join(names + [label])


def build_bindings(config: dict) -> list[tuple]:
    """{动作: 键描述} -> [(动作, mods, vk, label)]；未知动作或非法描述跳过。"""
    bindings = []
    for action, spec in (config or {}).items():
        if action not in ACTION_NAMES or not spec:
            continue
        try:
            mods, vk, label = parse_combo(spec)
        except HotkeyError:
            continue
        bindings.append((action, mods, vk, label))
    return bindings


def tk_sequences(spec: str) -> list[str]:
    """键描述 -> Tk bind 序列。"Ctrl+O" -> ["<Control-o>", "<Control-O>"]，
    字母键大小写各绑一个（Tk 对 Ctrl+字母 的 keysym 大小写随平台）；
    "F4" -> ["<F4>"]。不支持的描述返回空列表（仅用于应用内绑定）。"""
    try:
        parse_combo(spec)
    except HotkeyError:
        return []
    parts = [p.strip() for p in spec.split("+") if p.strip()]
    tk_mods = {"ctrl": "Control", "control": "Control", "alt": "Alt",
               "shift": "Shift", "win": "", "super": "", "meta": ""}
    mods, key = [], None
    for p in parts:
        low = p.lower()
        if low in tk_mods:
            if tk_mods[low]:
                mods.append(tk_mods[low])
        else:
            key = p
    k = key.upper()
    if k[0] == "F" and k[1:].isdigit():
        keys = [k]
    else:
        keys = [k.lower(), k] if k.isalpha() else [k]
    prefix = "".join(f"{m}-" for m in mods)
    return [f"<{prefix}{key_}>" for key_ in keys]


def _default_bindings() -> list[tuple]:
    return build_bindings(DEFAULT_CONFIG)


class HotkeyManager:
    """Windows 全局热键管理器。动作经 queue 交给 Tk 主线程轮询分发。

    重配置：restart(new_bindings) 会停掉旧热键线程（PostThreadMessage WM_QUIT）
    并重新注册；registered 集合记录注册成功的动作（键被其他程序占用时缺席）。"""

    def __init__(self, bindings=None):
        self.bindings = bindings if bindings is not None else _default_bindings()
        self.q: "queue.Queue[str]" = queue.Queue()
        self.available = False
        self.registered: set[str] = set()
        self._thread = None
        self._tid = 0
        self._ready = threading.Event()
        if sys.platform == "win32":
            self._start_win32()

    # ---------- Windows 实现 ----------

    def _start_win32(self):
        import ctypes
        self._user32 = ctypes.windll.user32
        self.available = False
        self.registered = set()
        self._ready.clear()
        self._thread = threading.Thread(target=self._win32_worker, daemon=True,
                                        name="minidict-hotkeys")
        self._thread.start()
        self._ready.wait(2.0)  # worker 注册完热键后置位

    def _win32_worker(self):
        import ctypes
        import ctypes.wintypes as wt
        user32 = self._user32
        # 注册必须在持有消息队列的线程（GetMessageW 属线程私有）；记录线程 id 供 stop 投递 WM_QUIT
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        id_map: dict[int, str] = {}
        for i, (action, mods, vk, _label) in enumerate(self.bindings, start=1):
            if user32.RegisterHotKey(None, i, mods, vk):
                id_map[i] = action
        self.registered = {a for a in id_map.values()}
        self.available = True  # 平台支持即视为可用；单个键是否注册成功看 registered
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                action = id_map.get(int(msg.wParam))
                if action:
                    self.q.put(action)
        for i in id_map:
            user32.UnregisterHotKey(None, i)

    def stop(self):
        """停掉热键线程并注销全部热键（重配置前调用）。"""
        import ctypes
        if self._thread is not None and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(timeout=2.0)
        self._thread = None
        self._tid = 0
        self.available = False
        self.registered = set()

    def restart(self, bindings) -> bool:
        """换绑热键：停旧线程 -> 重新注册。返回平台是否可用。"""
        self.stop()
        self.bindings = bindings
        if sys.platform == "win32":
            self._start_win32()
        return self.available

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


# ---------- 说明文案（状态栏启动提示用） ----------

def labels(bindings=None) -> list[str]:
    b = bindings if bindings is not None else _default_bindings()
    return [f"{label} {ACTION_NAMES.get(action, '')}".strip()
            for action, _m, _v, label in b]


def status_hint(bindings=None) -> str:
    if sys.platform == "win32":
        return "全局热键：" + " | ".join(labels(bindings))
    return "应用内快捷键：" + " | ".join(labels(bindings))


# 底栏窄槽位用的短名（完整名见 ACTION_NAMES）：底栏只有一行，
# 「Ctrl+Alt + S 截图 / M 唤回 / D 划词」比完整三串省一半宽度
SHORT_NAMES = {"snip": "截图", "show": "唤回", "select": "划词"}


def compact_hint(bindings=None, verbose: bool = True) -> str | None:
    """三动作共用同一修饰键前缀时压缩为一行（底栏槽位专用）。

    verbose=True：``Ctrl+Alt + S 截图 / M 唤回 / D 划词``（宽窗，带动作名）；
    verbose=False：``Ctrl+Alt S/M/D``（720 默认窗，四个入口+统计已占大半
    宽度，带动作名放不下；完整对应关系挂 hover 提示与欢迎页）。
    任一动作前缀不同、主键重复或键描述非法时返回 None——调用方退回
    status_hint 完整文案，绝不为了压缩而改写用户的真实键位。

    Args:
        bindings: build_bindings() 的结果；None 时取默认绑定。
        verbose: 是否带动作短名。
    Returns:
        压缩文案或 None。
    """
    b = bindings if bindings is not None else _default_bindings()
    spec = {action: label for action, _m, _v, label in b}
    if any(a not in spec for a in ACTION_NAMES):
        return None
    parts = [spec[a].split("+") for a in ACTION_NAMES]
    if any(len(p) < 2 for p in parts):
        return None
    mods = "+".join(parts[0][:-1])
    if any("+".join(p[:-1]) != mods for p in parts):
        return None
    keys = [p[-1] for p in parts]
    if len({k.upper() for k in keys}) != len(keys):
        return None
    if not verbose:
        return f"{mods} " + "/".join(keys)
    return mods + " + " + " / ".join(
        f"{k} {SHORT_NAMES.get(a, a)}" for k, a in zip(keys, ACTION_NAMES))
