# vendor/mt — 可选离线整句翻译（CTranslate2，英→中 / 中→英双向）

本目录承载 MiniDict 的可选离线整句译文层（`minidict/offline_mt.py`）。
**核心查词不依赖本目录**：模型/推理库缺失时译文层整体不显示，程序照常。

## 放置路径

```
vendor/mt/
├── wheels/                  ← 推理库 wheels（不进 git）
│   ├── ctranslate2-*.whl        Windows win_amd64，约 22MB
│   ├── sentencepiece-*.whl      Windows win_amd64
│   └── numpy-*.whl              ctranslate2 运行依赖
├── models/                  ← CTranslate2 格式模型目录（不进 git）
│   └── en-zh/
│       ├── model.bin            约 67–80MB（int8 量化）
│       ├── source.spm           SentencePiece 源词表
│       └── target.spm           SentencePiece 目标词表
└── translate-en_zh.argosmodel  ← 或直接放 Argos 包（zip，首次自动
                                  解压到 installed/，不进 git）
```

推荐模型：Argos `translate-en_zh-1_9`（CTranslate2 权重 + SentencePiece），
或 Helsinki-NLP/opus-mt-en-zh 的 CTranslate2 转换版（OPUS-MT en→zh int8）。

**本机已验证的实测配置**（2026-12-03，CTranslate2 4.9.1）：

```
vendor/mt/translate-en_zh-1_9.argosmodel   67,743,021 bytes (67.5 MB)   英→中
SHA-256  433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab
来源      https://argos-net.com/v1/translate-en_zh-1_9.argosmodel

vendor/mt/translate-zh_en-1_9.argosmodel   74,481,402 bytes (71.0 MB)   中→英
SHA-256  62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d
来源      https://argos-net.com/v1/translate-zh_en-1_9.argosmodel
```

两方向共用同一推理库（wheels 解压一次），模型按方向独立懒加载：
只用一个方向时内存占用与单向版相同；两方向都用到后各驻留一份。

包内布局（Argos 1.9 格式，`offline_mt.py` 已适配）：

```
translate-en_zh-1_9/
├── model/                  ← model.bin(82MB int8) + shared_vocabulary.json
├── sentencepiece.model     ← 共享词表（源/目标共用，与 model/ 同级）
└── stanza/                 ← Argos 自己的分句模型（本层不使用）
```

注意：加载器按「model.bin 所在目录」建 CT2 Translator，词表在
model/ 同级或子目录均可；模型加载约 3–4s（首次含 int8 转换），
之后单句翻译 <0.1s。

## 校验

放置模型后核对 SHA-256（示例）：

```
certutil -hashfile vendor\mt\translate-en_zh.argosmodel SHA256
```

与来源发布页（Argos Index / HF 仓库）给出的哈希比对后再使用。

## 运行库加载

首次使用时 wheels 自动解压到 `vendor/runtime/mt/`（只读环境回退
`%LOCALAPPDATA%\MiniDict\mt_runtime`）并挂 `sys.path`——不联网、
不写 site-packages。Windows 需 Visual C++ 运行库（多数系统已有；
缺失时 ctranslate2 导入失败，译文层显示「加载失败」并保持查词可用，
程序不会静默改装系统）。

## 不进 git

模型与 wheels 体积大、分发渠道独立，**不要提交**（`.gitignore` 已含
`vendor/mt/wheels/`、`vendor/mt/models/`、`vendor/mt/installed/`、
`vendor/mt/*.argosmodel`）。

## 许可证与署名

- CTranslate2：MIT（OpenNMT/CTranslate2 仓库 LICENSE）
- OPUS-MT 模型（Helsinki-NLP/opus-mt-*）：通常 CC-BY 4.0 或 Apache-2.0，
  以模型页 LICENSE 为准，署名 Helsinki-NLP / OPUS-MT
- argostranslate（若复用其 .argosmodel 格式）：MIT，模型 CC-BY（Argos Index 声明）

使用本层产出译文时，界面已标注「离线模型，仅供参考」；
对外分发时请随附上述许可声明原文。
