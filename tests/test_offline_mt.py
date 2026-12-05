# -*- coding: utf-8 -*-
"""可选离线英译中（CTranslate2 层）测试。

默认不下载、不依赖 80MB 真实模型：
1. 无模型/无推理库：status() 给出未安装提示，translate 返回 None，
   查词与组装完全不受影响、不崩溃
2. 注入假翻译器：组装视图下方出现「整句译文」块，注释行保持不变
3. 去掉假翻译器：译文块消失，程序照常

真实模型可选集成用例：仅当本机 vendor/mt/ 已放置真实模型时才断言译文，
失败不让默认硬门变红（单独提示）。

运行：python tests/test_offline_mt.py
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys
import time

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


def md_re_cjk(s: str) -> bool:
    import re
    return bool(re.search(r"[\u4e00-\u9fff]", s))


def drain_mt(a, timeout: float = 8.0) -> bool:
    """译文已改异步（后台线程 + 主线程轮询回填）：测试里泵事件循环，
    等在飞数归零且占位符消失（被回填或移除）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        a.root.update()
        out = a.text.get("1.0", "end")
        if getattr(a, "_mt_inflight", 0) == 0 and "正在翻译" not in out:
            a.root.update()
            a.root.update()
            return True
        time.sleep(0.02)
    return False


_GUARD_FILES = ["dicts.json", "history.json", "mywords.json", "practice.json", "hotkeys.json"]
_snap = {}
for _name in _GUARD_FILES:
    _p = os.path.join(ROOT, _name)
    _snap[_name] = open(_p, "rb").read() if os.path.exists(_p) else None

try:
    import tkinter as tk  # noqa: E402

    from minidict import offline_mt  # noqa: E402
    from minidict import app as md  # noqa: E402
    from minidict.dictlib import load_csv  # noqa: E402

    print("== 方向检测 ==")
    check("纯英文 → en>zh", offline_mt.detect_direction("Please on hold."), "en>zh")
    check("含中文 → zh>en", offline_mt.detect_direction("请等一下。"), "zh>en")
    check("空串 → en>zh", offline_mt.detect_direction(""), "en>zh")
    check("混排（有中文） → zh>en", offline_mt.detect_direction("hello 世界"), "zh>en")

    print("== 无模型降级 ==")
    offline_mt.reset()
    _orig_load = offline_mt._load
    _orig_model_dirs = offline_mt.model_dirs
    # 「无引擎」要显式模拟：本机放了真实模型时，reset() 后懒加载会把
    # 真模型装回来，必须暂换 _load 才能测降级路径
    offline_mt._load = lambda direction=None: None
    st = offline_mt.status()                 # 不抛异常
    check_true("状态提示未安装或降级", bool(st))
    check_true("无模型时 translate 返回 None", offline_mt.translate("hello world") is None)
    check_true("重复调用仍安全（单例缓存）", offline_mt.translate("another sentence") is None)
    check_true("中文方向同样安全降级", offline_mt.translate("请等一下") is None)

    print("== 假翻译器注入 ==")

    class _Fake:
        def translate(self, text: str) -> str:
            return f"〔假译文〕{text}"

    offline_mt.reset()
    offline_mt._load = _orig_load
    # UI 渲染先检查模型目录；fake translator 不依赖磁盘模型，因此显式
    # 模拟目录存在，避免无模型的 CI 环境提前跳过整句译文层。
    offline_mt.model_dirs = lambda: ["<fake-model>"]
    offline_mt._translators["en>zh"] = _Fake()

    root = tk.Tk()
    root.withdraw()
    a = md.MiniDictApp(root)
    a.dicts = [load_csv(os.path.join(HERE, "fixtures", "assembly_mini.csv"))]
    a._metas = [{"enabled": True}]

    a.var.set("please on hold")
    a._do_search()
    check_true("后台译文任务排入（占位符出现）", "正在翻译" in a.text.get("1.0", "end"))
    check_true("异步回填完成", drain_mt(a))
    out = a.text.get("1.0", "end")
    check_true("组装注释行仍在（词组短释义）", "推迟；中断" in out)
    check_true("译文块出现在组装之下", "整句译文" in out and "〔假译文〕" in out)
    check_true("译文不覆盖注释行（两者并存）",
               out.index("〔词组〕") < out.index("整句译文") < out.index("〔假译文〕"))

    tokens = md.re.findall(r"[A-Za-z][A-Za-z'-]*", "I really feel like having")
    a._show_sentence("I really feel like having", tokens)
    drain_mt(a)
    sent = a.text.get("1.0", "end")
    check_true("句视图注释行仍在", "想要某物" in sent)
    check_true("句视图也有译文块", "〔假译文〕" in sent)

    offline_mt.reset()
    offline_mt._load = lambda direction=None: None   # 模拟去掉翻译器（同上：屏蔽真模型懒加载）
    a.text.delete("1.0", "end")
    a.var.set("please on hold")
    a._do_search()
    drain_mt(a)
    out2 = a.text.get("1.0", "end")
    check_true("去掉翻译器后译文块消失", "整句译文" not in out2)
    check_true("注释行不受影响", "推迟；中断" in out2)

    offline_mt.reset()
    offline_mt._load = _orig_load
    offline_mt._translators["en>zh"] = _Fake()

    print("== 异步行为（seq 丢弃过期结果） ==")

    class _Slow:
        def translate(self, text: str) -> str:
            time.sleep(0.15)                      # 模拟推理延迟
            return f"〔慢译文〕{text}"

    offline_mt._translators["en>zh"] = _Slow()
    a.text.delete("1.0", "end")
    a._render_mt_block("first query")             # 旧查询先入队
    a.text.delete("1.0", "end")
    a._render_mt_block("second query")            # 新查询立刻顶掉（seq+1）
    check_true("seq 丢弃过期结果（只剩新译文）", drain_mt(a))
    sent2 = a.text.get("1.0", "end")
    check_true("新查询译文已回填", "〔慢译文〕second query" in sent2)
    check_true("旧查询译文未出现", "〔慢译文〕first query" not in sent2)

    print("== 并发加载锁 ==")
    offline_mt.reset()
    offline_mt._load = _orig_load
    offline_mt.model_dirs = _orig_model_dirs
    if offline_mt.model_dirs():
        import threading as _th
        offline_mt.reset()
        results = []
        def _pl():
            offline_mt.preload("en>zh")
            results.append(offline_mt._translators.get("en>zh"))
        ts = [_th.Thread(target=_pl) for _ in range(3)]
        for t in ts: t.start()
        for t in ts: t.join()
        loaded = [r for r in results if r is not None]
        check_true("并发预加载只构造一份（锁保护）",
                   len(loaded) == 3 and len({id(r) for r in loaded}) == 1)
    offline_mt.reset()

    root.destroy()

    # 真实模型可选集成用例：仅在本地确有模型时断言，失败不算硬门
    offline_mt.reset()
    offline_mt._load = _orig_load
    if offline_mt.model_dirs():
        offline_mt.reset()
        real = offline_mt.translate("Please on hold.")
        if real:
            print(f"  [集成] 英→中真实译文：{real!r}")
        else:
            print("  [集成] 本机有模型但加载/翻译未就绪（不算失败）")
        real_zh = offline_mt.translate("请等一下。")
        if real_zh:
            print(f"  [集成] 中→英真实译文：{real_zh!r}")
            check_true("中→英译文是英文（无 CJK）",
                       not md_re_cjk(real_zh))
            check_true("两方向各自驻留（按需懒加载缓存）",
                       len(offline_mt._translators) == 2)
        else:
            print("  [集成] 中→英模型未就绪（不算失败）")
    offline_mt.reset()
finally:
    offline_mt.reset()
    for _name, _data in _snap.items():
        _p = os.path.join(ROOT, _name)
        if _data is None:
            if os.path.exists(_p):
                os.remove(_p)
        else:
            with open(_p, "wb") as _f:
                _f.write(_data)

print(f"\n结果：{_PASS} 通过, {_FAIL} 失败")
sys.exit(1 if _FAIL else 0)
