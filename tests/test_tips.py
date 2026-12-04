"""
test_tips.py — 输入联想（中文释义联想 + 前缀联想）测试

借鉴欧路 DicLibs::addNormalizedSuggestionList 的联想管线：
- ASCII 输入 → 各词库前缀联想（跨库聚合，短词优先）
- 中文输入 → 释义联想（search_zh 反查释义含该中文的英文词）
- 键盘 Up/Down/Enter/Escape 与鼠标点击

需要图形环境：无 DISPLAY 时自动跳过（沙箱中先 Xvfb :99）。
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if sys.platform != "win32" and not os.environ.get("DISPLAY"):
    print("[跳过] 无图形环境（DISPLAY 未设置），联想 UI 测试需要 Xvfb")
    sys.exit(0)

import tkinter as tk  # noqa: E402

from minidict import app as md  # noqa: E402
from minidict.affix import HunspellDict  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


root = tk.Tk()
root.withdraw()
app = md.MiniDictApp(root)
app.dicts = [md.load_csv("assets/builtin.csv", name="内置"),
             HunspellDict(os.path.join("tests", "fixtures", "en_US.dic"), name="en_US 词缀")]
app._metas = [{"enabled": True}, {"enabled": True}]
root.update_idletasks()
root.update()


def tips_for(word):
    app.var.set(word)
    app._do_search()
    app._refresh_tips()
    root.update()
    if app.tip_list is None:
        return []
    return list(app.tip_list.get(0, "end"))


t = tips_for("学习")
check("中文释义联想：输入「学习」出 study", any(x.startswith("study") for x in t), True)
check("中文释义联想：条目带中文片段", all("—" in x for x in t), True)

t = tips_for("猫")
check("中文释义联想：输入「猫」出 cat", any(x.startswith("cat") for x in t), True)

t = tips_for("st")
check("前缀联想：study 排最前（短词优先）", t and t[0] == "study", True)
check("前缀联想：8 条上限", len(t) <= 8, True)

check("无匹配：不出联想框", tips_for("zzzqqq"), [])
check("空输入：不出联想框", tips_for(""), [])

# 键盘路径：Down 选中 + Enter 接受
tips_for("学习")
app._tip_move(1)
root.update()
sel = app.tip_list.get(app.tip_list.curselection()[0])
word = app._tip_items[app.tip_list.curselection()[0]][1]
app._tip_accept()
root.update()
check("键盘：Enter 接受后输入框填入英文词", app.var.get(), word)
check("键盘：接受后联想框关闭", app.tip_win is None, True)

# Escape 关闭
tips_for("学习")
app._hide_tips()
check("Escape：联想框关闭", app.tip_win is None, True)

# 中文反查链路本身（无 UI）
app.var.set("学习")
check("search_zh: 内置词库反查含 study", any(w == "study" for w, _ in app.dicts[0].search_zh("学习", 10)), True)

root.destroy()
print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
