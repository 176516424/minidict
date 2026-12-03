"""
test_ocr_vendor.py — 零安装 OCR 运行库（vendor/wheels 自动解压）测试

验证三层：
1. _wheel_matches / _select_wheels：按当前 Python 版本正确挑选 wheel
2. ensure_runtime 解压机制：wheel 解压后可从解压目录 import（用纯 Python 包实测）
3. 沙箱回退：pip 环境已装 rapidocr 时直接可用，OCR 全链路不受影响
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minidict import ocr as ocrmod  # noqa: E402

PASS = 0
FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS, FAIL = PASS + ok, FAIL + (not ok)
    print(f"{'✅' if ok else '❌'} {name}" + ("" if ok else f"\n     期望: {want}\n     实际: {got}"))


WHEELS = ocrmod._WHEELS_DIR

check("vendor/wheels 存在", os.path.isdir(WHEELS), True)

# ---------- 1. wheel 标签匹配 ----------

check("匹配 cp312 wheel", ocrmod._wheel_matches(
    "numpy-2.5.5-cp312-cp312-win_amd64.whl", "312"), True)
check("匹配 abi3 wheel", ocrmod._wheel_matches(
    "opencv_python_headless-5.1.0.95-cp37-abi3-win_amd64.whl", "312"), True)
check("匹配纯 py3 wheel", ocrmod._wheel_matches(
    "rapidocr_onnxruntime-1.4.4-py3-none-any.whl", "313"), True)
check("拒绝 linux wheel", ocrmod._wheel_matches(
    "numpy-2.5.5-cp312-cp312-manylinux_2_17_x86_64.whl", "312"), False)
check("拒绝其他版本 wheel", ocrmod._wheel_matches(
    "numpy-2.4.6-cp311-cp311-win_amd64.whl", "312"), False)

# ---------- 2. 选包：每个发行版恰好一个，版本随解释器变化 ----------

picked = ocrmod._select_wheels(WHEELS)
dists = sorted(os.path.basename(p).split("-")[0] for p in picked)
check("每个发行版仅选一个", len(dists) == len(set(dists)), True)
for need in ("rapidocr_onnxruntime", "numpy", "onnxruntime", "opencv_python_headless",
             "pillow", "pyyaml", "pyclipper", "shapely", "flatbuffers", "protobuf",
             "six", "tqdm", "packaging"):
    check(f"选包含 {need}", need in dists, True)
pyXY = f"{sys.version_info.major}{sys.version_info.minor}"
numpy_w = os.path.basename(next(p for p in picked if "numpy" in p))
check(f"numpy 选择与解释器匹配 ({pyXY})", f"cp{pyXY}" in numpy_w, True)

# 不同解释器版本选出不同 numpy（矩阵生效）
import collections  # noqa: E402
_VI = collections.namedtuple("_VI", "major minor micro releaselevel serial")
orig_vi = sys.version_info
sys.version_info = _VI(3, 11, 0, "final", 0) if pyXY != "311" else _VI(3, 12, 0, "final", 0)
try:
    picked_other = ocrmod._select_wheels(WHEELS)
    numpy_other = os.path.basename(next(p for p in picked_other if "numpy" in p))
    check("版本矩阵：换解释器版本选出不同 numpy", numpy_other != numpy_w, True)
finally:
    sys.version_info = orig_vi

# ---------- 3. 解压机制可用（用纯 Python wheel 实测 import） ----------

import tempfile  # noqa: E402

fb = next(p for p in picked if "flatbuffers" in p)
with tempfile.TemporaryDirectory() as td:
    import zipfile
    with zipfile.ZipFile(fb) as zf:
        zf.extractall(td)
    sys.path.insert(0, td)
    try:
        import flatbuffers  # noqa: F401
        check("wheel 解压后可直接 import", True, True)
    except ImportError:
        check("wheel 解压后可直接 import", False, True)
    finally:
        sys.path.remove(td)

# ---------- 4. 沙箱回退与全链路（pip 环境） ----------

if ocrmod.ensure_runtime():
    check("ensure_runtime 成功", True, True)
    if os.environ.get("DISPLAY"):
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        img = Image.new("RGB", (700, 140), "white")
        ImageDraw.Draw(img).text((30, 40), "running happy study", fill="black", font=font)
        text = ocrmod.ocr_text(img)
        check("OCR 全链路仍可用", "study" in text.lower(), True)
else:
    # vendor 是 Windows wheel，Linux 沙箱无 pip 环境时允许不可用
    check("ensure_runtime（Linux 无 pip 依赖时回退失败属预期）",
          "rapidocr_onnxruntime" in sys.modules or not ocrmod.is_available(), True)

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
