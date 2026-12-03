# MiniDict — 最小词典

一个只有**三个功能**的干净查词程序：**查词** + **导入词库** + **我的单词**。不含任何第三方软件代码，不打包任何专有/加密词库。

## 为什么这样设计

从欧路词典逆向测试得到的结论：它是 Qt 单体程序（16763 个函数深度耦合），**无法安全裁剪**成"只有查词"的二进制；它的 93MB `combined.bin` 是加密专有词库，**不能打包复用**（侵权）。因此按 Craft Anything 的净室（clean-room）理念——理解原理后自己实现——写了这个最小内核。

## 运行

Windows：双击 `minidict.cmd`（优先用 `pythonw` 启动，不弹黑窗；找不到 `pythonw` 时回退 `python`）。

命令行方式：

```bash
python3 minidict.py          # 需要图形环境；无显示器时先起 Xvfb 并设 DISPLAY
python3 minidict.py word     # 启动并直接查 word
```

释义排版：义项编号高亮加粗、例句绿色 ◆ 标记并缩进、中文译文灰色独立行、SYN/OPP 标签着色、悬挂缩进 + 行距。

沙箱中可用：`Xvfb :99 -screen 0 1440x900x24 &` 然后 `DISPLAY=:99 python3 minidict.py`。

## 三个功能

1. **查词**：顶部输入框输入单词，即时显示释义（含前缀提示）。
2. **发音**：点「🔊 发音」朗读当前单词。使用 Windows 自带 SAPI TTS（优先英文语音，如 Microsoft Zira），**完全离线**，零依赖。
3. **导入词库**：点右下角「词库管理」→「导入词库…」，选择开放格式词库文件。导入结果持久化到 `dicts.json`，重启后自动加载。
4. **词库管理**：右下角「词库管理」打开列表，勾选/取消勾选切换各词库的启用与停用（停用的词库不参与查询），可导入、移除词库（只移除引用不删文件）。启停状态持久化到 `dicts.json`。
5. **我的单词**（生词本）：
   - 查到词后点「☆ 加入我的单词」收藏（再点一次取消）
   - 点右下角「我的单词」打开列表：**双击单词**或「查这个词」直接回主窗口查释义，「删除」移除
   - 收藏列表持久化到 `mywords.json`
   - 首次运行自动把 `我的生词表.csv` 里的词预置为初始生词

## 支持的词库格式（零第三方依赖）

| 格式 | 说明 |
|---|---|
| CSV / TSV | 第一列单词、第二列释义，可选表头 `word,definition` |
| JSON | `[{word,definition},…]` 或 `{word: definition}` |
| TXT | 每行 `word = definition` / `word: definition` / `word<TAB>definition` |
| StarDict | `.ifo` + `.idx` + `.dict`（支持 `.dict.dz` gzip） |

内置词库 `builtin.csv`（107 个常用词）保证开箱可用。

## 文件

- `minidict.py` — Tkinter 界面
- `dictlib.py` — 查词引擎、词库加载器与「我的单词」数据层
- `builtin.csv` — 内置示例词库
- `我的生词表.csv` — 「我的单词」初始种子（可自行修改）
- `dicts.json` — 已导入词库的路径记录（运行时生成）
- `mywords.json` — 我的单词收藏列表（运行时生成）

## 实测验证

- 查词：输入 `dictionary` → `〔内置词库〕n. 词典，字典` ✅
- 导入：GUI 点击导入 `我的生词表.csv` → 状态栏词条数 107 → 110 ✅
- 我的单词：查词后点「☆ 加入我的单词」→ 按钮变「★ 已在我的单词」，`mywords.json` 持久化 ✅
- 管理窗口：双击 `ephemeral` → 主窗口显示 `〔我的生词表.csv〕adj. 短暂的，转瞬即逝的`，收藏状态正确同步 ✅
- 预置：首次启动自动预置 serendipity / ephemeral / resilience，状态栏「我的单词 3 个」✅
