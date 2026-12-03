"""
offline_mt.py — 可选离线整句翻译（CTranslate2 + OPUS-MT/Argos 模型，双向）

与核心查词的关系（有意设计）：
- 词库组装（词组优先 + 分行短释义）仍是理解整句的主路径；
- 本模块只是在其下并列多一层「整句译文」，**不替代、不覆盖**注释行；
- 模型或推理库缺失时该层整体不显示，查词与组装照常可用——
  核心零第三方依赖的设计不受影响。

方向（2026-12-03 起支持双向）：
- en→zh：Argos translate-en_zh-1_9；
- zh→en：Argos translate-zh_en-1_9；
- 按输入文本自动选方向：含 CJK → zh→en，否则 en→zh；
- **按需只加载当前方向**（每方向独立懒加载单例），只用一个方向时
  内存占用与单向版相同；两个方向都用到后各自驻留一份。

**零安装打包**（对齐 ocr.py 的 vendor 方案）：
- 推理库：vendor/mt/wheels/*.whl（ctranslate2 / sentencepiece 的
  win_amd64 轮子），首次使用解压到 vendor/runtime/mt/ 并挂 sys.path，
  不联网、不进 site-packages；两方向共用同一推理库，不重复安装；
- 模型：vendor/mt/models/<名>/（CTranslate2 目录：model.bin + spm 词表）
  或 vendor/mt/*.argosmodel（Argos zip，首次解压到 vendor/mt/installed/）。
  模型文件不进 git（约 68–75MB/方向），走 Release/本地分发，
  见 vendor/mt/README.md。
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
import threading
import zipfile

from minidict import ROOT

_MT_DIR = os.path.join(ROOT, "vendor", "mt")
_WHEELS_DIR = os.path.join(_MT_DIR, "wheels")
_MODELS_DIR = os.path.join(_MT_DIR, "models")
_INSTALLED_DIR = os.path.join(_MT_DIR, "installed")   # .argosmodel 解压目标

_CJK = re.compile(r"[\u4e00-\u9fff]")
_DIR_LABEL = {"en>zh": "英→中", "zh>en": "中→英"}

_translators: dict[str, "_CT2Translator"] = {}  # 方向 → 懒加载单例（测试可注入假翻译器）
_status: str | None = None
_ready = False            # vendor wheels 解压结果缓存
_last_dir: str | None = None
_load_lock = threading.Lock()   # 预加载线程与首个查询线程并发 _load 时防双重构造

_scan_cache: list[tuple[str, str, str]] | None = None   # 模型扫描结果缓存
_scan_sig: tuple[int, tuple[tuple[str, int, int], ...]] | None = None


def reset() -> None:
    """清空单例与状态缓存（测试用；生产代码不需要调用）。"""
    global _translators, _status, _ready, _last_dir, _scan_cache, _scan_sig
    with _load_lock:
        _translators = {}
        _status = None
        _ready = False
        _last_dir = None
        _scan_cache = None
        _scan_sig = None


def detect_direction(text: str) -> str:
    """按文本自动选方向：含 CJK → zh>en，否则 en>zh。"""
    return "zh>en" if _CJK.search(text) else "en>zh"


def last_direction() -> str | None:
    """最近一次 translate() 实际使用的方向（'en>zh' / 'zh>en'），UI 标注用。"""
    return _last_dir


def _platform_cache_dir() -> str:
    """wheels 解压目标：优先项目内 vendor/runtime/mt，只读环境回退用户目录。"""
    preferred = os.path.join(ROOT, "vendor", "runtime", "mt")
    if _writable(preferred):
        return preferred
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "MiniDict", "mt_runtime")
    return os.path.join(os.path.expanduser("~"), ".cache", "minidict", "mt_runtime")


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


def _select_wheels(wheels_dir: str) -> list[str]:
    """为当前解释器选出每个发行版的最优 wheel（简化标签匹配，同 ocr.py）。"""
    py = sys.version_info
    pyXY = f"{py.major}{py.minor}"
    best: dict[str, tuple[int, str]] = {}
    for path in sorted(glob.glob(os.path.join(wheels_dir, "*.whl"))):
        fname = os.path.basename(path)
        stem = fname[:-4] if fname.endswith(".whl") else fname
        parts = stem.split("-")
        if len(parts) < 5:
            continue
        py_tag, abi_tag, plat_tag = parts[-3], parts[-2], parts[-1]
        if plat_tag not in ("win_amd64", "any"):
            continue
        if py_tag == f"cp{pyXY}":
            rank = 4
        elif abi_tag == "abi3":
            rank = 3
        elif py_tag in (f"py{pyXY}", "py3", "py2.py3"):
            rank = 1
        else:
            rank = -1
        dist = parts[0]
        if dist not in best or rank > best[dist][0]:
            best[dist] = (rank, path)
    return [best[d][1] for d in sorted(best)]


def _ensure_runtime() -> bool:
    """确保 ctranslate2 + sentencepiece 可导入：优先 pip 环境，否则解压
    vendor/mt/wheels。结果缓存，不重复解压。"""
    global _ready
    if _ready:
        return True
    try:
        import ctranslate2  # noqa: F401
        import sentencepiece  # noqa: F401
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
        import ctranslate2  # noqa: F401
        import sentencepiece  # noqa: F401
        _ready = True
        return True
    except ImportError:
        return False


def _first_model_bin(base: str) -> str | None:
    """base 及其任意子目录下首个 model.bin 的所在目录
    （Argos 1.9 包在 translate-xx_yy/model/ 子目录）。"""
    if os.path.isfile(os.path.join(base, "model.bin")):
        return base
    hits = sorted(glob.glob(os.path.join(base, "**", "model.bin"), recursive=True))
    return os.path.dirname(hits[0]) if hits else None


def _has_model_bin(base: str) -> bool:
    return _first_model_bin(base) is not None


def _model_direction(model_dir: str, search_base: str) -> tuple[str, str]:
    """推断模型方向 (from_code, to_code)。优先 Argos metadata.json
    （在 search_base 下任意层级）；CT2 裸目录按目录名猜：
    zh 开头（zh-en / zh_en / zh2en）→ zh→en，否则 en→zh。"""
    for hit in sorted(glob.glob(os.path.join(search_base, "**", "metadata.json"),
                                recursive=True))[:1]:
        try:
            with open(hit, encoding="utf-8") as f:
                meta = json.load(f)
            fc, tc = meta.get("from_code"), meta.get("to_code")
            if fc and tc:
                return str(fc), str(tc)
        except Exception:
            pass
    name = os.path.basename(search_base).lower()
    if re.match(r"^zh[\W_]*en", name) or "zh_en" in name or "zh-en" in name:
        return "zh", "en"
    return "en", "zh"


def _scan_signature() -> tuple[int, tuple[tuple[str, int, int], ...]]:
    """缓存失效签名：models 目录 mtime + *.argosmodel 的 (名, 大小, mtime)。

    用 os.scandir/os.stat 而非 glob.glob，命中缓存时零 glob 调用，
    也不触碰 zipfile 解压。"""
    try:
        models_mtime = os.stat(_MODELS_DIR).st_mtime_ns
    except OSError:
        models_mtime = -1
    archives: list[tuple[str, int, int]] = []
    try:
        with os.scandir(_MT_DIR) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith(".") or not name.lower().endswith(".argosmodel"):
                    continue
                try:
                    st = entry.stat()
                    archives.append((name, st.st_size, st.st_mtime_ns))
                except OSError:
                    archives.append((name, -1, -1))
    except OSError:
        pass
    return models_mtime, tuple(sorted(archives))


def _scan_models() -> list[tuple[str, str, str]]:
    """扫描 vendor/mt 里可用的模型，返回 [(direction, model_dir, display_name)]。

    来源两种：vendor/mt/models/*/<model.bin>（CT2 格式目录）与
    vendor/mt/*.argosmodel（首次自动解压到 installed/）。方向见
    _model_direction（Argos 包以 metadata.json 为准）。结果按目录签名缓存，
    命中时不做 glob/解压；每次返回副本，防外部修改污染缓存。"""
    global _scan_cache, _scan_sig
    sig = _scan_signature()
    if _scan_cache is not None and sig == _scan_sig:
        return list(_scan_cache)
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    def _register(model_dir: str, search_base: str) -> None:
        if model_dir in seen:
            return
        seen.add(model_dir)
        fc, tc = _model_direction(model_dir, search_base)
        out.append((f"{fc}>{tc}", model_dir, os.path.basename(search_base)))

    for d in sorted(glob.glob(os.path.join(_MODELS_DIR, "*"))):
        if not os.path.isdir(d):
            continue
        mdir = _first_model_bin(d)
        if mdir:
            _register(mdir, d)
    for p in sorted(glob.glob(os.path.join(_MT_DIR, "*.argosmodel"))):
        name = os.path.splitext(os.path.basename(p))[0]
        dest = os.path.join(_INSTALLED_DIR, name)
        if not _has_model_bin(dest):
            try:
                os.makedirs(dest, exist_ok=True)
                with zipfile.ZipFile(p) as z:
                    z.extractall(dest)
            except Exception:
                continue
        mdir = _first_model_bin(dest)
        if mdir:
            _register(mdir, dest)
    _scan_cache = out
    _scan_sig = sig
    return list(out)


def model_dirs() -> list[str]:
    """发现的全部模型目录（兼容旧接口：不区分方向）。"""
    return [d for _, d, _ in _scan_models()]


def _find_model(direction: str) -> str | None:
    for d, model_dir, _ in _scan_models():
        if d == direction:
            return model_dir
    return None


def _load(direction: str):
    """加载指定方向的翻译引擎；任何缺失/失败都返回 (None, 原因)，绝不抛出。
    线程安全：UI 预加载线程与首个查询线程并发调用时，锁保证只构造一份。"""
    global _status
    with _load_lock:
        if direction in _translators:
            return _translators[direction]
        model_dir = _find_model(direction)
        if not model_dir:
            _status = (f"未安装 {_DIR_LABEL[direction]} 离线模型"
                       f"（vendor/mt/，需 translate-{direction.replace('>', '_')}）")
            return None
        if not _ensure_runtime():
            _status = "翻译推理库不可用（vendor/mt/wheels/）"
            return None
        try:
            import ctranslate2
            import sentencepiece as spm
            # 词表：标准 CT2 导出带 source.spm/target.spm；Argos 1.9 包只有一个
            # 共享 sentencepiece.model（源/目标共用），两者都接受
            shared = _find_spm(model_dir, ("source.spm", "src.spm", "sentencepiece.model"))
            if not shared:
                # Argos 布局：sentencepiece.model 与 model/ 同级（在父目录）
                shared = _find_spm(os.path.dirname(model_dir),
                                   ("source.spm", "src.spm", "sentencepiece.model"))
            if not shared:
                _status = "模型缺 SentencePiece 词表（source/target.spm 或 sentencepiece.model）"
                return None
            tgt_spm = (_find_spm(model_dir, ("target.spm", "tgt.spm"))
                       or _find_spm(os.path.dirname(model_dir), ("target.spm", "tgt.spm"))
                       or shared)
            tr = ctranslate2.Translator(model_dir, device="cpu", compute_type="int8")
            src_sp = spm.SentencePieceProcessor(model_file=shared)
            tgt_sp = spm.SentencePieceProcessor(model_file=tgt_spm)
            _status = (f"就绪：{_DIR_LABEL[direction]}"
                       f"（{os.path.basename(model_dir)}，CPU/int8）")
            _translators[direction] = _CT2Translator(tr, src_sp, tgt_sp)
            return _translators[direction]
        except Exception as e:                       # 模型损坏 / 缺 VC++ 运行库等
            _status = f"加载失败：{e}"
            return None


def _find_spm(d: str, names: tuple[str, ...]) -> str | None:
    for n in names:
        p = os.path.join(d, n)
        if os.path.isfile(p):
            return p
    # Argos 包可能带子目录
    for n in names:
        hits = glob.glob(os.path.join(d, "**", n), recursive=True)
        if hits:
            return hits[0]
    return None


class _CT2Translator:
    """ctranslate2 + SentencePiece 的最小封装：translate(text) -> str。"""

    def __init__(self, tr, src_sp, tgt_sp):
        self.tr = tr
        self.src_sp = src_sp
        self.tgt_sp = tgt_sp

    def translate(self, text: str) -> str:
        # CT2 的 translate_batch 接受 SPM token 字符串（不是 id 列表），
        # 输出的 hypotheses 也是 token 字符串。SentencePiece 的 decode(str 列表)
        # 在部分版本不剥 ▁，直接手动拼接再清理最稳。
        tokens = self.src_sp.encode(text, out_type=str)
        res = self.tr.translate_batch([tokens], max_batch_size=1, beam_size=4)
        out = "".join(res[0].hypotheses[0]).replace("▁", " ")
        return re.sub(r"\s+", " ", out).strip()


def get_translator(direction: str | None = None):
    """懒加载单例（按方向缓存）。返回 None 表示该方向不可用（不抛异常）。"""
    direction = direction or "en>zh"
    return _load(direction)


def preload(direction: str | None = None) -> None:
    """后台线程预加载指定方向模型（默认 en>zh），付掉首查的加载成本。
    任何失败静默返回；只加载一个方向——两方向都常驻会多一份模型内存。"""
    try:
        get_translator(direction or "en>zh")
    except Exception:
        pass


def status() -> str:
    """当前离线译文层状态（就绪方向/未安装/失败原因）。"""
    global _status
    if _translators:
        loaded = " & ".join(_DIR_LABEL[d] for d in sorted(_translators))
        return f"就绪：{loaded}（CPU/int8）"
    if _status is None:
        get_translator()
    return _status or "未安装"


def translate(text: str) -> str | None:
    """整句翻译（自动选方向：含 CJK → 中→英，否则 英→中）；
    该方向不可用或翻译失败时返回 None（调用方据此不显示）。"""
    global _last_dir
    direction = detect_direction(text)
    tr = _load(direction)
    if tr is None:
        return None
    try:
        out = tr.translate(text) or None
    except Exception:
        return None
    if out is not None:
        _last_dir = direction
    return out
