# 欧路词典（Linux v26.11.4）核心功能逆向分析 → MiniDict 适配评估

> 分析工具：Craft Anything v0.7.0（clean-room 逆向引擎）
> 分析对象：`eudic.AppImage` v26.11.4 解包主程序 `eudic`（14MB，未 stripped，25988 符号）
> 方法：符号表类聚类（15381 个函数）+ Craft Anything 反汇编/交叉引用验证。
> 本文只描述行为与设计思路，不复制任何欧路代码；MiniDict 实现全部为净室重写。

## 一句话结论

欧路的竞争力集中在 **词库引擎（EuDataBase，1949 个方法）+ 多格式导入（MDX/StarDict/Babylon/Eudb）+ 学习闭环（生词本/分类/单词卡）**；MiniDict 已覆盖「查词 + 导入 + 生词本」骨架，原评估的三项差距——**MDX 格式支持、词形还原（查 running 找到 run）、查词历史**——均已落地（MDX/MDD 含富文本文章视图与资源渲染；词形还原为净室 AffixMgr + 真实 en_US 词缀数据验证；历史为 history.json + queries.db 行为日志）。屏幕取词也已实现（离线 OCR 路线）；云同步、在线 TTS 仍不采纳。

## 欧路架构地图（符号证据）

| 子系统 | 核心类 | 方法数 | 证据要点 |
|---|---|---|---|
| 词库引擎 | `EuDataBase` | **1949** | `LibEudb::FindRecordByWord` 反汇编确认为**索引二分查找**（count 比较 + 折半分支）；`CommonIndexIO` 独立索引读写层 |
| 专有格式 | `EuDataBase::LibEudb(+Input)` | — | `deCompressChunk`、`calcMotherExeHash`：加密压缩块按需解压（56 11 魔数，专有格式，不可复用） |
| 开放格式 | `LibMdx`、`LibStarDict`、`Babylon` | — | MDX：`buildCommonIdx`/`collectContentOffsetsFromIndexChunk`；StarDict：同名 `FindRecordByWord` 接口（多格式统一抽象） |
| 主窗口/查词 | `DictMainWindow` | 335 | `topSearchBarEditTextChanged`（输入即查）、`fullTextSearchReturn`、`setCurrentSearchGroupId`（词典组） |
| 拼写/词形 | `AffixMgr` / `SuggestMgr` / `Hunspell` | 107/44/50 | affix 前后缀树、`compound_check`（复合词）、词形还原——即查 `running` 能落到 `run` |
| 中文释义联想 | `EuDataBase::ChineseWordExplanationSimilarity` | — | `oneHotEncoding` + `computeCosineDistance`：对中文释义做向量余弦相似度，实现"按释义模糊找词" |
| 发音 | `NetTtsEngine(+Stream)` | 75/31 | 在线 TTS（Bing 语音，mp3 解码播放）+ 本地音频文件播放 |
| 屏幕取词 | `CaptureWindow` | 125 | 划词/热键弹窗、多词典轮播（`btnNextDictTriggered`） |
| 学习闭环 | `StudyMainMng/Category/Editor` | 75/42/96 | `addWord/importStudy/ExportStudy/studySync`、生词分类树、单词卡 |
| 用户数据 | `CppSQLite3*` | ~130 | 用户数据/配置/历史全部落 SQLite |
| 搜索历史/等级 | `EuDataBase::CustomizeSQL` | — | `getHistorySearchCount`、`initLevelWords`（词汇分级） |
| 全文检索 | `LibEudb::getFullTextSearchResult` | — | 按词典开关（`btnToggleFulltextClick`） |
| 词库许可 | `DictLicense` | 47 | 验证/授权专有词库 |

## MiniDict 现状对照

MiniDict（本仓库 main，18 模块约 7,900 行）已实现：查词（归一化/通配/前缀提示）、MDX/MDD 导入与富文本文章视图（Tkhtml3 内核 + 自研子集渲染双引擎、MDD 图片/音频资源）、StarDict/CSV/TSV/JSON/TXT 导入、词形还原（净室 AffixMgr）、拼写建议、词库管理器（启用/停用/移除，持久化）、我的单词、中→英反查（`search_zh`）、Windows SAPI 发音、划词查词（Ctrl+Alt+D 气泡）、截图取词（RapidOCR 离线）、离线译文层（`offline_mt`）、查询行为日志（`queries.db`）。

## 评估结论（按优先级）

### ✅ P0 建议采纳（价值高、复杂度可控）

| 功能 | 欧路做法 | MiniDict 实现建议 | 评估理由 |
|---|---|---|---|
| **MDX 词库导入** | `LibMdx` 自建索引，zip/none 压缩块 | 纯 Python 实现 MDX v2 解析（zlib 块 + UTF-16 索引），不支持 LZO 时给出明确提示 | MDX 是中文学习者词库生态的最大宗格式；欧路自身也支持，属开放规范 |
| **词形还原** | Hunspell AffixMgr 全套词缀树 | 轻量规则版：查不到时依次尝试小写化、去 `-s/-es/-ed/-ing/-ly` 再查 | 学习者高频痛点；规则版能覆盖绝大多数场景，无需引入 Hunspell 依赖 |

> **v0.4 更新（AffixMgr 迁移落地）**：词形还原已从"盲拆规则"升级为**有验证的词缀引擎**
> （`affix.py`，净室重写）：解析公开规范格式的 Hunspell `.aff/.dic`（PFX/SFX 规则、
> strip/condition、前缀×后缀跨积），词根候选须在 `.dic` 中带对应旗标才生效。
> 实测 en_US（48,262 词条）：`studies→study`、`spied→spy`、`unzip→zip`、
> `unhappiness→happy`（跨积）；`running/wolves/knives` 等不规则形由 `.dic` 直接收录
> （与 Hunspell 语义一致）。未迁移：`compound_check`/`cpdpat_check`（复合词规则，
> 对查词典场景收益低）、phonetable/convtable/breaktable（拼写建议已由 difflib 覆盖）。
> 查询链路对齐欧路：显示词库优先吃词根 → 盲拆兜底 → 词缀库词形展示。

> **v0.4 追加（输入联想迁移）**：`DicLibs::addNormalizedSuggestionList` /
> `_exp_AddSuggestion` 的联想管线已净室迁移为输入框下实时候选列表——
> 英文输入走前缀联想（短词优先），中文输入走**释义联想**（`search_zh` 反查）；
> Hunspell 词缀库不参与联想候选（与欧路：拼写字典只做词形还原一致）。
| **查词历史** | SQLite 记录 + 计数 | 追加式 `history.json`（时间 + 词），主窗口可回看最近 100 条 | 实现成本极低，配合"我的单词"形成完整闭环 |
| **无结果时拼写建议** | Hunspell `SuggestMgr` 编辑距离 | `difflib.get_close_matches` 从词库键空间取 top3 | 查错词时的体验救场；纯标准库 |

### ⚠️ P1 可选（有价值但成本中等）

| 功能 | 欧路做法 | MiniDict 建议 | 理由 |
|---|---|---|---|
| 全文搜索 | 每词典可开关的全文索引 | SQLite FTS5（`CREATE VIRTUAL TABLE ... USING fts5`） | 大词库全文检索有用，但引入 SQLite 依赖与索引构建时间；词库小收益小 |
| 生词分类 | 分类树 + 拖拽 | 单层分类标签（`mywords.json` 加 `category` 字段） | 学习场景有用；树形+拖拽 UI 在 Tkinter 里成本过高 |
| 生词导出 | `ExportStudy` 多格式 | 导出 CSV（兼容本仓库 `导入` 格式，形成回路） | 简单且实用 |
| 中文释义模糊反查 | one-hot + 余弦相似度 | 现有 `search_zh` 子串匹配已够用；大词库可升级 FTS | 欧路为海量数据设计，MiniDict 规模下收益有限 |

### ❌ 不采纳（越界或得不偿失）

| 功能 | 欧路做法 | 不采纳理由 |
|---|---|---|
| 屏幕取词/热键弹窗 | `CaptureWindow`（125 方法）+ 全局热键 | 需要系统级 X11/Win32 hook，与"最小程序"定位冲突 |
| 云同步/账号 | `LibCfgOnlineSyncManager`、`ThirdPartyLogin` | 需要服务端；MiniDict 定位纯本地 |
| 在线 TTS | Bing 语音 mp3 拉流 | 引入网络依赖与隐私问题；保留现有离线 SAPI，够用 |
| Eudb 专有格式 | 加密压缩块 + `calcMotherExeHash` | **专有加密格式，解析/兼容涉版权风险**，永不触碰 |
| Babylon/Lingoes | BGL 解析器 | 格式萎缩，优先级低于 MDX |
| 词典组/多标签 | `setCurrentSearchGroupId`、TabWidget | UI 复杂度指数上升，与最小化目标冲突 |

## 建议路线图（MiniDict v0.3）

1. **P0 四项**：MDX 导入 → 词形还原 → 查词历史 → 拼写建议 —— ✅ 全部落地
   （MDX 含 MDD 资源与富文本；拼写建议用 RapidFuzz/difflib 轻量实现）
2. P0 落地后再评估 P1（先做生词导出 CSV）
3. 保持原则：不触碰 Eudb 专有格式、不引入网络依赖、不复制欧路代码

## 附：词库引擎（EuDataBase）内部设计专项分析

`EuDataBase` 1949 个方法按子模块拆解后的引擎级评估：

| 子模块 | 方法数 | 设计要点 | 对 MiniDict 的价值 |
|---|---|---|---|
| `StrOpt` | 115 | **查询归一化管道**：`normalize`/`compare`（忽略大小写）、`removeAccentForIdx`（去重音）、`isWildcardQuery`+`pattern_match`（`*`/`?` 通配）、`escapeFTSMatch`、`simplized/traditionalized`（简繁转换）、`calcWordDistance`（编辑距离供拼写建议） | ✅ 采纳轻量版：查询前统一小写+去重音；通配符用 `fnmatch` 即可支持 |
| `DicLibs` | 236 | **多库聚合器**：统一查询入口、`deferLoadLib`（**大词库懒加载**）、`detectNewLib`（词库目录热发现）、`addNormalizedSuggestionList`（建议列表一次聚合） | ⚠️ 采纳两点：StarDict/MDX 大词库改**懒加载索引**（按需读词条，不整本进内存）；导入目录时自动发现新词库 |
| `DicInfo` | 46 | 词库元数据：`calculateHashFromFile`+`generateDicID`（**按内容哈希识别词库**，防重复导入）、分类/在线/语音标志 | ✅ 采纳：词库身份 = 文件 SHA-256，重复导入同文件时提示已存在 |
| `DBIndex` | 25 | 索引项抽象 + 多比较器（`Comparor_iWord` 忽略大小写、`Comparor_Rating` 按词频排序） | ⚠️ 采纳思想：前缀建议按词频/长度排序而非字母序 |
| `WordInfoCache` | 42 | SQLite 缓存词条详情/学习记录，事务写入 | ❌ 现阶段 JSON 足够；规模上去后再迁 SQLite |
| `LibEpwing`(60)/`JpWordType`(113)/`LibLdx` | — | 日语系格式（EPWING/LDX）与日词分析 | ❌ 不采纳：超出英汉学习定位 |
| `MD4_mdx` | 24 | MDX 头校验与**加密 MDX 的 MD4 密钥派生** | ✅ 实现MDX导入时需要：标准 MDX 规范的一部分，非欧路专有 |
| `DicHTMLLayout` | 31 | 每词典独立 HTML 样式布局 | ❌ 不采纳：MiniDict 用统一结构化渲染 |

**引擎层结论**：欧路引擎最值得借鉴的不是某个算法，而是三层设计——①**查询归一化管道**（大小写/重音/通配统一处理后再进索引）、②**懒加载 + 内容哈希识别**（大词库可用性）、③**建议一次聚合**（多来源建议合并去重）。三者都可以用纯标准库做轻量实现，不影响"最小程序"定位。

## 分析过程证据（可复现）

```bash
cd /workspace/craft-anything
BIN=target/release/craft-anything-cli
E=/workspace/eudic-test/squashfs-root/eudic
$BIN --deep triage "$E"                       # 格式/框架识别（Qt, GCC 11.4, 25988 符号）
$BIN --deep core_overview_show "$E"           # 16763 函数 / 135万指令 / 62575 字符串
$BIN --deep native_functions_list "$E" --limit 400
$BIN --deep native_function_study "$E" \
  --function "_ZN10EuDataBase7LibEudb16FindRecordByWordERNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEERNS_7DBIndexE"
# 符号聚类：nm -C eudic | awk '$2~/^[TtWw]$/{print $3}' → 类清单
```

## 附：截图取词（SnipCapture / OCR）实现专项分析 v2

> 分析对象：欧路 Linux AppImage v26.11.4（eudic 主二进制，nm 符号 + 反编译伪代码 + .rodata 字符串）

### 一、总体架构：本地无 OCR 引擎，OCR 走「Windows 系统 OCR + 云端 API」双通道

| 证据 | 结论 |
|---|---|
| `nm -D` 无 tesseract/leptonica 任何符号 | 本地**没有**内置 OCR 引擎 |
| .rodata 字符串 `/CapabilityName:Language.OCR~~~en-US~0.0.1.0` | Windows 打包版声明 UWP OCR 能力（Windows.Media.Ocr 系统级 OCR） |
| `HttpManager::translateOcrRequest(QPixmap, QString, callback)` + 端点字符串 | 存在云端 OCR 通道 |
| `EUOCRAnalysis::ocrResult` 解析字段 `textAngle/lines/paragraphs/text/word/boundingBox` | 返回 schema 与 **Windows.Media.Ocr**（OcrResult/Lines/Words/BoundingBox）完全一致；`phonitic/explain` 为欧路附加的词典注释字段 |
| `mnuScreenShotSlot` / `closeScreenShot` / `hideOtherScreenShotAmplifer` 反编译均为 `return;` | Linux 版截图取词 UI 是**空壳 stub**，共享管线代码保留 |

### 二、完整链路（按 Windows 版还原）

1. **触发**：菜单 `DictMainWindow::mnuScreenShotSlot` 或热键（设置项 `ShortCut_SnipCapture`，
   存于 `SettingsEx` 组 "DICT"，键 `hotkeySnipCapture`）→ `HotkeyEngine::hotkeyActivated` 发 Qt 信号
   → `CaptureWindow::hotkeyActivatedSlot(EudicHotKeyAction)` 分发（划词/剪贴板/自动取词/发音等同源分发）。
2. **截图前**：`hideForSnipCapture` / `forceHideForSnipCapture` 读设置 `DICT/HideMainWindowOnSnipCapture`，
   隐藏主窗与放大镜（避免截到词典自身）；截图后 `showForSnipCapture` 按窗口各自可见性恢复。
3. **识别**：
   - 云端：`QHttpMultiPart` + `QHttpPart(Content-Type: application/octet-stream)`，
     `QPixmap::save` 进 `QBuffer`，POST `api.frdic.com/api/v2/dicts/ocr?mode=explain&primarylang=<语言>&paragraph=true`，
     回调 `(bool ok, int code, QString json)`。`mode=explain` 表示服务端识别后**直接附词典释义/音标**。
   - 本地（Windows 版）：系统 OCR 按 capability 声明调用（见上 schema 证据）。
4. **解析**：`EUOCRAnalysis::ocrResult` 用 `QJsonDocument→QVariantMap` 逐层取
   `lines/paragraphs/word/boundingBox` 组装 `std::vector<EUOCRResultItem>`；
   `EuDataBase::StrOpt::parseOcrResult` 清洗识别文本（去重音/标点）供查词。
5. **展示**：复用取词结果窗 `CaptureWindow`（QWebEngine 渲染释义，
   `getFinalRect`/`calculateFinalRectFromHtmlHeight` 按 HTML 高度自适应弹窗大小）；
   鼠标取词小弹窗为 `CaptureGrabWnd::nativeShow(3×QString, QPoint, bool)`（设置组 `CAPTURE/CapPopupIconStyle`）。

### 三、Linux 版现状

- 截图取词的**交互层**（选区遮罩、放大镜、屏幕截图触发）在 Linux 编译单元里是空函数；
- 但**共享管线完整保留**：SnipCapture 热键配置读写、主窗隐藏/恢复、
  `HttpManager::translateOcrRequest` 云端请求、`EUOCRAnalysis::ocrResult` 解析、结果窗复用。
- 无 X11 直接取词调用（`XQueryPointer` 等未链接），鼠标取词依赖 Qt 事件与 WebView 内 selection。

### 四、对 MiniDict 的评估（净室）

- **可迁移的是架构模式**，不是协议：截图 → 识别 → 查词 → 自适应弹窗。
- 欧路云端 OCR 是专有付费接口，**不逆向、不复刻调用**（本分析仅记录存在性）。
- 若 MiniDict 将来做截图查词，净室路线：
  1) 截图用系统工具（Linux: gnome-screenshot/flameshot CLI；Windows: Win+Shift+S 剪贴板轮询
     —— 即复用已有的 `CaptureWindow::clipboardUpdated` 思路）；
  2) OCR 用本地 tesseract（会破坏零依赖原则）或用户自配外部命令；
  3) 识别文本直接进现有查词管线（normalize → 词缀引擎 → 显示词库）。
  当前结论：**优先级低，暂不迁移**；MiniDict 保持「查词 + 导入 + 生词本」最小定位。
