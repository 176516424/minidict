# -*- coding: utf-8 -*-
"""快捷键功能测试：应用内快捷键、全局热键分发、截图前后的主窗隐藏/恢复。

运行：DISPLAY=:99 python3 tests/test_hotkeys.py
"""
import os
import sys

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


import tkinter as tk

import hotkeys as hkmod
import minidict as md
from affix import HunspellDict

root = tk.Tk()
root.withdraw()
app = md.MiniDictApp(root)
app.dicts = [md.load_csv("assets/builtin.csv"), HunspellDict("tests/fixtures/en_US.dic")]
app._metas = [{"enabled": True}, {"enabled": True}]
root.update()

print("== hotkeys 模块 ==")
check("默认绑定含 snip", [b[0] for b in hkmod.DEFAULT_BINDINGS][:1], ["snip"])
check("默认绑定含 show", [b[0] for b in hkmod.DEFAULT_BINDINGS][1], "show")
check_true("status_hint 提及截图取词", "截图取词" in hkmod.status_hint())
if sys.platform == "win32":
    check_true("Windows 下 available=True（注册热键）", hkmod.HotkeyManager().available)
else:
    check_true("Linux/macOS 下 available=False（降级）", not hkmod.HotkeyManager().available)
check_true("poll 空队列不抛异常", hkmod.HotkeyManager().poll(lambda a: None) is None)

print("== 应用内快捷键绑定 ==")
check_true("root 绑定了 F4", bool(root.bind("<F4>")))
check_true("输入框绑定了 F4", bool(app.entry.bind("<F4>")))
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

print("== 截图取词热键链路：隐藏主窗 -> 选区 -> OCR -> 恢复 ==")
# 注入固定 OCR 结果（不抓真实桌面：真人用机器上屏幕内容不可控，天然不稳定）
import ocr as _ocrmod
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
root.update()
check("OCR 完成后主窗恢复", root.state(), "normal")
check("识别结果进入输入框", app.var.get(), "study")
check("识别结果已查词", "study" in app.text.get("1.0", "end"), True)

# 失败路径也要恢复主窗
app._pre_snip_visible = True
app.root.withdraw()
root.update()
app._snip_ocr((0, 0, 2, 2))  # 面积过小 -> 无识别文字
root.update()
check("OCR 失败后主窗也恢复", root.state(), "normal")

root.destroy()
print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
