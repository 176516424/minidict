"""sniplog.py — 截图取词日志模式（排障用）

恒开、零开销设计：只在截图取词链路上写少量文本行 + 保存每次识别的
选区裁剪图（crops/），任何写入失败都静默吞掉，绝不影响 OCR 本身。

产物位置（仓库根，已被 .gitignore 排除）：
    logs/snip/snip-YYYYMMDD.log   按天滚动的文本日志
    logs/snip/crops/<run>.png     每次识别送入 OCR 的选区图（保留最近 20 张）

一次「截图取词」记为一次 run（run id = 启动时刻 HHMMSS-进程号尾号），
覆盖：入口、运行库状态、全屏快照、选区坐标与缩放、OCR 逐行结果与
置信度、分词与查询模式决策、异常堆栈。
"""
from __future__ import annotations

import datetime
import os
import time
import traceback

from minidict import ROOT

_DIR = os.path.join(ROOT, "logs", "snip")
_CROPS = os.path.join(_DIR, "crops")
_KEEP_CROPS = 20          # crops 目录只保留最近 N 张裁剪图
_KEEP_DAYS = 7            # 文本日志只保留最近 N 天（含今天），按文件名日期判断

_current: str | None = None   # 当前 run id（None 表示不在 run 中 / 日志不可用）
_day: str | None = None       # 当前日志文件对应的日期（跨天滚动）
_enabled = True               # 详细日志开关（含 OCR 文本与选区图等本地敏感内容）；UI 可关


def set_enabled(on: bool) -> None:
    """开关详细日志：关闭时 begin() 直接不开启 run（log/end/save_crop 全部自动静默）。"""
    global _enabled, _current
    _enabled = bool(on)
    if not _enabled:
        _current = None               # 正在进行的 run 立即停止记录


def is_enabled() -> bool:
    return _enabled


def clear_files() -> int:
    """删除全部截图日志（文本日志 + crops 选区图——含 OCR 文本与屏幕截图
    等本地敏感内容）；返回删除数，失败静默。"""
    n = 0
    try:
        for name in os.listdir(_DIR):
            if name.endswith(".log"):
                try:
                    os.unlink(os.path.join(_DIR, name))
                    n += 1
                except Exception:
                    pass
    except Exception:
        pass
    try:
        for name in os.listdir(_CROPS):
            if name.endswith(".png"):
                try:
                    os.unlink(os.path.join(_CROPS, name))
                    n += 1
                except Exception:
                    pass
    except Exception:
        pass
    return n


def current() -> str | None:
    """当前 run id；不在截图流程中时为 None（ocr.py 据此跳过逐行日志）。"""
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
        if _current:    # 上一个 run 没走到任何 end（如遮罩被 F4 重新触发顶掉）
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


def error(event: str, exc: BaseException, **fields):
    """异常事件：额外带一行精简堆栈（限 3 层）。"""
    tb = "".join(traceback.format_exception(exc)[-3:]).replace("\n", " | ")
    log(event, err=repr(exc), tb=tb, **fields)


def dump(text: str):
    """原样写入多行文本（如完整堆栈），不依赖当前 run。"""
    if not text:
        return
    for line in text.rstrip("\n").splitlines():
        _write(line)


def save_crop(img) -> str | None:
    """把送入 OCR 的选区图存为 crops/<run>.png（覆盖同名，便于逐 run 对照）。"""
    if not _current or img is None or not hasattr(img, "save"):
        return None
    try:
        os.makedirs(_CROPS, exist_ok=True)
        path = os.path.join(_CROPS, f"{_current}.png")
        img.save(path)
        _prune_crops()
        return path
    except Exception:
        return None


def _prune_logs():
    """按文件名日期删除超过 _KEEP_DAYS 天的 snip-*.log；失败静默。

    只做一次 os.listdir、不递归；文件名格式不合法或非日志文件一律不动。
    """
    try:
        today = datetime.date.today()
        cutoff = today - datetime.timedelta(days=_KEEP_DAYS - 1)
        for name in os.listdir(_DIR):
            if not (name.startswith("snip-") and name.endswith(".log")):
                continue
            stamp = name[5:-4]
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


def _prune_crops():
    """crops 目录超过 _KEEP_CROPS 张时按 mtime 删最旧的。"""
    try:
        files = [os.path.join(_CROPS, f) for f in os.listdir(_CROPS)
                 if f.endswith(".png")]
        if len(files) <= _KEEP_CROPS:
            return
        files.sort(key=os.path.getmtime)
        for path in files[:len(files) - _KEEP_CROPS]:
            os.unlink(path)
    except Exception:
        pass


def _write(line: str):
    """追加一行到当天日志；跨天自动滚动到新文件。写入失败静默。"""
    global _day
    try:
        today = time.strftime("%Y-%m-%d")
        if _day != today:
            _day = today
        path = os.path.join(_DIR, f"snip-{today.replace('-', '')}.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line.rstrip("\n") + "\n")
    except Exception:
        pass
