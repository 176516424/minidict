"""
affix.py — Hunspell 词缀引擎（净室实现，零第三方依赖）

迁移自欧路内嵌 Hunspell 的 AffixMgr 设计思想（见 docs/eudic-core-analysis.md）：
欧路二进制里嵌了完整 Hunspell（AffixMgr 107 个方法：affix_check / prefix_check /
suffix_check / build_pfxtree / build_sfxtree / expand_rootword ...）。
C++ 代码不可直接迁移（LGPL + 编译产物），但 **词缀规则文件格式是公开规范**，
这里按公开格式规范净室重写解析与检查逻辑。

能力（对标 AffixMgr 核心方法）：
- parse_file    -> 解析 .aff 的 PFX/SFX 规则（strip/affix/condition/跨积）
- affix_check   -> 查 running/studies/redone 等变形词，用规则反推词根，
                   且词根必须在 .dic 里带有对应词缀旗标（**有验证**，
                   区别于 dictlib.word_forms 的盲拆）
- expand_rootword -> 由词根正推全部变形（生成 running/studies/...）

不迁移的部分（对查词典场景收益低）：
- compound_check / cpdpat_check（复合词规则，en_US 主要用于日期序数词）
- phonetable / convtable / breaktable（拼写建议辅助，dictlib.suggest 已够用）

文件来源示例：LibreOffice dictionaries 仓库的 en_US.aff / en_US.dic。
"""
from __future__ import annotations

import os
import re
import unicodedata

from minidict.dictlib import normalize
from minidict import fuzzy


def _cond_regex(cond: str, suffix: bool) -> re.Pattern | None:
    """把 Hunspell 条件式编译为正则。
    条件式作用于词根：SFX 匹配词根结尾，PFX 匹配词根开头。
    支持：字面量、[...] 字符类（可带 ^ 取反）、. 通配、(...) 分组、? 可选。"""
    if cond in ("", ".", "(.)"):
        return None  # 无约束
    out = []
    i = 0
    while i < len(cond):
        c = cond[i]
        if c == "[":
            j = cond.find("]", i)
            if j < 0:
                out.append(re.escape(c)); i += 1
                continue
            out.append("[" + cond[i + 1:j] + "]")
            i = j + 1
        elif c == ".":
            out.append("."); i += 1
        elif c in "()?*+":
            out.append(c); i += 1
        else:
            out.append(re.escape(c)); i += 1
    body = "".join(out)
    try:
        return re.compile(body + "$" if suffix else "^" + body)
    except re.error:
        return None


class AffixRule:
    __slots__ = ("flag", "strip", "affix", "cross", "cond_re")

    def __init__(self, flag: str, strip: str, affix: str, cross: bool, cond_re):
        self.flag = flag
        self.strip = strip          # 词根需去掉的部分（"" 表示 0）
        self.affix = affix          # 变形词上多出来的部分（"" 表示 0）
        self.cross = cross          # 该词缀类是否允许与前缀跨积组合
        self.cond_re = cond_re

    def match_stem(self, stem: str) -> bool:
        return self.cond_re is None or bool(self.cond_re.search(stem))


class AffixMgr:
    """Hunspell 词缀管理器：加载 .aff 规则 + .dic 词表，做有验证的词形还原。"""

    def __init__(self, dic_path: str, aff_path: str | None = None):
        aff_path = aff_path or os.path.splitext(dic_path)[0] + ".aff"
        self._sfx: dict[str, list[AffixRule]] = {}   # 旗标 -> 后缀规则
        self._pfx: dict[str, list[AffixRule]] = {}   # 旗标 -> 前缀规则
        self._sfx_index: dict[str, list[AffixRule]] = {}  # affix 末字符 -> 规则
        self._pfx_index: dict[str, list[AffixRule]] = {}  # affix 首字符 -> 规则
        self._words: dict[str, tuple[str, str]] = {}      # 归一化词 -> (原词, 旗标串)
        self._parse_aff(aff_path)
        self._parse_dic(dic_path)

    # ---------- 解析 ----------
    def _parse_aff(self, path: str):
        if not os.path.exists(path):
            return
        self._cross: dict[str, bool] = {}   # 旗标 -> 该词缀类是否允许跨积（头部行第 3 列 Y/N）
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if parts[0] not in ("PFX", "SFX"):
                continue
            if len(parts) == 4:
                # 头部行：PFX/SFX flag cross count —— cross 记录该词缀类的跨积标志
                self._cross[parts[1]] = (parts[2].upper() == "Y")
                continue
            if len(parts) >= 5:
                # 规则行：PFX/SFX flag strip affix condition [morph...]
                is_pfx = parts[0] == "PFX"
                flag = parts[1]
                strip = "" if parts[2] == "0" else parts[2]
                affix = "" if parts[3] == "0" else parts[3]
                cond = parts[4] if len(parts) > 4 else "."
                if cond == "0":
                    cond = "."
                cross = self._cross.get(flag, False)
                rule = AffixRule(flag, strip, affix, cross,
                                 _cond_regex(cond, suffix=not is_pfx))
                if is_pfx:
                    self._pfx.setdefault(flag, []).append(rule)
                    self._pfx_index.setdefault(affix[:1], []).append(rule)
                else:
                    self._sfx.setdefault(flag, []).append(rule)
                    self._sfx_index.setdefault(affix[-1:] if affix else "", []).append(rule)

    def _parse_dic(self, path: str):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            first = f.readline()  # 首行为词条计数
            try:
                int(first.strip())
            except ValueError:
                self._add_entry(first)
            for line in f:
                self._add_entry(line)

    def _add_entry(self, line: str):
        token = line.strip().split()[0] if line.strip() else ""
        if not token:
            return
        if "/" in token:
            word, flags = token.split("/", 1)
        else:
            word, flags = token, ""
        self._words[normalize(word)] = (word, flags)

    # ---------- 查询（对标 AffixMgr::suffix_check / prefix_check） ----------
    def _try_suffix(self, word: str) -> list[str]:
        out = []
        w = normalize(word)
        if not w:
            return out
        for rule in self._sfx_index.get(w[-1], []) + self._sfx_index.get("", []):
            if not rule.affix or not w.endswith(rule.affix):
                continue
            stem = w[:len(w) - len(rule.affix)] + rule.strip
            if not stem or not rule.match_stem(stem):
                continue
            info = self._words.get(stem)
            if info and rule.flag in info[1]:
                out.append(info[0])
        return out

    def _try_prefix(self, word: str) -> list[str]:
        out = []
        w = normalize(word)
        if not w:
            return out
        for rule in self._pfx_index.get(w[:1], []):
            if not rule.affix or not w.startswith(rule.affix):
                continue
            stem = w[len(rule.affix):] + rule.strip
            if not stem or not rule.match_stem(stem):
                continue
            info = self._words.get(stem)
            if info and rule.flag in info[1]:
                out.append(info[0])
        return out

    def analyze(self, word: str) -> list[str]:
        """词形还原（有验证版）：返回候选词根（原词优先，去重，按 Hunspell 顺序）。
        依次尝试：后缀 -> 前缀 -> 前缀×后缀跨积（对标 affix_check 的三层检查）。"""
        w = word.strip()
        roots: list[str] = []
        def add(x: str):
            if x and normalize(x) != normalize(w) and x not in roots:
                roots.append(x)
        for r in self._try_suffix(w):
            add(r)
        sfx_roots = list(roots)
        for r in self._try_prefix(w):
            add(r)
        # 跨积：先剥前缀的词根再试后缀（如 redo -> do；unhappier -> unhappy）
        for rule in self._pfx_index.get(normalize(w)[:1], []):
            if not rule.affix or not normalize(w).startswith(rule.affix):
                continue
            mid = normalize(w)[len(rule.affix):] + rule.strip
            if not mid or not rule.match_stem(mid):
                continue
            for r in self._try_suffix(mid):
                add(r)
        return roots

    # ---------- 生成（对标 AffixMgr::expand_rootword） ----------
    def generate(self, word: str, limit: int = 50) -> list[str]:
        """由词典词正推全部变形词（用于生成词族，如 run -> runs/running/...）。"""
        info = self._words.get(normalize(word))
        if not info:
            return []
        out: list[str] = []
        flags = info[1]
        rules = []
        for fl in flags:
            rules.extend(self._sfx.get(fl, []))
        for rule in rules:
            stem = info[0]
            if rule.strip and not stem.lower().endswith(rule.strip.lower()):
                continue
            # Hunspell 语义：条件式作用于完整词根（含 strip 部分）
            if not rule.match_stem(stem):
                continue
            base = stem[:len(stem) - len(rule.strip)] if rule.strip else stem
            forms = [base + rule.affix]
            # 跨积：再叠加允许跨积的前缀
            if rule.cross:
                for fl2 in flags:
                    for prule in self._pfx.get(fl2, []):
                        if prule.cross and prule.match_stem(forms[0]):
                            forms.append(prule.affix + forms[0])
            for f in forms:
                if normalize(f) not in self._words and f not in out:
                    out.append(f)
            if len(out) >= limit:
                break
        return out

    def know(self, word: str) -> bool:
        """词是否在词表（原词或任意变形都可命中词根）。"""
        w = normalize(word)
        if w in self._words:
            return True
        return bool(self.analyze(word))

    def __len__(self) -> int:
        return len(self._words)


def load_affix_engine(path: str) -> AffixMgr | None:
    """给定 .dic 或 .aff 路径，构造 AffixMgr；无配套文件返回 None。
    借鉴欧路 DicLibs::deferLoadLib：词缀引擎独立加载，不阻塞主词库。"""
    p = path.lower()
    try:
        if p.endswith(".aff"):
            dic = path[:-4] + ".dic"
            if os.path.exists(dic):
                return AffixMgr(dic, path)
            return None
        if p.endswith(".dic"):
            aff = path[:-4] + ".aff"
            if os.path.exists(aff):
                return AffixMgr(path, aff)
            return None
    except Exception:
        return None
    return None


# ---------- 独立词库包装（借鉴欧路把 Hunspell 词表也挂进 DicLibs 列表） ----------

class HunspellDict:
    """把 AffixMgr 包装成 MiniDict 统一词库接口。
    .dic 本身无释义，lookup 返回「词根 + 生成词族」，并支持变形词归位。"""

    def __init__(self, dic_path: str, name: str | None = None):
        from minidict.dictlib import Entry
        self._Entry = Entry
        self._mgr = AffixMgr(dic_path)
        self.name = name or os.path.splitext(os.path.basename(dic_path))[0] + "（词缀）"

    def lookup(self, word: str) -> list:
        word = word.strip()
        if not word or any(c in word for c in "*?"):
            return []
        w = normalize(word)
        info = self._mgr._words.get(w)
        if info:  # 原词：展示词族
            forms = self._mgr.generate(info[0])
            body = "词典词根 ✓"
            if forms:
                body += "　词族：" + "  ".join(forms[:20])
            return [self._Entry(info[0], body)]
        roots = self._mgr.analyze(word)
        out = []
        for r in roots[:5]:
            forms = self._mgr.generate(r)
            body = f"词形还原 → {r}"
            if forms:
                body += "　词族：" + "  ".join(forms[:12])
            out.append(self._Entry(word, body))
        return out

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        w = normalize(word)
        # 与 SimpleDict/TextDict 同一模糊层（RapidFuzz 可选，未装回退 difflib）
        return fuzzy.best_matches(w, list(self._mgr._words), limit=limit,
                                  tokenwise=" " in w)

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        return []  # 纯词缀词表无释义，不参与中文释义联想

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        w = normalize(word)
        keys = sorted(self._mgr._words)
        import bisect
        i = bisect.bisect_left(keys, w)
        out = []
        for k in keys[i:]:
            if not k.startswith(w) or len(out) >= limit:
                break
            out.append(k)
        return out

    def __len__(self) -> int:
        return len(self._mgr)
