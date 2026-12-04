"""
test_querylog.py — 查询行为日志（SQLite）测试

覆盖：写入/读取、字段完整、统计、导出 JSONL/CSV、行数上限裁剪、
线程并发写、损坏文件降级、单例。脚本式（自带 PASS/FAIL，逐个直接跑）。
"""

from _test_bootstrap import configure_console
configure_console()
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from minidict import querylog as ql  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += not ok
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


def tmpdb(name="q.db"):
    return os.path.join(tempfile.mkdtemp(prefix="minidict-qlog-"), name)


def make_log(max_rows=100000):
    p = tmpdb()
    return ql.QueryLog(p, max_rows), p


# ---------- 1. 写入与读取 ----------

log, path = make_log()
check("初始为空", log.count(), 0)

ok = log.record("study", kind="word", source="entry", hit=True,
                n_results=2, dicts=["O8C", "builtin"], elapsed_ms=12)
check("写入成功", ok, True)
check("行数=1", log.count(), 1)

r = log.recent(1)[0]
check("query 字段", r["query"], "study")
check("kind 字段", r["kind"], "word")
check("source 字段", r["source"], "entry")
check("hit 字段", r["hit"], True)
check("n_results 字段", r["n_results"], 2)
check("dicts 字段", r["dicts"], ["O8C", "builtin"])
check("elapsed_ms 字段", r["elapsed_ms"], 12)
check("session 非空", bool(r["session"]), True)
check("ts 为 ISO8601", r["ts"][:4].isdigit() and "T" in r["ts"], True)

# 空 query 不写
check("空 query 被拒", log.record("   ", hit=False), False)
check("行数仍为 1", log.count(), 1)

# recent 顺序：新→旧
log.record("资源", kind="zh", source="snip", hit=False, elapsed_ms=30)
log.record("please on hold", kind="sentence", source="snip", hit=True, n_results=5)
check("recent 顺序", [d["query"] for d in log.recent(3)],
      ["please on hold", "资源", "study"])

# ---------- 2. 统计 ----------

st = log.stats()
check("total", st["total"], 3)
check("hit_rate", st["hit_rate"], round(2 / 3, 4))
check("by_kind", st["by_kind"], {"word": 1, "zh": 1, "sentence": 1})
check("by_source", st["by_source"], {"entry": 1, "snip": 2})
check("avg_elapsed_ms", st["avg_elapsed_ms"], round((12 + 30 + 0) / 3, 1))
check("top_queries 首位", st["top_queries"][0]["query"] in ("study", "资源", "please on hold"), True)
log.close()

# ---------- 3. 导出 ----------

log, path = make_log()
log.record("apple", kind="word", hit=True, n_results=1, dicts=["O8C"], elapsed_ms=5)
log.record("苹果", kind="zh", hit=False, elapsed_ms=8)
out_dir = tempfile.mkdtemp(prefix="minidict-qlog-out-")
jpath = os.path.join(out_dir, "q.jsonl")
cpath = os.path.join(out_dir, "q.csv")

check("JSONL 行数", log.export_jsonl(jpath), 2)
lines = open(jpath, encoding="utf-8").read().strip().splitlines()
check("JSONL 每行可解析", len([json.loads(x) for x in lines]), 2)
check("JSONL query 顺序", [json.loads(x)["query"] for x in lines], ["apple", "苹果"])

check("CSV 行数", log.export_csv(cpath), 2)
import csv as _csv
with open(cpath, encoding="utf-8", newline="") as f:
    rows = list(_csv.DictReader(f))
check("CSV 表头", "query" in rows[0] and "dicts" in rows[0], True)
check("CSV dicts 为 JSON 串", json.loads(rows[0]["dicts"]), ["O8C"])

check("limit 生效", len(log.to_jsonl_text(limit=1).strip().splitlines()), 1)
log.close()

# ---------- 4. 行数上限裁剪 ----------

log, path = make_log(max_rows=5)
for i in range(12):
    log.record(f"w{i}", hit=True)
check("裁剪后行数", log.count(), 5)
check("保留最新的", [d["query"] for d in log.recent(5)][0], "w11")
check("裁剪掉最旧的", "w0" in [d["query"] for d in log.recent(5)], False)
log.close()

# ---------- 5. 并发写（后台线程） ----------

log, path = make_log()
errors = []


def worker(prefix):
    try:
        for i in range(25):
            log.record(f"{prefix}-{i}", hit=True, elapsed_ms=i)
    except Exception as e:
        errors.append(repr(e))


ts = [threading.Thread(target=worker, args=(f"t{n}",)) for n in range(4)]
for t in ts:
    t.start()
for t in ts:
    t.join()
check("并发写无异常", errors, [])
check("并发写总行数", log.count(), 100)
log.close()

# ---------- 6. 损坏文件降级 ----------

bad = tmpdb("bad.db")
with open(bad, "wb") as f:
    f.write(b"not a sqlite database at all")
log2 = ql.QueryLog(bad)
check("损坏库不抛异常、计数 0", log2.count(), 0)
check("损坏库写入静默失败", log2.record("x"), False)
log2.close()

# ---------- 7. clear 与单例 ----------

log, path = make_log()
log.record("a", hit=True)
check("clear 成功", log.clear(), True)
check("clear 后为空", log.count(), 0)
log.close()

ql.reset()
inst1 = ql.get_log(tmpdb("single.db"))
inst2 = ql.get_log()
check("单例同一对象", inst1 is inst2, True)
ql.reset()

# ---------- 8. CSV 公式注入转义 ----------

def check_true(name, cond):
    check(name, bool(cond), True)


log, path = make_log()
for q in ("=HYPERLINK(\"http://x\",\"y\")", "+cmd|'/c calc'!A0", "-2+1", "@SUM(A1:A2)",
          "正常词", "-apple"):
    log.record(q, hit=True)
out_dir2 = tempfile.mkdtemp(prefix="minidict-qlog-out-")
cpath2 = os.path.join(out_dir2, "q.csv")
check("公式样本导出行数", log.export_csv(cpath2), 6)
with open(cpath2, encoding="utf-8", newline="") as f:
    rows2 = list(_csv.DictReader(f))
qs = [r["query"] for r in rows2]
check_true("= 开头加转义前缀", qs[0].startswith("'=HYPERLINK"))
check_true("+ 开头加转义前缀", qs[1].startswith("'+cmd"))
check_true("- 开头加转义前缀", qs[2].startswith("'-2+1"))
check_true("@ 开头加转义前缀", qs[3].startswith("'@SUM"))
check_true("普通查询不转义", qs[4] == "正常词")
check_true("普通短横开头单词不误伤…还是转义（安全优先）", qs[5].startswith("'-apple"))
# record() 入口会 strip，制表符/回车开头到不了库；单元函数层面兜底验证
check_true("制表符开头加转义前缀", ql._csv_safe_text("\tTAB()").startswith("'\t"))
check_true("回车开头加转义前缀", ql._csv_safe_text("\rCR()").startswith("'"))
check("安全文本原样", ql._csv_safe_text("apple"), "apple")
# JSONL 导出保持原样（给 LLM/程序消费，不引入前缀噪声）
jpath2 = os.path.join(out_dir2, "q.jsonl")
log.export_jsonl(jpath2)
jl = [json.loads(x)["query"] for x in open(jpath2, encoding="utf-8").read().strip().splitlines()]
check("JSONL query 原样不转义", jl[0], '=HYPERLINK("http://x","y")')
log.close()

print(f"\n结果：{PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
