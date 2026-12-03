"""
test_ocr.py — 截图取词（离线 OCR）测试

链路：选区 -> grab_screen -> RapidOCR 离线识别 -> 查词管线
依赖 rapidocr-onnxruntime + pillow（未安装时跳过）。
需要图形环境（Xvfb）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict import ocr as ocrmod  # noqa: E402

if not ocrmod.is_available():
    print("[跳过] 未安装 rapidocr-onnxruntime")
    sys.exit(0)
if not os.environ.get("DISPLAY"):
    print("[跳过] 无图形环境（DISPLAY 未设置）")
    sys.exit(0)

import tkinter as tk  # noqa: E402

from minidict import app as md  # noqa: E402
from minidict.affix import HunspellDict  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


# ---------- 1. 引擎层 ----------

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

font = None
for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
    if os.path.exists(p):
        font = ImageFont.truetype(p, 40)
        break
if font is None:
    font = ImageFont.load_default()

img = Image.new("RGB", (900, 160), "white")
d = ImageDraw.Draw(img)
d.text((30, 40), "running happy study", fill="black", font=font)

check("OCR 引擎可用", ocrmod.is_available(), True)
lines = ocrmod.ocr_image(img)
check("OCR 识别出行", len(lines) >= 1, True)
text = ocrmod.ocr_text(img)
check("OCR 识别出 study", "study" in text.lower(), True)
check("OCR 识别出 running", "running" in text.lower(), True)

# ---------- 2. 屏幕抓取 ----------

full = ocrmod.grab_screen()
check("grab_screen 全屏", full.size[0] > 0 and full.size[1] > 0, True)

# ---------- 3. GUI 链路：渲染文字到屏幕 -> 选区抓图 -> OCR -> 查词 ----------

root = tk.Tk()
root.withdraw()
app = md.MiniDictApp(root)
app.dicts = [md.load_csv("assets/builtin.csv", name="内置"),
             HunspellDict(os.path.join("tests", "fixtures", "en_US.dic"), name="en_US 词缀")]
app._metas = [{"enabled": True}, {"enabled": True}]
root.update_idletasks()
root.update()


def wait_snip():
    """OCR 已移到后台线程：驱动主线程轮询直到结果回填完毕。"""
    end = time.time() + 30
    while getattr(app, "_snip_inflight", 0) > 0 and time.time() < end:
        root.update()
        time.sleep(0.01)
    root.update()

demo = tk.Toplevel(root)
demo.wm_geometry("800x200+100+100")
lbl = tk.Label(demo, text="study v./n. study; research",
               font=("DejaVu Sans", 36), bg="white", fg="black")
lbl.pack(fill="both", expand=True)
root.update_idletasks()
root.update()

# 直接调 _snip_ocr（模拟选区完成后），bbox 覆盖 demo 窗口（文字垂直居中）
bbox = (100, 100, 900, 300)
app._snip_ocr(bbox)
wait_snip()
entry_text = app.var.get()
result_head = app.text.get("1.0", "end").strip().split("\n")[0]
check("截图取词: 输入框填入识别词", entry_text in ("study", "running", "happy", "research"), True)
check("截图取词: 结果区给出词条", "未找到" not in result_head, True)

# 未安装依赖时的降级提示（模拟）
app.status.config(text="", foreground="#555555")
demo.destroy()
root.destroy()

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
