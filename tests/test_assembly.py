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

from _test_bootstrap import configure_console
configure_console()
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
_GUARD_FILES = ["dicts.json", "history.json", "mywords.json", "practice.json", "hotkeys.json"]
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
    # 历史断言自洽：清空内存历史（不落盘，退出守卫还原真实文件）。
    # 否则真实 history.json 尾条恰为测试词（如基线工具查过 please on hold）
    # 时，History.add 的「连续重复不记」去重会让条数断言差 1，间歇失败。
    a.history._items = []

    print("== 欢迎页热键提示动态生成 ==")
    tip = a._welcome_tip()
    check_true("默认提示含 Ctrl+Alt+S 截图", "Ctrl+Alt+S 截图取词" in tip)
    check_true("默认提示含 Ctrl+Alt+M 唤起", "Ctrl+Alt+M 唤起主窗" in tip)
    check_true("默认提示含 Ctrl+Alt+D 划词", "Ctrl+Alt+D 划词查词" in tip)
    check_true("提示含固定的 Ctrl+F", "Ctrl+F 聚焦输入" in tip)
    check_true("过期文案 F4/Ctrl+O 不再出现",
               "F4" not in tip and "Ctrl+O" not in tip)
    a._hk_config["snip"] = "Ctrl+Alt+K"   # 模拟用户改键
    check_true("改键后提示跟随新配置", "Ctrl+Alt+K 截图取词" in a._welcome_tip())
    a._hk_config["snip"] = "Ctrl+Alt+S"

    print("== 搜索区整理（UI-04）==")
    # 焦点断言需要真实映射窗口（withdraw→deiconify 会把焦点重置到 toplevel，
    # 非用户真实路径）；后续 UI-03 层序断言在映射状态下坐标也更真实
    root.deiconify()
    for _ in range(3):
        root.update()
    check_true("清空按钮初始隐藏", not a.clear_btn.winfo_manager())
    a.var.set("apple")
    root.update()
    check_true("输入后清空按钮显示", a.clear_btn.winfo_manager() == "pack")
    a._clear_query()
    for _ in range(3):
        root.update()
    check("清空后输入为空", a.var.get(), "")
    check_true("清空后按钮隐藏", not a.clear_btn.winfo_manager())
    check_true("清空后焦点回输入框", isinstance(root.focus_get(), tk.Entry))
    check_true("欢迎页恢复", "输入单词" in a.text.get("1.0", "end"))
    a.var.set("apple")   # 恢复输入供后续断言

    print("== 底栏功能入口收敛（UI-05）==")
    import tkinter as _tk
    check_true("工具菜单按钮存在", a.tools_btn.winfo_ismapped())
    menu = root.nametowidget(a.tools_btn.cget("menu"))
    check("工具菜单 5 项（我的单词/卡片练习/历史/快捷键/日志）", menu.index("last") + 1, 5)
    kids = [w for w in a.pin_btn.master.winfo_children() if w.winfo_ismapped()]
    rightmost = max(w.winfo_x() + w.winfo_width() for w in kids)
    check_true("底栏控件不溢出窗口", rightmost <= a.pin_btn.master.winfo_width())
    # 窄窗：hint 隐藏，功能入口仍全部可达
    root.geometry("560x420")
    for _ in range(10):
        root.update()
    check_true("窄窗 hint 隐藏", not a.hint.winfo_ismapped())
    check_true("窄窗工具菜单可达", a.tools_btn.winfo_ismapped())
    check_true("窄窗固定按钮可达", a.pin_btn.winfo_ismapped())
    root.geometry("720x560")
    for _ in range(10):
        root.update()
    check_true("宽窗 hint 恢复", a.hint.winfo_ismapped())
    check_true("hint 在固定按钮左侧",
               a.hint.winfo_x() < a.pin_btn.winfo_x())

    print("== 主窗四层结构（UI-03）==")
    check_true("actionbar 层存在", hasattr(a, "actionbar") and hasattr(a, "mid"))
    check_true("操作栏初始隐藏", not a._actionbar_shown)
    a.var.set("apple")
    a._do_search()
    for _ in range(5):
        root.update()
    a._show_actionbar()
    for _ in range(3):
        root.update()
    top_y = a.entry.winfo_rooty()
    ab_y = a.actionbar.winfo_rooty()
    mid_y = a.mid.winfo_rooty()
    check_true("层序：搜索区 < 操作栏 < 结果区", top_y < ab_y < mid_y)
    a._show_actionbar()
    check_true("显示幂等", a._actionbar_shown)
    h1 = a.mid.winfo_height()
    a._hide_actionbar()
    a._hide_actionbar()   # 幂等
    for _ in range(3):
        root.update()
    h2 = a.mid.winfo_height()
    check_true("隐藏后结果区恢复空间", h2 >= h1 and not a._actionbar_shown)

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

    print("== 标题行发音/收藏动作（组合 / 句视图 / 截图整句） ==")
    _orig_head_actions = a._render_head_actions
    _head_calls: list[str] = []

    def _count_head(*args, **kwargs):
        _head_calls.append(a.text.get("1.0", "end"))
        return _orig_head_actions(*args, **kwargs)

    a._render_head_actions = _count_head
    try:
        a.current_word = "on hold"
        a.text.delete("1.0", "end")
        a._render_assembly("please on hold", rows)
        check("组合查询标题后调用词头动作", len(_head_calls), 1)
        check_true("按钮插入时组合标题已渲染",
                   "please on hold" in _head_calls[0] and "不是词条" in _head_calls[0])
        _head_calls.clear()

        sent_rows = a._sentence_assembly(q5)
        a.current_word = "on hold"
        a.text.delete("1.0", "end")
        a._render_sentence_view(q5, md.re.findall(r"[A-Za-z][A-Za-z'-]*", q5), sent_rows)
        check("句子视图标题后调用词头动作", len(_head_calls), 1)
        check_true("按钮插入时原句标题已渲染", q5 in _head_calls[0])
        _head_calls.clear()

        a.text.delete("1.0", "end")
        a._show_sentence("I really feel like having", tokens)
        check("截图整句标题后调用词头动作", len(_head_calls), 1)
        check_true("按钮插入时截图整句标题已渲染",
                   "I really feel like having" in _head_calls[0])
    finally:
        a._render_head_actions = _orig_head_actions

    print("== 词条头 / 音标分行排版 ==")
    split_ipa = md.MiniDictApp._split_ipa
    pop_pos = md.MiniDictApp._pop_head_pos
    check("双音标按 ; 拆段各自包 /…/",
          split_ipa("krəˈdenʃl ; NAmE krəˈdenʃl"),
          ["/krəˈdenʃl/", "NAmE /krəˈdenʃl/"])
    check("单音标直接包 /…/", split_ipa("ˈɔːθəraɪz"), ["/ˈɔːθəraɪz/"])
    head_pos, head_rest = pop_pos(
        "verb credential sb ( NAmE) to provide sb with credentials 提供证明书")
    check("词性从 rest 段首抽出", head_pos, "verb")
    check_true("抽词性后剩余释义继续走原有分层",
               head_rest.startswith("credential sb ( NAmE)"))
    check("词性可带紧随 [plural ] 标注",
          pop_pos("noun [plural ] things"), ("noun [plural ]", "things"))
    a.text.delete("1.0", "end")
    a._insert_entry(
        "cre·den·tial / krəˈdenʃl ; NAmE krəˈdenʃl / verb "
        "credential sb ( NAmE) to provide sb with credentials 提供证明书（或证件） "
        "credential credentials cre·den·tial / krəˈdenʃl ; NAmE krəˈdenʃl /",
        "测试词库")
    head_lines = [l for l in a.text.get("1.0", "end").split("\n") if l.strip()]
    check_true("词头行承载词头/词性/词库名",
               "cre·den·tial" in head_lines[0] and "verb" in head_lines[0]
               and "〔测试词库〕" in head_lines[0])
    check_true("音标独占一行且 NAmE 同排",
               "/krəˈdenʃl/" in head_lines[1]
               and "NAmE /krəˈdenʃl/" in head_lines[1])
    check_true("尾部重复词形+音标已清理",
               "credential credentials" not in a.text.get("1.0", "end"))

    print("== 颜色收口（POS_COLOR 唯一色表） ==")
    from minidict import sentence as sentence_mod  # noqa: E402
    colors = dict(sentence_mod.POS_COLOR)
    check("POS_COLOR 含名/动/形/副四类", colors,
          {"名": "#1a5fb4", "动": "#26a269", "形": "#7c52c7", "副": "#7c52c7"})
    check_true("app.py 无重复 POS_COLOR 定义", not hasattr(md, "POS_COLOR"))
    check_true("#7c52c7 只用于形/副",
               colors["形"] == colors["副"] == "#7c52c7"
               and colors["名"] != "#7c52c7" and colors["动"] != "#7c52c7")
    pos_cache_saved = getattr(a, "_pos_cache", {})
    a._pos_cache = {"hold": "动", "book": "名", "ready": "形", "not": "副"}
    try:
        a.text.delete("1.0", "end")
        a._render_assembly_rows([
            ("on hold", "词组", "推迟"), ("book", "词", "书"),
            ("hold", "词", "握住"), ("ready", "词", "准备好的"),
            ("not", "词", "不")])
        for p in ("名", "动", "形", "副"):
            tag = f"pos_{p}"
            try:
                ranges = a.text.tag_ranges(tag)
                fg = a.text.tag_cget(tag, "foreground")
            except tk.TclError:
                ranges, fg = (), ""
            check_true(f"组合查询 〔{p}〕 按 POS_COLOR 着色",
                       bool(ranges) and fg == colors[p])
        check_true("〔词组〕仍走灰色 dict", "〔词组〕" in a.text.get("1.0", "end"))
        a.text.delete("1.0", "end")
        a._render_sentence_view(q5, md.re.findall(r"[A-Za-z][A-Za-z'-]*", q5), sent_rows)
        for tag, p in (("sv_w", "名"), ("sv_v", "动"), ("sv_m", "形"),
                       ("lg0", "名"), ("lg1", "动"), ("lg2", "形")):
            check_true(f"{tag} 与 POS_COLOR 同色",
                       a.text.tag_cget(tag, "foreground") == colors[p])
    finally:
        a._pos_cache = pos_cache_saved

    print("== 状态反馈补齐（UI-08）==")
    # 空词库：明确指引而非「未找到」
    saved_dicts = a.dicts
    a.dicts = []
    try:
        a.var.set("apple")
        a._do_search()
        out = a.text.get("1.0", "end")
        check_true("空词库给明确标题", "还没有可用的词库" in out)
        check_true("空词库给行动指引", "词库管理" in out)
        check_true("空词库不误报未找到", "未找到" not in out)
    finally:
        a.dicts = saved_dicts
    # 无建议的未命中：给下一步动作
    a.var.set("zzzqqq")
    a._do_search()
    out = a.text.get("1.0", "end")
    check_true("未命中给下一步动作提示", "检查拼写" in out)
    check_true("操作栏随未命中隐藏", not a._actionbar_shown)

    print("== 词条动作抽离到操作栏（UI-06）==")
    a.current_word = "studies"
    a.text.delete("1.0", "end")
    a.text.insert("end", "studies", "head")
    a.text.insert("end", "\n")
    a.text.insert("end", "  → 词形还原：study", "dict")
    a._render_head_actions(narrow=True, avail_width=532)   # 参数保留兼容，抽层后忽略
    narrow_lines = a.text.get("1.0", "end").split("\n")
    check("窄窗查询词独占一行", narrow_lines[0], "studies")
    check_true("词形还原仍在正文", "词形还原：study" in a.text.get("1.0", "end"))
    check_true("正文不再嵌入动作控件（window_create 已移除）",
               len(a.text.window_names()) == 0)
    check_true("动作按钮在 actionbar 层",
               a.star_btn.master is a.actionbar)
    btns = {str(c.cget("text")) for c in a.actionbar.winfo_children()
            if isinstance(c, tk.ttk.Button)}
    check_true("发音/收藏按钮齐备",
               "🔊 发音" in btns and "☆ 加入我的单词" in btns)
    root.deiconify()
    try:
        root.update()
        check_true("操作栏已显示", a._actionbar_shown)
        ab_y = a.actionbar.winfo_rooty()
        tx_y = a.text.winfo_rooty()
        check_true("操作栏在结果区上方（随滚动固定）", ab_y < tx_y)
    finally:
        root.withdraw()
    # 无当前词 → 整层隐藏（发音不读输入框残留）
    a.current_word = ""
    a._render_head_actions()
    check_true("无当前词条动作层隐藏", not a._actionbar_shown)

    print("== ★ 词频星标不阻断 Oxford 分层解析 ==")
    running_defi = ('run·ning ★ / ˈrʌnɪŋ ; NAmE ˈrʌnɪŋ / noun , adjective '
                    'noun ★ [uncountable ]\n'
                    '1 ★ the action or sport of running 跑；跑步（运动）\n'
                    '◆ to go running 去跑步\n'
                    '◆ running shoes 跑鞋')
    a.text.delete("1.0", "end")
    a._insert_entry(running_defi, "Oxford8.csv")
    lines = a.text.get("1.0", "end").rstrip("\n").split("\n")
    check_true("★词条: 首行是词头行（run·ning + 词库名）",
               len(lines) > 0 and "run·ning" in lines[0]
               and "Oxford8.csv" in lines[0])
    check_true("★词条: 音标独占一行（含 NAmE）",
               len(lines) > 1 and "ˈrʌnɪŋ" in lines[1] and "NAmE" in lines[1])
    check_true("★词条: 无「★ /」残留", "★ /" not in a.text.get("1.0", "end"))
    check_true("★词条: [uncountable ] 不在词头行",
               "[uncountable" not in lines[0])
    # a 词条双音标形态：首个音标块能切出、rest 不被吞
    a_defi = ('a ★ / ə ; NAmE ə / / strong form eɪ strong form eɪ / '
              '( also an ) indefinite article 不定冠词')
    a.text.delete("1.0", "end")
    a._insert_entry(a_defi, "Oxford8.csv")
    a_lines = a.text.get("1.0", "end").rstrip("\n").split("\n")
    check_true("a词条: 词头行含 a", a_lines and "a" in a_lines[0])
    check_true("a词条: rest 未被吞（不定冠词释义在）",
               "不定冠词" in a.text.get("1.0", "end"))

    print("== 分隔线按可用宽度自适应 ==")
    a.text.delete("1.0", "end")
    a._insert_hr("sep")
    hr_line = a.text.get("1.0", "2.end")
    check_true("_insert_hr: 插入整行 ─ 不抛错",
               hr_line.startswith("─") and hr_line.rstrip("\n").count("─") >= 20)
    credential_defi = ('cre·den·tial / krəˈdenʃl ; NAmE krəˈdenʃl / verb '
                       'credential sb ( NAmE) to provide sb with credentials '
                       '提供证明书（或证件）')
    a.text.delete("1.0", "end")
    a._insert_entry(credential_defi, "Oxford8.csv")
    a._insert_entry(credential_defi, "O8C")
    check_true("credential 回归: 分层结构保留（词头行+音标行）",
               any("cre·den·tial" in l for l in a.text.get("1.0", "end").split("\n"))
               and "krəˈdenʃl" in a.text.get("1.0", "end"))

    # == 📌 固定主窗（置顶图钉） ==
    print("== 📌 固定主窗 ==")
    check_true("固定按钮存在", getattr(a, "pin_btn", None) is not None)
    check("默认不固定文案", a.pin_btn.cget("text"), "📌 固定")
    check_true("默认非置顶", not getattr(a, "_pinned", False))
    a._toggle_pin()
    check_true("切换后进入固定态", getattr(a, "_pinned", False) is True)
    check("固定态按钮文案", a.pin_btn.cget("text"), "📌 已固定")
    check_true("置顶属性生效", bool(root.attributes("-topmost")))
    a._toggle_pin()
    check_true("再次切换取消固定", getattr(a, "_pinned", False) is False)
    check("取消固定按钮文案复原", a.pin_btn.cget("text"), "📌 固定")
    check_true("取消置顶属性", not bool(root.attributes("-topmost")))

    # == MDX 富文本词条（HTML 文章视图，兼容回退纯文本） ==
    print("== MDX 富文本渲染 ==")
    from minidict.dictlib import Entry
    a._rich_frames_cleanup()
    a.text.delete("1.0", "end")
    a._insert_entry("fallback-txt", "Rich库",
                    Entry("w", "fallback-txt", {"html": "<p><b>rich-bold</b>释义</p>"}))
    out = a.text.get("1.0", "end")
    check_true("富文本优先渲染（Tkhtml frame 嵌入）",
               bool(getattr(a, "_rich_frames", None))
               and bool(a.text.window_names()))
    check_true("富文本带库名标记", "〔Rich库〕" in out)
    a.text.delete("1.0", "end")
    a._insert_entry("plain-txt", "Rich库", Entry("w", "plain-txt"))
    check_true("无 html 走纯文本路径", "plain-txt" in a.text.get("1.0", "end"))
    a.text.delete("1.0", "end")
    a._insert_entry("blank-html", "Rich库", Entry("w", "blank-html", {"html": "  "}))
    check_true("空 html 自动回退纯文本", "blank-html" in a.text.get("1.0", "end"))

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
