# -*- coding: utf-8 -*-
"""单词卡片窗口端到端测试：空格翻面、数字键评分、练习记录落盘。"""

from _test_bootstrap import configure_console
configure_console()

import os
import sys
import tempfile
import tkinter as tk
from tkinter import ttk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minidict.dictlib import MyWords  # noqa: E402
from minidict.practice import PracticeBook  # noqa: E402
from minidict.subwindows import SubwindowMixin  # noqa: E402


class _PracticeWindow(SubwindowMixin):
    def __init__(self, root, directory):
        self.root = root
        self.mywords = MyWords(os.path.join(directory, "mywords.json"))
        self.practice = PracticeBook(os.path.join(directory, "practice.json"))
        self.mywords.add("apple")

    def _lookup_zh(self, word):
        return word, "苹果"

    def _speak_worker(self, word):
        return None


def _find_button(window, text):
    stack = list(window.winfo_children())
    while stack:
        widget = stack.pop()
        if isinstance(widget, ttk.Button) and widget.cget("text") == text:
            return widget
        stack.extend(widget.winfo_children())
    return None


with tempfile.TemporaryDirectory(prefix="minidict-practice-ui-") as tmp:
    root = tk.Tk()
    root.deiconify()
    root.update()
    try:
        app = _PracticeWindow(root, tmp)
        mywords_window = app._open_mywords()
        root.update()
        listboxes = [w for w in mywords_window.winfo_children()[1].winfo_children()
                     if isinstance(w, tk.Listbox)]
        assert listboxes and "apple" in listboxes[0].get(0), "我的单词列表未显示收藏词"
        assert "未练习" in listboxes[0].get(0), "新收藏词的练习状态未显示"

        start = _find_button(mywords_window, "开始练习")
        assert start is not None, "我的单词窗口未显示开始练习按钮"
        start.invoke()
        root.update()
        windows = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert windows, "我的单词入口没有打开练习窗口"
        window = windows[-1]
        root.update()
        start_session = _find_button(window, "开始复习")
        assert start_session is not None, "练习设置页未显示开始按钮"
        start_session.invoke()
        root.update()

        window.event_generate("<KeyPress-space>")
        root.update()
        assert _find_button(window, "认识  (1)") is not None, "空格没有翻开答案"
        window.event_generate("<KeyPress-1>")
        root.update()

        record = app.practice.get("apple")
        assert record and record["review_count"] == 1, "数字 1 未保存认识评分"
        labels = [str(w.cget("text")) for w in window.winfo_children()[0].winfo_children()
                  if isinstance(w, ttk.Label)]
        assert "本轮完成" in labels, "评分后没有出现本轮摘要"
        assert "已记录 1 个单词的练习结果。" in labels, "摘要数量不正确"
        print("卡片 UI 测试通过：开始 → 空格翻面 → 1 评分 → 完成摘要并落盘")
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
