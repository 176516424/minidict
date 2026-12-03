"""
dictlib.py — 最小查词引擎（干净实现，零第三方依赖）
只做两件事：加载词库、查词。
支持格式：CSV/TSV/JSON/TXT 词表、StarDict (.ifo/.idx/.dict[.dz])。
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import re
import struct
from dataclasses import dataclass, field


@dataclass
class Entry:
    word: str
    definition: str
    extra: dict = field(default_factory=dict)


# 中文片段（用于中文反查英文）：连续汉字（允许间隔号），最长 16 字
CJK_RUN = re.compile(r"[\u4e00-\u9fff][\u4e00-\u9fff·]{0,15}")
HAS_CJK = re.compile(r"[\u4e00-\u9fff]")


class DictBase:
    """词库基类：统一接口 lookup(word) -> list[Entry]。"""
    name = "未命名词库"

    def lookup(self, word: str) -> list[Entry]:
        raise NotImplementedError

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        return []

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        """中文反查：query（含中文）-> [(英文词头, 命中的中文片段)]。"""
        return []

    def __len__(self) -> int:
        return 0


class SimpleDict(DictBase):
    """内存词库：word(lower) -> [Entry]，另建中文片段反向索引。"""
    def __init__(self, name: str, entries: list[Entry]):
        self.name = name
        self._data: dict[str, list[Entry]] = {}
        for e in entries:
            self._data.setdefault(e.word.strip().lower(), []).append(e)
        self._keys = sorted(self._data)
        # 中文反查索引：中文片段 -> [英文词头]（仅收录 ≤16 字片段，覆盖释义与例句译文）
        self._zh: dict[str, list[str]] = {}
        for e in entries:
            for run in set(CJK_RUN.findall(e.definition)):
                lst = self._zh.setdefault(run, [])
                if e.word not in lst:
                    lst.append(e.word)
        self._zh_keys = sorted(self._zh)

    def lookup(self, word: str) -> list[Entry]:
        w = word.strip().lower()
        return self._data.get(w, [])

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        w = word.strip().lower()
        if not w:
            return []
        out = []
        for k in self._keys:
            if k.startswith(w):
                out.append(k)
                if len(out) >= limit:
                    break
        return out

    def __len__(self) -> int:
        return sum(len(v) for v in self._data.values())

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        q = query.strip()
        if not q or not HAS_CJK.search(q):
            return []
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        # 1) 精确命中片段
        for w in self._zh.get(q, []):
            if w.lower() not in seen:
                seen.add(w.lower())
                out.append((w, q))
                if len(out) >= limit:
                    return out
        # 2) 片段子串包含
        for seg in self._zh_keys:
            if q in seg:
                for w in self._zh[seg]:
                    if w.lower() not in seen:
                        seen.add(w.lower())
                        out.append((w, seg))
                        if len(out) >= limit:
                            return out
        return out


# ---------- 文本类词库 ----------

def load_csv(path: str, name: str | None = None) -> SimpleDict:
    """CSV/TSV：第一列单词，第二列释义（其余列进 extra）。支持表头 word/definition。"""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t|")
            delim = dialect.delimiter
        except csv.Error:
            delim = "\t" if "\t" in sample else ","
        rows = list(csv.reader(f, delimiter=delim))
    entries = []
    start = 0
    if rows and rows[0] and rows[0][0].strip().lower() in ("word", "单词", "word/phrase"):
        start = 1
    for row in rows[start:]:
        if len(row) < 2 or not row[0].strip():
            continue
        extra = {"cols": row[2:]} if len(row) > 2 else {}
        entries.append(Entry(row[0].strip(), row[1].strip(), extra))
    return SimpleDict(name or os.path.basename(path), entries)


def load_json(path: str, name: str | None = None) -> SimpleDict:
    """JSON：支持 [{word,definition},...] 或 {word: definition}。"""
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    entries = []
    if isinstance(data, dict):
        for w, d in data.items():
            entries.append(Entry(str(w), str(d)))
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                w = item.get("word") or item.get("term") or item.get("key")
                d = item.get("definition") or item.get("meaning") or item.get("value") or ""
                if w:
                    entries.append(Entry(str(w), str(d), {k: v for k, v in item.items() if k not in ("word", "definition")}))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                entries.append(Entry(str(item[0]), str(item[1])))
    return SimpleDict(name or os.path.basename(path), entries)


def load_txt(path: str, name: str | None = None) -> SimpleDict:
    """纯文本词表：支持 'word = definition'、'word: definition'、'word\tdefinition' 或每行仅单词。"""
    entries = []
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = re.split(r"\s*[=:：\t]\s*", line, maxsplit=1)
            if len(m) == 2 and m[0].strip():
                entries.append(Entry(m[0].strip(), m[1].strip()))
            elif line.strip():
                entries.append(Entry(line.strip(), ""))
    return SimpleDict(name or os.path.basename(path), entries)


# ---------- StarDict ----------

def _open_maybe_gz(path: str):
    if path.endswith(".dz"):
        return gzip.open(path, "rb")
    return open(path, "rb")


class StarDict(DictBase):
    """StarDict 词库：读 .ifo（元信息）+ .idx（索引）+ .dict[.dz]（数据）。"""
    def __init__(self, ifo_path: str, name: str | None = None):
        self.name = name or os.path.splitext(os.path.basename(ifo_path))[0]
        base = ifo_path[:-4]
        # 解析 ifo
        info = {}
        with open(ifo_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if ":" in line:
                    k, v = line.split(":", 1)
                    info[k.strip().lower()] = v.strip()
        self.info = info
        idx_path = base + ".idx"
        if not os.path.exists(idx_path):
            raise FileNotFoundError(f"找不到 {idx_path}")
        dict_path = base + ".dict"
        if not os.path.exists(dict_path):
            dict_path = base + ".dict.dz"
        if not os.path.exists(dict_path):
            raise FileNotFoundError(f"找不到 {dict_path}")
        self.dict_path = dict_path
        # 读 idx：词(NUL) + 4字节偏移 + 4字节大小（大端）
        self._index: dict[str, list[tuple[int, int]]] = {}
        self._keys: list[str] = []
        with open(idx_path, "rb") as f:
            data = f.read()
        i = 0
        n = len(data)
        while i < n:
            j = data.find(b"\x00", i)
            if j < 0:
                break
            word = data[i:j].decode("utf-8", errors="replace")
            if j + 8 > n:
                break
            off, size = struct.unpack(">II", data[j + 1:j + 9])
            self._index.setdefault(word.lower(), []).append((off, size))
            self._keys.append(word.lower())
            i = j + 9
        self._keys.sort()
        self._cache: dict[tuple[int, int], str] = {}

    def _read_data(self, off: int, size: int) -> str:
        key = (off, size)
        if key in self._cache:
            return self._cache[key]
        with _open_maybe_gz(self.dict_path) as f:
            f.seek(off)
            raw = f.read(size)
        # StarDict 数据常见 text/plain 或 html，去掉可能的前导类型标记
        text = raw.decode("utf-8", errors="replace")
        text = re.sub(r"^[a-zA-Z0-9_-]{1,20}:\s*", "", text, count=1)
        self._cache[key] = text
        return text

    def lookup(self, word: str) -> list[Entry]:
        w = word.strip().lower()
        out = []
        for off, size in self._index.get(w, []):
            out.append(Entry(word, self._read_data(off, size)))
        return out

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        w = word.strip().lower()
        if not w:
            return []
        out = []
        for k in self._keys:
            if k.startswith(w):
                if not out or out[-1] != k:
                    out.append(k)
                    if len(out) >= limit:
                        break
        return out

    def __len__(self) -> int:
        return len(self._keys)


# ---------- 我的单词（生词本，持久化） ----------

class MyWords:
    """用户收藏的单词列表，JSON 持久化，保持加入顺序。"""

    def __init__(self, path: str):
        self.path = path
        self._words: list[str] = []
        self._load()

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._words = [str(w) for w in data]
        except Exception:
            pass

    def _save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._words, f, ensure_ascii=False, indent=2)

    def all(self) -> list:
        """按加入顺序返回全部单词（已去重）。"""
        seen, out = set(), []
        for w in self._words:
            if w not in seen:
                seen.add(w)
                out.append(w)
        return out

    def add(self, word: str) -> bool:
        """收藏单词；已存在返回 False。"""
        word = word.strip()
        if not word or word in self._words:
            return False
        self._words.append(word)
        self._save()
        return True

    def remove(self, word: str) -> bool:
        if word in self._words:
            self._words.remove(word)
            self._save()
            return True
        return False

    def __len__(self) -> int:
        return len(self.all())

    def __contains__(self, word: str) -> bool:
        return word in self._words


# ---------- 统一加载入口 ----------

def load_dict(path: str) -> DictBase:
    """根据扩展名自动选择加载器。"""
    p = path.lower()
    if p.endswith(".ifo"):
        return StarDict(path)
    if p.endswith(".json"):
        return load_json(path)
    if p.endswith(".csv"):
        return load_csv(path)
    if p.endswith(".tsv") or p.endswith(".txt") or p.endswith(".dic"):
        return load_txt(path)
    raise ValueError(f"不支持的词库格式：{os.path.splitext(path)[1]}")
