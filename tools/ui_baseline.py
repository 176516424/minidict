"""UI-00 基线截图工具：跑起 MiniDict 主窗，对代表性状态逐一截图。

用法（Windows，需图形环境）:
    python tools/ui_baseline.py [--out docs/ui-baseline]

固定测试查询词（写死以保证前后对比内容一致）:
    hit:        apple      （O8C 富文本 + Oxford8.csv 多库命中）
    miss/sugg:  applee     （未命中 + 拼写建议）
    sentence:   please on hold   （句子组合视图）
截图直接覆盖输出目录，供 UI 改造前后对照。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import ImageGrab  # noqa: E402

WELCOME = "welcome"
FIXED = {
    "01-welcome": None,
    "02-hit-apple": "apple",
    "03-miss-suggest": "applee",
    "04-sentence": "please on hold",
}


def _dpi() -> int:
    try:
        return int(ctypes.windll.user32.GetDpiForSystem())
    except Exception:
        return 96


def _enable_dpi_awareness() -> None:
    """进程级 DPI aware：让 winfo_* 返回物理像素，与 ImageGrab.grab 的
    物理坐标对齐（否则 125%/150% 缩放下 bbox 偏移、截图被裁）。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # PER_MONITOR_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _grab(bbox) -> "ImageGrab.Image":
    """全虚拟桌面抓取再裁剪：划词气泡会弹到鼠标所在副屏，
    ImageGrab.grab 默认只抓主屏，副屏 bbox 会得到全黑图。"""
    return ImageGrab.grab(all_screens=True).crop(bbox)


def _shot(root, path: str) -> None:
    """截主窗区域（不含阴影）。"""
    root.update_idletasks()
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    _grab((x, y, x + w, y + h)).save(path)
    print("  saved", path, f"({w}x{h})")


def _shot_toplevel(win, path: str) -> None:
    win.update_idletasks()
    win.update()
    x, y = win.winfo_rootx(), win.winfo_rooty()
    w, h = win.winfo_width(), win.winfo_height()
    _grab((x, y, x + w, y + h)).save(path)
    print("  saved", path, f"({w}x{h})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "ui-baseline"))
    args = ap.parse_args()
    out = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    os.makedirs(out, exist_ok=True)

    import tkinter as tk

    from minidict.app import MiniDictApp

    _enable_dpi_awareness()
    root = tk.Tk()
    root.geometry("640x680+80+60")
    a = MiniDictApp(root)
    root.deiconify()
    root.lift()
    root.focus_force()

    meta = {
        "platform": platform.platform(),
        "dpi_system": _dpi(),
        "scaling_pct": round(_dpi() / 96 * 100),
        "default_geometry": "640x680",
        "minsize": [root.wm_minsize()[0], root.wm_minsize()[1]],
        "tk_font": str(a.text.cget("font")),
        "fixed_queries": {k: v for k, v in FIXED.items() if v},
        "dicts_loaded": [d.name for d in a.dicts],
    }

    print("== 基线截图 ==")
    for name, word in FIXED.items():
        if word is None:
            a.var.set("")
            a._show_welcome()
        else:
            a.var.set(word)
            a._do_search()
        for _ in range(30):          # 富文本渲染/Tkhtml 需要几轮 update
            root.update()
            time.sleep(0.03)
        _shot(root, os.path.join(out, f"{name}.png"))

    # 副窗：词库管理（_open_dictmgr 创建 Toplevel；取最新创建的子窗）
    before = set(root.winfo_children())
    a._open_dictmgr()
    for _ in range(15):
        root.update()
        time.sleep(0.03)
    kids = [w for w in root.winfo_children()
            if isinstance(w, tk.Toplevel) and w not in before]
    dm = kids[-1] if kids else root
    _shot_toplevel(dm, os.path.join(out, "05-dictmgr.png"))
    try:
        dm.destroy()
    except Exception:
        pass

    # 浮层：划词气泡（鼠标位置附近，不真按全局热键）
    a._select_use_text("apple")
    for _ in range(15):
        root.update()
        time.sleep(0.03)
    pop = getattr(a, "_sel_popup", None)
    if pop is not None:
        _shot_toplevel(pop, os.path.join(out, "06-select-popup.png"))
        try:
            pop.destroy()
        except Exception:
            pass
    else:
        print("  [warn] 划词气泡未弹出")

    meta["notes"] = [
        "底栏同时承载：热键提示 hint + 词库管理/我的单词/历史/快捷键/日志/固定 六个按钮 + msg 瞬时消息",
        "欢迎页热键提示已动态生成（UI-02）",
        "词条动作按钮（复制/发音/收藏）嵌在结果 Text 内（UI-06 待抽离）",
        "窄窗 <560px 仅隐藏热键提示与缩短固定按钮文案",
    ]
    with open(os.path.join(out, "baseline.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print("== 完成，元信息写入 baseline.json ==")

    try:
        root.destroy()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
