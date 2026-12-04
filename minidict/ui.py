"""UI 设计变量（UI-01）：字体层级、颜色语义、间距、布局断点的唯一定义处。

约定（改样式只动这里，不改调用点）：
- 颜色按「用途」命名，不按色值命名；调用方禁止再写 #hex 硬编码。
- 字体是 (family, size, style) 元组，直接传给 font=。
- 间距常量用于 pack/grid padx/pady，保持同层控件节奏一致。
- NARROW_W 是底栏窄窗断点（px）：低于它切换短文案/隐藏次要提示，
  不在此处新增隐藏行为，改布局先过 UI-05 的可达性验收。

本模块只含常量与纯函数，不 import tkinter——可在无图形环境测试。
"""
from __future__ import annotations

# ---------- 字体 ----------
FONT_FAMILY = "Segoe UI"

# Text 正文 tag 层级（app.py 结果区）
F_TITLE = (FONT_FAMILY, 16, "bold")     # 词头（head）
F_HEAD = (FONT_FAMILY, 14, "bold")      # 二级词头/词条 hw
F_IPA = (FONT_FAMILY, 12)               # 音标
F_POS = (FONT_FAMILY, 11, "italic")     # 词性
F_ASM = (FONT_FAMILY, 12, "bold")       # 组合查询标题/句号
F_DICT = (FONT_FAMILY, 10)              # 词库来源（弱化小字）
F_WELCOME = (FONT_FAMILY, 14)           # 欢迎页正文
F_SENT = (FONT_FAMILY, 14)              # 句子视图主体
F_SENT_SMALL = (FONT_FAMILY, 10)        # 句子视图词性图例

# 浮层（划词气泡 / 截图结果）
F_POP_TEXT = (FONT_FAMILY, 11)          # 气泡正文
F_POP_HEAD = (FONT_FAMILY, 13, "bold")  # 气泡词头

# ---------- 颜色（语义） ----------
INK = "#1a1a1a"          # 主正文
INK_SOFT = "#333333"     # 次正文（例句英文）
INK_MUTED = "#555555"    # 次级提示（欢迎页/状态消息）
INK_FAINT = "#666666"    # 更弱（译文灰）
INK_GRAY = "#888888"     # 词库来源/弱化小字
INK_DEF = "#222222"      # 释义正文（略浅于 INK，Oxford 排版既有值）
INK_SEP_DOT = "#9a9a9a"   # 词头间隔点（介于灰与线之间）
INK_DISABLED = "#b0b0b0"  # 虚词/不可用
ACCENT = "#1a5fb4"       # 强调蓝：链接、序号、可点词
ACCENT_DEEP = "#1a3c6e"  # 词头深蓝（气泡 hw）
ACCENT_GREEN = "#26a269" # 例句标记/成功反馈
ACCENT_ORANGE = "#b14500"  # 标签/进行中状态（截图/划词等待）
DANGER = "#c01c28"       # 未命中/失败
HAIRLINE = "#e0e0e0"     # 分隔线
BG_PANEL = "#f0f0f0"     # 面板底（气泡操作条）
BG_PAGE = "#f3f3f3"      # 次级面板底
BG_WHITE = "#ffffff"     # 浮层底
BG_POP_BORDER = "#8a8a8a"  # 气泡 1px 边框
SEL_BLUE = "#eef3fb"     # 截图结果「进主窗」按钮底

# 句子视图词性色（sentence.POS_COLOR 的语义引用；形/副共用紫为既有设计）
POS_NOUN = "#1a5fb4"
POS_VERB = "#26a269"
POS_ADJ_ADV = "#7c52c7"

# ---------- 间距 ----------
PAD_S = 4
PAD_M = 8
PAD_L = 12

# ---------- 布局断点 ----------
NARROW_W = 560           # 底栏窄窗断点：低于它 hint 隐藏、固定按钮切短文案
DEFAULT_W, DEFAULT_H = 720, 560   # 主窗默认 geometry
MIN_W, MIN_H = 560, 420           # 主窗最小尺寸（wm_minspace 既有值）


def status_color(ok: bool) -> str:
    """底栏/浮层状态消息前景色：成功=次级灰，失败=危险红。"""
    return INK_MUTED if ok else DANGER
