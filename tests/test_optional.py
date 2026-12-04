# -*- coding: utf-8 -*-
"""三个可选库的加载与零依赖降级测试（脚本式，仿 test_affix.py 的 check 风格）。

覆盖：ensure_module 缺库 False、lemmatize 非英文 None、sys.modules fake 注入的
可用分支、fuzzy 两种分支、清掉 fake 后的降级不变量。
运行：python tests/test_optional.py
"""

from _test_bootstrap import configure_console
configure_console()
import difflib
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


from minidict import fuzzy, lemma, optional  # noqa: E402

print("== 1. ensure_module 对不存在的 dist 返回 False 且不抛异常 ==")
optional.reset()
try:
    got = optional.ensure_module("no_such_dist_for_minidict_test", "no_such_mod_for_minidict_test")
    check("不存在的 dist 返回 False 且不抛异常", got, False)
except Exception as exc:
    check("不存在的 dist 返回 False 且不抛异常", f"抛异常: {exc}", False)

print("== 1b. wheel 平台标签 ==")
_pyXY = f"{sys.version_info.major}{sys.version_info.minor}"
check("通用 py3-none-any wheel 匹配", optional._wheel_matches(
    "probe-1.0-py3-none-any.whl", _pyXY), True)
check("win_amd64 wheel 仅匹配 64 位 Windows", optional._wheel_matches(
    "probe-1.0-py3-none-win_amd64.whl", _pyXY),
      os.name == "nt" and sys.maxsize > 2**32)

print("== 2. lemmatize 对非英文返回 None ==")
lemma.reset()
for w in ("中文", "run1", "a-b", "", "  ", "don't"):
    try:
        got = lemma.lemmatize(w)
    except Exception as exc:
        got = f"抛异常: {exc}"
    check(f"非英文 {w!r} -> None", got, None)

print("== 3a. fake simplemma：可用分支 ==")
lemma.reset()
fake_simpl = types.ModuleType("simplemma")
fake_simpl.lemmatize = lambda word, lang="en": {
    "running": "run", "studies": "study"}.get(word, word)
sys.modules["simplemma"] = fake_simpl
try:
    check("running -> run", lemma.lemmatize("running"), "run")
    check("studies -> study", lemma.lemmatize("studies"), "study")
    check("原形相同 -> None", lemma.lemmatize("run"), None)
    check("ensure_module 注入模块返回 True",
          optional.ensure_module("simplemma", "simplemma"), True)
finally:
    sys.modules.pop("simplemma", None)

print("== 3b. fake symspellpy：可用分支 ==")
lemma.reset()
fake_sym = types.ModuleType("symspellpy")


class _Verbosity:
    CLOSEST = 1


class _SymSpell:
    calls: list[dict] = []

    def __init__(self, **kwargs):
        _SymSpell.calls.append(kwargs)

    def load_dictionary(self, *args):
        pass

    def lookup(self, word, verbosity, max_edit_distance=2):
        return [types.SimpleNamespace(term="dictionary")] if word == "dctionary" else []

    def word_segmentation(self, text):
        return types.SimpleNamespace(corrected_string="i met the below issue")


fake_sym.Verbosity = _Verbosity
fake_sym.SymSpell = _SymSpell
sys.modules["symspellpy"] = fake_sym
try:
    check("spell_suggest 命中", lemma.spell_suggest("dctionary"), ["dictionary"])
    check("spell_suggest limit 生效", lemma.spell_suggest("dctionary", limit=1), ["dictionary"])
    check("segment 粘连串分词", lemma.segment("imetthebelowissue"),
          ["i", "met", "the", "below", "issue"])
    check("SymSpell 构造参数", _SymSpell.calls[0],
          {"max_dictionary_edit_distance": 2, "prefix_length": 7})
    check("单例只构造一次", len(_SymSpell.calls), 1)
finally:
    sys.modules.pop("symspellpy", None)

print("== 4. fuzzy.best_matches 两种分支 ==")
keys = ["dictionary", "diction", "action"]
check("当前分支结果非空", bool(fuzzy.best_matches("dctionary", keys, limit=3)), True)
check("当前分支 dctionary 首选 dictionary",
      fuzzy.best_matches("dctionary", keys, limit=3)[0], "dictionary")

old_have = fuzzy.HAVE_RAPIDFUZZ
had_fuzz = hasattr(fuzzy, "fuzz")
had_process = hasattr(fuzzy, "process")
old_fuzz = getattr(fuzzy, "fuzz", None)
old_process = getattr(fuzzy, "process", None)


class _Fuzz:
    @staticmethod
    def ratio(a, b):
        return difflib.SequenceMatcher(None, a, b).ratio() * 100

    @staticmethod
    def token_set_ratio(a, b):
        return _Fuzz.ratio(a, b)


class _Process:
    @staticmethod
    def extract(query, choices, scorer=None, score_cutoff=0, limit=5):
        scored = [(c, scorer(query, c)) for c in choices]
        scored = [x for x in scored if x[1] >= score_cutoff]
        scored.sort(key=lambda x: -x[1])
        return scored[:limit]


try:
    fuzzy.HAVE_RAPIDFUZZ = False
    got = fuzzy.best_matches("dctionary", keys, limit=3)
    check("difflib 分支结果非空", bool(got), True)
    check("difflib 分支 dctionary 首选 dictionary", got[0], "dictionary")

    fuzzy.HAVE_RAPIDFUZZ = True
    fuzzy.fuzz = _Fuzz
    fuzzy.process = _Process
    got = fuzzy.best_matches("dctionary", keys, limit=3)
    check("RapidFuzz 分支结果非空", bool(got), True)
    check("RapidFuzz 分支 dctionary 首选 dictionary", got[0], "dictionary")
finally:
    fuzzy.HAVE_RAPIDFUZZ = old_have
    if had_fuzz:
        fuzzy.fuzz = old_fuzz
    else:
        fuzzy.__dict__.pop("fuzz", None)
    if had_process:
        fuzzy.process = old_process
    else:
        fuzzy.__dict__.pop("process", None)

print("== 5. 显式模拟缺库后的降级不变量 ==")
# 不依赖"环境里没有库"：真实 wheel 已能被加载，故把 ensure_module 临时换成
# 恒返回 False 的桩，并暂时移除三个库的 sys.modules 条目；结束一律恢复原状，
# 保证不影响同套件其他用例。
_mod_names = ("simplemma", "symspellpy", "rapidfuzz")
_saved_modules = {n: sys.modules[n] for n in _mod_names if n in sys.modules}
_orig_ensure = optional.ensure_module


def _no_module(dist, import_name):
    return False


optional.ensure_module = _no_module
try:
    for _n in _mod_names:
        sys.modules.pop(_n, None)
    lemma.reset()
    optional.reset()
    check("lemmatize 降级 None", lemma.lemmatize("running"), None)
    check("spell_suggest 降级 []", lemma.spell_suggest("dctionary"), [])
    check("segment 降级 []", lemma.segment("imetthebelowissue"), [])
    try:
        lemma.lemmatize("running")
        lemma.spell_suggest("dctionary")
        lemma.segment("imetthebelowissue")
        check("降级路径不抛异常", True, True)
    except Exception as exc:
        check("降级路径不抛异常", f"抛异常: {exc}", True)
finally:
    optional.ensure_module = _orig_ensure
    for _n in _mod_names:
        sys.modules.pop(_n, None)
    sys.modules.update(_saved_modules)
    lemma.reset()   # 清掉桩期间缓存的 _lemma_unavailable / _symspell
    optional.reset()

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
