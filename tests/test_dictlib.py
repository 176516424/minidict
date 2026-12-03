# -*- coding: utf-8 -*-
"""中文反查 search_zh 排序测试：主释义命中在前，例句译文噪声沉底。

背景：Oxford 行式释义里，例句译文行以 ◆ 开头。查「没有」时，
another/do 等词只是例句翻译里含「没有」，不应排在 without/lack
这类以「没有」为主释义的词前面。
运行：python tests/test_dictlib.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict.dictlib import SimpleDict, Entry, MdxDict  # noqa: E402

PASS = 0
FAIL = 0


def check(name, actual, expect):
    global PASS, FAIL
    if actual == expect:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}\n        期望 {expect!r}\n        实际 {actual!r}")


ENTS = [
    Entry(word="do", definition=(
        "v. aux 助动词\n"
        "◆ Without that contract, we're done for. 要是没有那份合同，我们就完了")),
    Entry(word="another", definition=(
        "det. 另一个的\n"
        "◆ 'Have you finished?' 'No.' “做完了？”“没有，我还有三个问题”")),
    Entry(word="without", definition=(
        "prep. 1 ★ not having sth 没有；缺乏\n"
        "◆ He went out without his keys. 他没带钥匙就出去了")),
    Entry(word="lack", definition="v. lack sth to not have sth 没有；缺乏"),
    Entry(word="non-", definition="prefix (in nouns 构成名词) 缺乏，没有"),
]

d = SimpleDict("t", ENTS)
words = [w for w, _ in d.search_zh("没有")]

print("== search_zh 相关性排序 ==")
check("主释义命中排最前", words[:2], ["without", "lack"])
check_true = lambda name, cond: check(name, bool(cond), True)
check_true("纯例句命中的词沉底或被过滤",
           "do" not in words[:2] and "another" not in words)
check_true("命中片段含查询本身（主释义或子串兜底）",
           all("没有" in seg for _, seg in d.search_zh("没有")))

print("== 边界 ==")
check("无中文查询返回空", d.search_zh("hello"), [])
check_true("子串片段走兜底（查「缺」命中「缺乏」）",
           "non-" in [w for w, _ in d.search_zh("缺")])

print("== MDX 共享记录偏移 ==")
class _MdxStub:
    _rec_blocks = [(0, 50, 0, 1000)]
    def __init__(self, starts):
        self._starts = starts
    def _build_record_map(self):
        pass

check("相邻重复偏移取下一个更大偏移", MdxDict._end_for(_MdxStub([100, 100, 200]), 100), 200)
check("唯一偏移取下一个偏移", MdxDict._end_for(_MdxStub([100, 200]), 100), 200)
check("最后一条记录返回记录区末尾", MdxDict._end_for(_MdxStub([100]), 100), 1000)

print(f"\n结果：{PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
