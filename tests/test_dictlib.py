# -*- coding: utf-8 -*-
"""中文反查 search_zh 排序测试：主释义命中在前，例句译文噪声沉底。

背景：Oxford 行式释义里，例句译文行以 ◆ 开头。查「没有」时，
another/do 等词只是例句翻译里含「没有」，不应排在 without/lack
这类以「没有」为主释义的词前面。
运行：python tests/test_dictlib.py
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys
import tempfile
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict import dictlib  # noqa: E402
from minidict.dictlib import SimpleDict, Entry, MdxDict, file_hash  # noqa: E402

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

print("== MDX 中文反查全量索引 + 磁盘缓存 ==")
TAIL_TEXT = "tail entry 独特尾词 命中"
N_ENTRIES = 6000
TAIL_WORD = "ztail"


def _fake_mdx(path):
    """不依赖真实 MDX：注入 _keys/_index/_read_record/_end_for/_path 的假对象。"""
    d = object.__new__(MdxDict)
    d._path = path
    d._keys = ["w%05d" % i for i in range(N_ENTRIES)] + [TAIL_WORD]
    d._index = {}
    d._start_word = {}
    for i, k in enumerate(d._keys):
        d._index[k] = [i]
        d._start_word[i] = k

    def read_record(start, end):
        return TAIL_TEXT if start == N_ENTRIES else "word %d definition" % start

    d._read_record = read_record
    d._end_for = lambda start: start + 1
    return d


@contextmanager
def _cache_dir(tmp):
    old = dictlib._zh_cache_dir
    dictlib._zh_cache_dir = lambda: os.path.join(tmp, "zhidx")
    try:
        yield
    finally:
        dictlib._zh_cache_dir = old


def _make_path(tmp):
    path = os.path.join(tmp, "fake.mdx")
    with open(path, "wb") as f:
        f.write(b"fake mdx bytes for stable sha256")
    return path


def test_full_coverage():
    with tempfile.TemporaryDirectory() as tmp:
        with _cache_dir(tmp):
            d = _fake_mdx(_make_path(tmp))
            # 尾部词条不在前 5000 的降级缓存里
            check("降级缓存不含尾部词条", [w for w, _ in d._zh_fallback()], [])
            d.warm_zh()
            check("全量索引命中尾部词条的中文",
                  [w for w, _ in d.search_zh("独特尾词")], [TAIL_WORD])


def test_cache_hit():
    with tempfile.TemporaryDirectory() as tmp:
        with _cache_dir(tmp):
            path = _make_path(tmp)
            d1 = _fake_mdx(path)
            calls1 = []
            orig1 = d1._read_record
            d1._read_record = lambda s, e: (calls1.append(s), orig1(s, e))[1]
            d1.warm_zh()
            r1 = [w for w, _ in d1.search_zh("独特尾词")]
            check("首次构建解码全部词条", len(calls1), N_ENTRIES + 1)

            d2 = _fake_mdx(path)
            calls2 = []
            orig2 = d2._read_record
            d2._read_record = lambda s, e: (calls2.append(s), orig2(s, e))[1]
            d2.warm_zh()
            r2 = [w for w, _ in d2.search_zh("独特尾词")]
            check("缓存命中不再解码", len(calls2), 0)
            check("缓存命中结果一致", r2, r1)


def test_corrupt_cache():
    with tempfile.TemporaryDirectory() as tmp:
        with _cache_dir(tmp):
            path = _make_path(tmp)
            _fake_mdx(path).warm_zh()  # 先生成缓存
            cache_file = os.path.join(tmp, "zhidx", file_hash(path)[:16] + ".json")
            with open(cache_file, "w", encoding="utf-8") as f:
                f.write("{ not valid json ")
            d = _fake_mdx(path)
            try:
                d.warm_zh()
                ok = True
            except Exception:
                ok = False
            check("损坏缓存不抛异常", ok, True)
            check("损坏缓存仍可查询",
                  [w for w, _ in d.search_zh("独特尾词")], [TAIL_WORD])


test_full_coverage()
test_cache_hit()
test_corrupt_cache()

print("== MDX resource：CSS 磁盘回退 ==")
# 词条 HTML 的 <link href="O8C.css"> 名字与 MDD 内样式表（OCD.css）常不一致，
# 只查 MDD 会让整套词典 CSS 落空、版式塌成一段（实测 O8C 踩坑）
rd = object.__new__(MdxDict)
rd._mdd = None
rd.css = "body{color:#333}"
check("css 请求回退磁盘挂载样式", rd.resource("O8C.css"), b"body{color:#333}")
check("css 回退路径前缀/大小写不敏感", rd.resource("/O8C.CSS"), b"body{color:#333}")
check("非 css 请求未命中返回 None", rd.resource("thumb/apple.jpg"), None)
check("空 key 返回 None", rd.resource(""), None)


class _MddHit:
    def resource(self, key):
        return b"MDD" if key.lower().endswith(".css") else None


class _MddMiss:
    def resource(self, key):
        return None


rd2 = object.__new__(MdxDict)
rd2._mdd = _MddHit()
rd2.css = "disk"
check("MDD 命中优先于磁盘 css", rd2.resource("OCD.css"), b"MDD")
rd3 = object.__new__(MdxDict)
rd3._mdd = _MddMiss()
rd3.css = "disk"
check("MDD 未命中回退磁盘 css", rd3.resource("O8C.css"), b"disk")

print("== MDX 前后台并发读取（句柄锁回归） ==")
# _read_record 共享 self._fh 做 seek+read；后台预热/预加载线程与前台查词
# 并发时，无锁会交错改变读位置导致释义错位。真实 O8C 存在时用两个线程
# 连续查询比对单线程基准；不存在则跳过（CI 零依赖环境）。
import time as _time
import threading as _threading

_o8c = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "dicts", "Oxford_mdict", "O8C.mdx")
if os.path.exists(_o8c):
    dreal = MdxDict(_o8c)
    PROBE = ["apple", "take", "time", "good", "credential"]
    ref = {w: [e.definition for e in dreal.lookup(w)] for w in PROBE}
    check_true("基准：探针词均有释义", all(ref.values()))

    stop = False
    drift = []

    def _hammer():
        while not stop:
            for w in PROBE:
                got = [e.definition for e in dreal.lookup(w)]
                if got != ref[w]:
                    drift.append(w)

    threads = [_threading.Thread(target=_hammer, daemon=True) for _ in range(2)]
    for t in threads:
        t.start()
    for _ in range(200):
        for w in PROBE:
            got = [e.definition for e in dreal.lookup(w)]
            if got != ref[w]:
                drift.append(w)
    stop = True
    for t in threads:
        t.join(timeout=5)
    check("并发查询释义无漂移", drift[:3], [])
    dreal.close()
else:
    print("  跳过：真实 O8C 词典不在 tests 环境")

print(f"\n结果：{PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
