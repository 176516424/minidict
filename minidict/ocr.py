"""
ocr.py — 截图取词的 OCR 核心（借鉴欧路 SnipCapture 架构，净室实现）

与欧路的差异（有意为之）：
- 欧路：Windows 系统 OCR + 自家云端 API（api.frdic.com），本地无 OCR 引擎
- MiniDict：**纯离线**，用开源 RapidOCR（PaddleOCR 模型 + ONNX Runtime），
  不调用任何云端接口；识别文本直接进 MiniDict 现有查词管线
  （normalize → 词缀引擎 AffixMgr → 显示词库）

**零安装设计**：OCR 运行库以 wheel 形式随项目打包在 vendor/wheels/
（Windows Python 3.11/3.12/3.13 的 win_amd64 版本），首次使用时自动解压到
vendor/runtime/ 并直接从项目内 import —— 不联网、不进 site-packages、
不需要用户执行任何安装命令。

开发环境（如本沙箱 Linux）：vendor 内是 Windows 二进制无法加载，
自动回退到 pip 安装的 rapidocr-onnxruntime（若已装）。
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import tempfile
import time
import zipfile

from minidict import ROOT

_engine = None          # 懒加载单例（借鉴欧路 DicLibs::deferLoadLib）
_ready: bool | None = None

# vendor/ 在仓库根，与包目录同级（见 minidict/__init__.py 的 ROOT）
_WHEELS_DIR = os.path.join(ROOT, "vendor", "wheels")


def _platform_cache_dir() -> str:
    """解压目标目录：优先项目内 vendor/runtime，只读环境回退用户缓存目录。"""
    preferred = os.path.join(ROOT, "vendor", "runtime")
    if _writable(preferred):
        return preferred
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "MiniDict", "ocr_runtime")
    return os.path.join(os.path.expanduser("~"), ".cache", "minidict", "ocr_runtime")


def _writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".probe")
        with open(probe, "w") as f:
            f.write("ok")
        os.unlink(probe)
        return True
    except OSError:
        return False


def _wheel_matches(fname: str, pyXY: str) -> bool:
    """判断 wheel 文件名是否兼容当前解释器（简化标签匹配，覆盖本打包集合）。"""
    stem = fname[:-4] if fname.endswith(".whl") else fname
    parts = stem.split("-")
    if len(parts) < 5:
        return False
    py_tag, abi_tag, plat_tag = parts[-3], parts[-2], parts[-1]
    if plat_tag not in ("win_amd64", "any"):
        return False
    minor = int(pyXY[1:])  # pyXY 形如 "312" → minor 是 "12"
    py_ok = py_tag in (f"py{pyXY}", "py3", "py2.py3", f"cp{pyXY}", "py39") or (
        py_tag.startswith("cp") and py_tag[3:].isdigit() and int(py_tag[3:]) <= minor)
    abi_ok = abi_tag in (f"cp{pyXY}", "abi3", "none")
    return py_ok and abi_ok


def _select_wheels(wheels_dir: str) -> list[str]:
    """为当前解释器选出每个发行版的最优 wheel（cp3xx > abi3 > py3）。"""
    py = sys.version_info
    pyXY = f"{py.major}{py.minor}"
    best: dict[str, tuple[int, str]] = {}
    for path in sorted(glob.glob(os.path.join(wheels_dir, "*.whl"))):
        fname = os.path.basename(path)
        if not _wheel_matches(fname, pyXY):
            continue
        stem = fname[:-4]
        py_tag, abi_tag = stem.split("-")[-3], stem.split("-")[-2]
        # 优先级：精确 cp3xx > abi3 > 通用 py3
        if py_tag == f"cp{pyXY}":
            rank = 4
        elif abi_tag == "abi3":
            rank = 3
        elif py_tag in (f"py{pyXY}", "py3", "py2.py3", "py39"):
            rank = 1
        else:
            rank = -1
        dist = fname.split("-")[0]
        if dist not in best or rank > best[dist][0]:
            best[dist] = (rank, path)
    return [best[d][1] for d in sorted(best)]


def ensure_runtime() -> bool:
    """确保 OCR 运行库可导入：优先 pip 环境，否则解压 vendor wheels 并挂 sys.path。
    返回是否成功（结果缓存，不重复解压）。"""
    global _ready
    if _ready:
        return True
    try:
        import rapidocr_onnxruntime  # noqa: F401  # 开发环境已 pip 安装
        _ready = True
        return True
    except ImportError:
        pass
    if not os.path.isdir(_WHEELS_DIR):
        return False
    wheels = _select_wheels(_WHEELS_DIR)
    if not wheels:
        return False
    cache = os.path.join(_platform_cache_dir(),
                         f"py{sys.version_info.major}{sys.version_info.minor}")
    try:
        os.makedirs(cache, exist_ok=True)
        for whl in wheels:
            with zipfile.ZipFile(whl) as zf:
                # wheel 即 zip，解压后目录可直接 sys.path 导入；跳过 .data 安装数据
                for member in zf.namelist():
                    if ".data/" in member:
                        continue
                    if member.endswith("/"):
                        # 纯目录条目：文件解压时隐式建目录，无需单独落盘。
                        # 若不跳过，isfile(目录) 恒 False 会导致每次启动都
                        # 重复"解压"上百个目录条目（外部删除守卫会拦截）。
                        continue
                    # 已存在且同尺寸的文件跳过：重复解压会在运行中的
                    # MiniDict 实例锁住已加载 .pyd 时 PermissionError
                    target = os.path.join(cache, member)
                    try:
                        if (os.path.isfile(target)
                                and os.path.getsize(target)
                                == zf.getinfo(member).file_size):
                            continue
                    except OSError:
                        pass
                    zf.extract(member, cache)
    except Exception:
        return False
    if cache not in sys.path:
        sys.path.insert(0, cache)
    try:
        import rapidocr_onnxruntime  # noqa: F401
        _ready = True
        return True
    except ImportError:
        return False


def is_available() -> bool:
    """OCR 运行库是否就绪（vendor 自动解压或 pip 已装）。"""
    return ensure_runtime()


def get_engine():
    """懒加载 RapidOCR 引擎（首次约 0.4s，之后复用）。"""
    global _engine
    if not ensure_runtime():
        raise RuntimeError("OCR 运行库不可用：vendor/wheels 缺失或 Python 版本不在 3.11–3.13")
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    return _engine


def _upscale_small(img, in_run=False, sniplog=None):
    """小高度选区自适应放大。

    根因（2026-12-03 实测）：文字行高 <32px 时（如 716x50 的选区），
    rec 归一化到 imgH=48 后字符比例失衡，英文空格 token 全部漏识别
    （"i met the below issue" -> "imetthebelowissue"）。
    2x LANCZOS 放大后空格完整恢复，置信度 0.980 -> 0.992。

    规则（2026-12-03 两轮实测标定）：
    - 单行小字（高 <64px）：放大 ceil(64/h) 倍（2–3 倍），恢复空格
      （716x50 选区 1x 全粘连 -> 2x 完整，置信度 0.980 -> 0.992）。
    - 多行小字（高 <200px、行高 ~30px）：1x 同样丢空格
      （861x139 三行选区 1x 两行粘连 -> 2x 全恢复），统一放大 2 倍。
    - 放大后最长边不超过 2400（RapidOCR max_side_len=2000 量级）。
    """
    try:
        from PIL import Image  # noqa: F401  # LANCZOS 重采样
        h = getattr(img, "height", 0)
        w = getattr(img, "width", 0)
        if not h or h >= 200:
            return img, 1
        if h < 64:
            scale = min(3, max(2, -(-64 // h)))
        else:
            scale = 2
        if w * scale > 2400 or h * scale > 2400:
            return img, 1
        big = img.resize((w * scale, h * scale), Image.LANCZOS)
        if in_run and sniplog:
            sniplog.log("upscale", scale=scale, before=f"{w}x{h}",
                        after=f"{w * scale}x{h * scale}")
        return big, scale
    except Exception:
        return img, 1


def ocr_image(img) -> list[tuple[str, float]]:
    """PIL Image -> [(文本, 置信度)]，按行（y 坐标）排序。

    日志模式（sniplog）：记录图像尺寸、耗时、逐行文本与置信度，
    以及送入 OCR 的原始选区图（crops/），便于对照识别质量。
    """
    engine = get_engine()
    from minidict import sniplog
    in_run = sniplog.current() is not None
    if in_run:
        sniplog.save_crop(img)
        sniplog.log("ocr_start",
                    size=f"{getattr(img, 'width', '?')}x{getattr(img, 'height', '?')}",
                    mode=getattr(img, "mode", "?"))
    img, scale = _upscale_small(img, in_run, sniplog)
    t0 = time.perf_counter()
    result, _ = engine(img)
    elapsed = time.perf_counter() - t0
    if not result:
        if in_run:
            sniplog.log("ocr_empty", elapsed=f"{elapsed:.3f}s", upscale=scale)
        return []
    out = []
    for box, text, score in result:
        y = min(p[1] for p in box)
        out.append((y, text.strip(), float(score)))
    out.sort(key=lambda t: (t[0], t[2]))
    lines = [(text, score) for _y, text, score in out if text]
    if in_run:
        sniplog.log("ocr_done", elapsed=f"{elapsed:.3f}s",
                    n_raw=len(result), n_lines=len(lines), upscale=scale)
        for i, (text, score) in enumerate(lines):
            sniplog.log(f"ocr_line[{i}]", score=f"{score:.3f}", text=text)
    return lines


def ocr_text(img) -> str:
    """识别全部文本（多行按 y 序拼接，空格连接）。"""
    lines = ocr_image(img)
    return " ".join(text for text, _s in lines).strip()


def grab_screen(bbox: tuple[int, int, int, int] | None = None):
    """截取屏幕区域 -> PIL Image。
    bbox=None 表示全屏。Linux 下 ImageGrab 失败时回退 scrot/import。"""
    from PIL import ImageGrab
    try:
        return ImageGrab.grab(bbox=bbox, all_screens=True)
    except Exception:
        pass
    # 命令行兜底（Linux X11）：scrot -a x,y,w,h / import -window root -crop
    x, y, x2, y2 = bbox if bbox else (0, 0, 0, 0)
    w, h = (x2 - x, y2 - y) if bbox else (None, None)
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    tmp.close()
    try:
        if shutil_which("scrot") and bbox:
            subprocess.run(["scrot", "-a", f"{x},{y},{w},{h}", "-o", tmp.name], check=True,
                           timeout=10)
        elif shutil_which("import"):
            cmd = ["import", "-window", "root"]
            if bbox:
                cmd += ["-crop", f"{w}x{h}+{x}+{y}"]
            cmd.append(tmp.name)
            subprocess.run(cmd, check=True, timeout=10)
        else:
            raise RuntimeError("屏幕抓取失败：Pillow 无 xcb 支持，且没有 scrot/import 工具")
        from PIL import Image
        return Image.open(tmp.name).convert("RGB")
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def shutil_which(name: str) -> str | None:
    from shutil import which
    return which(name)
