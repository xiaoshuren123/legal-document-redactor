# -*- coding: utf-8 -*-
"""
脱敏工具 - 命令行端到端测试

用一段模拟合同文本，跑通整条链路：
  识别 -> 分配替换词 -> 脱敏 -> 加密映射表 -> 解密 -> 还原

运行：python tests/test_pipeline.py
"""

import sys
import os
import pytest

# 把 src 加入路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.recognizers import recognize
from src.desensitizer import assign_replacements, apply_replacements, restore
from src.entity import label_of
from src.crypto import encrypt_mapping, decrypt_mapping


SAMPLE = """
技术服务合同

甲方：北京星河科技股份有限公司
统一社会信用代码：91110108MA01AB9X0K
法定代表人：张明远
联系电话：13812345678
邮箱：zhangmy@xinghe-tech.com

乙方：上海云栖数据科技有限公司
法定代表人：李慧敏
联系电话：021-87654321

第一条 合同金额
本合同总金额为人民币500万元整（¥5,000,000）。
其中技术开发费为人民币320万元，维护费为人民币180万元。

第二条 付款方式
甲方应在合同签署后，向乙方指定账户支付首期款。
乙方开户行：中国工商银行北京中关村支行
银行账号：6222020200112345678
纳税人识别号：91110108MA01AB9X0K

第三条 双方信息
甲方经办人：王建国，身份证号：110101198506153214。
乙方联系人：赵小芳，手机号：13900139000。

本合同一式两份，邮编100080。
"""


def test_pipeline():
    print("=" * 60)
    print("【1】原始文本")
    print("=" * 60)
    print(SAMPLE.strip())
    print()

    # --- 识别 ---
    print("=" * 60)
    print("【2】识别结果")
    print("=" * 60)
    entities = recognize(SAMPLE)
    for e in entities:
        print(f"  [{label_of(e.category):6s}] {e.text!r:30s} @ {e.start}-{e.end}")
    print(f"  共识别 {len(entities)} 条\n")

    assert entities, "未识别到任何敏感信息"

    # --- 分配替换词 ---
    print("=" * 60)
    print("【3】分配替换词")
    print("=" * 60)
    mapping = assign_replacements(entities)
    for e in entities:
        if e.replacement:
            print(f"  {e.text!r:30s} -> {e.replacement}")
    print(f"  映射表：{mapping}\n")

    # --- 脱敏 ---
    print("=" * 60)
    print("【4】脱敏后文本")
    print("=" * 60)
    masked = apply_replacements(SAMPLE, entities)
    print(masked.strip())
    print()

    # --- 一致性检查：脱敏文本里不应再出现原文 ---
    print("=" * 60)
    print("【5】一致性检查")
    print("=" * 60)
    leaks = []
    for original in mapping.values():
        if original in masked and original.strip():
            leaks.append(original)
    assert not leaks, f"脱敏后仍出现原文：{leaks}"
    print("  ✓ 脱敏后未发现原文残留\n")

    # --- 加密映射表 ---
    print("=" * 60)
    print("【6】加密映射表")
    print("=" * 60)
    password = "test-password-123"
    meta = {"原文件": "测试合同.docx", "操作人": "测试"}
    encrypted = encrypt_mapping(mapping, meta, password)
    print(f"  密码：{password}")
    print(f"  加密后大小：{len(encrypted)} 字节")
    print(f"  文件头：{encrypted[:4]}")
    print()

    # --- 解密 ---
    print("=" * 60)
    print("【7】解密映射表")
    print("=" * 60)
    decrypted = decrypt_mapping(encrypted, password)
    print(f"  meta：{decrypted['meta']}")
    print(f"  mapping：{decrypted['mapping']}\n")

    assert decrypted["mapping"] == mapping, "解密后的映射表与原文不一致！"
    print("  ✓ 加密-解密往返一致\n")

    # --- 错误密码测试 ---
    print("=" * 60)
    print("【8】错误密码测试")
    print("=" * 60)
    with pytest.raises(ValueError, match="密码错误，或文件已被篡改"):
        decrypt_mapping(encrypted, "wrong-password")
    print("  ✓ 错误密码被正确拒绝\n")

    # --- 还原 ---
    print("=" * 60)
    print("【9】还原脱敏文本")
    print("=" * 60)
    restored_text = restore(masked, mapping)
    # 还原后应与原文一致（忽略首尾空白）
    assert restored_text == SAMPLE, "还原后文本与原文有差异"
    print("  ✓ 还原后文本与原文完全一致")

    print()
    print("=" * 60)
    print("  ✅ 全部测试通过")
    print("=" * 60)
