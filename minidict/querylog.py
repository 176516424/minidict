"""
querylog.py — 查询行为日志（SQLite，零第三方依赖）。

只做一件事：把每次查词的结构化信息落进本地 SQLite，供后续导出给 AI 分析。

设计纪律（与 dictlib 的 History 一致）：
- 写入失败一律静默，绝不影响查词主流程（日志是旁路，不是依赖）。
- 单连接 + threading.RLock：OCR/MT 等后台线程也可能触发查询，SQLite 连接不可跨线程裸用。
- WAL 模式：读写并发时 UI 不被写阻塞；同步级别 NORMAL 兼顾速度与断电安全。
- 行数上限：超过 max_rows 时删最旧的，避免日志无限增长。

表结构（queries）：
  id          自增主键
  ts          ISO8601 时间戳（本地时间，含毫秒）
  query       查询原文
  kind        查询形态：word / zh / multi / sentence / miss
  source      触发来源：entry / snip / suggest / click / hotkey
  hit         是否命中词库：0/1
  n_results   命中词条数
  dicts       命中的词库名，JSON 数组字符串
  elapsed_ms  查询耗时（毫秒）
  session     启动会话标识（同一次运行内相同，便于分组分析）
"""
from __future__ import annotations

import contextlib
import csv
import datetime
import io
import json
import os
import re
import sqlite3
import threading
import time

# 会话标识：进程启动时间 + pid，同一次运行内所有记录共享
SESSION = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{os.getpid() % 10000:04d}"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    query      TEXT NOT NULL,
    kind       TEXT NOT NULL,
    source     TEXT NOT NULL,
    hit        INTEGER NOT NULL DEFAULT 0,
    n_results  INTEGER NOT NULL DEFAULT 0,
    dicts      TEXT NOT NULL DEFAULT '[]',
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    session    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_queries_ts ON queries(ts);
CREATE INDEX IF NOT EXISTS idx_queries_kind ON queries(kind);
CREATE INDEX IF NOT EXISTS idx_queries_source ON queries(source);
"""

# CSV 公式注入危险前缀（OWASP CSV Injection）：= 公式 / +/- 数值符号 / @ 宏 /
# 制表符与回车（部分表格软件据此把后续内容当公式）
_CSV_FORMULA_LEAD = re.compile(r"^[=+\-@\t\r]")


def _csv_safe_text(v: str) -> str:
    """电子表格公式前缀转义：危险开头前置单引号，强制按文本解释。"""
    return "'" + v if _CSV_FORMULA_LEAD.match(v) else v


class QueryLog:
    """查词行为日志：SQLite 持久化，线程安全，写失败静默。"""

    def __init__(self, path: str, max_rows: int = 100000):
        self.path = path
        self.max_rows = max_rows
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._broken = False          # 连接不可用时不再反复重试
        self._open()

    # ---------- 连接管理 ----------

    def _open(self) -> None:
        try:
            parent = os.path.dirname(os.path.abspath(self.path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5.0)
            with self._lock:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=NORMAL")
                self._conn.executescript(_SCHEMA)
                self._conn.commit()
        except Exception:
            self._disable()

    def _disable(self) -> None:
        """任何 SQLite 异常都降级为不可用，保持静默。"""
        self._broken = True
        with contextlib.suppress(Exception):
            if self._conn is not None:
                self._conn.close()
        self._conn = None

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                with contextlib.suppress(Exception):
                    self._conn.commit()
                with contextlib.suppress(Exception):
                    self._conn.close()
            self._conn = None

    def __del__(self):
        with contextlib.suppress(Exception):
            self.close()

    # ---------- 写入 ----------

    def record(self, query: str, kind: str = "word", source: str = "entry",
               hit: bool = False, n_results: int = 0, dicts: list[str] | None = None,
               elapsed_ms: int = 0, session: str | None = None) -> bool:
        """追加一条查询记录；成功 True，失败静默 False。"""
        q = str(query).strip() if query is not None else ""
        if self._broken or self._conn is None or not q:
            return False
        ts = datetime.datetime.now().isoformat(timespec="milliseconds")
        dicts_json = json.dumps(dicts or [], ensure_ascii=False)
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO queries (ts, query, kind, source, hit, n_results, "
                    "dicts, elapsed_ms, session) VALUES (?,?,?,?,?,?,?,?,?)",
                    (ts, q, str(kind), str(source), int(bool(hit)),
                     int(n_results), dicts_json, int(elapsed_ms),
                     session or SESSION))
                self._conn.commit()
                self._prune_locked()
            return True
        except Exception:
            self._disable()
            return False

    def _prune_locked(self) -> None:
        """超出行数上限时删除最旧的记录（调用方须持有 _lock）。"""
        if self.max_rows <= 0 or self._conn is None:
            return
        row = self._conn.execute(
            "SELECT COUNT(*) FROM queries").fetchone()
        total = int(row[0]) if row else 0
        if total > self.max_rows:
            self._conn.execute(
                "DELETE FROM queries WHERE id IN ("
                "SELECT id FROM queries ORDER BY id LIMIT ?)",
                (total - self.max_rows,))
            self._conn.commit()

    # ---------- 读取 ----------

    def recent(self, n: int = 100) -> list[dict]:
        """最近 n 条（新→旧），每行转成 dict。"""
        if self._broken or self._conn is None:
            return []
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT id, ts, query, kind, source, hit, n_results, dicts, "
                    "elapsed_ms, session FROM queries ORDER BY id DESC LIMIT ?",
                    (max(0, int(n)),)).fetchall()
            return [self._row_to_dict(r) for r in rows]
        except Exception:
            return []

    @staticmethod
    def _row_to_dict(row) -> dict:
        d = {
            "id": row[0], "ts": row[1], "query": row[2], "kind": row[3],
            "source": row[4], "hit": bool(row[5]), "n_results": row[6],
            "elapsed_ms": row[8], "session": row[9],
        }
        try:
            d["dicts"] = json.loads(row[7])
        except Exception:
            d["dicts"] = []
        return d

    def count(self) -> int:
        if self._broken or self._conn is None:
            return 0
        try:
            with self._lock:
                row = self._conn.execute("SELECT COUNT(*) FROM queries").fetchone()
            return int(row[0]) if row else 0
        except Exception:
            return 0

    def stats(self) -> dict:
        """汇总统计：总量、命中率、查询形态/来源分布、平均耗时、最常查的词。"""
        out = {
            "total": 0, "hit_rate": 0.0, "avg_elapsed_ms": 0.0,
            "by_kind": {}, "by_source": {}, "top_queries": [],
        }
        if self._broken or self._conn is None:
            return out
        try:
            with self._lock:
                total = int(self._conn.execute(
                    "SELECT COUNT(*) FROM queries").fetchone()[0])
                if not total:
                    return out
                hits = int(self._conn.execute(
                    "SELECT COUNT(*) FROM queries WHERE hit=1").fetchone()[0])
                avg = self._conn.execute(
                    "SELECT AVG(elapsed_ms) FROM queries").fetchone()[0]
                kinds = self._conn.execute(
                    "SELECT kind, COUNT(*) FROM queries GROUP BY kind ORDER BY COUNT(*) DESC").fetchall()
                sources = self._conn.execute(
                    "SELECT source, COUNT(*) FROM queries GROUP BY source ORDER BY COUNT(*) DESC").fetchall()
                tops = self._conn.execute(
                    "SELECT query, COUNT(*) c FROM queries GROUP BY query "
                    "ORDER BY c DESC LIMIT 10").fetchall()
            out.update({
                "total": total,
                "hit_rate": round(hits / total, 4),
                "avg_elapsed_ms": round(float(avg or 0), 1),
                "by_kind": {k: int(v) for k, v in kinds},
                "by_source": {s: int(v) for s, v in sources},
                "top_queries": [{"query": q, "count": int(c)} for q, c in tops],
            })
            return out
        except Exception:
            return out

    def clear(self) -> bool:
        if self._broken or self._conn is None:
            return False
        try:
            with self._lock:
                self._conn.execute("DELETE FROM queries")
                self._conn.commit()
            return True
        except Exception:
            return False

    # ---------- 导出（给 AI 喂数据） ----------

    def export_jsonl(self, path: str, limit: int | None = None,
                     since: str | None = None) -> int:
        """导出 JSONL（每行一条 JSON，最易喂给 LLM）；返回导出行数。"""
        rows = self._select(limit, since)
        try:
            parent = os.path.dirname(os.path.abspath(path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                for d in rows:
                    f.write(json.dumps(d, ensure_ascii=False) + "\n")
            return len(rows)
        except Exception:
            return 0

    def export_csv(self, path: str, limit: int | None = None,
                   since: str | None = None) -> int:
        """导出 CSV；返回导出行数（不含表头）。

        公式注入防护：查询内容是用户可控文本，以 = + - @ 制表符 回车 开头的
        单元格会被 Excel/WPS 当公式执行（CSV Injection，OWASP）。导出时给
        这类单元格前置单引号强制按文本解释——导出文件是给人/表格软件看的，
        前缀可接受；JSONL 导出保持原样不转义。
        """
        rows = self._select(limit, since)
        fields = ["id", "ts", "query", "kind", "source", "hit", "n_results",
                  "elapsed_ms", "session", "dicts"]
        try:
            parent = os.path.dirname(os.path.abspath(path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                for d in rows:
                    item = dict(d)
                    item["query"] = _csv_safe_text(str(d["query"]))
                    item["dicts"] = json.dumps(d["dicts"], ensure_ascii=False)
                    w.writerow(item)
            return len(rows)
        except Exception:
            return 0

    def to_jsonl_text(self, limit: int | None = None,
                      since: str | None = None) -> str:
        """返回 JSONL 文本（不落盘），便于直接塞进 prompt 或剪贴板。"""
        buf = io.StringIO()
        for d in self._select(limit, since):
            buf.write(json.dumps(d, ensure_ascii=False) + "\n")
        return buf.getvalue()

    def _select(self, limit: int | None, since: str | None) -> list[dict]:
        if self._broken or self._conn is None:
            return []
        sql = ("SELECT id, ts, query, kind, source, hit, n_results, dicts, "
               "elapsed_ms, session FROM queries")
        clauses, args = [], []
        if since:
            clauses.append("ts >= ?")
            args.append(since)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        order = " ORDER BY id ASC"
        lim = ""
        if limit is not None:
            lim = " LIMIT ?"
            args.append(max(0, int(limit)))
        try:
            with self._lock:
                rows = self._conn.execute(sql + where + order + lim, args).fetchall()
            return [self._row_to_dict(r) for r in rows]
        except Exception:
            return []


# ---------- 模块级单例（app 与各 mixin 共用） ----------

_instance: QueryLog | None = None


def get_log(path: str | None = None, max_rows: int = 100000) -> QueryLog:
    """获取进程内单例；首次调用时传入 db 路径创建。"""
    global _instance
    if _instance is None:
        from minidict import ROOT
        _instance = QueryLog(path or os.path.join(ROOT, "queries.db"), max_rows)
    return _instance


def reset() -> None:
    """供测试用：关闭并清空单例引用。"""
    global _instance
    if _instance is not None:
        _instance.close()
    _instance = None
