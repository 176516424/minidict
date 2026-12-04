# -*- coding: utf-8 -*-
"""快捷键功能测试：应用内快捷键、全局热键分发、截图前后的主窗隐藏/恢复。

运行：DISPLAY=:99 python3 tests/test_hotkeys.py
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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


def check_raises(name, exc_type, fn):
    try:
        fn()
        check(name, "no-raise", exc_type.__name__)
    except exc_type:
        check(name, exc_type.__name__, exc_type.__name__)


def wait_snip():
    """OCR 已移到后台线程：驱动主线程轮询直到结果回填完毕。"""
    end = time.time() + 5
    while getattr(app, "_snip_inflight", 0) > 0 and time.time() < end:
        root.update()
        time.sleep(0.01)
    root.update()


import tkinter as tk

from minidict import hotkeys as hkmod
from minidict import app as md
from minidict.affix import HunspellDict

root = tk.Tk()
root.withdraw()
app = md.MiniDictApp(root)
app.dicts = [md.load_csv("assets/builtin.csv"), HunspellDict("tests/fixtures/en_US.dic")]
app._metas = [{"enabled": True}, {"enabled": True}]
root.update()

print("== hotkeys 模块 ==")
print("== 热键配置解析 ==")
check("默认配置 snip=Ctrl+Alt+S", hkmod.DEFAULT_CONFIG.get("snip"), "Ctrl+Alt+S")
check("默认配置 show=Ctrl+Alt+M", hkmod.DEFAULT_CONFIG.get("show"), "Ctrl+Alt+M")
check("默认配置 select=Ctrl+Alt+D", hkmod.DEFAULT_CONFIG.get("select"), "Ctrl+Alt+D")
check("parse_combo Ctrl+Alt+M 规范化", hkmod.parse_combo("Ctrl+Alt+M")[2], "Ctrl+Alt+M")
check("parse_combo F4", hkmod.parse_combo("F4")[2], "F4")
check_raises("parse_combo 拒绝无修饰键单字母", hkmod.HotkeyError,
             lambda: hkmod.parse_combo("O"))
check_raises("parse_combo 拒绝空描述", hkmod.HotkeyError, lambda: hkmod.parse_combo(""))
check_raises("parse_combo 拒绝 F25", hkmod.HotkeyError, lambda: hkmod.parse_combo("F25"))
check("tk_sequences Ctrl+Alt+M", hkmod.tk_sequences("Ctrl+Alt+M"),
      ["<Control-Alt-m>", "<Control-Alt-M>"])
check("tk_sequences F4", hkmod.tk_sequences("F4"), ["<F4>"])
bindings = hkmod.build_bindings(hkmod.DEFAULT_CONFIG)
check("默认绑定含 snip", [b[0] for b in bindings][:1], ["snip"])
check("默认绑定含 show", [b[0] for b in bindings][1], "show")
check_true("status_hint 提及截图取词", "截图取词" in hkmod.status_hint())
check_true("app 配置加载默认值（show=Ctrl+Alt+M）", app._hk_config.get("show") == "Ctrl+Alt+M")
if sys.platform == "win32":
    check_true("Windows 下 available=True（注册热键）", hkmod.HotkeyManager().available)
else:
    check_true("Linux/macOS 下 available=False（降级）", not hkmod.HotkeyManager().available)
check_true("poll 空队列不抛异常", hkmod.HotkeyManager().poll(lambda a: None) is None)

print("== 应用内快捷键绑定 ==")
check_true("root 绑定了 Ctrl+Alt+S（默认 snip 键）",
           bool(root.bind("<Control-Alt-s>")) and bool(root.bind("<Control-Alt-S>")))
check_true("输入框绑定了 Ctrl+Alt+S", bool(app.entry.bind("<Control-Alt-s>")))
check_true("root 绑定了 Ctrl+Alt+M（默认 show 键）",
           bool(root.bind("<Control-Alt-m>")) and bool(root.bind("<Control-Alt-M>")))
check_true("root 绑定了 Ctrl+Alt+D（默认 select 键）",
           bool(root.bind("<Control-Alt-d>")))
check_true("Ctrl+F 绑定（聚焦输入框）", bool(root.bind_all("<Control-f>")))

print("== Ctrl+F 聚焦输入框 ==")
root.deiconify()
root.update()
app.text.focus_set()
root.update()
app._focus_entry()
root.update()
check("聚焦后输入框获得焦点", str(root.focus_get()) == str(app.entry), True)

print("== 全局热键动作分发 ==")
app._on_hotkey("show")
root.update()
check("show 动作：主窗恢复显示", root.state(), "normal")
check("show 动作：输入框获得焦点", str(root.focus_get()) == str(app.entry), True)
# 未知动作不抛异常
check_true("未知动作安全忽略", app._on_hotkey("nope") is None)

print("== 热键队列 -> poll 分发（模拟热键线程） ==")
hkm = hkmod.HotkeyManager()
app.hotkeys = hkm
hkm.dispatch_test("snip")
got = []
hkm.poll(got.append)
check("poll 取出排队动作", got, ["snip"])
# poll 通过 _poll_hotkeys 周期调度驱动：队列被消费即视为送达
hkm.dispatch_test("show")
app._poll_hotkeys()
check("poll 周期分发消费队列动作", hkm.q.empty(), True)

print("== 热键重配置（restart 换绑） ==")
if sys.platform == "win32":
    r = hkm.restart(hkmod.build_bindings({"snip": "Ctrl+Alt+K", "show": "Ctrl+O"}))
    check_true("restart 后平台可用", r)
    check_true("restart 后 snip 注册成功（Ctrl+Alt+K 未被占用）", "snip" in hkm.registered)
    # 换绑后应用内按键也应跟随：root 上 Ctrl+Alt+k 生效、F4 解绑
    app._hk_config = {"snip": "Ctrl+Alt+K", "show": "Ctrl+O"}
    app._apply_hotkeys()
    check_true("应用内跟随新配置 Ctrl+Alt+K", bool(root.bind("<Control-Alt-k>")))
    check("应用内旧 F4 已解绑", root.bind("<F4>"), "")
    # 还原默认配置
    app._hk_config = dict(hkmod.DEFAULT_CONFIG)
    app._apply_hotkeys()
    check_true("还原默认后 Ctrl+Alt+S 重新绑定", bool(root.bind("<Control-Alt-s>")))

print("== 截图取词热键链路：隐藏主窗 -> 选区 -> OCR -> 恢复 ==")
# 注入固定 OCR 结果（不抓真实桌面：真人用机器上屏幕内容不可控，天然不稳定）
from minidict import ocr as _ocrmod
_ocrmod.ensure_runtime = lambda: True
_ocrmod.grab_screen = lambda bbox: "fake-image-bytes"
_ocrmod.ocr_text = lambda img: "study v./n. study; research"
root.update()
app._on_hotkey("snip")
root.update()
check("snip 后主窗隐藏（hideForSnipCapture）", root.state(), "withdrawn")
check_true("选区遮罩已创建", len([w for w in root.winfo_children()
                                if isinstance(w, tk.Toplevel)]) >= 1)# 模拟 Esc 取消
ov = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)][-1]
ov.event_generate("<Escape>")
root.update()
check("Esc 取消后主窗恢复（showForSnipCapture）", root.state(), "normal")

# 完整 OCR 链路（主窗隐藏状态下，热键触发场景）
app._pre_snip_visible = True
app.root.withdraw()
root.update()
app._snip_ocr((100, 100, 900, 300))
wait_snip()
check("OCR 完成后主窗恢复", root.state(), "normal")
# 输入框完整回填识别原文；查询对象仍是首个词（见下一项断言）
check("识别结果完整进入输入框", app.var.get(), "study v./n. study; research")
check("识别结果已查词", "study" in app.text.get("1.0", "end"), True)

# 失败路径也要恢复主窗
app._pre_snip_visible = True
app.root.withdraw()
root.update()
app._snip_ocr((0, 0, 2, 2))  # 面积过小 -> 无识别文字
wait_snip()
check("OCR 失败后主窗也恢复", root.state(), "normal")

print("== 改键捕获模式（对话框）==")
# 捕获会写 hotkeys.json（用户配置）——测试前备份、结束恢复，避免污染真实配置
import json as _json
_hk_cfg_path = md.HOTKEYS_CFG
_hk_backup = open(_hk_cfg_path, encoding="utf-8").read() if os.path.exists(_hk_cfg_path) else None
# messagebox.showwarning 会弹模态框卡死测试：替换为记录器
_warns = []
_real_warn = md.messagebox.showwarning
md.messagebox.showwarning = lambda *a, **k: _warns.append(a[0] if a else "")

_hkwin = app._open_hotkey_cfg()
root.update()
# 对话框子控件：[0]=说明 Label，[1..3]=snip/show/select 行，[-1]=按钮区
_snip_row, _show_row, _select_row = (_hkwin.winfo_children()[1],
                                     _hkwin.winfo_children()[2],
                                     _hkwin.winfo_children()[3])
_snip_lbl = _snip_row.winfo_children()[1]
_select_lbl = _select_row.winfo_children()[1]

# 5a. 修饰键单独按下：保持捕获（旧版在此退出捕获 -> 组合键永远无法完成）
app._capture_hotkey("select", _select_lbl, _hkwin)
root.update()
check("捕获中提示", "按下新组合键" in _select_lbl.cget("text"), True)
_hkwin.event_generate("<Control_L>")
root.update()
check("按 Ctrl 后仍处捕获模式", app._hk_editing, "select")
check_true("按 Ctrl 后提示未退回", "按下新组合键" in _select_lbl.cget("text"))
_hkwin.event_generate("<Alt_L>")
root.update()
check("按 Alt 后仍处捕获模式", app._hk_editing, "select")

# 5b. 组合键完成捕获：Ctrl+Alt+9 -> select 换绑成功
_hkwin.event_generate("<Control-Alt-9>")
root.update()
check("组合键写入配置", app._hk_config.get("select"), "Ctrl+Alt+9")
check_true("捕获标记已复位", app._hk_editing is None)
check_true("提示已更新为新键", "Ctrl+Alt+9" in _select_lbl.cget("text"))
if sys.platform == "win32" and app.hotkeys is not None:
    check_true("新键已重新注册为全局热键", "select" in app.hotkeys.registered)

# 5c. 捕获期间全局动作被抑制（防误触截图/划词）
app._hk_editing = "snip"
_before = getattr(app, "_snip_inflight", 0)
app._on_hotkey("snip")
root.update()
check("捕获期间 snip 动作被忽略", getattr(app, "_snip_inflight", 0), _before)
app._hk_editing = None

# 5d. Esc 取消：配置不变
app._capture_hotkey("snip", _snip_lbl, _hkwin)
root.update()
_before_cfg = dict(app._hk_config)
_hkwin.event_generate("<Escape>")
root.update()
check("Esc 取消后配置不变", app._hk_config, _before_cfg)
check_true("Esc 取消后捕获复位", app._hk_editing is None)

# 还原用户配置文件与测试改动的配置
_hkwin.destroy()
md.messagebox.showwarning = _real_warn
app._hk_config = dict(hkmod.DEFAULT_CONFIG)
app._apply_hotkeys()
if _hk_backup is None:
    if os.path.exists(_hk_cfg_path):
        os.remove(_hk_cfg_path)
else:
    open(_hk_cfg_path, "w", encoding="utf-8").write(_hk_backup)

root.destroy()
print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
