# -*- coding: utf-8 -*-
"""组装查询、模糊建议与句视图测试。

覆盖：
1. _sentence_assembly：整句不是词条时，最长已有词组优先 + 剩余实词补短释义
2. _phrase_query 最长匹配：四词词头优先于其中的两词组
3. _plain_zh 义项感知：on hold 两义项都带上；on 不抓 HELP 帮助文本
4. _show_sentence 与输入框组装同一套行结构；历史/收藏行为一致
5. 组装成功写入 history、current_word 可收藏；record=False 不写历史
6. fuzzy.best_matches：多词 tokenwise 不近出整串外形垃圾；单词建议无短片段污染
7. HunspellDict.suggest 走同一模糊层
8. 测试不依赖 dicts/Oxford8.csv；不永久改写根目录的运行时 json

运行：python tests/test_assembly.py
"""
import os
import sys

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


# ---- 守卫：测试前后根目录运行时 json 保持原样（可在测试中写，退出前还原） ----
_GUARD_FILES = ["dicts.json", "history.json", "mywords.json", "hotkeys.json"]
_snap = {}
for _name in _GUARD_FILES:
    _p = os.path.join(ROOT, _name)
    _snap[_name] = open(_p, "rb").read() if os.path.exists(_p) else None

try:
    import tkinter as tk  # noqa: E402

    from minidict import app as md  # noqa: E402
    from minidict.dictlib import load_csv  # noqa: E402
    from minidict import fuzzy  # noqa: E402
    from minidict.affix import HunspellDict  # noqa: E402

    FIXTURE = os.path.join(HERE, "fixtures", "assembly_mini.csv")

    root = tk.Tk()
    root.withdraw()
    a = md.MiniDictApp(root)
    mini = load_csv(FIXTURE)
    a.dicts = [mini]
    a._metas = [{"enabled": True}]

    print("== 组装查询 _sentence_assembly ==")
    rows = a._sentence_assembly("please on hold")
    check_true("组装出行", rows is not None and len(rows) >= 2)
    if rows:
        phr = next(r for r in rows if r[1] == "词组")
        check("词组是最长已有词组 on hold", phr[0], "on hold")
        check_true("on hold 短释义含推迟义", "推迟" in phr[2])
        check_true("on hold 短释义含电话等候义", "电话接通后" in phr[2])
        words = [r[0].casefold() for r in rows]
        check_true("please 补进单词行", "please" in words)
        check_true("hold 不重复出现（词组内成分已剔除）", "hold" not in words[1:])
        # 行序 = 原句位置序：please(0) 在 on hold(1) 之前
        check("行按原句位置排序（please 先于 on hold）",
              [w.casefold() for w, _, _ in rows], ["please", "on hold"])
        g_please = next(r[2] for r in rows if r[0].casefold() == "please")
        check_true("各中文短释义互不拼接成一句", "推迟" not in g_please)

    rows2 = a._sentence_assembly("I really feel like having")
    check_true("feel like 词组命中（占位符尾巴容忍）",
               rows2 and rows2[0][0] == "feel like")

    print("== 无中文缩写词条解析 ==")
    hit = a._lookup_zh("it's")
    check_true("it's 解析出中文（short form 指向词兜底）",
               hit is not None and "它" in hit[1])
    rows3 = a._sentence_assembly("it's not ready yet")
    check_true("缩写词组装修行且释义为中文",
               rows3 and rows3[0][0] == "it's" and "它" in rows3[0][2])

    print("== 组装行不再截腰 ==")
    rows4 = a._sentence_assembly("please hold book ready yet still not")
    words4 = [r[0] for r in rows4]
    check("7 实词句全部成行（旧上限 5 会截断）", len(words4), 7)
    check_true("句尾词仍在行内", "not" in words4)

    print("== _phrase_query 最长匹配 ==")
    toks = md.re.findall(r"[A-Za-z][A-Za-z'-]*", "on the other hand please")
    check("四词词头优先于其中的两词组", a._phrase_query(toks), "on the other hand")
    toks2 = md.re.findall(r"[A-Za-z][A-Za-z'-]*", "please on hold")
    check("两词句命中 on hold 而非 Please", a._phrase_query(toks2), "on hold")

    print("== _plain_zh 义项感知 ==")
    ents = [e for e in mini.lookup("on") if not e.definition.startswith("See")]
    zh_on = md.MiniDictApp._plain_zh(ents[0].definition)
    check_true("on 不抓 HELP 帮助文本", "用法说明" not in zh_on and "HELP" not in zh_on)
    check_true("on 抽到真释义「在…上」", "在…上" in zh_on)
    zh_hold = md.MiniDictApp._plain_zh(
        next(e for e in mini.lookup("on hold") if not e.definition.startswith("See")).definition)
    check("on hold = 推迟义 / 电话义", zh_hold, "推迟；中断 / （电话接通后）等某人接电话")

    print("== 组装历史与收藏 ==")
    hist_before = len(a.history.recent(1000))
    a.var.set("please on hold")
    a._do_search()                      # record=True：组装成功也入历史
    check_true("历史写入 please on hold",
               any(h["word"] == "please on hold" for h in a.history.recent(1000)))
    check("current_word = 首个词组行（可收藏）", a.current_word, "on hold")
    out = a.text.get("1.0", "end")
    check_true("组合查询标注（多词紧凑卡片）", "〔组合查询 · 3 词〕" in out)
    check_true("原句只出现一次（标题行）",
               out.count("please on hold") == 1)
    check_true("词组行带标记", "on hold" in out and "〔词组〕" in out)
    lines = out.split("\n")
    line_hold = next(l for l in lines if "on hold" in l and "推迟" in l)
    line_please = next(l for l in lines
                       if l.strip().startswith("please") and "—" in l)
    check_true("两行中文不连成一句", "推迟" not in line_please and "请" in line_please)
    a._do_search(record=False)          # record=False：即时联想不写历史
    check("record=False 不写历史",
          len(a.history.recent(1000)), hist_before + 1)

    print("== 四种形态分发 ==")
    a.var.set("on hold")
    a._do_search(record=False)          # 词组整串命中 → 完整词条视图（非组装）
    out_exact = a.text.get("1.0", "end")
    check_true("词组整串命中走完整词条（无组装标注）",
               "〔组合查询" not in out_exact and "推迟；中断" in out_exact)
    q5 = "does this mean we start earliest with the beginning of new year"
    a.var.set(q5)
    a._do_search(record=False)          # ≥5 词 → 句子视图
    out_sent = a.text.get("1.0", "end")
    check_true("句子视图横幅（词数）", "〔句子 · 12 词〕" in out_sent)
    check_true("句子视图原句只出现一次（主标题）", out_sent.count(q5) == 1)
    check_true("句子视图编号行", "1. " in out_sent and "2. " in out_sent)
    check_true("句子视图覆盖行交代虚词", "未注释" in out_sent and "does" in out_sent)
    check_true("句子视图新 year 词组行", "new year" in out_sent)
    a.var.set("please on hold")
    a._do_search(record=False)          # 2 词 → 紧凑卡片（无编号行）
    out_multi = a.text.get("1.0", "end")
    check_true("多词紧凑卡片无编号行", "1. " not in out_multi
               and "按原句顺序组装" in out_multi)

    print("== 截图整句与组装一致 ==")
    tokens = md.re.findall(r"[A-Za-z][A-Za-z'-]*", "I really feel like having")
    a._show_sentence("I really feel like having", tokens)
    sent = a.text.get("1.0", "end")
    check_true("句视图横幅（截图来源）", "〔截图整句" in sent)
    check_true("句视图含词组行短释义", "feel like" in sent and "想要某物" in sent)
    check_true("句视图不再自动展开长词条", "〔内置示例词库〕" not in sent)
    check("句视图 current_word = 首行词组", a.current_word, "feel like")
    check_true("句视图历史记录原句",
               any(h["word"] == "I really feel like having" for h in a.history.recent(1000)))

    print("== fuzzy.best_matches ==")
    keys = ["leasehold", "leaseholder", "hold on", "on hold", "please", "please god"]
    if fuzzy.HAVE_RAPIDFUZZ:
        multi = fuzzy.best_matches("please on hold", keys, limit=6, tokenwise=True)
        check_true("多词 tokenwise 不再近出 leasehold", "leasehold" not in multi)
        check_true("多词命中真词头 on hold", "on hold" in multi)
    single = fuzzy.best_matches("dctionary", ["dictionary", "diction", "action"], limit=3)
    check("单词拼写建议", single[0], "dictionary")
    check_true("单词建议无短片段污染",
               all(len(s) >= 4 for s in
                   fuzzy.best_matches("dctionary", ["dictionary", "ct", "dc", "ion"], limit=4)))

    print("== HunspellDict.suggest 走同一模糊层 ==")
    hs = HunspellDict(os.path.join(HERE, "fixtures", "en_US.dic"))
    sugg = hs.suggest("studdy")
    check_true("Hunspell 建议非空且是词表词", bool(sugg) and sugg[0] == "study")
    check_true("Hunspell 建议无单字符垃圾", all(len(s) >= 2 for s in sugg))

    print("== 词性识别（词条头解析 → 句视图着色/注释行标签） ==")
    pos_f = md.MiniDictApp._pos_from_definition
    check("Oxford 全词 verb → 动",
          pos_f("au·thor·ize / ˈɔːθəraɪz / verb [often passive ] to permit"), "动")
    check("Oxford 全词 noun → 名",
          pos_f("pol·icy ★ AWL / ˈpɒləsi / noun ( plural pol·icies )"), "名")
    check("Oxford 全词 adverb → 副",
          pos_f("not ★ / nɒt ; NAmE nɑːt / adverb"), "副")
    check("缩写 n. → 名", pos_f("n. 书，书籍；v. 预订"), "名")
    check("缩写 adj. → 形", pos_f("adj. 准备好的；现成的"), "形")
    check("exclamation → 叹", pos_f("exclamation 用以礼貌地提出请求"), "叹")
    check_true("释义正文里的 verbs 不误判",
               pos_f("used to form the negative of the verbs be, do") == "")
    check_true("无词性标记的头行返回空",
               pos_f("is / ɪz ; NAmE ɪz / ☞ be is") == "")
    pos_cache = getattr(a, "_pos_cache", {})
    a._pos_cache = {}
    check("token 词性：hold → 动", a._pos_of_token("hold"), "动")   # 夹具 v. [transitive]
    check("token 词性：not → 副", a._pos_of_token("not"), "副")
    check("token 词性：book → 名", a._pos_of_token("book"), "名")   # 夹具 n. 书
    check("token 词性：ready → 形", a._pos_of_token("ready"), "形")
    check("token 词性：夹具外词返回空", a._pos_of_token("zzznope"), "")
    check_true("token 词性缓存生效", "hold" in a._pos_cache)
    a._pos_cache = pos_cache

    root.destroy()
finally:
    # 还原守卫文件（测试期间写入的历史等全部回滚）
    for _name, _data in _snap.items():
        _p = os.path.join(ROOT, _name)
        if _data is None:
            if os.path.exists(_p):
                os.remove(_p)
        else:
            with open(_p, "wb") as _f:
                _f.write(_data)

if not fuzzy.HAVE_RAPIDFUZZ:
    print("  [提示] rapidfuzz 未安装，tokenwise 用例走 difflib 降级路径")

print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
