# MiniDict

> **完全离线的 Windows 桌面词典**  
> 把你自己的词库，变成一台本地词典。查词、屏幕取词、整句解读、生词收藏与卡片复习——全程离线、不上传、无广告。

MiniDict 是为英语阅读者设计的轻量桌面工具。它不绑定任何词库，也不在仓库里分发词条内容。你导入什么，就查什么。核心功能基于 Python 标准库，只要有带 tkinter 的 Python 3 即可运行，无需 pip install，无需构建。

**稳定版本**：v0.3.0（2026-12-04） · **本地开发快照目标**：v0.4.0 · 支持 Windows + Python 3.11–3.13 · [更新记录](CHANGELOG.md)

---

## 为什么选择 MiniDict

| 你在意 | MiniDict 的做法 |
|--------|-----------------|
| **隐私** | 查词、OCR、翻译全部在本机完成；查询记录只写入本地 `queries.db`，不联网、不上传 |
| **省心** | 核心零第三方依赖，双击即可启动 |
| **词库自由** | 支持 CSV / TSV / JSON / TXT / StarDict / MDX / Hunspell，导入你自己的词库 |
| **读得懂** | Oxford 式分层排版：词头、音标、词性、义项、例句、中文各归其位 |
| **不止查单词** | 截图取词 + 词组优先 + 句子视图 + 可选离线整句译文 |

- ✅ 截图取词、划词查词、发音、生词本、单词卡片练习、复习记录、历史、热键改绑全部内置
- ⚠️ **词库需自行准备**：仓库仅内置 107 词示例库，完整体验请导入合法获取的 MDX 词库（如 Oxford）

---

## 30 秒上手

### 1. 启动

**Windows**：双击仓库根目录的 `minidict.cmd`。启动器会自动选择带 tkinter 的 Python（优先 `C:\Python312\pythonw.exe`，其次 PATH 中的 `pythonw` / `python`），不弹出黑窗。

命令行：

```bash
python -m minidict           # 打开主窗
python -m minidict word      # 打开并直接查 word
```

**系统要求**：Windows、Python 3.11–3.13 且包含 tkinter。

### 2. 导入词库（首次必做）

MiniDict **不随仓库分发任何词库文件**（词条内容有版权）。请使用你自己合法获得的资源：

1. 准备 `.mdx` 词条文件（通常还带 `.mdd` 资源包，可一并打成 `.zip`）
2. 主窗右下角点击「词库管理 → 导入词库」，选择 `.mdx` 或包含词库的 `.zip`（自动解包并导入，`.mdd` / `.css` 一并处理）
3. 勾选启用即可查询。路径与 SHA-256 记入 `dicts.json`，下次启动自动加载

词形还原想更准？可从 [LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries) 获取 `en_US.aff` / `en_US.dic` 一并导入。

### 3. 第一次查词

输入 `running` 回车，即可看到词形还原提示、词头、音标与分层释义。  
按 **Ctrl+Alt+S** 框选屏幕任意文字，直接取词查询。

---

## 功能地图

| 我想… | 用这个 | 效果示例 |
|-------|--------|----------|
| 查单词及变体 | 词形还原 | `running → run`、`studies → study` |
| 查拼写不确定的词 | 拼写建议 | `dctionary → dictionary` |
| 用中文找英文词 | 中文反查 | 输入「词典」列出相关英文词头 |
| 查词组 | 最长词组优先 | `on the other hand` 优先于 `on hold` |
| 看懂一整句 | 组合查询 / 句视图 | 按最长词组 + 剩余实词组装，词性着色、逐词可点 |
| 从屏幕取词 | 截图取词（Ctrl+Alt+S） | 框选 → 离线 OCR → 自动进查词 |
| 划词查词 | 选中文字按 Ctrl+Alt+D | 任意程序选中 → 鼠标旁弹气泡显示释义 |
| 记生词 | ☆ 加入我的单词 | 收藏后可在「我的单词」回查 |
| 听发音 | 🔊 发音 | Windows SAPI 离线朗读 |
| 翻译整句 | 可选离线译文 | 英↔中，模型缺失时自动隐藏 |
| 分析查词习惯 | 查询日志导出 | 导出 JSONL 喂给 AI 做统计 |

### 查词与排版

- 即时查词、大小写与重音归一化、通配符（`app*`、`c?t`）
- **词形还原**：有 Hunspell 词缀库时按规则验证；无则盲拆；可选 simplemma 进一步兜底
- **中文反查**：全量反向索引 + 空闲预热，查询从秒级降至几十毫秒
- **组合查询 / 句视图**：≥5 词时进入句视图，原句作标题，词组橙色、虚词灰、名词蓝、动词绿、形/副紫；点词进详情后可返回整句
- **Oxford 式排版**：词头、词性、词库名同行；音标独占一行；义项、中文、例句分层渲染；多词库按库分节

### 截图取词（离线 OCR）

点搜索行「📷 截图取词」或按 **Ctrl+Alt+S** → 全屏遮罩框选 → 离线 OCR → 进入查词管线。

- **完全本地**：RapidOCR（PaddleOCR 模型 + ONNX Runtime），零云端
- **小字自适应放大**：选区高度不足时先高质量放大再识别
- **多显示器 / 高 DPI** 支持，结果弹窗按选区所在屏钳制
- 识别后：≥3 词英文进句子视图；框选位置原地弹出结果小窗
- 排障日志：`logs/snip/snip-YYYYMMDD.log`（恒开）

### 划词查词

在任意程序选中文字，按 **Ctrl+Alt+D** → 鼠标附近弹出释义气泡。

- 零依赖实现：模拟 Ctrl+C 复制选中内容后恢复原剪贴板
- 气泡内可发音、一键进主窗完整结果
- 支持固定主窗（📌），划词时结果始终可见
- 智能分流：短词/短语弹气泡，长句进句子视图

### 生词本、历史与联想

- 输入联想：英文按前缀，中文按释义反查
- 查词历史与生词本可回查、清空
- 单词卡片可按到期、不熟或随机快速复习；空格翻答案，1/2/3 记录认识、模糊、不认识
- 每个词保存复习次数、最近评分和下次复习时间；练习记录只保存在本机，可导出 JSON 备份
- 从底栏「工具 → 单词卡片练习」或「我的单词 → 开始练习」进入
- 窄窗（≤560px）自动隐藏热键提示，保证四个功能按钮可见

### MDX / MDD 富文本

有 HTML 的词条走富文本渲染（对标 GoldenDict-ng / MDict 文章视图），牛津类 MDX 保留原有分层、音标、色彩与发音按钮。

三级回退：
1. **tkinterweb**（推荐，Tkhtml3 内核，MDict PC 版同款）
2. 自研 HTML 子集渲染器
3. 纯文本管线（保证其他功能不受影响）

支持 MDD 资源按需读取、音频播放、词条内跳转（`bword://`）。

Windows x64 发行包内含 TkinterWeb 及 Tkhtml3 wheel；首次使用时会自动解压到用户缓存，
无需联网或全局安装。没有匹配 wheel（例如 Linux/macOS）时会自动回退到自研渲染器。
版本与校验和见 [`vendor/wheels/README.md`](vendor/wheels/README.md)。

---

## 界面一览

| 区域 | 内容 |
|------|------|
| **搜索区** | 输入框 + 查词按钮 + 截图取词 |
| **结果区** | 查询词标题（发音/收藏）→ 词典词头 → 音标 → 释义分层 |
| **底栏** | 统计与瞬时消息 + 四个功能按钮 |

以下均为程序真实运行截图：

### 查词：分层词条与词头操作
![查词主界面](docs/screenshots/01-entry.png)

### 句子视图：词性着色与逐词注释
![句子视图](docs/screenshots/02-sentence.png)

### 词库管理：导入与启用
![词库管理](docs/screenshots/03-dictmgr.png)

### 生词本：收藏与复习
![生词本](docs/screenshots/04-mywords.png)

### 快捷键：全局热键改绑
![快捷键设置](docs/screenshots/05-hotkeys.png)

### 窄窗：四个按钮优先
![560 窄窗](docs/screenshots/06-narrow.png)

---

## 快捷键

| 热键（默认，可配置） | 作用 | 范围 |
|----------------------|------|------|
| **Ctrl+Alt+S** | 截图取词 | 全局 + 应用内 |
| **Ctrl+Alt+D** | 划词查词 | 全局（Windows） |
| **Ctrl+Alt+M** | 唤起主窗并聚焦输入框 | 全局（Windows） |
| **Ctrl+F** | 聚焦输入框 | 应用内 |
| **Esc** | 取消选区 / 关闭弹窗 | 应用内 |

默认统一使用 Ctrl+Alt 组合，避开常见冲突键。右下角「快捷键」可改绑，配置存于 `hotkeys.json`。

---

## 个性化设置

### 可选加速库与渲染引擎

simplemma / RapidFuzz / symspellpy 为可选增强，从 `vendor/wheels/` 按需加载，缺失时静默降级，核心功能不受影响。TkinterWeb/Tkhtml3 wheel 也放在此目录，用于 Windows x64 下渲染 MDX HTML；其它平台仍可通过 pip 环境使用，或自动回退到内置渲染器。

| 库 | 解决什么 | 缺失时 |
|----|----------|--------|
| simplemma | 无词缀库时兜底词形还原 | 回退盲拆 |
| RapidFuzz | 加速模糊匹配 | 回退 difflib |
| symspellpy | 补拼写建议与 OCR 粘连串分词 | 回退空建议 |

### 离线整句译文

CTranslate2 + Argos OPUS-MT 模型支持英↔中双向懒加载。模型放 `vendor/mt/`（不进 git）。模型缺失时译文层自动隐藏，不影响查词。

---

## 你的数据

所有数据都留在本机，以下文件**不进 git**：

| 文件 | 内容 | 用途 |
|------|------|------|
| `dicts.json` | 词库路径与哈希 | 下次启动自动加载 |
| `history.json` / `mywords.json` | 查词历史 / 生词本 | 回查与复习 |
| `practice.json` | 单词卡片熟悉度与逐次复习记录 | 到期复习、统计与导出备份 |
| `queries.db` | 结构化查询日志 | 导出给 AI 分析 |
| `logs/snip/` | 截图日志与选区图 | OCR 排障 |

### 导出查词记录给 AI 分析

```bash
python tools/export_queries.py                       # 打印统计摘要
python tools/export_queries.py --out q.jsonl         # 全部导出为 JSONL
python tools/export_queries.py --last 200 --out recent.jsonl
python tools/export_queries.py --since 2026-12-03T00:00:00 --out today.jsonl
```

JSONL 可直接喂给 AI。示例 prompt：

> 以下是我的查词记录（JSONL）。请统计最常查的 20 个词、中文反查占比、命中率低的查询及其可能原因，并建议我应该重点补哪些词库。

---

## 常见问题

**双击 `minidict.cmd` 没反应？**  
需要带 tkinter 的 Python 3。也可手动运行 `python -m minidict` 查看报错。

**查不到词？**  
先在「词库管理」确认已导入并启用。支持大小写/重音归一化与通配符；单词查不到时会给出词形还原与拼写建议。

**截图取词识别不准？**  
选区尽量贴合文字；小字会自动放大。详情见 `logs/snip/` 日志。

**划词查词没反应？**  
目标程序需响应 Ctrl+C 复制。目标程序以管理员权限运行时，需以管理员身份运行 MiniDict。快捷键冲突时可在设置中改绑。

**发音没声音？**  
使用 Windows SAPI TTS，依赖系统已安装的语音。

**看不到整句译文？**  
离线译文为可选层，模型缺失时自动隐藏，属预期行为。

---

## 版本说明

当前版本：**v0.3.0**（2026-12-04 · 稳定性与性能专项）

采用语义化版本 `vMAJOR.MINOR.PATCH`（`MAJOR = 0` 表示尚未正式版）。

| 版本 | 日期 | 主要内容 |
|------|------|----------|
| **v0.3.0** | 2026-12-04 | 稳定性与性能：Tkhtml3 富文本、中文反查全量索引、OCR 异步化、截图日志、查询日志、可选库加速、UI 增强 |
| v0.2.0 | 2026-12-03 | 功能成型：双向离线翻译、截图取词、词条分层排版、词性着色、单实例 |
| v0.1.0 | 2026-11 | 初始版本：零依赖词典内核、StarDict/MDX、历史/生词、全局热键、离线发音 |

详细变更见 [CHANGELOG.md](CHANGELOG.md)。

---

## 给开发者

### 测试

在仓库根目录直接运行脚本式测试：

```bash
python tests/test_affix.py
python tests/test_assembly.py
python tests/test_dictlib.py
# ... 更多测试见 tests/ 目录
```

最近一轮：**616 项通过、0 失败**（15 个套件，含 `test_ui_round2`：动作栏
去前缀/截断、底栏热键提示两档、样式令牌收口、固定置顶一致性）。
CI 在 Windows + Python 3.11 / 3.12 / 3.13 上运行零依赖测试套件
（缺 vendor wheels 的套件跳过，无 Tkhtml 时自动只跑纯逻辑段）。

### 项目结构

```
minidict/
├── minidict/
│   ├── app.py           # 主窗装配、查询管线、热键、发音
│   ├── dictlib.py       # 词库加载、归一化、中文反查、MDX/StarDict
│   ├── affix.py         # Hunspell 词缀引擎
│   ├── fuzzy.py         # 模糊匹配
│   ├── lemma.py         # 词形还原 / 拼写建议
│   ├── optional.py      # 可选库加载与降级
│   ├── offline_mt.py    # 双向离线译文
│   ├── hotkeys.py       # 全局热键
│   ├── ocr.py           # 离线 OCR
│   ├── snip.py          # 截图取词
│   ├── render.py        # 词条分层排版
│   └── sentence.py      # 句子视图
├── minidict.cmd         # Windows 启动器
├── assets/              # 内置示例词库
├── tests/               # 脚本式测试
├── tools/               # 辅助脚本
├── docs/                # 文档与截图
└── vendor/              # OCR 与翻译运行库（不进 git）
```

代码与数据分离：路径统一由 `minidict/__init__.py` 的 `ROOT` 派生。clone 后直接双击启动器即可运行。

---

## 许可与免责

- 本项目代码以 [MIT License](LICENSE) 开源；净室实现，不含任何第三方软件代码。
- **不分发任何词库文件**：Oxford 等词库的词条内容版权归其权利人所有，不在 MIT 覆盖范围内。请从合法来源获取并遵守对应许可证。MiniDict 仅在本机读取用户自备的词库。
- OCR / 翻译运行库与模型的许可证见 `vendor/mt/NOTICE.md` 及相关说明。

---

**MiniDict** —— 你的词库，你的词典，完全离线。
