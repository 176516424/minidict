# MiniDict — 最小词典

一个**完全离线**的 Windows 桌面查词程序：查词、词形还原、中文反查、截图取词（离线 OCR）、
生词本、离线发音与可选离线整句译文。基于 Python 标准库 Tkinter，核心功能**零第三方依赖**；
不打包任何专有/加密词库，词库全部由用户自备的开放格式文件导入。

---

## 版本说明

当前版本：**v0.3.0**（2026-12-03 · 稳定性与性能专项）。

采用语义化版本 `vMAJOR.MINOR.PATCH`；尚未发布正式版（`MAJOR = 0`），因此 `MINOR` 递增代表
一批用户可见功能，`PATCH` 递增代表缺陷修复。本仓库暂不打 git tag，版本以本文档为准。

| 版本 | 日期 | 主要内容 |
|---|---|---|
| **v0.3.0** | 2026-12-03 | 稳定性与性能专项：中文反查全量索引、OCR 异步化、截图日志、SQLite 查询日志、app.py 拆分 |
| v0.2.0 | 2026-12-03 | 功能成型：双向离线翻译、截图取词、词条分层排版、词性着色、单实例 |
| v0.1.0 | 2026-11 | 初始版本：零依赖词典内核、StarDict/MDX、历史/生词、全局热键、离线发音 |

逐项变更见 [CHANGELOG.md](CHANGELOG.md)。说明：词库版本（如 Oxford_mdict 的版本）由词库
自身维护，与上表的应用版本无关。

---

## 快速开始

**Windows**：双击仓库根目录的 `minidict.cmd`（优先用 `pythonw` 启动，不弹黑窗）。

命令行：

```bash
python -m minidict           # 启动 GUI
python -m minidict word      # 启动并直接查 word
```

需要 Python 3.11–3.13 且带 tkinter；无需 `pip install`，无需构建。

---

## 词库获取（重要）

MiniDict **不随仓库分发任何词库文件**（词条内容有版权）。开箱只有一个 107 词的内置示例库
`assets/builtin.csv`；要获得完整的牛津双解体验，请自行从另一个仓库下载 Oxford_mdict：

> **Oxford_mdict 下载仓库（占位，待维护者填写实际地址）：**
> `<<OXFORD_MDICT_GIT_URL>>`

步骤：

1. 到上面的 Git 地址下载/克隆 `Oxford_mdict` 词库包（通常包含 `.mdx` + `.mdd` 等文件）；
2. 在 MiniDict 主窗右下角点「词库管理 → 导入词库」，选择 `.mdx` 或包含词库的 `.zip`
   （zip 会自动解包并逐个导入）；
3. 导入后勾选启用即可查询。词库路径与 SHA-256 记在 `dicts.json`，下次启动自动加载。

请遵守词库自身的许可证与版权要求；MiniDict 只做本地读取，不上传任何词条内容。

Hunspell 词形还原数据可另外从
[LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries) 获取 `en_US.aff` / `en_US.dic`。

---

## 功能一览

### 查词与释义排版

- 即时查词、大小写与重音归一化（`APPLE` / `Café` → `apple` / `cafe`）、通配符（`app*`、`c?t`）
- **词形还原**：查 `running` / `studies` / `knives` 自动回到 `run` / `study` / `wolf`；
  有 Hunspell 词缀库时按规则验证还原，无词缀库时盲拆兜底
- **拼写建议**：`dctionary` → `dictionary`；多词按词集合计分，避免整串外形误导
- **中文反查**：输入「词典」列出释义含该中文的英文词头，主释义优先；一次性反向索引 +
  空闲预热，中文查询从秒级降到几十毫秒
- **词组优先**：多词查询与截图整句匹配最长词组词条（`on the other hand` 优先于 `on hold`）
- **组合查询**：整句不是词条时，按「最长词组 + 剩余实词」逐行组装，短释义在侧，
  明确标注“组装推断”，点任意行查完整词条
- **句视图**：≥5 词走专门的整句视图——原句作标题（词组橙色高亮、虚词灰、名词蓝、
  动词绿、形/副紫），逐词注释按原句位置编号，词性图例只在句视图出现；
  **点词进详情后，详情顶部有「← 返回整句」链接可回退原查询**
- Oxford 式分层排版：词典词头（间隔点次要色）与词性、词库名同行，音标独占一行
  （UK/NAmE 按 `;` 拆段后各自包 `/…/`）；义项/中文独立行/例句 ◆ 绿标/SYN-OPP 着色，
  多词库结果按库分节，空态与未找到有明确提示
- 查词历史（`history.json`）可在底部窗口回查/清空；窗口宽度 ≤560px 时自动隐藏热键提示，
  底部历史/快捷键/我的单词/词库管理四按钮保持原序且不被挤出可视区

### 可选加速（simplemma / RapidFuzz / symspellpy）

三个第三方库都是可选增强：simplemma 在无 Hunspell 词缀库时兜底词形还原，RapidFuzz 加速模糊
建议，symspellpy 补拼写建议与 OCR 粘连串分词。它们从 `vendor/wheels/` 的 wheel 按需解压到
运行缓存后加载，不 `pip install`、不进 `site-packages`、wheel 不进 git；任何一库缺失时自动
退回内置零依赖路径（盲拆 / difflib / 空建议），行为与现在完全一致。

### 词库管理

支持 CSV / TSV / JSON / TXT / StarDict（`.ifo/.idx/.dict[.dz]`）/ MDX（v1/v2，
zlib 或无压缩块；LZO 与加密文件给出明确提示）/ Hunspell（`.dic` + `.aff`）。
MDX 只建词索引、释义按需解压，大词库不整本进内存；MDX 碎片条目会自动重组后再渲染。

勾选/取消切换启用状态、导入/移除词库（只移除引用，不删源文件）；按内容哈希判重。

### 输入联想与生词本

英文输入按前缀跨库联想，中文输入按释义反查联想；↑/↓ 选择、Enter 查询、Esc 关闭。
查到词后点「☆」收藏，右下角「我的单词」可回查（`mywords.json`，首次运行预置种子词表）。

### 截图取词（离线 OCR）

点搜索行「查词」右侧的次要按钮「📷 截图取词」或按 **F4** → 全屏遮罩拖拽框选（背景是冻结的屏幕快照）→ 离线 OCR →
识别文本进查词管线。

- **RapidOCR**（PaddleOCR 模型 + ONNX Runtime）纯本地识别，零云端调用。
  OCR 运行库作为 win_amd64 wheel 从 GitHub Release 下载，放 `vendor/wheels/` 后首次使用
  自动解压到 `vendor/runtime/`；也可直接 `pip install rapidocr-onnxruntime pillow`。
  不进 `site-packages`，项目目录只读时回退 `%LOCALAPPDATA%`。
- **小字自适应放大**：选区高度不足时先高质量放大再识别，修复英文空格漏识别
  （`imetthebelowissue…` → `i met the below issue…`）。
- **多显示器 / 高 DPI**：遮罩覆盖整个虚拟桌面，画布逻辑坐标与快照物理像素按比例映射；
  取词弹窗按选区所在屏钳制，不会从副屏被拉回主屏。遮罩背景用 LANCZOS 降采样保持清晰；
  背景生成失败自动降级为半透明遮罩，Esc 永远可退出。
- **识别后**：≥3 词英文进句子视图（词组/逐词注释 + 可选整句译文），单词/短语直查首词；
  输入框完整显示识别原文；框选位置原地弹出结果小窗（原文 + 一键复制 + 逐词释义，
  Esc / 失焦 / 15 秒超时自动关闭）。
- **日志模式**（排障用，恒开）：`logs/snip/snip-YYYYMMDD.log` 逐次记录运行库加载、
  快照、选区坐标与缩放、OCR 逐行文本与置信度、放大倍数、查询决策与耗时；
  `logs/snip/crops/` 保存最近 20 张送入 OCR 的选区图。两者均不进 git。
  Tk 回调异常也会把完整堆栈写进该日志，主窗隐藏时自动恢复，避免“假退出”。

### 发音与离线译文

- 发音：Windows SAPI TTS（优先英文语音），离线、零依赖。
- 可选整句译文：CTranslate2 + Argos OPUS-MT 模型，支持 **英→中 / 中→英** 双向懒加载；
  模型与 wheels 放 `vendor/mt/`（体积大，不进 git，见 `vendor/mt/README.md` 与 `NOTICE.md`）。
  缺失时译文层整块隐藏，查词与组装照常可用；译文标注“离线模型，仅供参考”，
  与词库组装行并列不覆盖。

### 快捷键

| 热键（默认，可配置） | 作用 | 范围 |
|---|---|---|
| **F4** | 截图取词 | 全局 + 应用内 |
| **Ctrl+O** | 唤起主窗并聚焦输入框 | 全局（Windows） |
| **Ctrl+F** | 聚焦输入框 | 应用内 |
| **Esc** | 取消选区 / 关闭弹窗 / 关联想框 | 应用内 |

右下角「快捷键」可改绑（需含 Ctrl/Alt/Win 或 F1–F24），配置存 `hotkeys.json`。
全局热键 Windows 用 `RegisterHotKey` + `GetMessageW`（零依赖），其他平台自动降级为应用内快捷键。

---

## 查询数据分析（给 AI 喂数据）

每次查词都会把结构化记录写进本机 SQLite `queries.db`（**个人数据，不进 git**），
供后续导出给 AI 做行为分析——例如找出高频查词、翻译方向偏好、命中率短板。
日志是旁路：写库失败静默跳过，绝不影响查词。

字段（`queries` 表）：

| 字段 | 含义 |
|---|---|
| `ts` | ISO8601 时间戳（本地，毫秒） |
| `query` | 查询原文 |
| `kind` | 形态：`word` / `zh`（中文反查）/ `multi` / `sentence` / `miss` |
| `source` | 来源：`entry`（回车/按钮）/ `typing`（逐键）/ `suggest`（联想）/ `click`（点词）/ `snip`（截图取词） |
| `hit` / `n_results` | 是否命中 / 命中词条数 |
| `dicts` | 命中的词库名（JSON 数组） |
| `elapsed_ms` | 查询耗时 |
| `session` | 启动会话标识（同一次运行相同，便于分组） |

导出工具：

```bash
python tools/export_queries.py                       # 打印统计摘要（默认）
python tools/export_queries.py --out q.jsonl         # 全部导出为 JSONL（喂 LLM 首选）
python tools/export_queries.py --last 200 --out recent.jsonl
python tools/export_queries.py --since 2026-12-03T00:00:00 --out today.jsonl
python tools/export_queries.py --fmt csv --out q.csv --stats-out summary.json
```

JSONL 每行一条记录，可直接作为上下文喂给 AI。分析 prompt 示例：

> 以下是我的查词记录（JSONL）。请统计最常查的 20 个词、中文反查占比、
> 命中率低的查询及其可能原因，并建议我应该重点补哪些词库。

数据量上限默认 10 万条，超出后自动删最旧的；如需调整，改 `QueryLog(max_rows=...)`。
清空记录可在 Python 里调 `QueryLog(path).clear()`。

---

## 测试

脚本式测试（非 pytest 收集式），在仓库根目录直接运行：

```bash
python tests/test_affix.py         # 词缀引擎 + 真实 en_US 回归
python tests/test_assembly.py      # 组合查询 / 词组 / 句视图 / 词性着色 / 返回导航
python tests/test_dictlib.py       # 词库解析细节
python tests/test_hotkeys.py       # 热键绑定、队列分发、截图恢复
python tests/test_offline_mt.py    # 双向离线译文层降级与并列渲染（假翻译器）
python tests/test_ocr_vendor.py    # vendor wheel 选包矩阵 / 解压 / 导入
python tests/test_querylog.py      # SQLite 查询行为日志（写入/统计/导出/并发/降级）
python tests/test_snip_popup.py    # 取词弹窗（需图形环境）
python tests/test_tips.py          # 输入联想（需图形环境）
python tests/test_ocr.py           # OCR 查词链路（需图形环境 + OCR 运行库）
```

Linux / 无头环境先起 `Xvfb :99 -screen 0 1440x900x24 &` 并设 `DISPLAY=:99`。

最近一轮结果：affix 29、assembly 57、dictlib 15、hotkeys 38、offline_mt 23、
ocr_vendor 24、querylog 38、snip_popup 24 全部通过；tips / ocr 在无头环境跳过。

---

## 项目结构

```
minidict/
├── minidict/
│   ├── app.py           # Tkinter 主窗装配、查询管线、热键、发音
│   ├── dictlib.py       # 词库加载、归一化、中文反查、MDX/StarDict、历史/生词
│   ├── affix.py         # Hunspell 词缀引擎
│   ├── fuzzy.py         # 模糊匹配（RapidFuzz 可选）
│   ├── offline_mt.py    # 双向离线译文（CTranslate2，vendor/mt）
│   ├── hotkeys.py       # 全局热键（Windows）
│   ├── ocr.py           # 离线 OCR + 小字放大
│   ├── sniplog.py       # 截图取词日志模式（文本日志 + 选区图）
│   ├── querylog.py      # SQLite 查询行为日志（导出给 AI 分析）
│   ├── snip.py          # 截图取词链路 mixin
│   ├── subwindows.py    # 词库/历史/生词副窗 mixin
│   ├── render.py        # 词条分层排版 mixin
│   └── sentence.py      # 句子视图/组装 mixin
├── minidict.cmd         # Windows 启动器
├── assets/              # 内置示例词库与生词种子
├── tests/               # 脚本式测试
├── tools/               # 辅助脚本
├── docs/                # 设计/对比文档
├── vendor/              # OCR 与翻译运行库、模型（不进 git）
├── dicts/               # 用户导入的词库（不进 git）
├── logs/                # 截图日志与选区图（不进 git）
└── *.json               # 运行时配置/历史/生词（不进 git）
```

代码与数据分离：路径统一由 `minidict/__init__.py` 的 `ROOT` 派生；不采用 `src/` 布局，
clone 后直接双击启动器即可运行。

---

## 版权与免责

- 本项目代码为净室实现，不含任何第三方软件代码。
- **不分发任何词库文件**：Oxford_mdict 等词库的词条内容版权归其权利人所有，
  请从合法来源获取并遵守对应许可证；MiniDict 仅在本机读取用户自备的词库。
- OCR / 翻译运行库与模型的许可证见 `vendor/mt/NOTICE.md` 及相关 Release 说明。
