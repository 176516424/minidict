# -*- coding: utf-8 -*-
"""test_logprivacy.py — 划词/截图日志隐私控制测试。

覆盖：详细日志开关（关闭后 begin 静默、正在进行的 run 立即停写）、
clear_files 清理入口（文本日志 + crops 选区图）。脚本式（自带 PASS/FAIL）。
日志目录 monkeypatch 到临时目录，不污染仓库根 logs/。
"""

from _test_bootstrap import configure_console
configure_console()
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from minidict import sellog, sniplog  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += not ok
    print(("PASS" if ok else "FAIL"), name,
          "" if ok else f"-> {got!r} (want {want!r})")


def check_true(name, cond):
    check(name, bool(cond), True)


tmp = tempfile.mkdtemp(prefix="minidict-logpriv-")
sellog._DIR = os.path.join(tmp, "select")
sniplog._DIR = os.path.join(tmp, "snip")
sniplog._CROPS = os.path.join(sniplog._DIR, "crops")

print("== sellog 详细日志开关 ==")
check_true("默认开启", sellog.is_enabled())
run = sellog.begin()
check_true("开启时 begin 返回 run id", bool(run))
sellog.log("clip_preview", text="secret text")
sellog.end()
files = os.listdir(sellog._DIR)
check_true("开启时日志落盘", len(files) == 1 and files[0].endswith(".log"))
body = open(os.path.join(sellog._DIR, files[0]), encoding="utf-8").read()
check_true("日志含文本预览（即敏感内容）", "secret text" in body)

sellog.set_enabled(False)
check("关闭后 begin 静默返回 None", sellog.begin(), None)
check_true("关闭后 log 不写盘", sellog.log("x", text="y") is None
           and len(os.listdir(sellog._DIR)) == 1)

sellog.set_enabled(True)
run2 = sellog.begin()               # 造一个未 end 的悬空 run
sellog.set_enabled(False)
check_true("开关关闭立即终止在飞 run", sellog.current() is None)
sellog.set_enabled(True)

print("== sellog clear_files ==")
before = len(os.listdir(sellog._DIR))
n = sellog.clear_files()
check("清空划词日志文件数", n, before)
check("清空后目录为空", os.listdir(sellog._DIR), [])

print("== sniplog 详细日志开关 ==")
check_true("默认开启", sniplog.is_enabled())
run3 = sniplog.begin()
check_true("开启时 begin 返回 run id", bool(run3))
sniplog.log("decision", raw="ocr text")
sniplog.end()
check_true("开启时日志落盘", len(os.listdir(sniplog._DIR)) == 1)

sniplog.set_enabled(False)
check("关闭后 begin 静默返回 None", sniplog.begin(), None)

# crops：关闭时 save_crop 静默（begin 没开 run）
class _FakeCrop:
    def save(self, path):
        with open(path, "wb") as f:
            f.write(b"fake image data")


img = _FakeCrop()
check("关闭后 save_crop 静默", sniplog.save_crop(img), None)
sniplog.set_enabled(True)
run4 = sniplog.begin()
path = sniplog.save_crop(img)
check_true("开启时选区图落盘", bool(path) and os.path.exists(path))
sniplog.end()

print("== sniplog clear_files ==")
n2 = sniplog.clear_files()
check("清空截图日志（1 日志 + 1 选区图）", n2, 2)
check("crops 目录清空", os.listdir(sniplog._CROPS), [])
check("文本日志清空",
      [f for f in os.listdir(sniplog._DIR) if f.endswith(".log")], [])

# 复位默认状态，避免影响其他测试/后续运行
sellog.set_enabled(True)
sniplog.set_enabled(True)

print(f"\n结果：{PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
