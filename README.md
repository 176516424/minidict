# MiniDict — 完全离线的 Windows 桌面词典

> **一句话**：把你自己的词库变成一台本地词典——查词、屏幕取词、整句解读、生词收藏，
> 全程离线、不上传、无广告。

MiniDict 是给**英语阅读者**做的桌面工具。它不绑定任何特定词库，也不在仓库里附带词条；
你导入什么词库，就查什么内容。核心功能基于 Python 标准库，带 tkinter 的 Python 3 即可运行。

**当前版本 v0.3.0**（2026-12-03） · 支持 Windows + Python 3.11–3.13 · [查看更新记录](CHANGELOG.md)

---

## 为什么选 MiniDict

| 你在意什么 | MiniDict 怎么做 |
|---|---|
| **隐私** | 查词、OCR、翻译全部在本机完成；查询记录只写进本地 `queries.db`，不联网、不上传 |
| **省心** | 核心功能零第三方依赖，无需 `pip install`、无需构建，双击即可启动 |
| **词库自由** | 支持 CSV / TSV / JSON / TXT / StarDict / MDX / Hunspell，导入你自己的词库 |
| **读得懂** | Oxford 式分层排版：词头、音标、词性、义项、例句、中文各归其位 |
| **不止查单词** | 截图取词 + 词组优先 + 句子视图 + 可选离线整句译文，长句也能拆开看 |

✅ 截图取词、划词查词、发音、生词本、历史、热键改绑都已内置
⚠️ **词库需要你自己准备**：仓库只内置 107 词示例库，完整体验请导入 Oxford_mdict（见下方）

---

## 30 秒开始

### 1. 启动

**Windows**：双击仓库根目录的 `minidict.cmd`。启动器会自动挑选带 tkinter 的 Python
（优先 `C:\Python312\pythonw.exe`，其次 PATH 中的 `pythonw` / `python`），不弹黑窗。

命令行启动：

```bash
python -m minidict           # 打开主窗
python -m minidict word      # 打开并直接查 word
```

**系统要求**：Windows、Python 3.11–3.13 且包含 tkinter。无需安装依赖、无需构建。

### 2. 导入词库（首次必做）

MiniDict **不随仓库分发任何词库文件**（词条内容有版权），也没有官方推荐
下载源——请使用你自己合法获得的 MDX 资源：

1. 准备 `.mdx` 词条文件（如 Oxford 双解等，通常还带 `.mdd` 资源包，
   可一并打成 `.zip`）；
2. 主窗右下角点「词库管理 → 导入词库」，选择 `.mdx` 或包含词库的 `.zip`
   （zip 会自动解包并逐个导入，`.mdd`/`.css` 资源一并解出供富文本渲染）；
3. 勾选启用即可查询。词库路径与 SHA-256 记在 `dicts.json`，下次启动自动加载。

请遵守词库自身的许可证与版权要求；MiniDict 只在本机读取，不上传任何词条内容。

词形还原还想更准？可另外从 [LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries)
获取 `en_US.aff` / `en_US.dic` 一并导入。

### 3. 第一次查词

在输入框键入 `running` → 回车。你会看到词形还原提示、词典词头、音标与分层释义。
按 **Ctrl+Alt+S** 可以框选屏幕上的任意文字直接取词。

---

## 功能地图

按你想做的事找功能：

| 我想… | 用这个 | 效果示例 |
|---|---|---|
| 查单词及变体 | 词形还原 | `running → run`、`studies → study`、`knives → wolf` |
| 查拼写不确定/写错的词 | 拼写建议 | `dctionary → dictionary` |
| 用中文找英文词 | 中文反查 | 输入「词典」列出释义含该中文的英文词头 |
| 查词组 | 最长词组优先 | `on the other hand` 优先于 `on hold` |
| 看懂一整句 | 组合查询 / 句视图 | 按「最长词组 + 剩余实词」逐行组装，词性着色、逐词可点 |
| 从屏幕/图片取词 | 截图取词（Ctrl+Alt+S） | 框选文字 → 离线 OCR → 自动进查词管线 |
| 划词查词 | 选中文字按 Ctrl+Alt+D | 在任意程序里选中 → 全局快捷键 → 鼠标旁弹气泡直接显示释义 |
| 记生词 | ☆ 加入我的单词 | 点词头收藏，右下角「我的单词」回查 |
| 听发音 | 🔊 发音 | Windows SAPI 离线朗读当前词 |
| 翻译整句 | 可选离线译文 | 英→中 / 中→英，模型缺失时自动隐藏 |
| 分析自己的查词习惯 | 查询日志导出 | 导出 JSONL 喂给 AI 做统计（见下方） |

### 查词与释义排版

- 即时查词、大小写与重音归一化（`APPLE` / `Café` → `apple` / `cafe`）、通配符（`app*`、`c?t`）。
- **词形还原**：有 Hunspell 词缀库时按规则验证还原，无词缀库时盲拆兜底；
  可选 simplemma 进一步兜底（见「个性化设置」）。
- **中文反查**：一次性建立全量反向索引并空闲预热，中文查询从秒级降到几十毫秒。
- **组合查询**：整句不是词条时按原句顺序逐行组装，明确标注“组装推断”，点任意行查完整词条。
- **句视图**（≥5 词）：原句作标题，词组橙色高亮、虚词灰、名词蓝、动词绿、形/副紫，
  逐词注释按位置编号，词性图例只在句视图出现；点词进详情后，顶部有「← 返回整句」可回退。
- **Oxford 式排版**：词典词头（间隔点次要色）与词性、词库名同行，音标独占一行
  （UK/NAmE 按 `;` 拆段后各自包 `/…/`）；义项、中文、例句分层渲染，多词库按库分节。

### 截图取词（离线 OCR）

点搜索行「查词」右侧的次要按钮「📷 截图取词」或按 **Ctrl+Alt+S** → 全屏遮罩拖拽框选
（背景是冻结的屏幕快照）→ 离线 OCR → 识别文本进查词管线。

- **完全本地**：RapidOCR（PaddleOCR 模型 + ONNX Runtime）识别，零云端调用。
  运行库作为 win_amd64 wheel 放 `vendor/wheels/` 后首次使用自动解压到 `vendor/runtime/`；
  也可 `pip install rapidocr-onnxruntime pillow`。
- **小字自适应放大**：选区高度不足时先高质量放大再识别，修复英文空格漏识别
  （`imetthebelowissue…` → `i met the below issue…`）。
- **多显示器 / 高 DPI**：遮罩覆盖整个虚拟桌面，坐标按比例映射；结果弹窗按选区所在屏钳制，
  不会从副屏被拉回主屏；遮罩背景用 LANCZOS 降采样保持清晰，生成失败自动降级，Esc 永远可退出。
- **识别后**：≥3 词英文进句子视图，单词/短语直查首词；输入框完整显示识别原文；
  框选位置原地弹出结果小窗（原文 + 一键复制 + 逐词释义，Esc / 失焦 / 15 秒超时关闭）。
- **排障日志**（恒开）：`logs/snip/snip-YYYYMMDD.log` 逐次记录运行库加载、选区坐标、
  OCR 逐行文本与置信度、放大倍数、查询决策与耗时；`logs/snip/crops/` 保存最近 20 张选区图。

### 划词查词（选中 + 快捷键）

在任意程序里**选中文字**，按 **Ctrl+Alt+D**（可改绑）→ MiniDict 在鼠标附近
**弹出释义气泡**，直接显示各词库释义——不打断当前窗口，气泡内可发音、
点「⤢ 主窗完整结果」进主窗；长句仍进主窗句子视图。

- **零依赖实现**：ctypes `SendInput` 模拟 Ctrl+C 让目标程序复制选中内容
  （先等物理修饰键松开，避免 Ctrl+Alt+D 还按着时被目标程序当成 Ctrl+Alt+C 吞掉），
  轮询剪贴板取词后**恢复原剪贴板文本**（不破坏你复制过的东西）；
- **气泡弹窗**：词/短语在鼠标旁弹无边框气泡直接看释义；气泡不写主窗、
  不填输入框，点「⤢ 主窗完整结果」才回填主窗并查询；🔊 直接朗读气泡词
  （不依赖主窗状态）；Esc / 点回工作窗口自动关闭；主窗已在前台时按
  Ctrl+Alt+D 退化为唤起主窗（同 Ctrl+Alt+M）；
- **📌 固定主窗**：底栏「📌 固定」把主窗置顶钉在当前位置（GoldenDict 图钉
  语义）——划词气泡、截图取词时主窗结果始终可见不被覆盖；再点一次取消；
  窄窗时按钮缩为图标（📍=已固定）；
- **智能分流**：单词/短语（≤7 词）整体进查词管线（含中文，走中文反查）；
  含句末标点的长句或 ≥8 词自动进句子视图；
- **主窗在前台时自动退化为唤起**：MiniDict 自己是前台窗口时没有选中文本
  可取，此时按 Ctrl+Alt+D 直接唤起主窗并聚焦输入框（同 Ctrl+Alt+M），不报错；
- **已知局限**：目标程序必须响应 Ctrl+C 复制（极少数终端 / 只读查看器不支持）；
  目标程序以管理员权限运行而 MiniDict 不是时，模拟按键被系统拦截；
  若原剪贴板是图片/文件等非文本内容，被目标程序的复制覆盖后无法还原。

### 生词本、历史与联想

- 输入联想：英文按前缀跨库联想，中文按释义反查联想；↑/↓ 选择、Enter 查询、Esc 关闭。
- 查词历史（`history.json`）可在底部窗口回查/清空；生词本（`mywords.json`）首次运行预置种子词表。
- 窗口宽度 ≤560px 时自动隐藏热键提示，底部「历史 / 快捷键 / 我的单词 / 词库管理」四按钮保持原序。

### MDX / MDD 富文本词条

MDX 词库不再一律转纯文本：**有 HTML 的词条走富文本渲染**（对标 GoldenDict-ng
/ MDict 的文章视图），观感差距最大的牛津类 MDX 保留原有的分层、音标、色彩
与发音按钮版式。渲染引擎三级回退：

1. **tkinterweb（推荐）**：Tkhtml3 内核——**MDict PC 版同款**，HTML 4.01 +
   CSS 2.1 全兼容（表格/列表/图片/样式）。`pip download tkinterweb
   tkinterweb-tkhtml` 两个 wheel 放 `vendor/wheels/` 即自动加载
   （win_amd64；不入 git）；嵌入结果区随窗口宽度自适应重排；
2. **自研 HTML 子集渲染器**：粗斜下删、sup/sub、行内样式、空白折叠、
   `display:block` 分层、ul/ol、h1-h6、极简 CSS（`.class`/元素选择器）；
   未知标签透传内容，畸形 HTML 绝不崩溃；
3. **纯文本管线**：`definition` 纯文本原样保留（句视图、中文反查、划词
   气泡、收藏全部不受影响）；任何异常或零产出自动回退到这级。
- **MDD 资源按需读取**：`.mdx` 自动挂载同名 `.mdd`/`.css`（zip 导入时
  自动解包校验修复）；图片 PNG/GIF 内置解码、JPEG 可选 Pillow；缺失图标
  静默不占位，音频按钮仍可点（🔊），损坏资源标 🖼；
- **音频链接**：`sound://` 与 .mp3/.wav 结尾的链接点击即播（wav 走
  winsound，mp3 走 MCI，均为零依赖；Speex .spx 暂不支持播放）；
- **词条内跳转**：`bword://` 链接点击即回主窗查该词；
- **兼容现有设计**：纯文本管线原样保留——`definition` 仍是纯文本（句视图、
  中文反查、划词气泡、收藏全部不受影响）；富文本只在主窗结果区渲染，
  任何异常或零产出自动回退纯文本。

---

## 界面一览

| 区域 | 内容 |
|---|---|
| **搜索区** | 输入框 + 查词按钮 + 截图取词（次要样式），截图不再独占一行 |
| **结果区** | 查询词标题行（右侧发音 / 收藏）→ 词典词头行（词性 + 词库名）→ 音标行 → 释义分层 |
| **底栏** | 左侧统计与瞬时消息，右侧四个功能按钮；窄窗下省略统计与热键提示，保证四按钮可见 |

以下均为程序真实运行截图。

### 查词：分层词条与词头操作

![查词主界面](docs/screenshots/01-entry.png)

查询词行右侧是发音与收藏；词典词头带词性和〔词库名〕，音标独占一行，UK/NAmE 同排。

### 句子视图：词性着色与逐词注释

![句子视图](docs/screenshots/02-sentence.png)

词组橙色、动词绿、形/副紫、虚词灰；图例只在句视图出现，注释行的〔名〕〔动〕与图例同色。

### 词库管理：导入与启用

![词库管理](docs/screenshots/03-dictmgr.png)

勾选启用、逐库移除、底部导入新词库；词库路径与哈希记在 `dicts.json`。

### 生词本：收藏与复习

![生词本](docs/screenshots/04-mywords.png)

收藏的词可在此回查、删除，或点「查这个词」直接进详情。

### 快捷键：全局热键改绑

![快捷键设置](docs/screenshots/05-hotkeys.png)

点「修改」后直接按下新组合键，支持 Ctrl / Alt / Win 修饰键或 F1–F24。

### 窄窗：四个按钮优先

![560 窄窗](docs/screenshots/06-narrow.png)

宽度 ≤560px 时收起统计与热键提示，底栏四个按钮全部保留；标题行的发音/收藏折到下一行右侧。

---

## 快捷键

| 热键（默认，可配置） | 作用 | 范围 |
|---|---|---|
| **Ctrl+Alt+S** | 截图取词 | 全局 + 应用内 |
| **Ctrl+Alt+D** | 划词查词（先在任意程序选中文字） | 全局（Windows） |
| **Ctrl+Alt+M** | 唤起主窗并聚焦输入框 | 全局（Windows） |
| **Ctrl+F** | 聚焦输入框 | 应用内 |
| **Esc** | 取消选区 / 关闭弹窗 / 关闭联想框 | 应用内 |

默认键刻意统一用 Ctrl+Alt 组，避开单键与常见应用组合（F4 关标签、
Ctrl+O 打开文件、Ctrl+Q 退出——全局热键会把这些键整组吞掉）。

右下角「快捷键」可改绑（需含 Ctrl/Alt/Win 或 F1–F24），配置存 `hotkeys.json`。
全局热键在 Windows 用 `RegisterHotKey` + `GetMessageW` 实现（零依赖），其他平台自动降级为应用内快捷键。

---

## 个性化设置

### 可选加速库（不需要 pip install）

simplemma / RapidFuzz / symspellpy 是三个可选增强：

| 库 | 解决什么 | 缺失时 |
|---|---|---|
| simplemma | 无 Hunspell 词缀库时兜底词形还原 | 回退盲拆 |
| RapidFuzz | 加速模糊匹配建议 | 回退 difflib |
| symspellpy | 补拼写建议与 OCR 粘连串分词 | 回退空建议 |

它们从 `vendor/wheels/` 的 wheel 按需解压到运行缓存后加载，不进 `site-packages`、wheel 不进 git；
任何一库缺失都会静默降级，核心查词行为不变。

### 离线整句译文

CTranslate2 + Argos OPUS-MT 模型支持英→中 / 中→英双向懒加载。模型与 wheels 放 `vendor/mt/`
（体积大，不进 git，见 `vendor/mt/README.md` 与 `NOTICE.md`）。模型缺失时译文层整块隐藏，
查词与组装照常可用；译文标注“离线模型，仅供参考”，与词库组装行并列不覆盖。

---

## 你的数据

MiniDict 的所有数据都留在本机。以下文件都**不进 git**：

| 文件 | 内容 | 用途 |
|---|---|---|
| `dicts.json` | 词库路径与哈希 | 下次启动自动加载词库 |
| `history.json` / `mywords.json` | 查词历史 / 生词本 | 回查与复习 |
| `queries.db` | 结构化查询日志 | 导出给 AI 分析（见下） |
| `logs/snip/` | 截图日志与选区图 | OCR 排障 |

### 把查词记录导出给 AI 分析

每次查词都会旁路写入本机 SQLite `queries.db`；写库失败静默跳过，绝不影响查词。
默认上限 10 万条，超出自动删最旧。

字段（`queries` 表）：

| 字段 | 含义 |
|---|---|
| `ts` | ISO8601 时间戳（本地，毫秒） |
| `query` | 查询原文 |
| `kind` | 形态：`word` / `zh`（中文反查）/ `multi` / `sentence` / `miss` |
| `source` | 来源：`entry`（回车/按钮）/ `typing`（逐键）/ `suggest`（联想）/ `click`（点词）/ `snip`（截图取词）/ `select`（划词） |
| `hit` / `n_results` | 是否命中 / 命中词条数 |
| `dicts` | 命中的词库名（JSON 数组） |
| `elapsed_ms` | 查询耗时 |
| `session` | 启动会话标识（同一次运行相同，便于分组） |

导出命令：

```bash
python tools/export_queries.py                       # 打印统计摘要（默认）
python tools/export_queries.py --out q.jsonl         # 全部导出为 JSONL（喂 LLM 首选）
python tools/export_queries.py --last 200 --out recent.jsonl
python tools/export_queries.py --since 2026-12-03T00:00:00 --out today.jsonl
python tools/export_queries.py --fmt csv --out q.csv --stats-out summary.json
```

JSONL 每行一条记录，可直接作为上下文喂给 AI。示例 prompt：

> 以下是我的查词记录（JSONL）。请统计最常查的 20 个词、中文反查占比、
> 命中率低的查询及其可能原因，并建议我应该重点补哪些词库。

如需调整上限，改 `QueryLog(max_rows=...)`；清空记录可在 Python 里调 `QueryLog(path).clear()`。

---

## 常见问题

**双击 `minidict.cmd` 没反应？**
需要带 tkinter 的 Python 3。启动器会依次尝试已知安装和 PATH 中的解释器并验证 tkinter；
都找不到时会弹窗提示。也可手动运行 `python -m minidict` 看报错。

**查不到词？**
先在「词库管理」确认词库已导入且勾选启用。查词支持大小写与重音归一化及通配符；
单词查不到时会给出词形还原提示与拼写建议。

**截图取词识别不准？**
选区尽量贴合文字；小字会自动放大。OCR 运行库缺失时功能不可用，请检查 `vendor/wheels/`；
逐次识别详情见 `logs/snip/` 日志。

**截图时画面变糊或黑屏？**
遮罩背景是冻结快照经 LANCZOS 降采样生成，属正常现象；生成失败会自动降级为半透明遮罩，
Esc 随时退出。若异常退出，堆栈会写入截图日志且主窗自动恢复。

**划词查词没反应？**
目标程序必须响应 Ctrl+C 复制（浏览器、Office、常规编辑器都支持；少数终端用
Ctrl+Shift+C，只读查看器可能不支持复制）。目标程序以管理员权限运行时系统会
拦截 MiniDict 的模拟按键（以管理员身份运行 MiniDict 可解决）。选中文本与
剪贴板现有内容相同时，靠剪贴板序列号仍能识别新复制，不影响取词。
快捷键被其他程序占用时，到「快捷键」设置里换一个组合键即可。
排查失败原因可看 `logs/select/select-YYYYMMDD.log`（每次划词记录原剪贴板、
修饰键等待、Ctrl+C 投递与前台窗口标题、超时/取词结局）。

**发音没声音？**
发音使用 Windows SAPI TTS，依赖系统已安装的语音；只朗读当前查询词，不读输入框残留文本。

**看不到整句译文？**
离线译文是可选层，模型缺失时整块隐藏，这是预期降级，不影响查词。

**窗口太窄按钮挤不下？**
宽度 ≤560px 时自动隐藏热键提示，保证四个功能按钮不被挤掉。

---

## 版本说明

当前版本：**v0.3.0**（2026-12-03 · 稳定性与性能专项）。

采用语义化版本 `vMAJOR.MINOR.PATCH`；尚未发布正式版（`MAJOR = 0`），因此 `MINOR` 递增代表
一批用户可见功能，`PATCH` 递增代表缺陷修复。本仓库暂不打 git tag，版本以本文档为准。

| 版本 | 日期 | 主要内容 |
|---|---|---|
| **v0.3.0** | 2026-12-03 | 稳定性与性能专项：中文反查全量索引、OCR 异步化、截图日志、SQLite 查询日志、可选库加速、UI 增强 |
| v0.2.0 | 2026-12-03 | 功能成型：双向离线翻译、截图取词、词条分层排版、词性着色、单实例 |
| v0.1.0 | 2026-11 | 初始版本：零依赖词典内核、StarDict/MDX、历史/生词、全局热键、离线发音 |

逐项变更见 [CHANGELOG.md](CHANGELOG.md)。词库版本（如 Oxford_mdict 的版本）由词库自身维护，
与上表的应用版本无关。

---

## 给开发者

### 测试

脚本式测试（非 pytest 收集式），在仓库根目录直接运行：

```bash
python tests/test_affix.py         # 词缀引擎 + 真实 en_US 回归
python tests/test_assembly.py      # 组合查询 / 词组 / 句视图 / 词性着色 / 返回导航
python tests/test_dictlib.py       # 词库解析细节
python tests/test_hotkeys.py       # 热键绑定、队列分发、截图恢复
python tests/test_offline_mt.py    # 双向离线译文层降级与并列渲染（假翻译器）
python tests/test_ocr_vendor.py    # vendor wheel 选包矩阵 / 解压 / 导入
python tests/test_querylog.py      # SQLite 查询行为日志（含 CSV 公式注入转义）
python tests/test_logprivacy.py    # 划词/截图日志隐私开关与清理入口
python tests/test_optional.py      # 可选库加载与缺库降级
python tests/test_snip_popup.py    # 取词弹窗（需图形环境）
python tests/test_tips.py          # 输入联想（需图形环境）
python tests/test_ocr.py           # OCR 查词链路（需图形环境 + OCR 运行库）
```

最近一轮结果：**544 项通过、0 失败**（affix 29 / assembly 109 / dictlib 23 /
htmlrich 56 / hotkeys 50 / logprivacy 18 / offline_mt 23 / ocr_vendor 24 /
optional 26 / querylog 49 / richweb 27 / select 65 / snip_popup 34 / tips 11），
GUI 冒烟通过。
CI 在 Windows + Python 3.11 / 3.12 / 3.13 上逐个运行零依赖测试套件——
覆盖上表 14 个套件中的 13 个（`test_ocr_vendor` 依赖不入库的 vendor
wheels 跳过；`test_richweb` 无 Tkhtml 时自动只跑纯逻辑段）。

### 项目结构

```
minidict/
├── minidict/
│   ├── app.py           # 主窗装配、查询管线、热键、发音
│   ├── dictlib.py       # 词库加载、归一化、中文反查、MDX/StarDict
│   ├── affix.py         # Hunspell 词缀引擎
│   ├── fuzzy.py         # 模糊匹配（RapidFuzz 可选）
│   ├── lemma.py         # 词形还原 / 拼写建议 / 粘连串分词（可选库封装）
│   ├── optional.py      # 可选库 wheel 选择与降级加载
│   ├── offline_mt.py    # 双向离线译文（CTranslate2，vendor/mt）
│   ├── hotkeys.py       # 全局热键（Windows）
│   ├── ocr.py           # 离线 OCR + 小字放大
│   ├── sniplog.py       # 截图取词日志
│   ├── querylog.py      # SQLite 查询行为日志
│   ├── snip.py          # 截图取词链路 mixin
│   ├── subwindows.py    # 词库/历史/生词副窗 mixin
│   ├── render.py        # 词条分层排版 mixin
│   └── sentence.py      # 句子视图/组装 mixin
├── minidict.cmd         # Windows 启动器
├── assets/              # 内置示例词库与生词种子
├── tests/               # 脚本式测试
├── tools/               # 辅助脚本（查询日志导出等）
├── docs/                # 设计/对比文档
├── vendor/              # OCR 与翻译运行库、模型（不进 git）
└── *.json / dicts/ / logs/ / queries.db*   # 运行时数据（不进 git）
```

代码与数据分离：路径统一由 `minidict/__init__.py` 的 `ROOT` 派生；不采用 `src/` 布局，
clone 后直接双击启动器即可运行。

---

## 许可与免责

- 本项目代码以 [MIT License](LICENSE) 开源；净室实现，不含任何第三方软件代码。
- **不分发任何词库文件**：Oxford_mdict 等词库的词条内容版权归其权利人所有，
  不在 MIT 覆盖范围内；请从合法来源获取并遵守对应许可证，MiniDict 仅在
  本机读取用户自备的词库。
- OCR / 翻译运行库与模型的许可证见 `vendor/mt/NOTICE.md` 及相关 Release 说明。
