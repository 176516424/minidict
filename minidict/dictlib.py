"""
dictlib.py — 最小查词引擎（干净实现，零第三方依赖）
只做两件事：加载词库、查词。
支持格式：CSV/TSV/JSON/TXT 词表、StarDict (.ifo/.idx/.dict[.dz])、MDX (.mdx)。

借鉴净室分析得到的引擎设计（见 docs/eudic-core-analysis.md）：
- 查询归一化管道：小写 + 去重音统一后再进索引
- 通配符查询（* / ?）
- 大词库懒加载（MDX 只建词索引，释义按需解压读取）
- 内容哈希识别词库（防重复导入）
"""
from __future__ import annotations

import bisect
import csv
from minidict import fuzzy
import fnmatch
import gzip
import hashlib
import json
import os
import re
import struct
import threading
import time
import unicodedata
import zlib
from dataclasses import dataclass, field


@dataclass
class Entry:
    word: str
    definition: str
    extra: dict = field(default_factory=dict)


# 中文片段（用于中文反查英文）：连续汉字（允许间隔号），最长 16 字
CJK_RUN = re.compile(r"[\u4e00-\u9fff][\u4e00-\u9fff·]{0,15}")
HAS_CJK = re.compile(r"[\u4e00-\u9fff]")

# 中文反查全量索引的磁盘缓存目录：项目根/logs/zhidx（logs/ 已被 .gitignore 忽略）
def _zh_cache_dir() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "logs", "zhidx")


# ---------- 查询归一化（借鉴欧路 StrOpt::normalize / removeAccentForIdx） ----------

def normalize(text: str) -> str:
    """查询/词头统一归一化：小写 + 去重音（NFKD 分解后丢弃组合符）。"""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t.strip().lower()


def word_forms(word: str) -> list[str]:
    """词形还原（借鉴欧路 AffixMgr 思想，规则轻量版）：
    查 running 找到 run、查 studies 找到 study。返回按优先级排列的候选形。"""
    w = word.strip().lower()
    out = [w]
    def add(x):
        if x and x not in out:
            out.append(x)
    if w.endswith("ies") and len(w) > 4:
        add(w[:-3] + "y")          # studies -> study
        add(w[:-3] + "ie")         # ties -> tie
    if w.endswith("ves") and len(w) > 4:
        add(w[:-3] + "f")          # wolves -> wolf
        add(w[:-3] + "fe")         # knives -> knife
    if w.endswith("es") and len(w) > 3:
        add(w[:-2])
    if w.endswith("s") and len(w) > 2:
        add(w[:-1])
    if w.endswith("ied") and len(w) > 4:
        add(w[:-3] + "y")          # studied -> study
    if w.endswith("ed") and len(w) > 3:
        add(w[:-1])                # hoped -> hope
        add(w[:-2])                # jumped -> jump
    if w.endswith("ing") and len(w) > 4:
        add(w[:-3])                # doing -> do
        add(w[:-3] + "e")          # hoping -> hope
        add(w[:-4])                # running -> run
    if w.endswith("ly") and len(w) > 4:
        add(w[:-2])                # quickly -> quick
        add(w[:-2] + "le")         # simply -> simple
    if w.endswith("er") and len(w) > 3:
        add(w[:-2])
    if w.endswith("est") and len(w) > 4:
        add(w[:-3])
    return out


def _suggest_more(word: str, base: list[str], limit: int) -> list[str]:
    """fuzzy 结果不足时用可选 symspellpy 补足（去重、base 在前、不超 limit）。"""
    if len(base) >= limit:
        return base
    try:
        from minidict import lemma
        extra = lemma.spell_suggest(word, limit)
    except Exception:
        return base
    out = list(base)
    seen = {normalize(w) for w in out}
    for w in extra:
        key = normalize(w)
        if key and key not in seen:
            seen.add(key)
            out.append(w)
            if len(out) >= limit:
                break
    return out


def file_hash(path: str) -> str:
    """文件 SHA-256（借鉴欧路 DicInfo::calculateHashFromFile：按内容识别词库）。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class DictBase:
    """词库基类：统一接口 lookup(word) -> list[Entry]。"""
    name = "未命名词库"

    def lookup(self, word: str) -> list[Entry]:
        raise NotImplementedError

    def close(self) -> None:
        """释放底层资源（文件句柄等）；幂等，默认空实现，子类按需覆盖。"""
        return None

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        return []

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        """拼写建议（借鉴欧路 Hunspell SuggestMgr 思想，编辑距离近似）。"""
        return []

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        """中文反查：query（含中文）-> [(英文词头, 命中的中文片段)]。"""
        return []

    def warm_zh(self) -> None:
        """预热中文反查加速索引（后台线程空闲时调用；基类无索引，空操作）。"""
        return None

    def __len__(self) -> int:
        return 0


class SimpleDict(DictBase):
    """内存词库：normalized word -> [Entry]，另建中文片段反向索引。"""
    def __init__(self, name: str, entries: list[Entry]):
        self.name = name
        self._data: dict[str, list[Entry]] = {}
        for e in entries:
            self._data.setdefault(normalize(e.word), []).append(e)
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
        w = normalize(word)
        if any(c in w for c in "*?"):  # 通配符查询（借鉴 StrOpt::isWildcardQuery）
            out: list[Entry] = []
            for k in fnmatch.filter(self._keys, w)[:50]:
                out.extend(self._data[k])
            return out
        return self._data.get(w, [])

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        """前缀提示：二分定位，按「短优先 + 字母序」排序（借鉴 DBIndex::Comparor_Rating）。"""
        w = normalize(word)
        if not w:
            return []
        i = bisect.bisect_left(self._keys, w)
        out = []
        for k in self._keys[i:]:
            if not k.startswith(w):
                break
            out.append(k)
        out.sort(key=lambda k: (len(k), k))
        return out[:limit]

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        if any(c in word for c in "*?"):
            return []
        # RapidFuzz 优先（token_set_ratio 对多词查询按词集合计分，
        # 'please on hold' 不会再近出 'leasehold'）；未装则回退 difflib
        base = fuzzy.best_matches(normalize(word), self._keys, limit=limit,
                                  tokenwise=" " in word)
        return _suggest_more(word, base, limit)

    def __len__(self) -> int:
        return sum(len(v) for v in self._data.values())

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        q = query.strip()
        if not q or not HAS_CJK.search(q):
            return []
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        # 1) 精确命中片段：按相关性排序——「主释义行命中」在前，「例句译文」噪声沉底。
        #    Oxford 行式释义里例句译文行以 ◆ 开头：命中点之前同行若出现 ◆，
        #    说明命中的只是例句的中文翻译，不算主释义。
        ranked: list[tuple[tuple[float, int, str], str]] = []
        for w in self._zh.get(q, []):
            best: tuple[float, int, str] | None = None
            for e in self._data.get(normalize(w), []):
                for m in re.finditer(re.escape(q), e.definition):
                    line_start = e.definition.rfind("\n", 0, m.start()) + 1
                    if "◆" in e.definition[line_start:m.start()]:
                        continue
                    cand = (m.start() / max(len(e.definition), 1),
                            len(e.definition), w)
                    if best is None or cand < best:
                        best = cand
            if best is not None:
                ranked.append((best, w))
        ranked.sort(key=lambda x: x[0])
        for _, w in ranked:
            if w.lower() not in seen:
                seen.add(w.lower())
                out.append((w, q))
                if len(out) >= limit:
                    return out
        # 2) 片段子串包含：全部片段 join 成一个大字符串后用 str.find
        #    （C 级速度）+ offsets/bisect 映射回片段；分隔符 '\n' 非 CJK，
        #    纯中文查询不会跨片段误命中。原先逐片段 Python 级 `q in seg`
        #    在几万片段时每次查询要几十毫秒。
        big, offs = self._zh_sub_index()
        pos = 0
        while True:
            p = big.find(q, pos)
            if p < 0:
                break
            pos = p + 1
            i = bisect.bisect_right(offs, p) - 1
            seg = self._zh_keys[i]
            if seg == q:                     # 精确命中已在第 1 步处理
                continue
            for w in self._zh[seg]:
                if w.lower() not in seen:
                    seen.add(w.lower())
                    out.append((w, seg))
                    if len(out) >= limit:
                        return out
        return out

    def _zh_sub_index(self) -> tuple[str, list[int]]:
        """子串包含加速索引（懒构建一次）：大字符串 + 各片段起始偏移。"""
        idx = getattr(self, "_zh_big", None)
        if idx is None:
            keys = self._zh_keys
            big = "\n".join(keys)
            offs: list[int] = []
            pos = 0
            for k in keys:
                offs.append(pos)
                pos += len(k) + 1
            idx = (big, offs)
            self._zh_big = idx               # 整体赋值（GIL 下原子），线程安全
        return idx

    def warm_zh(self) -> None:
        self._zh_sub_index()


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
    """StarDict 词库：读 .ifo（元信息）+ .idx（索引）+ .dict[.dz]（数据）。
    索引进内存，释义按需读取（借鉴 DicLibs::deferLoadLib 懒加载思想）。"""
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
        self._dict_fh = None
        self._iolock = threading.Lock()   # _read_data 的 seek+read 与句柄级位置保护
        # 读 idx：词(NUL) + 4字节偏移 + 4字节大小（大端）
        self._index: dict[str, list[tuple[int, int]]] = {}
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
            self._index.setdefault(normalize(word), []).append((off, size))
            i = j + 9
        self._keys = sorted(self._index)
        self._cache: dict[tuple[int, int], str] = {}

    def _read_data(self, off: int, size: int) -> str:
        key = (off, size)
        if key in self._cache:
            return self._cache[key]
        with self._iolock:
            if self._dict_fh is None:
                self._dict_fh = _open_maybe_gz(self.dict_path)
            self._dict_fh.seek(off)
            raw = self._dict_fh.read(size)
        # StarDict 数据常见 text/plain 或 html，去掉可能的前导类型标记
        text = raw.decode("utf-8", errors="replace")
        text = re.sub(r"^[a-zA-Z0-9_-]{1,20}:\s*", "", text, count=1)
        if len(self._cache) > 256:
            self._cache.clear()
        self._cache[key] = text
        return text

    def lookup(self, word: str) -> list[Entry]:
        w = normalize(word)
        if any(c in w for c in "*?"):
            out: list[Entry] = []
            for k in fnmatch.filter(self._keys, w)[:50]:
                for off, size in self._index.get(k, []):
                    out.append(Entry(k, self._read_data(off, size)))
            return out
        out = []
        for off, size in self._index.get(w, []):
            out.append(Entry(word, self._read_data(off, size)))
        return out

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        w = normalize(word)
        if not w:
            return []
        i = bisect.bisect_left(self._keys, w)
        out = []
        for k in self._keys[i:]:
            if not k.startswith(w):
                break
            out.append(k)
        out.sort(key=lambda k: (len(k), k))
        return out[:limit]

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        if any(c in word for c in "*?"):
            return []
        # RapidFuzz 优先（token_set_ratio 对多词查询按词集合计分，
        # 'please on hold' 不会再近出 'leasehold'）；未装则回退 difflib
        base = fuzzy.best_matches(normalize(word), self._keys, limit=limit,
                                  tokenwise=" " in word)
        return _suggest_more(word, base, limit)

    def close(self) -> None:
        """关闭 .dict[.dz] 数据句柄；幂等，重复调用安全。"""
        fh = getattr(self, "_dict_fh", None)
        if fh is not None and not fh.closed:
            fh.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def __len__(self) -> int:
        return len(self._keys)


# ---------- MDX（借鉴欧路 LibMdx：自建词索引 + 释义按需解压） ----------

_MDX_TAG = re.compile(rb'(\w+)="(.*?)"', re.DOTALL)
_MDX_LINK = re.compile(r"^@@@LINK=(.+?)\s*$")
_HTML_BR = re.compile(r"<br\s*/?>|</p\s*>|</div\s*>|</li\s*>|</tr\s*>", re.I)
_HTML_TAG = re.compile(r"<[^>]+>")


def _mdx_html_to_text(s: str) -> str:
    """MDX 词条多为 HTML 片段，转成 MiniDict 文本渲染器友好的多行文本。"""
    s = _HTML_BR.sub("\n", s)
    # 剥标签时以空格占位（<i>put</i> her 剥成 puther 是丢词 bug），随后压缩多空格
    s = _HTML_TAG.sub(" ", s)
    s = re.sub(r" {2,}", " ", s)
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'),
                 ("&nbsp;", " "), ("&#39;", "'"), ("&amp;", "&")):
        s = s.replace(a, b)
    lines = [ln.strip() for ln in s.split("\n")]
    return "\n".join(ln for ln in lines if ln)


class MdxDict(DictBase):
    """MDX v1/v2 词库（zlib/无压缩块；LZO 压缩或加密文件给出明确提示）。
    只在内存里建词索引（词 -> 记录块内偏移），释义按需解压读取。"""
    def __init__(self, path: str, name: str | None = None):
        self.name = name or os.path.splitext(os.path.basename(path))[0]
        self._path = path
        self._fh = open(path, "rb")
        # 单句柄 I/O 锁：_read_record/_build_record_map/read_bytes 共享 self._fh
        # 做 seek+read，位置是句柄级状态；后台中文索引预热线程（app._warm_zh）
        # 与前台查词并发时交错 seek 会让释义读到错位内容。锁只包文件读段，
        # 解压/缓存命中不持锁不拖慢 UI。
        self._iolock = threading.Lock()
        self._block_cache: dict[int, bytes] = {}   # 块号 -> 解压后内容（小缓存）
        self._parse_header()
        self._build_index()
        # 同目录同名资源包 / 样式表（zip 导入已解出，此前一直「备用」未用）：
        # .mdd 存词条 HTML 引用的图片/音频/CSS 资源，富文本渲染按需读取
        # （MddDict 是本类的资源子类，不递归挂载自身）
        self._mdd = None
        self.css = ""
        if isinstance(self, MddDict):
            return
        base = os.path.splitext(path)[0]
        if os.path.exists(base + ".mdd"):
            try:
                self._mdd = MddDict(base + ".mdd")
            except Exception:
                self._mdd = None
        try:
            with open(base + ".css", "r", encoding="utf-8", errors="replace") as f:
                self.css = f.read()
        except OSError:
            pass

    def resource(self, key: str) -> bytes | None:
        """按 HTML 引用取 MDD 资源字节（图片/音频）。大小写与路径分隔符
        不敏感（MDX 各家写法不一：/a.png、\\a.png、/Oxford8/img/a.png）。
        MDD 未命中时对 .css 请求回退磁盘挂载的主样式表：词条 HTML 的
        <link href="O8C.css"> 与 MDD 内样式表（OCD.css 等）名字常不一致，
        只查 MDD 会让整套词典 CSS 落空、版式塌成一段（实测 O8C 踩坑）。
        无 MDD 且无 CSS 命中返回 None（渲染层显示占位）。"""
        if not key:
            return None
        if self._mdd is not None:
            try:
                data = self._mdd.resource(key)
            except Exception:
                data = None
            if data:
                return data
        if key.lower().endswith(".css") and self.css:
            return self.css.encode("utf-8")
        return None

    # ----- 头部 -----
    def _parse_header(self):
        f = self._fh
        header_size = struct.unpack(">I", f.read(4))[0]
        header_bytes = f.read(header_size)
        adler = struct.unpack("<I", f.read(4))[0]
        if adler != zlib.adler32(header_bytes) & 0xFFFFFFFF:
            raise ValueError("MDX 头部校验失败（文件损坏）")
        text = header_bytes[:-2].decode("utf-16-le", errors="replace")
        self.header = {k.decode(): v.decode() for k, v in _MDX_TAG.findall(text.encode("utf-8"))}
        self._version = float(self.header.get("GeneratedByEngineVersion", "1.0"))
        self._num_fmt = ">Q" if self._version >= 2.0 else ">I"
        self._num_w = 8 if self._version >= 2.0 else 4
        enc = (self.header.get("Encoding") or "UTF-16").upper()
        # 空串视同 UTF-16（MDD 普遍留空，key 路径按标准为 UTF-16；
        # get 默认值对「key 存在但为空」无效，实测 O8C.mdd 踩坑）
        self._enc = {"GBK": "GB18030", "GB2312": "GB18030"}.get(enc, enc)
        enc_flag = self.header.get("Encrypted", "0")
        try:
            self._encrypt = 0 if enc_flag in ("No", "0") else (1 if enc_flag == "Yes" else int(enc_flag))
        except ValueError:
            self._encrypt = 0
        self._key_block_offset = f.tell()
        if self._encrypt:
            raise ValueError("该 MDX 文件启用了加密（Encrypted），MiniDict 不支持加密词库")

    def _read_number(self, f) -> int:
        return struct.unpack(self._num_fmt, f.read(self._num_w))[0]

    # ----- 词索引 -----
    def _build_index(self):
        f = self._fh
        f.seek(self._key_block_offset)
        if self._version >= 2.0:
            block = f.read(8 * 5)
            num_key_blocks, self._num_entries, _, key_block_info_size, key_block_size = \
                struct.unpack(">5Q", block)
            adler = struct.unpack(">I", f.read(4))[0]
            if adler != zlib.adler32(block) & 0xFFFFFFFF:
                raise ValueError("MDX 关键区块校验失败")
        else:
            num_key_blocks, self._num_entries, key_block_info_size, key_block_size = \
                struct.unpack(">4I", f.read(4 * 4))
        key_block_info = f.read(key_block_info_size)
        sizes = self._decode_key_block_info(key_block_info)
        key_block_compressed = f.read(key_block_size)
        self._record_block_offset = f.tell()
        # 解出词 -> 记录偏移
        self._keys: list[str] = []                 # 归一化词，有序
        self._index: dict[str, list[int]] = {}     # 归一化词 -> [记录起始偏移]
        self._starts: list[int] = []               # 与 _keys 对齐的记录偏移（用于定位块）
        i = 0
        for comp_size, decomp_size in sizes:
            kb = self._decompress(key_block_compressed[i:i + comp_size], decomp_size)
            i += comp_size
            self._split_key_block(kb)

    def _decode_key_block_info(self, info: bytes) -> list[tuple[int, int]]:
        if self._version >= 2.0:
            if info[:4] != b"\x02\x00\x00\x00":
                raise ValueError("MDX 关键区索引块异常")
            if self._encrypt & 0x02:
                raise ValueError("该 MDX 关键区索引加密（Encrypted=2），MiniDict 不支持")
            info = zlib.decompress(info[8:])
        out = []
        i = 0
        text_term = 1 if self._version >= 2.0 else 0
        byte_w = 2 if self._version >= 2.0 else 1
        while i < len(info):
            i += self._num_w                      # 块内词条数（跳过）
            head_size = struct.unpack(">H" if self._version >= 2.0 else ">B", info[i:i + byte_w])[0]
            i += byte_w
            i += (head_size + text_term) * (2 if self._enc == "UTF-16" else 1)
            tail_size = struct.unpack(">H" if self._version >= 2.0 else ">B", info[i:i + byte_w])[0]
            i += byte_w
            i += (tail_size + text_term) * (2 if self._enc == "UTF-16" else 1)
            comp = self._read_number_from(info, i); i += self._num_w
            decomp = self._read_number_from(info, i); i += self._num_w
            out.append((comp, decomp))
        return out

    def _read_number_from(self, buf: bytes, i: int) -> int:
        return struct.unpack(self._num_fmt, buf[i:i + self._num_w])[0]

    @staticmethod
    def _decompress(block: bytes, decomp_size: int) -> bytes:
        btype = block[:4]
        if btype == b"\x00\x00\x00\x00":
            return block[8:]
        if btype == b"\x02\x00\x00\x00":
            return zlib.decompress(block[8:])
        if btype == b"\x01\x00\x00\x00":
            raise ValueError("该 MDX 使用 LZO 压缩，需要 python-lzo 支持，MiniDict 暂不包含")
        raise ValueError("未知的 MDX 压缩类型")

    def _split_key_block(self, kb: bytes):
        w = self._num_w
        enc = self._enc
        delim = b"\x00\x00" if enc == "UTF-16" else b"\x00"
        step = 2 if enc == "UTF-16" else 1
        i = 0
        if not hasattr(self, "_start_word"):
            self._start_word: dict[int, str] = {}
        while i < len(kb):
            start = struct.unpack(self._num_fmt, kb[i:i + w])[0]
            j = i + w
            while j < len(kb) and kb[j:j + step] != delim:
                j += step
            word = kb[i + w:j].decode(enc, errors="replace").strip()
            self._index.setdefault(normalize(word), []).append(start)
            self._keys.append(normalize(word))
            self._starts.append(start)
            self._start_word.setdefault(start, word)
            i = j + step

    # ----- 记录块（懒加载） -----
    def _build_record_map(self):
        if hasattr(self, "_rec_blocks"):
            return
        with self._iolock:
            f = self._fh
            f.seek(self._record_block_offset)
            num_blocks = self._read_number(f)
            self._read_number(f)  # 总词条数（与 _num_entries 一致，跳过）
            f.read(self._num_w)   # record_block_info_size（跳过）
            f.read(self._num_w)   # record_block_size（跳过）
            self._rec_blocks = []  # (文件偏移, comp_size, 解压后起始偏移, 解压后长度)
            # 记录区布局：4×8 字节头 → 连续的 info 表（num_blocks 对 comp/decomp）
            # → 紧接的块数据。info 表内不能按 comp 跳步（早期实现误把表当数据，
            # 第 2 块起偏移全飞，lookup 报 seek 溢出）。
            sizes = [(self._read_number(f), self._read_number(f))
                     for _ in range(num_blocks)]
            data_off = f.tell()                      # 第一个块数据的文件偏移
        decomp_base = 0
        for comp, decomp in sizes:
            self._rec_blocks.append((data_off, comp, decomp_base, decomp))
            data_off += comp
            decomp_base += decomp

    def _read_record(self, start: int, end: int, raw: bool = False) -> str:
        """读取记录：默认返回纯文本（_mdx_html_to_text 转换）；raw=True 返回
        原始 HTML（富文本渲染用）。同一块有 _block_cache，两种取法代价一致。"""
        self._build_record_map()
        # 定位块
        bi = bisect.bisect_right(self._rec_blocks, start, key=lambda b: b[2]) - 1
        if bi < 0 or not (start < self._rec_blocks[bi][2] + self._rec_blocks[bi][3]):
            return ""
        pos = bi
        foff, comp, dstart, dlen = self._rec_blocks[pos]
        with self._iolock:    # seek+read 与块缓存更新整段持锁（前后台共享句柄）
            if pos not in self._block_cache:
                self._fh.seek(foff)
                raw_bytes = self._fh.read(comp)
                data = self._decompress(raw_bytes, dlen)
                if len(self._block_cache) > 4:
                    self._block_cache.clear()
                self._block_cache[pos] = data
            data = self._block_cache[pos]
        text = data[start - dstart:min(end - dstart, dlen)].decode(self._enc, errors="replace")
        text = text.strip("\x00").strip()
        return text if raw else _mdx_html_to_text(text)

    # ----- 统一接口 -----
    def lookup(self, word: str, _depth: int = 0) -> list[Entry]:
        w = normalize(word)
        if any(c in w for c in "*?"):
            out: list[Entry] = []
            for k in fnmatch.filter(self._keys, w)[:50]:
                out.extend(self.lookup(k, _depth))
            return out
        out = []
        starts = self._index.get(w, [])
        for start in starts:
            end = self._end_for(start)
            html = self._read_record(start, end, raw=True)
            text = _mdx_html_to_text(html)
            m = _MDX_LINK.match(text)
            if m and _depth < 3:  # 跳转词条（@@@LINK=...）
                return self.lookup(m.group(1), _depth + 1)
            extra = {"html": html} if html and _HTML_TAG.search(html) else {}
            out.append(Entry(word, text, extra))
        return out

    def _end_for(self, start: int) -> int:
        # 同一记录偏移可能对应多词（同词多块）；取紧随其后且大于 start 的最小偏移
        import bisect as _b
        idx = _b.bisect_right(self._starts, start)
        if idx < len(self._starts):
            return self._starts[idx]
        self._build_record_map()
        return self._rec_blocks[-1][2] + self._rec_blocks[-1][3]

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        w = normalize(word)
        if not w:
            return []
        i = bisect.bisect_left(self._keys, w)
        out = []
        for k in self._keys[i:]:
            if not k.startswith(w):
                break
            out.append(k)
        out.sort(key=lambda k: (len(k), k))
        return out[:limit]

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        if any(c in word for c in "*?"):
            return []
        # RapidFuzz 优先（token_set_ratio 对多词查询按词集合计分，
        # 'please on hold' 不会再近出 'leasehold'）；未装则回退 difflib
        base = fuzzy.best_matches(normalize(word), self._keys, limit=limit,
                                  tokenwise=" " in word)
        return _suggest_more(word, base, limit)

    def _zh_fallback(self) -> list[tuple[str, str]]:
        """降级缓存：前 5000 词条文本只解码一次，之后每次查询做子串扫描。
        全量索引就绪前（或构建失败时）用这份缓存，避免阻塞 UI 线程。"""
        cache = []
        for k in self._keys[:5000]:
            for start in self._index.get(k, []):
                try:
                    text = self._read_record(start, self._end_for(start))
                except Exception:
                    continue
                if HAS_CJK.search(text):
                    cache.append((self._word_of(start), text))
        return cache

    def _zh_texts(self) -> list[tuple[str, str]]:
        """中文反查文本缓存：先触发后台全量构建（非阻塞），构建完成前返回
        前 5000 词条的降级缓存；构建完成后 _zh_text_cache 整体替换为全量。"""
        self._zh_ensure_full()
        cache = getattr(self, "_zh_text_cache", None)
        if cache is None:
            cache = self._zh_fallback()
            self._zh_text_cache = cache       # 整体赋值，线程安全
        return cache

    def _zh_ensure_full(self) -> None:
        """非阻塞排程：全量索引未就绪且未排程时，起后台线程构建。"""
        if getattr(self, "_zh_full_ready", False) or getattr(self, "_zh_build_started", False):
            return
        self._zh_build_started = True          # GIL 下原子，避免重复排程
        threading.Thread(target=self._zh_build_full, daemon=True).start()

    def _zh_build_full(self) -> None:
        """磁盘缓存命中则直接加载；否则遍历全部去重词条构建全量索引并落盘。
        任何失败都保留当前（前 5000）缓存，功能不退化。"""
        key = None
        cache_path = None
        try:
            key = file_hash(self._path)[:16]
            cache_path = os.path.join(_zh_cache_dir(), key + ".json")
        except Exception:
            pass
        # 1) 缓存命中：直接加载（文件缺失/损坏/JSON 解析失败静默回退重建）
        if cache_path:
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if (isinstance(data, dict) and data.get("version") == 1
                        and data.get("key") == key and isinstance(data.get("items"), list)):
                    items = [(x[0], x[1]) for x in data["items"]
                             if isinstance(x, list) and len(x) == 2]
                    self._zh_text_cache = items     # 整体赋值，线程安全
                    self._zh_full_ready = True
                    return
            except Exception:
                pass
        # 2) 全量构建：遍历全部 _keys（去重词条），筛含 CJK 的
        try:
            items: list[tuple[str, str]] = []
            seen: set[str] = set()
            for k in self._keys:
                if k in seen:
                    continue
                seen.add(k)
                for start in self._index.get(k, []):
                    try:
                        text = self._read_record(start, self._end_for(start))
                    except Exception:
                        continue
                    if HAS_CJK.search(text):
                        items.append((self._word_of(start), text))
        except Exception:
            return                              # 保持前 5000 缓存，不退化
        self._zh_text_cache = items             # 整体赋值，线程安全
        self._zh_full_ready = True
        # 3) 落盘（原子写：.tmp + os.replace）
        if cache_path and key:
            try:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                _atomic_save_json(cache_path,
                                  {"version": 1, "key": key, "items": items}, 1)
            except Exception:
                pass                            # 写缓存失败不影响查询

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        # MDX 词库通常较大：索引就绪后扫描全量词条，否则用前 5000 词条降级
        q = query.strip()
        if not q or not HAS_CJK.search(q):
            return []
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for w, text in self._zh_texts():
            if q in text and w and w.lower() not in seen:
                seen.add(w.lower())
                out.append((w, q))
                if len(out) >= limit:
                    return out
        return out

    def warm_zh(self) -> None:
        """预热中文反查全量索引（同步完成缓存加载或全量解码）。

        app.py 的 _warm_zh 已在后台线程调用本方法；从 UI 线程直接调用会阻塞
        数秒（首次全量解码），请勿在 UI 线程直接调用。UI 线程的查询走
        _zh_texts()：它只触发后台构建并立即返回前 5000 词条的降级缓存。
        """
        if getattr(self, "_zh_full_ready", False):
            return
        self._zh_build_started = True
        self._zh_build_full()

    def _word_of(self, start: int) -> str:
        return self._start_word.get(start, "")

    def close(self) -> None:
        """关闭 .mdx 文件句柄；幂等，重复调用安全。"""
        fh = getattr(self, "_fh", None)
        if fh is not None and not fh.closed:
            fh.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def __len__(self) -> int:
        return self._num_entries


class MddDict(MdxDict):
    """MDD 资源包：容器格式与 MDX 完全一致，但 key 是资源路径（图片/音频/
    CSS 等），记录区是文件原始字节而非文本。只提供按需 resource() 读取，
    不参与查词管线（不暴露 lookup/prefix/suggest）。"""

    def __init__(self, path: str, name: str | None = None):
        super().__init__(path, name)
        # 资源路径索引：归一化（小写、\ 与 / 统一、去前导分隔符）-> [记录偏移]
        # MDX 各家 HTML 引用写法不一，路径与文件名两种形态都要能命中
        self._res_index: dict[str, list[int]] = {}
        for start, word in self._start_word.items():
            norm = self._norm_res_key(word)
            if norm:
                self._res_index.setdefault(norm, []).append(start)
                base = norm.rsplit("/", 1)[-1]
                self._res_index.setdefault(base, []).append(start)

    @staticmethod
    def _norm_res_key(key: str) -> str:
        return (key or "").replace("\\", "/").lstrip("/").lower().strip()

    def resource(self, key: str) -> bytes | None:
        """按 HTML 引用读取资源字节；未命中返回 None。"""
        for probe in dict.fromkeys([self._norm_res_key(key),
                                    self._norm_res_key(os.path.basename(key or ""))]):
            for start in self._res_index.get(probe, []):
                try:
                    data = self.read_bytes(start, self._end_for(start))
                    if data:
                        return data
                except Exception:
                    continue
        return None

    def read_bytes(self, start: int, end: int) -> bytes:
        """记录区按原始字节读取（不 decode、不去 \x00——资源是二进制）。"""
        self._build_record_map()
        bi = bisect.bisect_right(self._rec_blocks, start, key=lambda b: b[2]) - 1
        if bi < 0 or not (start < self._rec_blocks[bi][2] + self._rec_blocks[bi][3]):
            return b""
        pos = bi
        foff, comp, dstart, dlen = self._rec_blocks[pos]
        with self._iolock:    # 与 _read_record 同一把句柄锁（资源读取与查词并发）
            if pos not in self._block_cache:
                self._fh.seek(foff)
                data = self._decompress(self._fh.read(comp), dlen)
                if len(self._block_cache) > 8:
                    self._block_cache.clear()      # 图片字节大，缓存上限稍放宽
                self._block_cache[pos] = data
            data = self._block_cache[pos]
        return data[start - dstart:min(end - dstart, dlen)]

    # ----- 资源包不参与查词：三个查词接口全部封死 -----
    def lookup(self, word: str, _depth: int = 0) -> list[Entry]:
        return []

    def prefix(self, word: str, limit: int = 20) -> list[str]:
        return []

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        return []

    def search_zh(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        return []


# ---------- JSON 持久化辅助（原子写 + 损坏恢复） ----------

def _atomic_save_json(path: str, data, indent: int) -> None:
    """先写同目录 .tmp 文件，再 os.replace 原子替换正式文件。

    写入失败时清理临时文件，绝不留下半截的正式文件。
    """
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise


def _load_json_list(path: str) -> list:
    """读 JSON 列表；文件不存在或内容损坏时返回空列表。

    解析失败（或内容非列表）视为损坏：原文件改名为 .corrupt-<时间戳> 保留，
    改名失败也静默；内存保持空，下次 _save 会重建。
    """
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except Exception:
        pass
    try:
        os.replace(path, "%s.corrupt-%d" % (path, int(time.time() * 1000)))
    except Exception:
        pass
    return []


# ---------- 查词历史（借鉴欧路 CustomizeSQL 历史，轻量 JSON 版） ----------

class History:
    """查词历史：追加式 JSON 持久化，保留最近 max_keep 条。"""

    def __init__(self, path: str, max_keep: int = 1000):
        self.path = path
        self.max_keep = max_keep
        self._items: list[dict] = []
        self._load()

    def _load(self):
        self._items = [x for x in _load_json_list(self.path)
                       if isinstance(x, dict) and x.get("word")]

    def _save(self):
        _atomic_save_json(self.path, self._items, 1)

    def add(self, word: str):
        word = word.strip()
        if not word:
            return
        if self._items and self._items[-1]["word"] == word:
            return  # 连续重复不记
        self._items.append({"word": word, "time": time.strftime("%Y-%m-%d %H:%M:%S")})
        if len(self._items) > self.max_keep:
            self._items = self._items[-self.max_keep:]
        self._save()

    def recent(self, n: int = 100) -> list[dict]:
        return list(reversed(self._items[-n:]))

    def clear(self):
        self._items = []
        self._save()

    def __len__(self) -> int:
        return len(self._items)


# ---------- 我的单词（生词本，持久化） ----------

class MyWords:
    """用户收藏的单词列表，JSON 持久化，保持加入顺序。"""

    def __init__(self, path: str):
        self.path = path
        self._words: list[str] = []
        self._load()

    def _load(self):
        self._words = [str(w) for w in _load_json_list(self.path)]

    def _save(self):
        _atomic_save_json(self.path, self._words, 2)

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
    if p.endswith(".mdx"):
        return MdxDict(path)
    if p.endswith(".json"):
        return load_json(path)
    if p.endswith(".csv"):
        return load_csv(path)
    if p.endswith(".tsv") or p.endswith(".txt"):
        return load_txt(path)
    if p.endswith(".dic"):
        # Hunspell .dic（带 .aff 词缀规则）走词缀引擎；否则当纯文本词表
        if os.path.exists(os.path.splitext(path)[0] + ".aff"):
            from minidict.affix import HunspellDict
            return HunspellDict(path)
        return load_txt(path)
    raise ValueError(f"不支持的词库格式：{os.path.splitext(path)[1]}")
