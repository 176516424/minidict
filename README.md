# MiniDict — 最小词典

一个**完全离线**的 Windows 桌面查词程序：查词、生词本、多词库管理、中文反查、
截图取词、离线发音。基于 Python 标准库 Tkinter，核心功能**零第三方依赖**；
不打包任何专有/加密词库，词库全部来自用户自备的开放格式文件。

## 运行

Windows：双击 `minidict.cmd`（优先用 `pythonw` 启动，不弹黑窗；找不到 `pythonw` 时回退 `python`）。

命令行方式：

```bash
python -m minidict            # 需要图形环境；无显示器时先起 Xvfb 并设 DISPLAY
python -m minidict word       # 启动并直接查 word
```

沙箱中可用：`Xvfb :99 -screen 0 1440x900x24 &` 然后 `DISPLAY=:99 python -m minidict`。

## 功能

### 查词

- 顶部输入框输入单词，即时显示释义（含前缀提示）
- **查询归一化**：大小写与重音无关（`APPLE` / `Café` 与 `apple` / `cafe` 命中一致）
- **词形还原**：查 `running` / `studies` / `knives` 自动还原到 `run` / `study` / `wolf`
- **通配符**：`app*`、`*tion`、`c?t`
- **拼写建议**：查不到时按相似度给出近似词（`dctionary` → `dictionary`）；
  装了 RapidFuzz（可选）时走 C++ 加速且多词查询按词集合计分，
  `please on hold` 不会再近出 `leasehold` 这类整串外形误导
- **中文反查**：输入「词典」「机缘」等中文，从双解词库的反向索引中列出对应英文词头，
  主释义命中排前、例句译文噪声沉底，点击即查
- **词组识别**：多词查询与截图整句自动匹配**最长**词组词条（`feel like` 命中
  Oxford `feel like sth` 词条，容忍 sth/sb 占位符尾巴；`on the other hand`
  命中四词词头而非其中的两词组）
- **组合查询**：输入整句（如 `please on hold`）不是词条时，按「最长已有词组 +
  剩余实词」分行组装——词组行带多义项短释义（`on hold`：推迟；中断 / 电话接通后
  等某人接电话），单词行带各自释义；明确标注这是组装推断而非现成释义，
  点击任意一行查看完整词条
- **查词历史**：追加式 JSON，底部「历史」窗口可回查/清空

释义排版：义项编号高亮加粗、例句绿色 ◆ 标记并缩进、中文译文灰色独立行、
SYN/OPP 标签着色、悬挂缩进 + 行距。

### 词库管理与导入

- 右下角「词库管理」打开列表：勾选/取消勾选切换各词库的启用与停用（停用的词库
  不参与查询），可导入、移除词库（只移除引用不删文件）
- 启停状态、词库路径与内容 SHA-256 持久化到 `dicts.json`，重启后自动加载；
  按内容哈希判重，同文件改名再导入会提示「已存在」
- 内置词库 `assets/builtin.csv`（107 个常用词）保证开箱可用

支持的词库格式（解析器均为手写实现，零第三方依赖）：

| 格式 | 说明 |
|---|---|
| CSV / TSV | 第一列单词、第二列释义，可选表头 `word,definition` |
| JSON | `[{word,definition},…]` 或 `{word: definition}` |
| TXT | 每行 `word = definition` / `word: definition` / `word<TAB>definition` |
| StarDict | `.ifo` + `.idx` + `.dict`（支持 `.dict.dz` gzip；释义按需读取） |
| MDX | `.mdx`（v1/v2，zlib 或无压缩块；释义按需解压，LZO 压缩与加密文件给出明确提示） |
| Hunspell | `.dic` + `.aff`（词缀规则词库，见下） |

### 词缀引擎

`affix.py` 按公开的 Hunspell 词缀文件格式规范实现（零第三方依赖）：

- **有验证的词形还原**：查 `studies` → 按 `SFX S y ies [^aeiou]y` 规则反推 `study`，
  且词根必须在 `.dic` 中带有对应旗标——区别于盲拆规则的噪声候选
- **前缀 / 后缀 / 跨积**：`unzip → zip`、`unhappiness → happy`（un + ness 跨积）
- **词族生成**：`happy → happier / happiest / unhappier / unhappiness`
- **不规则形直查**：`running / wolves / knives` 由 `.dic` 直接收录（与 Hunspell 语义一致）
- **查询链路**：显示词库优先吃词根 → 盲拆兜底 → 词缀库词形展示

词库来源：公开的 Hunspell 词典文件（如
[LibreOffice dictionaries](https://github.com/LibreOffice/dictionaries) 的
`en_US.aff` / `en_US.dic`）。通过「词库管理 → 导入词库」选择 `.dic`
（需同目录有 `.aff`）即可挂载。

### 输入联想

输入框下实时弹出候选列表：

- **英文输入 → 前缀联想**：跨显示词库聚合，短词优先
- **中文输入 → 中文释义联想**：输入「学习」即时联想出释义含「学习」的英文词
  （`learn — 学习`、`study — 学习`），来自各词库 `search_zh` 反向索引
- 键盘操作：↑/↓ 选择、Enter 查询选中词、Esc 关闭；鼠标点击同样生效
- Hunspell 词缀库只做词形还原，不参与联想候选

### 截图取词（离线 OCR）

点「📷 截图取词」或按 **F4** → 全屏遮罩拖拽框选（显示冻结的屏幕快照）→
离线 OCR → 识别文本进查词管线。

- **OCR 引擎**：开源 **RapidOCR**（PaddleOCR 模型 + ONNX Runtime，中英文混合识别），
  **完全离线，无云端调用**
- **零安装**：OCR 运行库（win_amd64 wheel，覆盖 Windows Python 3.11/3.13，约 172MB）
  不进 git（体积原因），从 GitHub Release 下载 `minidict-v0.7-vendor-part1.zip` +
  `part2.zip`，解压到项目目录 `vendor/wheels/` 下（首次使用自动解压到 `vendor/runtime/`
  并直接从项目内 import）——不联网、不进 site-packages、不需要任何安装命令；
  项目目录只读时回退到 `%LOCALAPPDATA%\MiniDict\ocr_runtime`。
  若已 pip 安装 `rapidocr-onnxruntime`，无 vendor 也可直接用
- **多显示器 + 高 DPI**：遮罩覆盖整个虚拟桌面（双屏均可框选）；画布逻辑坐标与
  快照物理像素按比例线性映射，Windows 高 DPI 缩放（如 150%）下选区不错位
- **英文整句 → 句子模式**（≥3 词）：原句展示 + 与组合查询同一套行结构
  （词组短释义 + 剩余实词短释义，点击任意一行查完整词条）；
  单词/短语照旧直查；中文识别结果整段进中文反查
- **取词弹窗**：识别完成后在框选位置原地弹出结果小窗——顶部识别原文 +
  一键「复制原文」，词组置顶、逐词中文释义；Esc / 点击其他位置自动关闭，
  15 秒超时兜底，弹窗位置贴近选区、自动钳制在屏幕内
- 截图取词触发时先**隐藏主窗**，结束/取消/失败都会恢复，不会截到词典自身
- 屏幕抓取：PIL.ImageGrab（Windows/macOS 原生；Linux X11 需 Pillow 带 xcb，
  失败自动回退 `scrot` / ImageMagick `import`）

### 离线发音

查词后点「🔊 发音」朗读当前单词。使用 Windows 自带 SAPI TTS
（优先英文语音，如 Microsoft Zira），**完全离线**，零依赖。

### 可选离线整句译文

组合查询与截图整句视图的注释行之下，可再并列一层「整句译文」：

- **可选打包，核心不依赖**：用 CTranslate2（MIT）在 CPU/int8 上跑
  OPUS-MT / Argos 的 en→zh 模型（约 67–80MB）；模型与推理库放在
  `vendor/mt/`（wheels 首次使用自动解压，不联网、不进 site-packages），
  缺失时译文层整体不显示，查词与组装照常可用
- **两层并列，互不覆盖**：词库组装的词组/单词注释行完整保留，
  译文仅作为额外参考块附加其下，标注「离线模型，仅供参考」
- 放置路径、SHA-256 校验、许可证见 `vendor/mt/README.md` 与
  `vendor/mt/NOTICE.md`

### 快捷键

| 热键（默认，可配置） | 作用 | 生效范围 |
|---|---|---|
| **F4** | 截图取词（框选 → 离线 OCR → 自动查词） | 全局（窗口不在前台也能按）+ 应用内 |
| **Ctrl+O** | 唤起主窗并聚焦输入框（全选待输入） | 全局（Windows） |
| **Ctrl+F** | 聚焦输入框 | 应用内，全平台（固定） |
| **Esc** | 取消选区 / 关闭联想框 | 应用内 |

**热键可配置**：主窗右下角「快捷键」打开设置，点「修改」后直接按下新组合键
（需含 Ctrl/Alt/Win 修饰键，或为 F1-F24）。配置持久化到 `hotkeys.json`；
换绑即时生效（应用内 + 全局一起换），新键被其他程序占用时自动回退并提示。

- 全局热键 Windows 下用 `ctypes` 调 `RegisterHotKey` + `GetMessageW` 实现——
  零第三方依赖、零安装；热键线程独立运行，动作经队列转交 Tk 主线程分发；
  重配置经 `WM_QUIT` 停旧线程后重新注册
- Linux/macOS 无统一全局热键 API，自动降级：应用内快捷键照常，状态栏给出提示

### 我的单词（生词本）

- 查到词后点「☆ 加入我的单词」收藏（再点一次取消）
- 点右下角「我的单词」打开列表：**双击单词**或「查这个词」直接回主窗口查释义，「删除」移除
- 收藏列表持久化到 `mywords.json`
- 首次运行自动把 `assets/我的生词表.csv` 里的词预置为初始生词

## 测试

测试为可独立运行的脚本（非 pytest 收集式），在仓库根目录执行：

```bash
python tests/test_affix.py        # 29 项：词缀引擎全链路 + 真实 en_US 回归
python tests/test_hotkeys.py      # 21 项：热键绑定、队列分发、隐藏/恢复全链路
python tests/test_tips.py         # 11 项：输入联想（需图形环境 DISPLAY=:99）
python tests/test_ocr.py          # 7 项：OCR 查词链路（需图形环境 + OCR 运行库）
python tests/test_assembly.py     # 31 项：组合查询/最长词组/句视图一致（自带夹具，无需大词库）
python tests/test_offline_mt.py   # 10 项：离线译文层降级与并列渲染（假翻译器，无需真实模型）
python tests/test_ocr_vendor.py   # 25 项：vendor wheel 选包矩阵/解压/导入
python tests/test_snip_popup.py   # 24 项：取词弹窗（需图形环境）
```

## 项目结构

```
minidict/                      # 仓库根
├── minidict/                  # 应用包
│   ├── app.py                 #   主程序：Tkinter 界面 + 截图取词 + 句子模式 + TTS 发音
│   ├── dictlib.py             #   查词引擎：词库加载 / 归一化 / 中文反查 / MDX·StarDict / 历史·生词
│   ├── affix.py               #   Hunspell 词缀引擎（词形还原 / 词族）
│   ├── fuzzy.py               #   模糊匹配层（RapidFuzz 可选加速，difflib 回退）
│   ├── offline_mt.py          #   可选离线英译中（CTranslate2，vendor/mt 发现与降级）
│   ├── hotkeys.py             #   全局热键（F4 截图取词，Windows）
│   └── ocr.py                 #   离线 OCR（RapidOCR，vendor wheels 零安装）
├── minidict.cmd               # Windows 双击启动器（pythonw -m minidict）
├── assets/                    # 随程序分发的数据文件
│   ├── builtin.csv            #   内置示例词库
│   └── 我的生词表.csv          #   「我的单词」初始种子（可自行修改）
├── tests/                     # 脚本式测试：python tests/test_xxx.py 直接运行
├── tools/                     # 辅助脚本（make_test_mdx.py 生成测试 MDX）
├── docs/                      # 设计文档
├── vendor/                    # OCR 运行库 wheels（本地，不进 git，见上方下载说明）
├── dicts/                     # 本地词库（不进 git：Oxford 等词条内容有版权）
├── dicts.json                 # 已导入词库路径与 SHA-256（运行时生成，不进 git）
├── mywords.json               # 我的单词收藏（运行时生成，不进 git）
├── history.json               # 查词历史（运行时生成，不进 git）
└── hotkeys.json               # 热键用户配置（运行时生成，不进 git）
```

数据与代码分离：`assets/`、`vendor/`、`dicts/` 与运行时 JSON 都在仓库根，
包内只放代码；路径统一由 `minidict/__init__.py` 的 `ROOT` 派生。
不采用 `src/` 布局——双击启动器直接在仓库根 `pythonw -m minidict`，
无需安装即可运行（见 `pyproject.toml` 注释）。

## 版权说明

- 本项目代码不含任何第三方软件代码
- 词典数据不随仓库分发：`dicts/` 下的本地词库（如 Oxford 系列）词条内容
  版权归出版社所有，请自行准备开放格式词库文件
