# Legal Document Redactor 合成文档集 v1

这是一套用于体验、回归测试和问题复现的公开合成法律文本，不包含有意收集的真实客户文档或真实案件材料。

## 内容

| 文件 | 语言或场景 | 行数 | 主要用途 |
| --- | --- | ---: | --- |
| `documents/zh_comprehensive_contract.txt` | 中文合同 | 270 | 合同主体、联系方式、金额、账号和编号 |
| `documents/ja_comprehensive_contract.txt` | 日文合同 | 1,754 | 长文本、日文法律字段和重复实体 |
| `documents/ko_comprehensive_contract.txt` | 韩文合同 | 247 | 韩文主体、联系人和合同字段 |
| `documents/zh_en_bilingual_contract.txt` | 中英双语合同 | 412 | 双语上下文和跨语言重复实体 |
| `documents/zh_en_ja_trilingual.txt` | 中英日三语文本 | 215 | 多语言混排和跨语种字段 |
| `documents/zh_litigation_documents.txt` | 中文诉讼文书合集 | 278 | 原告、被告、申请人、被执行人等法律角色 |
| `documents/edge_cases_stress.txt` | 边界与压力测试 | 388 | 格式变体、紧邻实体、特殊字符和对抗性输入 |
| `documents/negative_false_positive.txt` | 负样例 | 225 | 检查普通词语、占位说明和数字是否被误报 |

`annotations/ground_truth.jsonl` 包含 19 条人工确认的局部标注，用于验证典型敏感实体、负样例和字符位置。它不是八份文档的全量标注，也不能直接用于计算整个数据集的准确率或召回率。

## 目录结构

```text
synthetic-v1/
├── documents/                  # 8 份 UTF-8 TXT 合成文档
├── annotations/
│   └── ground_truth.jsonl      # 部分字符级标注
├── annotation.schema.json      # 单条 JSONL 记录的字段规范
├── DATA_CARD.md                # 来源、处理方式、限制和风险
└── manifest.json               # 文件大小、行数和 SHA-256
```

## 使用方法

体验桌面程序时，可以从 `documents/` 中任选一份 TXT 文件导入。开发者可结合 `annotations/ground_truth.jsonl` 编写回归测试，或将无法正确处理的最小片段整理成新的合成用例。

每条标注示例：

```json
{
  "schema_version": "1.0",
  "case_id": "edge-person-001",
  "document": "edge_cases_stress.txt",
  "expectation": "sensitive",
  "category": "PERSON",
  "text": "张三丰",
  "start": 577,
  "end": 580,
  "note": "法定代表人"
}
```

`start` 和 `end` 使用 Python 字符串的零基、左闭右开位置：`document_text[start:end] == text`。

## 安全说明

- 所有外部邮箱域名均已替换为 `example.com`、`.test` 或 `.invalid` 等保留域，请勿将样例联系方式用于真实通信。
- 文档中的人物关系、交易、案件和联系方式均为合成场景；个别法律、公共机构、银行或技术产品名称可能作为上下文词出现，不代表任何合作、交易或评价。
- 格式真实的身份证号、手机号、账号等仅用于测试识别边界，不应作为真实身份或支付信息使用。
- 公开样例对所有贡献者可见，因此适合复现和回归，不构成保密盲测集。

详细限制见 [DATA_CARD.md](DATA_CARD.md)。除另有说明外，本数据集随仓库按 [Apache License 2.0](../../LICENSE) 提供。
