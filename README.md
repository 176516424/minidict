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
| StarDict | `.ifo` + `.idx` + `.dict`（支持 `.dict.dz` gzip；释义按需读取） |
| MDX | `.mdx`（v1/v2，zlib 或无压缩块；释义按需解压，LZO 压缩与加密文件给出明确提示） |
| Hunspell | `.dic` + `.aff`（词缀规则词库：变形词自动归位 + 词族展示，见下） |

内置词库 `builtin.csv`（107 个常用词）保证开箱可用。

## 词缀引擎（AffixMgr，v0.4，迁移自欧路内嵌 Hunspell）

欧路内嵌了完整 Hunspell（`AffixMgr` 107 个方法）。C++ 代码不可迁移（LGPL + 编译产物），
但 **词缀规则文件格式是公开规范**，`affix.py` 按公开格式净室重写（零第三方依赖）：

- **有验证的词形还原**：查 `studies` → 按 `SFX S y ies [^aeiou]y` 规则反推 `study`，
  且词根必须在 `.dic` 中带有对应旗标 —— 区别于盲拆规则（`word_forms`）的噪声候选
- **前缀 / 后缀 / 跨积**：`unzip → zip`、`unhappiness → happy`（un + ness 跨积）
- **词族生成**：`happy → happier / happiest`（对标 `AffixMgr::expand_rootword`）
- **不规则形直查**：`running / wolves / knives` 由 `.dic` 直接收录（与 Hunspell 语义一致）
- **查询链路**：显示词库优先吃词根 → 盲拆兜底 → 词缀库词形展示，与欧路行为一致

词库来源：公开的 Hunspell 词典文件（如 [LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries) 的 `en_US.aff` / `en_US.dic`）。
通过「词库管理 → 导入词库」选择 `.dic`（需同目录有 `.aff`）即可挂载。

测试：`python3 tests/test_affix.py`（手工小词库全链路 + 真实 en_US 回归，29 项断言）。

## 输入联想（v0.4，迁移自欧路 `DicLibs::addNormalizedSuggestionList`）

输入框下实时弹出候选列表（对标欧路输入联想）：

- **英文输入 → 前缀联想**：跨显示词库聚合，短词优先（借鉴 `DBIndex::Comparor_Rating`）
- **中文输入 → 中文释义联想**：输入「学习」即时联想出释义含「学习」的英文词
  （`learn — 学习`、`study — 学习`），来自各词库 `search_zh` 反向索引
- 键盘操作：↑/↓ 选择、Enter 查询选中词、Esc 关闭；鼠标点击同样生效
- 与欧路口径一致：Hunspell 词缀库只做词形还原，不参与联想候选

测试：`DISPLAY=:99 python3 tests/test_tips.py`（11 项断言，需图形环境）。

## 截图取词（v0.4，借鉴欧路 SnipCapture，OCR 纯离线）

点「📷 截图取词」→ 全屏遮罩拖拽框选 → 离线 OCR → 识别文本直接进查词管线。

- **OCR 与欧路不同路**：欧路走 Windows 系统 OCR + 自家云端 API；MiniDict 用开源
  **RapidOCR**（PaddleOCR 模型 + ONNX Runtime，中英文混合识别），**完全离线，无云端调用**
- **零安装**：OCR 运行库（win_amd64 wheel，覆盖 Windows Python 3.11/3.12/3.13，约 172MB）
  不进 git（体积原因），从 GitHub Release 下载 `minidict-v0.7-vendor-part1.zip` +
  `part2.zip`，解压到项目目录 `vendor/wheels/` 下（首次使用自动解压到 `vendor/runtime/`
  并直接从项目内 import）—— 不联网、不进 site-packages、不需要任何安装命令；
  项目目录只读时回退到 `%LOCALAPPDATA%\MiniDict\ocr_runtime`。
  若已 pip 安装 `rapidocr-onnxruntime`，无 vendor 也可直接用
- 英文整句（≥3 词）进**句子模式**：n-gram 词组优先（`feel like` 命中 Oxford
  `feel like sth` 词条，容忍 sth/sb 占位符尾巴），原句 + 词组 + 实义词逐个可点击查词，
  虚词（I/a/the…）自动淡化；单词/短语照旧直查首词；中文识别结果整段进中文反查
- 屏幕抓取：PIL.ImageGrab（Windows/macOS 原生；Linux X11 需 Pillow 带 xcb，失败自动回退
  `scrot` / ImageMagick `import`）
- Linux 开发环境（vendor 内是 Windows 二进制无法加载）：回退 pip 安装的
  `rapidocr-onnxruntime`
- 已知限制：仅支持主屏选区；Windows 高 DPI 缩放下选区坐标可能有偏移（后续适配）

测试：`DISPLAY=:99 python3 tests/test_ocr.py`（7 项断言）、
`python3 tests/test_ocr_vendor.py`（25 项断言：wheel 选包矩阵/解压/导入）。

### 取词弹窗（借鉴欧路 `CaptureGrabWnd::nativeShow`）

截图识别完成后，**在框选位置原地弹出结果小窗**：

- 顶部显示识别原文，一键**「复制原文」**（复制按钮会短暂变为「✓ 已复制」）
- **多单词支持**：识别文本中的每个单词逐个查词，各显示一行中文释义；
  未命中的词自动做词形还原兜底，均未收录则标注「词库未收录」
- 中文识别文本自动走释义反查，弹窗直接列出对应的英文词头
- 底部「主窗查看完整释义」→ 唤起主窗并执行完整查询（含词形还原标注）
- Esc / 点击其他位置自动关闭，15 秒超时兜底；弹窗位置贴近选区、自动钳制在屏幕内

测试：`DISPLAY=:99 python3 tests/test_snip_popup.py`（24 项断言）。

## 快捷键（v0.4，借鉴欧路 HotkeyEngine 分发模式）

| 热键 | 作用 | 生效范围 |
|---|---|---|
| **F4** | 截图取词（框选 → 离线 OCR → 自动查词） | 全局（窗口不在前台也能按）+ 应用内 |
| **Ctrl+Alt+M** | 唤起主窗并聚焦输入框（全选待输入） | 全局（Windows） |
| **Ctrl+F** | 聚焦输入框 | 应用内，全平台 |
| **Esc** | 取消选区 / 关闭联想框 | 应用内 |

- 全局热键 Windows 下用 `ctypes` 调 `RegisterHotKey` + `GetMessageW` 实现——
  **零第三方依赖、零安装**；热键线程独立运行，动作经队列转交 Tk 主线程分发
- 截图取词触发时先**隐藏主窗**（对标欧路 `HideMainWindowOnSnipCapture`），
  结束/取消/失败都会恢复，不会截到词典自身
- Linux/macOS 无统一全局热键 API，自动降级：应用内快捷键照常，状态栏给出提示

测试：`DISPLAY=:99 python3 tests/test_hotkeys.py`（21 项断言：绑定、队列分发、
隐藏/恢复全链路、失败路径恢复）。

## 查词引擎特性（v0.3，源自欧路引擎的净室借鉴）

设计依据见 `docs/eudic-core-analysis.md`（Craft Anything 对欧路 v26.11.4 的逆向分析）：

- **查询归一化**：小写 + 去重音统一处理（`Café` → `cafe`，借鉴 `StrOpt::normalize`）
- **词形还原**：查 `running` / `studies` / `knives` 自动还原到 `run` / `study` / `wolf`（借鉴 `AffixMgr` 思想，规则轻量版）
- **通配符**：`app*`、`*tion`、`c?t`（借鉴 `StrOpt::isWildcardQuery`）
- **拼写建议**：查不到时按编辑距离给近似词（借鉴 `Hunspell SuggestMgr`）
- **前缀建议排序**：短词优先，不再是纯字母序（借鉴 `DBIndex::Comparor_Rating`）
- **词库内容哈希判重**：按文件 SHA-256 识别，改名/搬家不重复导入（借鉴 `DicInfo::calculateHashFromFile`）
- **大词库懒加载**：MDX/StarDict 只建词索引，释义按需解压读取（借鉴 `DicLibs::deferLoadLib`）
- **查词历史**：追加式 JSON，底部「历史」窗口可回查/清空（借鉴 `CustomizeSQL` 历史）

## 项目结构

```
minidict/
├── minidict.py            # 主程序：Tkinter 界面 + 截图取词 + 句子模式 + TTS 发音
├── dictlib.py             # 查词引擎：词库加载 / 归一化 / 中文反查 / MDX·StarDict / 历史·生词
├── affix.py               # Hunspell 词缀引擎（词形还原 / 词族，净室实现）
├── hotkeys.py             # 全局热键（F4 截图取词，Windows）
├── ocr.py                 # 离线 OCR（RapidOCR，vendor wheels 零安装）
├── minidict.cmd           # Windows 双击启动器
├── assets/                # 随程序分发的数据文件
│   ├── builtin.csv        #   内置示例词库
│   └── 我的生词表.csv      #   「我的单词」初始种子（可自行修改）
├── tests/                 # 脚本式测试：python tests/test_xxx.py 直接运行
├── tools/                 # 辅助脚本（make_test_mdx.py 生成测试 MDX）
├── docs/                  # 设计与净室分析文档
├── vendor/                # OCR 运行库 wheels（本地，不进 git，见上方下载说明）
├── dicts/                 # 本地词库（不进 git：Oxford 等词条内容有版权）
├── dicts.json             # 已导入词库路径与 SHA-256（运行时生成，不进 git）
├── mywords.json           # 我的单词收藏（运行时生成，不进 git）
└── history.json           # 查词历史（运行时生成，不进 git）
```

模块保持与 `vendor/` 邻接的扁平布局：`ocr.py` 以自身位置定位
`vendor/wheels/`，双击启动器与零安装设计均依赖此结构（见 `pyproject.toml`
注释），故不采用 `src/` 包布局。

## 文件

- `minidict.py` — Tkinter 界面
- `dictlib.py` — 查词引擎、词库加载器（含 MDX/StarDict）与数据层
- `assets/builtin.csv` — 内置示例词库
- `assets/我的生词表.csv` — 「我的单词」初始种子（可自行修改）
- `tools/make_test_mdx.py` — 生成最小合法测试 MDX 文件（验证解析器用）
- `docs/eudic-core-analysis.md` — 欧路核心功能逆向分析与适配评估
- `dicts.json` — 已导入词库的路径与内容哈希（运行时生成）
- `mywords.json` — 我的单词收藏列表（运行时生成）
- `history.json` — 查词历史（运行时生成）

## 实测验证

- 查词：输入 `dictionary` → `〔内置词库〕n. 词典，字典` ✅
- 导入：GUI 点击导入 `我的生词表.csv` → 状态栏词条数 107 → 110 ✅
- 我的单词：查词后点「☆ 加入我的单词」→ 按钮变「★ 已在我的单词」，`mywords.json` 持久化 ✅
- 管理窗口：双击 `ephemeral` → 主窗口显示 `〔我的生词表.csv〕adj. 短暂的，转瞬即逝的`，收藏状态正确同步 ✅
- 预置：首次启动自动预置 serendipity / ephemeral / resilience，状态栏「我的单词 3 个」✅

### v0.3 引擎升级实测

- 词形还原：GUI 查 `studies` → 「studies → 词形还原：study」+ `〔builtin.csv〕v./n. 学习；研究` ✅
- 查词历史：查词后 `history.json` 落盘，「历史」窗口显示 `studies (2026-12-03 10:11:06)`，支持回查/清空 ✅
- MDX 解析：`tools/make_test_mdx.py` 生成 v2/zlib 测试文件 → 查词（大小写无关）、通配 `app*`、前缀、拼写建议、中文反查全部正确 ✅
- 归一化：`APPLE`/`Café` 与 `apple`/`cafe` 命中一致 ✅
- 拼写建议：`dctionary` → `dictionary` ✅
- 内容哈希：同文件改名再导入 → 提示「已存在」不重复导入 ✅
