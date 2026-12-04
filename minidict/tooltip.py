"""轻量 Tk 工具提示（UI-04）：图标型/次要按钮的可发现性辅助。

零依赖、单实例复用；仅桌面端使用，不影响任何查询逻辑。
"""
from __future__ import annotations

import tkinter as tk

from minidict import ui as _ui

_DELAY_MS = 600


class ToolTip:
    """绑定到一个控件的悬浮提示；showtip/hidetip 手动可控，便于测试。"""

    def __init__(self, widget: tk.Widget, text: str):
        self._widget = widget
        self._text = text
        self._tip: tk.Toplevel | None = None
        self._after_id: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._cancel, add="+")
        widget.bind("<ButtonPress>", self._cancel, add="+")   # 点按即收
        widget.bind("<Destroy>", lambda e: self._cancel(), add="+")

    def set_text(self, text: str) -> None:
        """更新提示文本（底栏提示随窗宽切换长短时复用同一个 ToolTip，
        避免每次重建累积 <Enter> 绑定）。"""
        self._text = text

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self._widget.after(_DELAY_MS, self.showtip)

    def _cancel(self, _event=None):
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self.hidetip()

    def showtip(self):
        if self._tip is not None or not self._text:
            return
        tip = tk.Toplevel(self._widget)
        self._tip = tip
        tip.wm_overrideredirect(True)
        lbl = tk.Label(
            tip, text=self._text, justify="left",
            background=_ui.BG_PAGE, foreground=_ui.INK_SOFT,
            font=_ui.F_MINI, relief="solid", borderwidth=1,
            padx=6, pady=3,
        )
        lbl.pack()
        # 默认出现在控件下方左缘；超右缘回拉
        x = self._widget.winfo_rootx()
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 2
        tip.update_idletasks()
        right_edge = (self._widget.winfo_toplevel().winfo_rootx()
                      + self._widget.winfo_toplevel().winfo_width())
        if x + tip.winfo_reqwidth() > right_edge:
            x = max(0, right_edge - tip.winfo_reqwidth())
        tip.wm_geometry(f"+{x}+{y}")
        try:
            tip.attributes("-topmost", True)
        except tk.TclError:
            pass

    def hidetip(self):
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None
