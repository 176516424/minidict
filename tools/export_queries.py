#!/usr/bin/env python3
"""导出 MiniDict 查询行为日志（queries.db）供 AI 分析。

用法（在仓库根目录）：
  python tools/export_queries.py                       # 打印统计摘要
  python tools/export_queries.py --out q.jsonl         # 导出全部为 JSONL（喂 LLM 首选）
  python tools/export_queries.py --out q.csv --fmt csv # 导出 CSV
  python tools/export_queries.py --last 200 --out recent.jsonl
  python tools/export_queries.py --since 2026-12-03T00:00:00 --out today.jsonl
  python tools/export_queries.py --stats-out summary.json  # 统计另存 JSON

字段说明见 README「查询数据分析」章节。默认库路径为 ROOT/queries.db，
可用 --db 覆盖（例如分析某次导出的库副本）。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minidict.querylog import QueryLog  # noqa: E402


def _write_file(log: QueryLog, rows: list[dict], path: str, fmt: str) -> int:
    """把给定的行列表写成 JSONL/CSV（复用 QueryLog 的字段顺序）。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if fmt == "csv":
        import csv
        fields = ["id", "ts", "query", "kind", "source", "hit", "n_results",
                  "elapsed_ms", "session", "dicts"]
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for d in rows:
                item = dict(d)
                item["dicts"] = json.dumps(d["dicts"], ensure_ascii=False)
                w.writerow(item)
    else:
        with open(path, "w", encoding="utf-8") as f:
            for d in rows:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Export MiniDict query log for AI analysis")
    ap.add_argument("--db", default=os.path.join(ROOT, "queries.db"),
                    help="SQLite db path (default: ROOT/queries.db)")
    ap.add_argument("--out", help="output file; omit to only print stats")
    ap.add_argument("--fmt", choices=("jsonl", "csv"), default="jsonl")
    ap.add_argument("--last", type=int, help="only last N records (by id)")
    ap.add_argument("--since", help="ISO8601 lower bound on ts, e.g. 2026-12-03T00:00:00")
    ap.add_argument("--stats-out", help="also write stats JSON to this path")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print(f"数据库不存在：{args.db}")
        print("先用 MiniDict 查询几次词，日志会在启动时自动创建。")
        return 1

    log = QueryLog(args.db)
    stats = log.stats()

    print("== 查询日志统计 ==")
    print(f"总记录：{stats['total']}  命中率：{stats['hit_rate']:.0%}  "
          f"平均耗时：{stats['avg_elapsed_ms']}ms")
    if stats["by_kind"]:
        print("查询形态：" + "  ".join(f"{k}={v}" for k, v in stats["by_kind"].items()))
    if stats["by_source"]:
        print("触发来源：" + "  ".join(f"{k}={v}" for k, v in stats["by_source"].items()))
    if stats["top_queries"]:
        print("最常查：" + "  ".join(
            f"{x['query']}×{x['count']}" for x in stats["top_queries"][:5]))

    if args.out:
        # --last 取最新的 N 条：导出方法内部是 ORDER BY id ASC LIMIT n（取最早），
        # 所以这里不能把 n 当 limit 传，否则导出的是最早 N 条。改用 recent() 取尾部
        # 再自行写出，保证时间正序、语义与 --last 一致。
        if args.last is not None:
            rows = list(reversed(log.recent(args.last)))
            if args.since:
                rows = [r for r in rows if r["ts"] >= args.since]
            count = _write_file(log, rows, args.out, args.fmt)
        else:
            if args.fmt == "csv":
                count = log.export_csv(args.out, since=args.since)
            else:
                count = log.export_jsonl(args.out, since=args.since)
        print(f"已导出 {count} 条 -> {args.out}（{args.fmt}）")

    if args.stats_out:
        with open(args.stats_out, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
        print(f"统计已写入 -> {args.stats_out}")

    log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
