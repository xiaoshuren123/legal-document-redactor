# 法务字段识别与复验

使用 `non_llm` 时，完整字段候选会在规则与 NER 片段合并之前进入同一条流水线。可识别的边界包括带法定后缀的企业名、明确角色后的姓名、带国家区号的电话，以及包含门牌、楼层和部分邮编格式的地址。边界命中仍须经过白名单、公共机构保护与格式检查。具有门牌及道路结构的英文地址可含 Court。重复短名不能把另一完整字段截短。

默认策略继续处理金额、日期、案号等内容。经业务授权明确启用 `court_sharing` 后，可按预设保留部分公开信息。带明确标签的公开编号、产品编号和名称按字段上下文排除误识别，字典项和校验有效的强标识仍优先保护。保留项必须单独检查，切勿根据脱敏覆盖率推断文件可以直接外发。

- 本地回归可执行 `python -m pytest -q tests/non_llm/test_legal_fields.py tests/guardrails/test_text_recovery.py tests/formats/test_reviewed_documents.py tests/intranet/test_reviewed_documents_api.py`。
- 对外验收须冻结未见过的合成样本，加载实际模型，并核对每一次完整覆盖、明文残留、受保护业务内容、映射外改动和逐字恢复。样本揭盲后只计为回归，首次分数单列。
- 需要人工检查未标注的自由叙述、多语言长文、非常规地址、混排及复核后修改。还原兼容性见[还原约束](RESTORE_INTEGRITY.md)。
