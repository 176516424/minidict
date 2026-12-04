"""可选第三方库加载器：优先 pip 环境，否则从 vendor/wheels 解压到运行缓存。

可选加速库与富文本渲染依赖均按需加载：
- 已 pip 安装：直接 import；
- 未安装：选兼容当前解释器的 wheel，解压到用户缓存的 pyXY 目录并挂 sys.path[0]；
- 任何一步失败：静默返回 False，调用方按零依赖路径继续。

思路复用 ocr.py 的 wheel 标签匹配 / 选包 / 缓存机制，但不改动 ocr.py。
解压目标一律放用户缓存（不写 vendor/）；路径统一由 minidict.ROOT 派生。
"""
from __future__ import annotations

import glob
import importlib
import os
import sys
import zipfile

from minidict import ROOT

_WHEELS_DIR = os.path.join(ROOT, "vendor", "wheels")
_STATE: dict[str, bool] = {}   # dist -> 上次判定；True 也做廉价 import 校验以自纠过期缓存


def _platform_cache_dir() -> str:
    """解压根目录：用户缓存，避免只读/受管的 vendor 目录写入失败。"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "MiniDict", "optional_runtime")
    return os.path.join(os.path.expanduser("~"), ".cache", "minidict", "optional_runtime")


def _wheel_matches(fname: str, pyXY: str) -> bool:
    """判断 wheel 文件名是否兼容当前解释器与操作系统（覆盖本打包集合）。"""
    stem = fname[:-4] if fname.endswith(".whl") else fname
    parts = stem.split("-")
    if len(parts) < 5:
        return False
    py_tag, abi_tag, plat_tag = parts[-3], parts[-2], parts[-1]
    if plat_tag not in ("win_amd64", "any"):
        return False
    # win_amd64 wheel 含 Windows 原生二进制；Linux/macOS 或 32 位 Python
    # 即使能导入其中的 .py 文件，也不能据此判定 Tkhtml/OCR runtime 可用。
    if plat_tag == "win_amd64" and (os.name != "nt" or sys.maxsize <= 2**32):
        return False
    minor = int(pyXY[1:])  # pyXY 形如 "312" → minor 是 "12"
    py_ok = py_tag in (f"py{pyXY}", "py3", "py2.py3", f"cp{pyXY}", "py39") or (
        py_tag.startswith("cp") and py_tag[3:].isdigit() and int(py_tag[3:]) <= minor)
    abi_ok = abi_tag in (f"cp{pyXY}", "abi3", "none")
    return py_ok and abi_ok


def _select_wheel(dist: str) -> str | None:
    """为当前解释器选出指定发行版的最优 wheel（cp3xx > abi3 > py3）。"""
    py = sys.version_info
    pyXY = f"{py.major}{py.minor}"
    target = dist.lower().replace("_", "-")
    best: tuple[int, str] | None = None
    for path in sorted(glob.glob(os.path.join(_WHEELS_DIR, "*.whl"))):
        fname = os.path.basename(path)
        if fname.split("-")[0].lower().replace("_", "-") != target:
            continue
        if not _wheel_matches(fname, pyXY):
            continue
        stem = fname[:-4]
        py_tag, abi_tag = stem.split("-")[-3], stem.split("-")[-2]
        if py_tag == f"cp{pyXY}":
            rank = 4
        elif abi_tag == "abi3":
            rank = 3
        elif py_tag in (f"py{pyXY}", "py3", "py2.py3", "py39"):
            rank = 1
        else:
            rank = -1
        if best is None or rank > best[0]:
            best = (rank, path)
    return best[1] if best else None


def ensure_module(dist: str, import_name: str) -> bool:
    """确保 import_name 可导入：pip 环境优先，否则解压 vendor wheel 并挂 sys.path。

    成功 True，任何异常 False（静默降级）。判定按 dist 缓存，不重复解压。
    """
    # 廉价快路径：已装（或测试注入）直接可用；同时校正过期的 True 缓存。
    try:
        importlib.import_module(import_name)
        _STATE[dist] = True
        return True
    except Exception:
        pass
    if _STATE.get(dist) is False:
        return False
    try:
        wheel = _select_wheel(dist)
    except Exception:
        wheel = None
    if not wheel:
        _STATE[dist] = False
        return False
    cache = os.path.join(_platform_cache_dir(),
                         f"py{sys.version_info.major}{sys.version_info.minor}")
    try:
        os.makedirs(cache, exist_ok=True)
        with zipfile.ZipFile(wheel) as zf:
            # wheel 即 zip；跳过 .data 安装数据与纯目录条目。
            # 已存在且同尺寸的文件跳过：避免运行中锁住已加载模块时 PermissionError。
            for member in zf.namelist():
                if ".data/" in member or member.endswith("/"):
                    continue
                target = os.path.join(cache, member)
                try:
                    if (os.path.isfile(target)
                            and os.path.getsize(target) == zf.getinfo(member).file_size):
                        continue
                except OSError:
                    pass
                zf.extract(member, cache)
    except Exception:
        _STATE[dist] = False
        return False
    if cache not in sys.path:
        sys.path.insert(0, cache)
    try:
        importlib.import_module(import_name)
        _STATE[dist] = True
        return True
    except Exception:
        _STATE[dist] = False
        return False


def reset() -> None:
    """清空判定缓存（仅供测试隔离使用）。"""
    _STATE.clear()
