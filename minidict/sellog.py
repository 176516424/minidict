# -*- coding: utf-8 -*-
"""sellog.py — 划词查词日志模式（排障用，仿 sniplog）

恒开、零开销设计：只在划词链路上写少量文本行，任何写入失败都静默吞掉，
绝不影响划词本身。产物（仓库根，已被 .gitignore 排除）：
    logs/select/select-YYYYMMDD.log   按天滚动的文本日志，只保留最近 7 天

一次「划词」记为一次 run（run id = 启动时刻 HHMMSS-进程号尾号），覆盖：
入口（原剪贴板预览与序列号）、修饰键等待时长、Ctrl+C 投递结果与前台
窗口标题（发给谁了）、轮询结局（取到 / 超时，含序列号变化）。
"""
from __future__ import annotations

import datetime
import os
import time

from minidict import ROOT

_DIR = os.path.join(ROOT, "logs", "select")
_KEEP_DAYS = 7            # 文本日志只保留最近 N 天（含今天），按文件名日期判断

_current: str | None = None   # 当前 run id（None 表示不在 run 中 / 日志不可用）
_day: str | None = None       # 当前日志文件对应的日期（跨天滚动）
_enabled = True               # 详细日志开关（含剪贴板预览等本地敏感内容）；UI 可关


def set_enabled(on: bool) -> None:
    """开关详细日志：关闭时 begin() 直接不开启 run（log/end/save 全部自动静默）。"""
    global _enabled, _current
    _enabled = bool(on)
    if not _enabled:
        _current = None               # 正在进行的 run 立即停止记录


def is_enabled() -> bool:
    return _enabled


def clear_files() -> int:
    """删除全部划词日志文件（含文本预览等本地敏感内容）；返回删除数，失败静默。"""
    n = 0
    try:
        for name in os.listdir(_DIR):
            if not name.endswith(".log"):
                continue
            try:
                os.unlink(os.path.join(_DIR, name))
                n += 1
            except Exception:
                pass
    except Exception:
        pass
    return n


def current() -> str | None:
    """当前 run id；不在划词流程中时为 None。"""
    return _current


def begin() -> str | None:
    """开启一次 run。返回 run id（日志不可用或已关闭时返回 None，不影响主流程）。"""
    global _current, _day
    if not _enabled:
        return None
    try:
        os.makedirs(_DIR, exist_ok=True)
        _prune_logs()
        run = time.strftime("%H%M%S") + f"-{os.getpid() % 10000:04d}"
        if _current:    # 上一个 run 没走到任何 end（异常打断），标记覆盖
            _write(f"===== run {_current} superseded by {run} =====")
        _current = run
        _day = time.strftime("%Y-%m-%d")
        _write(f"===== run {run} start =====")
        return run
    except Exception:
        _current = None
        return None


def end(note: str = ""):
    """结束当前 run。"""
    global _current
    if not _current:
        return
    _write(f"===== run {_current} end {'(' + note + ')' if note else ''} =====")
    _current = None


def log(event: str, **fields):
    """写一行事件日志：`HH:MM:SS.mmm event k=v k=v`。"""
    if not _current:
        return
    now = time.time()
    ts = time.strftime("%H:%M:%S") + f".{int(now % 1 * 1000):03d}"
    kv = " ".join(f"{k}={v}" for k, v in fields.items())
    _write(f"{ts} {event}{(' ' + kv) if kv else ''}")


def _prune_logs():
    """按文件名日期删除超过 _KEEP_DAYS 天的 select-*.log；失败静默。"""
    try:
        today = datetime.date.today()
        cutoff = today - datetime.timedelta(days=_KEEP_DAYS - 1)
        for name in os.listdir(_DIR):
            if not (name.startswith("select-") and name.endswith(".log")):
                continue
            stamp = name[7:-4]
            if len(stamp) != 8 or not stamp.isdigit():
                continue
            try:
                day = datetime.datetime.strptime(stamp, "%Y%m%d").date()
            except ValueError:
                continue
            if day < cutoff:
                os.unlink(os.path.join(_DIR, name))
    except Exception:
        pass


def _write(line: str):
    """追加一行到当天日志；跨天自动滚动到新文件。写入失败静默。"""
    global _day
    try:
        today = time.strftime("%Y-%m-%d")
        if _day != today:
            _day = today
        path = os.path.join(_DIR, f"select-{today.replace('-', '')}.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line.rstrip("\n") + "\n")
    except Exception:
        pass
