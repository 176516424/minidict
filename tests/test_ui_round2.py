# -*- coding: utf-8 -*-
"""第二轮 UI 收口测试：动作栏去重/截断、底栏热键提示、样式令牌、
固定置顶一致性、560 搜索行宽度、富文本路径词头保留。

运行：python tests/test_ui_round2.py
"""

from _test_bootstrap import configure_console
configure_console()
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

_PASS = 0
_FAIL = 0


def check(name, actual, expect):
    global _PASS, _FAIL
    if actual == expect:
        _PASS += 1
        print(f"  PASS  {name}")
    else:
        _FAIL += 1
        print(f"  FAIL  {name}\n        期望 {expect!r}\n        实际 {actual!r}")


def check_true(name, cond):
    check(name, bool(cond), True)


# ---- 守卫：测试前后根目录运行时 json 保持原样 ----
_GUARD_FILES = ["dicts.json", "history.json", "mywords.json", "practice.json", "hotkeys.json"]
_snap = {}
for _name in _GUARD_FILES:
    _p = os.path.join(ROOT, _name)
    _snap[_name] = open(_p, "rb").read() if os.path.exists(_p) else None

try:
    import tkinter as tk

    from minidict import app as md
    from minidict import hotkeys as hkmod
    from minidict import ui as _ui
    from minidict.dictlib import Entry, load_csv

    FIXTURE = os.path.join(HERE, "fixtures", "assembly_mini.csv")

    root = tk.Tk()
    root.withdraw()
    a = md.MiniDictApp(root)
    mini = load_csv(FIXTURE)
    a.dicts = [mini]
    a._metas = [{"enabled": True}]
    a.history._items = []          # 不依赖真实 history.json 尾条
    root.deiconify()
    root.geometry("720x560")
    for _ in range(6):
        root.update()

    # ================= 1. 动作栏：去前缀 / 截断 / 按钮固定占位 =================
    print("== 动作栏：去重与截断（560 窄窗）==")
    root.geometry("560x460")
    for _ in range(8):
        root.update()
    long_word = "the quick brown fox jumps over the lazy dog and keeps running"
    a.current_word = long_word
    a._render_head_actions()
    for _ in range(6):
        root.update()
    texts = [str(c.cget("text")) for c in a.actionbar.winfo_children()
             if isinstance(c, tk.ttk.Widget)]
    check_true("不再出现「词条动作：」前缀",
               not any("词条动作" in t for t in texts))
    labels = [c for c in a.actionbar.winfo_children()
              if isinstance(c, tk.ttk.Label)]
    lbl = labels[0] if labels else None
    check_true("存在对象名标签", lbl is not None)
    shown = str(lbl.cget("text")) if lbl else ""
    check_true("长词头已截断（省略号）", shown.endswith("…") and len(shown) < len(long_word))
    check_true("截断后是原词前缀", long_word.startswith(shown[:-1]))
    ab_w = a.actionbar.winfo_width()
    star = a.star_btn
    check_true("收藏按钮仍可见（未被挤出）", star.winfo_ismapped())
    check_true("收藏按钮右缘在动作栏内",
               star.winfo_x() + star.winfo_width() <= ab_w)
    speak = [c for c in a.actionbar.winfo_children()
             if isinstance(c, tk.ttk.Button) and "发音" in str(c.cget("text"))]
    check_true("发音按钮仍可见", bool(speak) and speak[0].winfo_ismapped())
    check_true("截断标签挂了 hover 提示（有 <Enter> 绑定）",
               bool(lbl.bind("<Enter>")) if lbl else False)
    # 短词/词组：完整显示，词组优先沿用 current_word
    a.current_word = "on hold"
    a._render_head_actions()
    for _ in range(3):
        root.update()
    lbl2 = [c for c in a.actionbar.winfo_children()
            if isinstance(c, tk.ttk.Label)][0]
    check("词组对象名完整显示", str(lbl2.cget("text")), "on hold")

    # ================= 2. 底栏热键提示：启动即有、按宽度显隐 =================
    print("== 底栏热键提示 ==")
    hint_text = str(a.hint.cget("text")).strip()
    check_true("启动即写入热键提示（不再是空白槽）", bool(hint_text))
    check_true("窄档提示含共用前缀与三键", "Ctrl+Alt" in hint_text
               and "S/M/D" in hint_text)
    root.geometry("720x560")
    for _ in range(8):
        root.update()
    check("720：提示显示", a.hint.winfo_manager(), "pack")
    check("720：显示极短档（不带动作名）", str(a.hint.cget("text")).strip(),
          "Ctrl+Alt S/M/D")
    check_true("720：底栏不溢出",
               max(c.winfo_x() + c.winfo_width()
                   for c in a.hint.master.winfo_children()
                   if c.winfo_manager()) <= a.hint.master.winfo_width())
    root.geometry("560x460")
    for _ in range(8):
        root.update()
    check_true("560：提示整槽隐藏（非空标签）", not a.hint.winfo_manager())
    root.geometry("900x600")
    for _ in range(8):
        root.update()
    check("900：提示恢复", a.hint.winfo_manager(), "pack")
    check_true("900：切回带动作名的宽档",
               "截图" in str(a.hint.cget("text"))
               and "唤回" in str(a.hint.cget("text")))
    # 改键后前缀不一致 → 退回完整文案（不硬压）
    saved = dict(a._hk_config)
    a._hk_config["snip"] = "F9"
    a._update_hotkey_hint()
    full = str(a.hint.cget("text"))
    check_true("前缀不一致时退回完整文案", "全局热键" in full or "快捷键" in full)
    a._hk_config = saved
    a._update_hotkey_hint()
    # compact_hint 纯函数边界
    d = hkmod.build_bindings(dict(hkmod.DEFAULT_CONFIG))
    ch_v = hkmod.compact_hint(d, verbose=True)
    ch_s = hkmod.compact_hint(d, verbose=False)
    check_true("compact_hint 宽档带动作名", bool(ch_v) and "截图" in ch_v)
    check("compact_hint 窄档只有键位", ch_s, "Ctrl+Alt S/M/D")
    check_true("compact_hint 主键重复时返回 None",
               hkmod.compact_hint(hkmod.build_bindings(
                   {"snip": "Ctrl+Alt+S", "show": "Ctrl+Alt+S",
                    "select": "Ctrl+Alt+D"})) is None)
    check_true("hover 提示可更新（复用同一 ToolTip）",
               getattr(a, "_hint_tip", None) is not None)

    # ================= 3. 样式令牌收口 =================
    print("== 字号/色值收口 ==")
    check("查询词头锁定 16 粗", _ui.F_TITLE, (_ui.FONT_FAMILY, 16, "bold"))
    check("浮层词头是令牌", _ui.F_POP_HEAD[1], 13)
    hex_re = re.compile(r'"#[0-9a-fA-F]{3,6}"')
    font_re = re.compile(r'"(?:Segoe UI|Microsoft YaHei)"')
    offenders = []
    for fn in sorted(os.listdir(os.path.join(ROOT, "minidict"))):
        if not fn.endswith(".py") or fn == "ui.py":
            continue
        src = open(os.path.join(ROOT, "minidict", fn), encoding="utf-8").read()
        for regex, kind in ((hex_re, "hex"), (font_re, "font")):
            for m in regex.finditer(src):
                offenders.append(f"{fn}:{kind}:{m.group(0)}")
    check("ui.py 之外无裸色值/字面字体", offenders, [])
    check_true("select.py 走令牌（无字面字体）",
               '"Segoe UI"' not in open(os.path.join(ROOT, "minidict", "select.py"),
                                        encoding="utf-8").read())
    check_true("snip.py 走令牌（无裸色值）",
               "#444444" not in open(os.path.join(ROOT, "minidict", "snip.py"),
                                     encoding="utf-8").read())

    # ================= 4. 固定置顶不被 _show_main 冲掉 =================
    print("== 📌 固定与唤起一致性 ==")
    if getattr(a, "_pinned", False):
        a._toggle_pin()
    a._toggle_pin()                       # 进入固定
    a._show_main()
    t0 = time.time()
    while time.time() - t0 < 0.5:         # 跨过 300ms 的临时置顶窗口
        root.update()
        time.sleep(0.02)
    check_true("固定后唤起主窗仍置顶", bool(root.attributes("-topmost")))
    check_true("固定态标记未被改写", getattr(a, "_pinned", False) is True)
    a._toggle_pin()                       # 取消固定
    a._show_main()
    t0 = time.time()
    while time.time() - t0 < 0.5:
        root.update()
        time.sleep(0.02)
    check_true("取消固定后唤起不置顶", not bool(root.attributes("-topmost")))

    # ================= 5. 560 搜索行宽度 =================
    print("== 560 搜索行四件套 ==")
    root.geometry("560x460")
    for _ in range(8):
        root.update()
    check("560：截图按钮收成图标", a.snap_btn.cget("text"), "📷")
    check("560：截图按钮宽度=3", int(a.snap_btn.cget("width")), 3)
    check_true("560：输入框宽度 >= 200px", a.entry.winfo_width() >= 200)
    root.geometry("720x560")
    for _ in range(8):
        root.update()
    check("720：截图按钮恢复全称", a.snap_btn.cget("text"), "📷 截图取词")

    # ================= 6. 富文本路径不丢分层词头 =================
    print("== 富文本路径词头保留 ==")

    class _RichDict:
        name = "Rich库"

        def __init__(self):
            self._mgr = None

        def __len__(self):
            return 1

        def lookup(self, w):
            return [Entry(w, "fallback", {"html": "<p><b>rich-bold</b> style</p>"})]

        def suggest(self, w, n=5):
            return []

        def prefix(self, w, n=8):
            return []

    saved_dicts, saved_metas = a.dicts, a._metas
    a.dicts, a._metas = [_RichDict()], [{"enabled": True}]
    try:
        a.var.set("apple")
        a._render_results("apple")
        for _ in range(6):
            root.update()
        head_line = a.text.get("1.0", "1.end")
        check("富文本命中：首行仍是查询词头", head_line, "apple")
        check_true("富文本命中：词头 tag 仍为 head",
                   "head" in a.text.tag_names("1.0"))
        check_true("富文本命中：嵌入 frame 与词头共存",
                   bool(a.text.window_names()) and head_line == "apple")
    finally:
        a._rich_frames_cleanup()
        a.dicts, a._metas = saved_dicts, saved_metas

    root.destroy()
finally:
    for _name, _data in _snap.items():
        _p = os.path.join(ROOT, _name)
        if _data is None:
            if os.path.exists(_p):
                os.remove(_p)
        else:
            with open(_p, "wb") as _f:
                _f.write(_data)

print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
