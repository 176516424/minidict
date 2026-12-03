"""三个可选第三方库的能力封装：词形还原 / 拼写建议 / 粘连串分词。

全部懒加载：import 本模块不触发任何第三方库加载；任何异常都吞掉，
缺库时 lemmatize -> None、spell_suggest/segment -> []，调用方无需感知。
"""
from __future__ import annotations

import importlib
import os
import re

from minidict import optional

_EN_WORD = re.compile(r"^[A-Za-z]+$")
_DICT_NAME = "frequency_dictionary_en_82_765.txt"
_lemma_unavailable = False      # 模块级「不可用」缓存：避免每次查词都尝试 import
_symspell: object | None = None  # 词典懒加载单例（只加载一次）


def lemmatize(word: str) -> str | None:
    """simplemma 兜底词形还原：仅纯英文词，结果与原词不同才返回，缺库返回 None。"""
    global _lemma_unavailable
    if not isinstance(word, str) or not _EN_WORD.fullmatch(word):
        return None
    if _lemma_unavailable:
        return None
    try:
        if not optional.ensure_module("simplemma", "simplemma"):
            _lemma_unavailable = True
            return None
        mod = importlib.import_module("simplemma")
        result = mod.lemmatize(word, lang="en")
        if not isinstance(result, str) or not result.strip():
            return None
        if result.strip().lower() == word.lower():
            return None
        return result
    except Exception:
        _lemma_unavailable = True
        return None


def _dictionary_path(mod) -> str | None:
    """定位包自带词频词典（importlib.resources 优先，包目录兜底）。"""
    try:
        import importlib.resources as res
        path = res.files(mod).joinpath(_DICT_NAME)
        if path.is_file():
            return str(path)
    except Exception:
        pass
    try:
        base = os.path.dirname(str(getattr(mod, "__file__", "")))
        if base:
            path = os.path.join(base, _DICT_NAME)
            if os.path.isfile(path):
                return path
    except Exception:
        pass
    return None


def _symspell_instance():
    """symspellpy 懒加载单例：构造并装载一次词频词典。"""
    global _symspell
    if _symspell is None:
        mod = importlib.import_module("symspellpy")
        ss = mod.SymSpell(max_dictionary_edit_distance=2, prefix_length=7)
        path = _dictionary_path(mod)
        if path:
            ss.load_dictionary(path, 0, 1)
        _symspell = ss
    return _symspell


def spell_suggest(word: str, limit: int = 5) -> list[str]:
    """symspellpy 拼写建议：返回 term 列表，缺库或异常返回 []。"""
    if not isinstance(word, str) or not word or limit <= 0:
        return []
    try:
        if not optional.ensure_module("symspellpy", "symspellpy"):
            return []
        ss = _symspell_instance()
        mod = importlib.import_module("symspellpy")
        verbosity = getattr(getattr(mod, "Verbosity", None), "CLOSEST", None)
        if verbosity is None:
            return []
        out: list[str] = []
        for item in list(ss.lookup(word, verbosity, max_edit_distance=2))[:limit]:
            term = getattr(item, "term", item)
            if isinstance(term, str) and term:
                out.append(term)
        return out
    except Exception:
        return []


def segment(text: str) -> list[str]:
    """symspellpy word_segmentation：粘连串补空格，缺库或异常返回 []。"""
    if not isinstance(text, str) or not text:
        return []
    try:
        if not optional.ensure_module("symspellpy", "symspellpy"):
            return []
        ss = _symspell_instance()
        result = ss.word_segmentation(text)
        corrected = getattr(result, "corrected_string", "")
        return corrected.split() if isinstance(corrected, str) else []
    except Exception:
        return []


def reset() -> None:
    """清空模块级缓存（仅供测试隔离使用）。"""
    global _lemma_unavailable, _symspell
    _lemma_unavailable = False
    _symspell = None
    optional.reset()
