"""
test_affix.py — AffixMgr（Hunspell 词缀引擎迁移）测试

覆盖三块：
1. 手工小词库（fixture）：前缀 / 后缀 / 条件式 / 前缀×后缀跨积
2. 真实 en_US 词库（tests/fixtures/en_US.aff+.dic，LibreOffice dictionaries）：
   规则形还原、不规则形直查、词族生成、盲拆对比
3. dictlib.load_dict 自动路由（.dic+.aff -> HunspellDict）
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict.affix import AffixMgr, HunspellDict, load_affix_engine  # noqa: E402
from minidict.dictlib import load_dict, word_forms  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


# ---------- 1. 手工 fixture ----------

AFF = """SET UTF-8
PFX U Y 1
PFX U 0 un .
SFX P Y 2
SFX P y iness [^aeiou]y
SFX P 0 ness [^y]
SFX S Y 1
SFX S y ies [^aeiou]y
SFX S 0 s [^sxzhy]
SFX D Y 1
SFX D y ied [^aeiou]y
"""

DIC = """7
cat/S
happy/UP
study/DS
do/A
wolf/M
run
zzz
"""

with tempfile.TemporaryDirectory() as td:
    aff = os.path.join(td, "mini.aff")
    dic = os.path.join(td, "mini.dic")
    open(aff, "w").write(AFF)
    open(dic, "w").write(DIC)

    m = AffixMgr(dic, aff)
    check("fixture: 后缀 y->ies", m.analyze("studies"), ["study"])
    check("fixture: 后缀 y->ied", m.analyze("studied"), ["study"])
    check("fixture: 前缀 un", m.analyze("unhappy"), ["happy"])
    check("fixture: 跨积 un+iness", "happy" in m.analyze("unhappiness"), True)
    check("fixture: 规则不匹配拒绝（cat 不带 ied）", m.analyze("catted"), [])
    check("fixture: 未知词拒绝", m.analyze("qqqqing"), [])
    check("fixture: know 原词", m.know("wolf"), True)
    check("fixture: know 变形", m.know("studies"), True)
    check("fixture: know 拒绝", m.know("catted"), False)
    check("fixture: generate studies", m.generate("study"), ["studied", "studies"])
    check("fixture: load_affix_engine(.dic)", type(load_affix_engine(dic)).__name__, "AffixMgr")
    check("fixture: load_affix_engine(.aff)", type(load_affix_engine(aff)).__name__, "AffixMgr")

# ---------- 2. 真实 en_US 词库 ----------

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
en_dic = os.path.join(FIX, "en_US.dic")
if os.path.exists(en_dic):
    m2 = AffixMgr(en_dic)
    print(f"\n[en_US] {len(m2)} 词条")
    check("en_US: studies -> study", m2.analyze("studies"), ["study"])
    check("en_US: spied -> spy", m2.analyze("spied"), ["spy"])
    check("en_US: creation -> create", m2.analyze("creation"), ["create"])
    check("en_US: loveliest -> lovely", m2.analyze("loveliest"), ["lovely"])
    check("en_US: 前缀 unzip -> zip", m2.analyze("unzip"), ["zip"])
    check("en_US: 跨积 unhappiness 含 happy", "happy" in m2.analyze("unhappiness"), True)
    check("en_US: 不规则形 wolves 词表直收", m2.know("wolves"), True)
    check("en_US: 不规则形 running 词表直收", m2.know("running"), True)
    check("en_US: 无效词拒绝", m2.know("qqqqqqq"), False)
    check("en_US: 词族 study（词表已有 studied 不重复生成；re 前缀跨积产出 restudy 系列）",
          m2.generate("study"), ["studying", "restudying", "restudied", "studies", "restudies"])
    check("en_US: 词族 happy（un 前缀跨积产出 unhappier/unhappiness）",
          m2.generate("happy"), ["happier", "unhappier", "happiest", "unhappiness"])

    # 盲拆 vs 词缀验证
    check("精度: unzip 盲拆为空而词缀命中", word_forms("unzip")[1:] == [], True)
    check("精度: studies 盲拆含噪声（studie/studi）",
          len(word_forms("studies")[1:]) > 1, True)

    d = HunspellDict(en_dic)
    es = d.lookup("studies")
    check("HunspellDict: studies 归位 study",
          bool(es) and es[0].definition.startswith("词形还原 → study"), True)
    es = d.lookup("happy")
    check("HunspellDict: happy 显示词族",
          bool(es) and es[0].definition.startswith("词典词根"), True)
    check("HunspellDict: 未知词", d.lookup("zzzqqq"), [])

    dd = load_dict(en_dic)
    check("load_dict 路由: .dic+.aff -> HunspellDict", type(dd).__name__, "HunspellDict")
else:
    print("\n[跳过] 未找到 en_US fixtures")

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
