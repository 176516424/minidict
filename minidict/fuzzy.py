"""模糊匹配层（引入 RapidFuzz）。

RapidFuzz（https://github.com/rapidfuzz/RapidFuzz，MIT）是 C++ 实现的
快速模糊串匹配库，API 与老 fuzzywuzzy 兼容但快几个数量级。

本应用的核心设计是零第三方依赖，因此 RapidFuzz 作为**可选加速**：
- 已安装：process.extract 走 C++，多词查询用 token_set_ratio（按词集合
  计分，整串外形近似但词对不上的垃圾建议——leasehold vs please on
  hold——会被正确压到阈值之下）；
- 未安装：回退 difflib.get_close_matches，功能可用只是慢且无 token 感知。
"""

from __future__ import annotations

import difflib

try:
    from minidict import optional
    try:
        optional.ensure_module("rapidfuzz", "rapidfuzz")  # 可选：vendor wheel 兜底
    except Exception:
        pass
except Exception:
    pass

try:
    from rapidfuzz import fuzz, process  # type: ignore
    HAVE_RAPIDFUZZ = True
except ImportError:          # 未安装时优雅降级
    HAVE_RAPIDFUZZ = False


def best_matches(query: str, choices, limit: int = 5,
                 cutoff: int = 72, tokenwise: bool = False) -> list[str]:
    """从 choices 里取与 query 最相近的至多 limit 个词头。

    tokenwise=True 用于多词查询：按词集合计分（token_set_ratio），
    避免『please on hold』近出『leasehold』这类整串外形误导。
    cutoff 用 0-100 量表（difflib 回退时换算成 0-1）。
    """
    if not choices:
        return []
    if HAVE_RAPIDFUZZ:
        # 单词建议用 ratio（与 difflib 语义一致）：WRatio 带 partial 子串加成，
        # 会把 'dctionary' 的建议污染成 'ct'/'dc' 这类垃圾短片段
        scorer = fuzz.token_set_ratio if tokenwise else fuzz.ratio
        res = process.extract(query, list(choices), scorer=scorer,
                              score_cutoff=cutoff, limit=limit)
        return [r[0] for r in res]
    return difflib.get_close_matches(query, list(choices), n=limit,
                                     cutoff=cutoff / 100)
