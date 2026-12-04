"""MiniDict — 完全离线的 Windows 桌面词典。

包结构：
    app       Tkinter 主程序（窗口、查词、截图取词 UI）
    dictlib   词库引擎（加载/查询/中文反向索引/历史）
    affix     Hunspell 词缀引擎（词形还原、词族生成）
    hotkeys   全局热键（RegisterHotKey，配置驱动）
    ocr       截图 OCR（RapidOCR，vendor wheels 零安装）
    select    划词查词（SendInput 模拟复制 + 剪贴板取词）

入口：pythonw -m minidict（见根目录 minidict.cmd）。
"""

import os

# 仓库根目录：包目录的上一级。
# 随程序分发的数据（assets/、vendor/）与用户运行时数据
# （dicts/、dicts.json 等）都放在仓库根，不进包内。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
