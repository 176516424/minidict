# 欧路词典 vs MiniDict 功能对比报告

> 对比依据：欧路 Linux AppImage v26.11.4 主二进制（nm 符号表 16,763 函数 + 反编译伪代码 + .rodata 字符串）
> vs MiniDict 工作区实现（minidict 包 18 个模块约 7,900 行纯 Python，零第三方依赖，可选 vendor 增强）。

## 一、总体定位

| | 欧路词典 | MiniDict |
|---|---|---|
| 代码规模 | 16,763 函数、25,988 符号的单体 Qt/C++ 应用（另含 WebView 内嵌网页前端） | 约 7,900 行 Python（18 模块），Tkinter UI，无需安装 |
| 网络依赖 | 云端词典、TTS、OCR、配置同步、账号授权 | **零云端调用**（OCR 亦纯离线） |
| 依赖 | Qt / WebEngine / SQLite / Hunspell / boost / pcre 等十几个三方库 | 标准库 + 可选增强（OCR/拼写/富文本均 vendor 内置） |

MiniDict 不是复刻欧路全部功能，而是净室迁移其**查词典引擎设计**并保持最小定位。

## 二、逐模块对比

### 1. 查词管线（核心）

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 查询归一化 | `StrOpt::normalize`（去重音、大小写折叠） | `dictlib.normalize`（同样式） | ✅ 已迁移 |
| 二分查找 | `FindRecordByWord` | `SimpleDict`/`MdxDict` 内排序 + bisect | ✅ 对齐 |
| 通配符查询 | `*` / `?` | fnmatch 实现 | ✅ 已有 |
| 前缀查询 | `DBIndex` 前缀索引 | `prefix()` 方法 | ✅ 已有 |
| 中文反查 | 释义索引反查 | `search_zh` 倒排 | ✅ 已有 |
| 词形还原 | AffixMgr 词缀树（规则验证） | `AffixMgr` 净室重写 + 盲拆兜底 | ✅ 已迁移（v0.4） |
| 拼写建议 | Hunspell `SuggestMgr`（ngram/phonet） | RapidFuzz token 集合比对（vendor 可选）+ difflib 兜底 + symspellpy 补足 | ⚠️ 简化版够用 |
| 词族展开 | `expand_rootword` | `AffixMgr.generate` | ✅ 已迁移 |

### 2. 词库格式

| 格式 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| MDX/MDD | LibMdx 全套（含加密、LZO） | MDX v1/v2 zlib 读取 + 懒加载 + MDD 资源（图片/音频）+ 富文本文章视图（Tkhtml3 内核 / 自研子集渲染双引擎） | ✅ 常用子集 + 富文本 |
| StarDict | LibStarDict（.dict.dz） | `.ifo/.idx/.dict(.dz)` + 按需读取 | ✅ 已有 |
| CSV/TSV/JSON/TXT | —（自有格式为主） | 全支持，零依赖 | ✅ MiniDict 独有优势 |
| 欧路自带 `.eudic/.bin` | 加密私有格式 | 不逆向、不复刻 | ❌ 有意不做（版权红线） |
| 词库内容哈希判重 | `DicInfo::calculateHashFromFile` | SHA-256 `file_hash` | ✅ 已迁移 |
| 懒加载 | `DicLibs::deferLoadLib` | MDX 释义按需解压 + 词库引擎延迟加载 | ✅ 已迁移 |

### 3. 输入联想

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 前缀联想 | `addNormalizedSuggestionList` | 输入框实时候选框 | ✅ 已迁移 |
| 中文释义联想 | 同上管线 | 中文输入 → `search_zh` 反查 | ✅ 已迁移 |
| 键盘操作 | ↑/↓/Enter | ↑/↓/Enter/Esc | ✅ 对齐 |
| 联想排序 | `Comparor_Rating`（评分排序） | 短词优先 | ⚠️ 简化 |
| 只取显示词库 | 拼写字典不参与联想 | 同规则 | ✅ 对齐 |

### 4. 截图取词 / 取词弹窗

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 截图触发 | 热键 + 菜单（`ShortCut_SnipCapture`） | F4 全局热键 + 按钮 | ✅ 已迁移 |
| 截图前隐藏主窗 | `HideMainWindowOnSnipCapture` | withdraw/deiconify 全路径恢复 | ✅ 对齐 |
| OCR 来源 | Windows 系统 OCR + 云端 API | **RapidOCR 离线**（vendor 内置，零安装） | ✅ 路线不同但更轻 |
| 结果原地弹窗 | `CaptureGrabWnd::nativeShow` | `_snip_popup`：原文+复制+逐词释义 | ✅ 已迁移 |
| 复制原文 | 支持 | 「复制原文」按钮 | ✅ 对齐 |
| 多单词 | 逐词识别 | tokens 逐词查词（≤6 个去重） | ✅ 对齐 |
| 选区放大镜 | `hideOtherScreenShotAmplifer`（Linux 空 shell） | ❌ 未做 | ⚠️ 低优先级 |
| 高 DPI 选区 | 系统级适配 | 虚拟桌面坐标按快照比例映射（LANCZOS 缩放），弹窗按选区所在屏钳制 | ✅ 已适配 |

### 5. 快捷键

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 全局热键引擎 | `HotkeyEngine`（8 方法，全平台） | ctypes `RegisterHotKey`（Windows）+ 应用内绑定 | ✅ Windows 已覆盖 |
| 截图热键 | 默认可配置 | 可配置（快捷键设置 UI + hotkeys.json 持久化），默认 Ctrl+Alt+S | ✅ 已迁移 |
| 划词查词 | 屏幕取词（独立链路） | Ctrl+Alt+D 划词：模拟复制 → 气泡原地释义 → 点击才进主窗 | ✅ MiniDict 对齐交互 |
| 唤起主窗 | 热键唤醒 | Ctrl+Alt+M（deiconify+聚焦+全选） | ✅ 已迁移 |
| 热键设置 UI | `SettingDialog` 完整面板 | 快捷键设置对话框（捕获改键 / 恢复默认 / 冲突提示） | ✅ 已有 |

### 6. 学习 / 记忆功能（差距最大的模块）

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 生词本 | StudyEditor/StudyCategory/StudyMainMng（75+ 方法，SQLite 存储） | `mywords.json`（收藏/管理窗/双击重查） | ✅ 最小版已有 |
| 单词复习/测试 | 多种测验模式 + Anki 导出 | ❌ 无（仅可生成 Anki 卡组的外部脚本） | ❌ 未做 |
| 查词历史 | SQLite | `history.json` | ✅ 已有 |
| 单词发音 TTS | `NetTtsEngine`（75 方法，Bing/在线流式 TTS） | Windows SAPI（离线，Linux 静默） | ⚠️ 简化 |
| 例句/原声例句库 | 云端 | ❌ | ❌ 不做（依赖云） |

### 7. 网络 / 账号（有意不做）

| 能力 | 欧路 | MiniDict | 状态 |
|---|---|---|---|
| 云词典在线查询 | `WebApplicationWindow` / MiniSearchWindow | ❌ | ❌ 有意不做 |
| 翻译整句 | `EUTranslationEngineManager`（33 方法，云端） | 离线译文层 `offline_mt`（本地词典拼接力，双引擎降级，无云端调用） | ⚠️ 路线不同：不联网 |
| 配置云同步 | `LibCfgOnlineSyncManager`（67 方法） | ❌（文件即配置，可自行放网盘） | ❌ 不做 |
| 授权/词库许可 | `DictLicense` + `ThirdPartyLogin` | ❌ 开源免费 | ❌ 不做 |

## 三、结论

1. **核心查词体验已对齐**：归一化 → 二分/通配/前缀 → 词形还原（真 Hunspell 词缀数据验证）→ 拼写建议 → 中文反查的完整管线，与欧路引擎设计逐项对齐，且 MDX/StarDict/CSV 全格式可用。
2. **取词链路已完成闭环**：热键 → 隐藏主窗 → 框选 → 离线 OCR → 原地弹窗（原文复制 + 逐词中文）→ 主窗完整释义，交互顺序与欧路 SnipCapture/CaptureGrabWnd 一致，OCR 路线比欧路更轻（纯离线、零安装）。
3. **剩余差距集中在两类**：
   - 学习记忆模块（复习/测验/分类）——欧路最大子系统（StudyMainMng 等 200+ 方法），是下一个最值得做的方向，净室可做；
   - TTS（欧路在线引擎 vs SAPI 本地）——可考虑 edge-tts 类开源方案；
   - 选区放大镜——体验项，优先级低。
4. 云端能力（云词典/在线翻译/同步/授权）**有意不做**，与"零依赖、零安装、离线可用"的产品定位一致；整句翻译走本机词典拼接的离线译文层。

> 数据来源：`/tmp/all_funcs.txt`（nm 符号表）、Craft Anything 反编译伪代码、`docs/eudic-core-analysis.md`。
