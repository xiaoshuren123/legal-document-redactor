# Legal Document Redactor

一款面向法律文书的本地桌面脱敏工具。项目强调“自动识别 + 人工复核 + 严格导出”，用于在将文档交给外部系统或大语言模型前，辅助识别并替换敏感信息。

> 当前状态：早期公开预备版。请勿将自动识别结果视为最终结论；任何输出都必须经过人工复核。

## 核心能力

- 运行时文档处理设计为本地离线，不上传原文、密码或映射表。
- 结合规则引擎、Microsoft Presidio 和 spaCy 识别敏感实体。
- 支持中文、英文、日文和韩文法律文本识别。
- 支持人名、机构名、地址、联系方式、证件号码、银行账号、知识产权编号等常见类别。
- 自动识别后必须经过人工确认，才能生成脱敏文件。
- 支持可读假名和带唯一标识的严格还原两种替换模式。
- 使用密码加密的版本化映射表恢复原文。

## 格式支持

| 格式 | 当前处理方式 |
| --- | --- |
| TXT | 严格脱敏与还原 |
| DOCX | 保留结构的严格脱敏与还原 |
| XLSX | 保留工作簿结构的严格脱敏与还原 |
| DOC | Windows 下通过本机 Microsoft Word 离线转换为 DOCX |
| 数字 PDF | 预处理为 DOCX 后进入复核流程 |
| 扫描 PDF | 暂不支持 |
| PPTX | 严格工作流暂不支持 |

DOC 和数字 PDF 的转换依赖 Windows 与本机 Microsoft Word。转换后的 DOCX 是后续严格工作流的输入。

## 安装

推荐使用 Python 3.13，并在独立虚拟环境中安装。

```powershell
git clone https://github.com/xiaoshuren123/legal-document-redactor.git
cd legal-document-redactor

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

严格识别管线还需要下载四个 spaCy 模型：

```powershell
python -m spacy download en_core_web_sm
python -m spacy download zh_core_web_sm
python -m spacy download ja_core_news_sm
python -m spacy download ko_core_news_sm
```

安装依赖及语言模型需要联网；文档识别、复核、脱敏和还原流程设计为本地运行。

## 启动

```powershell
python run_gui.py
```

## 测试

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

当前公开测试仅包含源码级单元测试和内嵌的合成样例。内部测试产物、Office/PDF 样本及高度拟真的旧数据集未纳入公开仓库。

## 安全边界

- 自动识别必然存在漏报和误报，不能替代人工审查。
- 请勿在未复核的情况下对外发送脱敏结果。
- 映射表包含恢复原文所需的信息，应与脱敏文件分开保存和传输。
- 遗失密码或映射表可能导致内容无法恢复。
- 本项目不构成法律、合规或数据保护意见，也不保证满足特定司法辖区的匿名化标准。

发现安全问题时，请不要创建公开 Issue，参见 [SECURITY.md](SECURITY.md)。

## 参与贡献

提交代码前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 第三方依赖

主要依赖及许可证信息见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。发布打包后的二进制文件前，还需单独履行 PySide6/Qt、fpdf2 等 LGPL 依赖的再分发义务。

## License

Copyright 2026 xiaoshuren123

Licensed under the [Apache License 2.0](LICENSE).

---

## English summary

Legal Document Redactor is an offline-first desktop tool for review-driven, reversible redaction of legal documents. It combines deterministic rules, Microsoft Presidio, and spaCy, and supports Chinese, English, Japanese, and Korean text.

The project is an early release. Automated detection can produce false positives and false negatives. Human review is mandatory before relying on or sharing any output.

