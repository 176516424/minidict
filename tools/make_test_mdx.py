# 构造一个最小合法的 MDX v2 (UTF-16, zlib) 文件用于验证 MdxDict 解析器
import struct, zlib

entries = [
    ("apple",  "n. 苹果<br>a fruit that grows on trees"),
    ("run",    "v. 跑；运行<br>to move fast on foot"),
    ("dictionary", "n. 词典<br>a book that lists words"),
    ("apple pie",  "n. 苹果派"),
]
entries.sort(key=lambda x: x[0].lower())

# 记录块
defs = []
offsets = []
pos = 0
for w, d in entries:
    b = d.encode("utf-16-le") + b"\x00\x00"
    offsets.append(pos); defs.append(b); pos += len(b)
record_data = b"".join(defs)
rec_comp = b"\x02\x00\x00\x00" + struct.pack(">I", zlib.adler32(record_data) & 0xFFFFFFFF) + zlib.compress(record_data)
rec_info = struct.pack(">QQ", len(rec_comp), len(record_data))
record_section = struct.pack(">QQQQ", 1, len(entries), len(rec_info), len(rec_comp)) + rec_info + rec_comp

# 关键块（词 -> 记录偏移），UTF-16 编码 NUL 结尾
kb = b""
for (w, _), off in zip(entries, offsets):
    kb += struct.pack(">Q", off) + w.encode("utf-16-le") + b"\x00\x00"
kb_comp = b"\x02\x00\x00\x00" + struct.pack(">I", zlib.adler32(kb) & 0xFFFFFFFF) + zlib.compress(kb)
# 关键块索引: num_entries u64, head_size u16(0), tail_size u16(0), comp u64, decomp u64
kbi = struct.pack(">QHHQQ", len(entries), 0, 0, len(kb_comp), len(kb))
kbi_comp = b"\x02\x00\x00\x00" + struct.pack(">I", zlib.adler32(kbi) & 0xFFFFFFFF) + zlib.compress(kbi)
key_section = struct.pack(">5Q", 1, len(entries), len(kbi), len(kbi_comp), len(kb_comp))
key_section += struct.pack(">I", zlib.adler32(key_section) & 0xFFFFFFFF)
key_section += kbi_comp + kb_comp

# 头部
header_text = '<Dict GeneratedByEngineVersion="2.0" Title="测试词库" Encoding="UTF-16" Encrypted="0" />\r\n\x00'
header_bytes = header_text.encode("utf-16-le")
out = struct.pack(">I", len(header_bytes)) + header_bytes + struct.pack("<I", zlib.adler32(header_bytes) & 0xFFFFFFFF)
out += key_section + record_section
open("/tmp/test.mdx", "wb").write(out)
print("写入 /tmp/test.mdx", len(out), "bytes")
