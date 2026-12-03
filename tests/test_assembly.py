# -*- coding: utf-8 -*-
"""组装查询与模糊建议测试。

覆盖：
1. _sentence_assembly：整句不是词条时，最长已有词组优先 + 剩余实词补短释义
2. _plain_zh 义项感知：on hold 两义项都带上；on 不抓 HELP 帮助文本
3. fuzzy.best_matches：多词查询不再近出整串外形近似的垃圾词（leasehold）

运行：python tests/test_assembly.py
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


import tkinter as tk  # noqa: E402

from minidict import app as md  # noqa: E402
from minidict.dictlib import load_dict  # noqa: E402
from minidict import fuzzy  # noqa: E402

root = tk.Tk()
root.withdraw()
a = md.MiniDictApp(root)
ox = load_dict("dicts/Oxford8.csv")
a.dicts = [md.load_csv("assets/builtin.csv"), ox]
a._metas = [{"enabled": True}, {"enabled": True}]

print("== 组装查询 _sentence_assembly ==")
rows = a._sentence_assembly("please on hold")
check_true("组装出行", rows is not None and len(rows) >= 2)
if rows:
    check("首行是最长已有词组 on hold", rows[0][0], "on hold")
    check("词组行标记", rows[0][1], "词组")
    check_true("on hold 短释义含推迟义", "推迟" in rows[0][2])
    check_true("on hold 短释义含电话等候义", "电话接通后" in rows[0][2])
    words = [r[0].casefold() for r in rows]
    check_true("please 补进单词行", "please" in words)
    check_true("hold 不重复出现（词组内成分已剔除）", "hold" not in words[1:])

rows2 = a._sentence_assembly("I really feel like having")
check_true("feel like 词组命中", rows2 and rows2[0][0] == "feel like")

print("== _plain_zh 义项感知 ==")
ents = [e for e in ox.lookup("on") if "HELP" not in e.definition[:60]]
check_true("on 不抓 HELP 帮助文本", "特殊用法" not in md.MiniDictApp._plain_zh(ents[0].definition))
check_true("on 抽到真释义「在…上」", "在…上" in md.MiniDictApp._plain_zh(ents[0].definition))
zh_hold = md.MiniDictApp._plain_zh(
    next(e for e in ox.lookup("on hold") if not e.definition.startswith("See")).definition)
check("on hold = 推迟义 / 电话义", zh_hold, "推迟；中断 / （电话接通后）等某人接电话")

print("== fuzzy.best_matches ==")
keys = ["leasehold", "leaseholder", "hold on", "on hold", "please", "please god"]
if fuzzy.HAVE_RAPIDFUZZ:
    multi = fuzzy.best_matches("please on hold", keys, limit=6, tokenwise=True)
    check_true("多词 tokenwise 不再近出 leasehold", "leasehold" not in multi)
    check_true("多词命中真词头 on hold", "on hold" in multi)
single = fuzzy.best_matches("dctionary", ["dictionary", "diction", "action"], limit=3)
check("单词拼写建议", single[0], "dictionary")
if not fuzzy.HAVE_RAPIDFUZZ:
    print("  [提示] rapidfuzz 未安装，tokenwise 用例走 difflib 降级路径（前两项跳过判定）")

root.destroy()
print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
