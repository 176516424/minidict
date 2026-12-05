# -*- coding: utf-8 -*-
"""单词卡片练习记录测试（仅标准库，无 Tk 窗口）。"""

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict.practice import PracticeBook  # noqa: E402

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


def check_true(name, condition):
    check(name, bool(condition), True)


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "practice.json")
    book = PracticeBook(path)
    check("新记录文件不提前创建", os.path.exists(path), False)

    first = book.review("apple", "known", NOW)
    check("首次熟悉记录次数", first["review_count"], 1)
    check("首次熟悉度", first["familiarity"], "known")
    check("首次认识两天后复习", first["due_at"],
          (NOW + timedelta(days=2)).isoformat(timespec="seconds"))
    check("逐次事件有记录", len(book.events()), 1)

    later = book.review("Apple", "known", NOW + timedelta(days=2))
    check("忽略大小写累计次数", later["review_count"], 2)
    check("连续认识间隔加倍", later["interval_days"], 4.0)
    check("按大小写查询同一词", book.get("APPLE")["review_count"], 2)

    book.review("banana", "unsure", NOW)
    book.review("cherry", "unknown", NOW)
    check("模糊词隔天复习", book.get("banana")["due_at"],
          (NOW + timedelta(days=1)).isoformat(timespec="seconds"))
    check("不认识词十分钟后复习", book.get("cherry")["due_at"],
          (NOW + timedelta(minutes=10)).isoformat(timespec="seconds"))

    check("到期模式含未练和已到期词",
          book.select_words(["apple", "banana", "cherry", "date"], "due", 10, NOW),
          ["date"])
    check("不熟模式含未练/模糊/不认识词",
          set(book.select_words(["apple", "banana", "cherry", "date"], "weak", 10, NOW)),
          {"banana", "cherry", "date"})
    check("随机模式最多按数量限制",
          len(book.select_words(["a", "b", "c"], "random", 2, NOW)), 2)
    check("统计收藏词总数", book.counts(["apple", "banana", "cherry", "date"], NOW)["total"], 4)
    check("统计到期数", book.counts(["apple", "banana", "cherry", "date"], NOW)["due"], 1)

    reopened = PracticeBook(path)
    check("重启后摘要保留", reopened.get("apple")["review_count"], 2)
    check("重启后逐次记录保留", len(reopened.events("apple")), 2)
    export = os.path.join(tmp, "backup.json")
    reopened.export_to(export)
    check_true("导出 JSON 备份", os.path.isfile(export))
    check("导出包含所有评分事件", len(PracticeBook(export).events()), 4)

with tempfile.TemporaryDirectory() as tmp:
    broken = os.path.join(tmp, "practice.json")
    with open(broken, "w", encoding="utf-8") as f:
        f.write("{ broken json")
    safe = PracticeBook(broken)
    check("损坏文件以空状态启动", safe.get("apple"), None)
    check("损坏原件被保留隔离", os.path.exists(broken), False)
    check_true("存在损坏文件备份", any(name.startswith("practice.json.corrupt-")
                                            for name in os.listdir(tmp)))

print(f"\n总计：{PASS} 项通过，{FAIL} 项失败")
sys.exit(1 if FAIL else 0)
