# -*- coding: utf-8 -*-
"""截图取词弹窗测试：原地弹窗、多单词逐词释义、复制原文、关闭行为。

运行：DISPLAY=:99 python3 tests/test_snip_popup.py
"""

from _test_bootstrap import configure_console
configure_console()
import json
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


import tkinter as tk

from minidict import app as md
from minidict.affix import HunspellDict

root = tk.Tk()
root.withdraw()
app = md.MiniDictApp(root)
app.dicts = [md.load_csv("assets/builtin.csv"), HunspellDict("tests/fixtures/en_US.dic")]
app._metas = [{"enabled": True}, {"enabled": True}]
root.update()


def walk(w, acc):
    """递归收集窗口树中的 Label 文本与 Button 控件。"""
    for c in w.winfo_children():
        if isinstance(c, tk.Label):
            acc.append(c["text"])
        walk(c, acc)


def find_button(w, text):
    for c in w.winfo_children():
        if isinstance(c, tk.Button) and c["text"] == text:
            return c
        hit = find_button(c, text)
        if hit:
            return hit
    return None


def collect(pop):
    labels = []
    walk(pop, labels)
    return labels


print("== 释义中文提取 _plain_zh ==")
check("内置词库释义", app._plain_zh("n. 苹果；苹果树"), "n. 苹果；苹果树")
html_out = app._plain_zh("<b>v.</b> 学习<p>研究</p>")
check_true("HTML 释义剥标签且保留中文",
           "学习" in html_out and "研究" in html_out and "<" not in html_out)
check_true("纯英文释义回退",
           app._plain_zh("a domesticated feline animal").startswith("a domesticated feline"))
check("长释义截断", len(app._plain_zh("中文" * 100)), 41)  # 40 字 + 省略号

print("== 单词快速取释义（词形还原兜底） ==")
hit = app._lookup_zh("study")
check_true("study 直查命中", hit is not None and hit[0] == "study")
check_true("study 释义含中文", hit is not None and "学习" in hit[1])
hit2 = app._lookup_zh("zzzqqq")
check("未知词返回 None", hit2, None)

print("== 多单词弹窗 ==")
pop = app._snip_popup((100, 100, 500, 200),
                      "apple study banana", ["apple", "study", "banana"])
root.update()
labels = collect(pop)
check_true("弹窗包含识别原文", "apple study banana" in labels)
check_true("弹窗包含第一个词 apple", "apple" in labels)
check_true("弹窗包含第二个词 study", "study" in labels)
check_true("弹窗包含第三个词 banana", "banana" in labels)
check_true("复制原文按钮存在", find_button(pop, "复制原文") is not None)
check_true("主窗查看按钮存在", find_button(pop, "主窗查看完整释义") is not None)

print("== 复制原文 ==")
btn = find_button(pop, "复制原文")
btn.invoke()
root.update()
check("点击复制后剪贴板 = 识别原文", root.clipboard_get(), "apple study banana")
check("复制按钮反馈已复制", btn["text"], "✓ 已复制")

pop.event_generate("<Escape>")
root.update()
check("Esc 关闭弹窗", pop.winfo_exists(), False)

print("== 逐词释义内容验证（多单词各查各的） ==")
pop1 = app._snip_popup((100, 100, 500, 200), "cat book", ["cat", "book"])
root.update()
l1 = collect(pop1)
i_cat = l1.index("cat")
i_book = l1.index("book")
check("cat 释义行", l1[i_cat + 1], "n. 猫")
check_true("book 释义行（含两个义项）", "书" in l1[i_book + 1] and "预订" in l1[i_book + 1])
pop1.event_generate("<Escape>")
root.update()

print("== 中文识别文本弹窗（走释义反查） ==")
pop2 = app._snip_popup((0, 0, 300, 100), "学习", [])
root.update()
l2 = collect(pop2)
check_true("中文文本弹窗展示反查词头 learn", "learn" in l2)
check_true("中文文本弹窗展示反查词头 study", "study" in l2)
pop2.event_generate("<Escape>")
root.update()

print("== 弹窗位置钳制 ==")
# 用实际屏幕右下角（不硬编码分辨率；本机可能是 2560x1440 等）
sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
pop3 = app._snip_popup((sw - 60, sh - 40, sw - 10, sh - 10), "book", ["book"])
root.update()
check_true("右下角截图时弹窗被钳制在屏幕内",
           pop3.winfo_x() + pop3.winfo_width() <= sw
           and pop3.winfo_y() + pop3.winfo_height() <= sh)
pop3.event_generate("<Escape>")
root.update()

print("== 失焦自动关闭 ==")
pop4 = app._snip_popup((100, 100, 400, 150), "cat", ["cat"])
root.update()
check_true("弹窗创建", pop4.winfo_exists())
pop4.event_generate("<FocusOut>")
root.update()
time.sleep(0.35)
root.update()
check("失焦后自动关闭", pop4.winfo_exists(), False)

print("== 超时兜底关闭 ==")
pop5 = app._snip_popup((100, 100, 400, 150), "cat", ["cat"])
root.update()
root.after(15400, lambda: None)
# 等待 15s 定时器触发（用 update + sleep 模拟事件循环）
end = time.time() + 16
while time.time() < end and pop5.winfo_exists():
    root.update()
    time.sleep(0.1)
check("15s 后自动关闭", pop5.winfo_exists(), False)

print("== 小选区收尾恢复主窗 ==")
# 此前 <4px 选区分支只清理状态不恢复主窗，用户误以为程序退出
app.root.withdraw()
root.update()
app._pre_snip_visible = True
app._snip_inflight = 1
app._snip_screen_img = "fake-snapshot"
app._snip_too_small()
root.update()
check("主窗恢复可见", app.root.state() != "withdrawn", True)
check("inflight 清零", app._snip_inflight, 0)
check("快照引用清理", getattr(app, "_snip_screen_img", None), None)

print("== 本地日志隐私设置 ==")
from minidict import sellog, sniplog
settings_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "settings.json")
if os.path.exists(settings_path):
    os.rename(settings_path, settings_path + ".bak-test")
try:
    win = app._open_log_settings()
    root.update()
    check_true("对话框创建", win.winfo_exists())
    check("默认开详细日志", sellog.is_enabled(), True)
    check("sniplog 默认开", sniplog.is_enabled(), True)
    app._detail_log_var.set(False)
    app._toggle_detail_logs()
    check("关闭后 sellog 静默", sellog.is_enabled(), False)
    check("关闭后 sniplog 静默", sniplog.is_enabled(), False)
    check_true("settings.json 落盘 detail_logs=False",
               os.path.exists(settings_path)
               and json.load(open(settings_path, encoding="utf-8")).get("detail_logs") is False)
    app._detail_log_var.set(True)
    app._toggle_detail_logs()
    check("重新打开生效", sellog.is_enabled(), True)
    win.destroy()
    root.update()
finally:
    if os.path.exists(settings_path + ".bak-test"):
        if os.path.exists(settings_path):
            os.remove(settings_path)
        os.rename(settings_path + ".bak-test", settings_path)
    elif os.path.exists(settings_path):
        os.remove(settings_path)   # 测试产物不入库

root.destroy()
print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
