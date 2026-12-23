<div align="center">

# Legal Document Redactor

**法律文书脱敏工作台，以及 Mac Studio 内网 AI 能力平台的参考能力 #1**

规则与 NER（命名实体识别）负责批量发现候选，法律专业人员负责最终判断；<br>
工具自动完成一致替换、加密映射和受控还原，替代反复标记、维护词表与 `Ctrl+H`。

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4?logo=windows)
![Privacy](https://img.shields.io/badge/Privacy-Local%20%26%20Offline-2ea44f)
![Local LLM](https://img.shields.io/badge/Local%20LLM-Not%20Required-6f42c1)
![Tests](https://img.shields.io/badge/Tests-510%20passed-brightgreen)

[English](README.en.md) · [项目亮点](#为什么值得关注) · [快速开始](#快速开始) · [合成数据集](#合成数据集) · [反馈问题](https://github.com/xiaoshuren123/legal-document-redactor/issues)

</div>

![法律文书脱敏工具的识别与人工复核界面](docs/assets/review-interface.png)

> 截图中的姓名、地址、证件号码、账号和文书内容均为合成测试数据。

## 为什么做这个项目

没有专用工具时，律师通常需要先通读文档并标记敏感信息，另建一份原文与替换词的对应表，再通过多轮 `Ctrl+H` 完成替换。文件经过大语言模型或外部协作方处理后，还要重新查表，把假名逐项替换回真实内容并再次核对。大量时间消耗在机械操作、前后一致性和防止漏替换上，而不是法律判断本身。

本项目不试图用更大的模型替代律师判断，而是把这套手工流程变成一个**轻量、可复核、可阻断、可还原**的本地工作流：

| 传统手工流程 | 本项目 |
| --- | --- |
| 通读全文，逐个圈出姓名、账号、编号等信息 | 规则与 NER 先批量生成候选，减少从零查找 |
| 另建 Excel 或纸面词表，维护原文与替换词 | 自动聚合同一主体，并生成版本化加密映射表 |
| 对每个词执行多轮 `Ctrl+H` | 按确认的位置和策略批量替换，避免误伤同名普通文本 |
| 大模型处理后再查表逐项替换回来 | 使用映射表执行严格还原或尽力还原，并输出诊断 |
| 最后重新通读，确认没有漏项和错替换 | 强制完成候选决策、残留复扫、回读校验和还原模拟 |

```mermaid
flowchart LR
    A["选择本地文件"] --> B["格式预检"]
    B --> C["规则 + NER 混合识别"]
    C --> D["人工确认、补漏与纠错"]
    D --> E["设置一致假名"]
    E --> F["残留复扫与安全校验"]
    F --> G["脱敏文件"]
    F --> H["密码加密映射表"]
    G --> I["提供给 AI 或外部协作方"]
    H --> J["严格 / 尽力还原"]
```

## 为什么值得关注

| 真实问题 | 本项目的处理方式 |
| --- | --- |
| 本地 LLM 部署体积大、资源要求高 | 不内置本地 LLM，不需要模型服务或 GPU（图形处理器）推理环境；使用规则、Presidio 与 spaCy 小型语言模型 |
| 律师把大量时间花在标记、建表、`Ctrl+H` 和回填 | 自动生成候选、统一假名、加密映射并受控还原，把时间留给专业判断 |
| 原文不适合上传到在线服务 | 识别、复核、加密、脱敏和还原均在本机完成，运行时不上传文档 |
| NER 无法可靠理解每一份法律文书 | 自动识别只提供候选；未完成逐项人工决策就不能导出，并支持补标、取消、改类别、调边界和全文搜索 |
| 同一主体在全文多次出现 | 按主体聚合出现位置，统一使用可编辑假名，减少前后不一致 |
| 只做字符串替换容易破坏文档 | 使用位置化替换；DOCX、XLSX 导出后重新读取并检查结构与内容 |
| 脱敏后还可能残留敏感信息 | 导出前执行残留复扫；新命中会送回复核流程，而不是静默放行 |
| 交给 AI 后仍需要恢复真实信息 | 同时生成密码保护的版本化映射表，支持严格还原或自然假名的尽力还原 |
| AI 可能删除、复制或修改替换标识 | 标识假名模式会校验标识的数量、位置和归属，异常时阻断严格还原 |
| 法律文本包含专业编号、角色语境和多语种内容 | 21 个输出类别、87 个法律角色触发词，并结合中英日韩法律文本规则 |

## 核心亮点

### 1. 有意保持轻量：无需本地 LLM

- 不内置本地 LLM，不要求部署模型服务、量化模型或 GPU 推理环境。
- 使用规则、Microsoft Presidio 和 spaCy 小型语言模型生成候选，相比本地 LLM 方案更适合普通办公设备。
- 依赖和语言模型安装完成后，识别、人工复核、映射加密、脱敏和还原均设计为离线运行。
- 密码不落盘，映射表使用每文件随机盐和 PBKDF2-HMAC-SHA256 派生密钥。
- 处理实际文档时不依赖在线 API，也不会把原文交给外部识别服务。

这项取舍也意味着项目不把 NER 的输出包装成“高准确率答案”。NER 负责减少查找工作量，法律专业人员负责确认哪些内容需要脱敏、采用什么类别和替换策略。

### 2. Human-in-the-loop（人工复核闭环，HITL）脱敏策略工作台

自动识别仅生成候选，不替代使用者的专业判断。所有候选会以彩色标记呈现在原文上下文中，由使用者完成确认、修正或补充；每个候选必须形成明确决策，未完成复核不能进入正式导出：

- 确认或取消单个候选；
- 框选漏识别内容并新增标记；
- 修改实体类别；
- 调整识别边界；
- 按类别整类启用或排除；
- 全文搜索同一姓名、账号、编号或项目代号；
- 撤销和重做复核操作；
- 创建本次会话使用的自定义类别。

它不只是 NER 的“纠错页面”，而是一套灵活的脱敏策略操作平台：律师可以根据文件用途决定脱敏范围、实体分类、替换边界和假名风格，同时保留完整上下文进行判断。

### 3. 自动化最费时的替换、建表与回填

- 对确认后的出现位置执行批量替换，不需要逐词反复 `Ctrl+H`。
- 自动保证同一主体使用同一假名，并阻止不同主体误用同一假名。
- 自动生成密码保护的映射表，不需要另行维护原文与替换词对照表。
- 大语言模型处理脱敏文本后，可使用映射表执行严格还原或尽力还原。
- 对标识丢失、重复、位置变化和无法还原的内容给出诊断，不静默输出看似正常的结果。

项目替代的是机械劳动和易错的状态管理，不替代律师对“什么应当脱敏、脱敏到什么程度、结果能否对外使用”的责任判断。

### 4. 面向法律文本的 21 类内置实体

| 领域 | 内置类别 |
| --- | --- |
| 主体与联系信息 | 人名、公司名、机构名、地址、手机号、固定电话、邮箱、邮政编码 |
| 身份与账户信息 | 身份证号、统一社会信用代码、银行账号、开户行 |
| 文书与交易信息 | 合同编号、金额 |
| 知识产权编号 | 专利号、商标号、软件著作权 |
| 知识产权名称 | 专利名称、商标名称、软件著作权名称、作品著作权名称 |

识别管线支持中文、英文、日文和韩文；不同语言使用各自的法律字段规则与别名策略。

### 5. 87 个法律角色触发词，不等于只有 21 种识别语境

21 类是最终输出的**敏感信息类别**；债权人、债务人、原告、被告等属于帮助系统定位敏感值的**法律角色触发词**，角色文字本身通常不是需要删除的个人信息。

例如：

| 原文 | 识别结果 |
| --- | --- |
| `债权人：张三` | `张三` → 人名 |
| `债务人：李四` | `李四` → 人名 |
| `债权人：北京星河科技有限公司` | `北京星河科技有限公司` → 公司名 |
| `被执行人：赵六` | `赵六` → 人名 |

当前中文规则包含 87 个角色触发词，覆盖：

- 合同角色：法定代表人、经办人、出借人、借款人、出租人、承租人、保证人、担保人等；
- 诉讼与执行角色：原告、被告、上诉人、申请人、第三人、证人、被执行人等；
- 商事与破产角色：债权人、债务人、抵押人、质权人、投保人、受益人、破产管理人等；
- 交易角色：许可人、受让人、普通合伙人、供应商、采购方、服务方等。

这种设计避免把“债权人”本身误当作一个需要替换的实体类别，同时仍能利用它准确识别后面的人名或公司名。

### 6. 两种假名模式，兼顾阅读与还原

- **标识假名模式**：输出类似 `张三〔P01〕` 的唯一标识，适合交给 AI 处理后再进行严格还原。
- **自然假名模式**：输出更自然的可读假名，适合只需要阅读或分享脱敏件的场景；还原属于尽力匹配，必须人工复核。

同一主体的全部出现位置使用同一假名；不同主体不能使用重复假名。

![脱敏方式与替换假名设置界面](docs/assets/alias-settings.png)

### 7. 文档感知，而不是先压成纯文本

- **DOCX**：处理正文、表格、页眉、页脚、脚注和尾注中的文本，并尽量保留原有排版结构。
- **XLSX**：处理文本单元格和批注；导出后核对工作表结构与公式指纹。
- **TXT**：保留编码与 BOM，并执行严格往返校验。
- **DOC / 数字 PDF**：先在本机转换为 DOCX，再进入统一复核流程。

### 8. 导出不是最后一步，安全门禁才是

正式写出文件前后会执行多层检查：

1. 所有候选必须有明确的人工决策；
2. 替换位置、主体分组和假名必须一致；
3. 脱敏结果再次执行残留扫描；
4. 映射表加密后立即执行解密往返校验；
5. 输出文件重新读取，核验文本和结构；
6. 内存中模拟还原，确认能够回到原始内容；
7. 源文件、输出文件和映射表路径不得互相覆盖。

## 适合哪些场景

- 将合同、诉状、判决书、尽调材料交给大语言模型分析之前；
- 向外部律师、顾问、供应商或合作方提供最小必要信息；
- 法务知识库、案例库或模型评测数据的预处理；
- 跨境项目中对中英日韩法律文本进行统一复核；
- 需要保留上下文可读性，同时保留受控恢复能力的内部协作。

## 当前支持范围

| 格式 | 当前能力 | 重要边界 |
| --- | --- | --- |
| TXT | 严格脱敏与还原 | 支持编码与 BOM 校验 |
| DOCX | 保留结构的严格脱敏与还原 | 复杂域、嵌入对象等仍应人工检查 |
| XLSX | 保留工作簿结构的严格脱敏与还原 | 检测公式、批注及部分高风险结构 |
| DOC | 本机转换为 DOCX 后处理 | 需要 Windows 和 Microsoft Word |
| 数字 PDF | 提取文本并生成 DOCX 后处理 | 版式可能重排 |
| 扫描 PDF | 暂不支持 | 当前不内置 OCR |
| PPTX | 暂不支持严格工作流 | 不应绕过格式预检强行处理 |

当前版本一次处理一个文件。自动识别不能替代人工审查，也不构成法律、合规或数据保护意见。

## 统一引擎、内网平台与上线评估

本分支把 Non-LLM 与 Local-LLM 收成可插拔引擎，并把脱敏做成 Mac Studio 内网 AI 平台的参考能力 #1。平台标准见 [`docs/MAC_STUDIO_PLATFORM_STANDARD.md`](docs/MAC_STUDIO_PLATFORM_STANDARD.md)，上线评估见 [`docs/EVALUATION_AND_DEPLOYMENT_REPORT.md`](docs/EVALUATION_AND_DEPLOYMENT_REPORT.md)。

```bash
python -m src.cli serve --host 0.0.0.0 --port 8765
python -m src.cli detect contract.txt --engine hybrid
PYTHONPATH=. python eval_suite/run_eval.py
```

## Track A：非 LLM 生产引擎

本分支增加本地 CPU 神经网络 NER（GLiNER + 中文 CLUENER）、规则融合、别名共指、原生 PDF 物理脱敏、扫描件 OCR、批量工作区、白名单/黑名单/预设，以及仅绑定 `127.0.0.1` 的 Web 复核台。详见 [`docs/ACCEPTANCE_REPORT_NON_LLM.md`](docs/ACCEPTANCE_REPORT_NON_LLM.md)。

```bash
python -m src.cli download-model
python run_cli.py recognize datasets/synthetic-v1/documents/zh_comprehensive_contract.txt
python run_web.py
```

## 快速开始

### Windows 预览包

Windows 10/11 64 位用户可在 [Releases](https://github.com/xiaoshuren123/legal-document-redactor/releases) 下载 `v0.1.0-preview.1`。

> [!IMPORTANT]
> 当前 Windows 可执行文件未使用公共信任代码签名证书签名，因此 Windows 可能显示“未知发布者”或 Microsoft Defender SmartScreen 提示。这表示系统无法通过数字证书确认发布者身份，并不等同于已经检测到恶意软件；同样，没有出现提示也不构成安全保证。请仅从本仓库 Releases 下载，并核对 Release 页面公布的 SHA-256。

在 PowerShell 中核验下载文件：

```powershell
Get-FileHash `
  .\legal-document-redactor-v0.1.0-preview.1-windows-x64.zip `
  -Algorithm SHA256
```

> `v0.1.0-preview.1` 是未签名预发行版，ZIP 与完成私有审查的构建字节一致，没有为了发布或补签名而重新打包。该二进制不是从当前 tag 执行的可复现构建；正式稳定版计划从确定的 Git tag 重新构建并生成新的哈希。

### 从源码运行

推荐使用 Python 3.13 和独立虚拟环境：

```powershell
git clone https://github.com/xiaoshuren123/legal-document-redactor.git
cd legal-document-redactor

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

安装四个 spaCy 语言模型：

```powershell
python -m spacy download en_core_web_sm
python -m spacy download zh_core_web_sm
python -m spacy download ja_core_news_sm
python -m spacy download ko_core_news_sm
```

启动桌面应用：

```powershell
python run_gui.py
```

第一次识别会加载语言模型，耗时通常高于后续操作。

## 合成数据集

完成安装后，可以先使用 [`datasets/synthetic-v1/`](datasets/synthetic-v1/) 中的公开合成文档体验完整流程，无需准备真实合同或案件材料。

- `documents/` 提供 8 份 UTF-8 TXT 文档，覆盖中文合同、诉讼文书、中英日多语言文本、韩文文本、边界压力样例和负样例；
- `annotations/ground_truth.jsonl` 提供 19 条部分字符级标注，用于验证典型实体和误报边界；
- `annotation.schema.json` 定义单条标注的字段结构；
- `manifest.json` 记录每份文件的大小、行数和 SHA-256；
- [`DATA_CARD.md`](datasets/synthetic-v1/DATA_CARD.md) 说明来源、公开前处理、适用范围和限制。

首次体验时，从 [`documents/`](datasets/synthetic-v1/documents/) 任选一份 TXT 导入即可。所有外部邮箱域名均已替换为保留域，数据集中没有有意收集的真实客户文档或真实案件材料。

当前 v1 是**可下载的 TXT 合成文档集**，不是完整准确率基准：标注只覆盖部分典型片段，且公开样例可能被开发者用于调试。未来发布真实效果指标时，仍需使用未参与开发、未公开的独立评测集。

## 安全模型与边界

> [!IMPORTANT]
> 自动识别可能漏报或误报。任何脱敏结果都必须经过人工复核，并在发送前重新打开通读。

- 映射表包含恢复原文所需的信息，必须与密码分开保存和传输。
- 密码无法找回；遗失密码或映射表可能导致内容无法恢复。
- 映射表与密码一旦同时泄露，真实信息即可被恢复。
- 自然假名模式只能尽力还原；严格恢复需求应使用标识假名模式。
- 发现安全漏洞时不要创建公开 Issue，请按 [SECURITY.md](SECURITY.md) 报告。

## 测试与验证

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

当前公开测试集包含 471 项通过的源码级测试。测试体系不只验证“能否识别”，还覆盖人工复核、文件结构、安全边界和失败阻断：

| 测试层 | 主要位置 | 验证重点 |
| --- | --- | --- |
| 识别与法律规则 | [`tests/legal_rules/`](tests/legal_rules/)、[`tests/test_recognizers_ip.py`](tests/test_recognizers_ip.py) | 中英日韩实体规则、法律角色语境、边界截断和误报控制 |
| 文件工作流 | [`tests/formats/`](tests/formats/) | TXT、DOCX、XLSX 的脱敏、还原、格式预检、回读和结构校验 |
| 安全边界 | [`tests/security/`](tests/security/) | 映射表加密、错误密码、篡改检测和离线边界 |
| 人工复核与界面 | [`tests/gui/`](tests/gui/)、[`tests/regression/test_review_location_slice.py`](tests/regression/test_review_location_slice.py) | 候选确认、补标、边界调整、位置化替换和 GUI 流程 |
| 回归与泛化 | [`tests/regression/`](tests/regression/)、[`tests/holdout/`](tests/holdout/) | 已修复问题、相似表达、负样例和防止针对单一样例硬编码 |

这些测试既是回归保护，也是可执行的行为说明：贡献者修改识别规则或文件处理逻辑后，可以用同一套命令验证是否破坏已有能力。`471 passed` 表示当前代码通过了这些已声明场景，不等同于真实法律文书上的准确率、召回率或零漏报保证。

### 测试代码与合成数据集的关系

| 目录 | 主要面向 | 内容形式 | 作用 |
| --- | --- | --- | --- |
| [`tests/`](tests/) | 开发者和贡献者 | pytest 测试代码、嵌入式合成用例和运行时生成的临时文档 | 自动判断代码修改是否破坏既有行为 |
| [`datasets/synthetic-v1/`](datasets/synthetic-v1/) | 使用者、研究者和贡献者 | 可直接下载的 TXT 文档、部分 JSONL 标注、schema 和 data card | 手工体验、错误复现和公开协作 |
| 独立评测集 | 项目维护者 | 不参与开发、未公开的安全评测样例 | 防止对公开用例过拟合，并支持未来效果指标 |

公开数据集不包含 pytest 运行产物、映射表、内部 Office/PDF 样本或历史业务数据。仓库中的 `tests/holdout/` 对所有人可见，因此只能作为公开泛化与回归检查，不能替代真正的保密盲测。

## Roadmap

- [ ] 发布从确定 Git tag 可复现构建的 Windows 安装包；
- [ ] 增加 GitHub Actions 持续集成和动态测试徽章；
- [ ] 改进英文、日文和韩文界面体验；
- [ ] 扩展更多法律辖区的字段规则与评测集；
- [x] 发布带 schema、manifest 和 data card 的 v1 TXT 合成文档集；
- [ ] 增加 DOCX、XLSX、PDF 合成样本，并建立未参与开发的独立评测集；
- [ ] 增强批量处理和审计记录能力；
- [ ] 在安全边界明确的前提下评估 OCR 支持。

欢迎通过 [Issues](https://github.com/xiaoshuren123/legal-document-redactor/issues) 提交可复现的问题、格式兼容案例和不包含真实个人信息的合成测试样例。

## 参与贡献

如果这个项目解决了你的问题：

- 给仓库一个 Star，让更多需要本地脱敏的团队看到它；
- 分享你所在法律场景中最难识别的字段类型；
- 提交最小可复现 Issue 或 Pull Request；
- 帮助补充多语言规则、文档和合成测试。

贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 第三方依赖

项目结合 Microsoft Presidio、spaCy、PySide6、python-docx、openpyxl、cryptography 等开源组件。主要依赖及许可证信息见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## License

Copyright 2026 xiaoshuren123

Licensed under the [Apache License 2.0](LICENSE).
