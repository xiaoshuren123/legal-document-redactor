# -*- coding: utf-8 -*-
"""
生成测试用模拟合同 docx，用于验证 docx 读取 + 脱敏流程。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from docx import Document


def make_sample(output_path: str):
    doc = Document()

    # 标题
    doc.add_heading("技术服务合同", level=1)

    # 双方信息段落
    doc.add_paragraph("甲方：北京星河科技股份有限公司")
    doc.add_paragraph("统一社会信用代码：91110108MA01AB9X0K")
    doc.add_paragraph("法定代表人：张明远")
    doc.add_paragraph("联系电话：13812345678")
    doc.add_paragraph("邮箱：zhangmy@xinghe-tech.com")
    doc.add_paragraph("")

    doc.add_paragraph("乙方：上海云栖数据科技有限公司")
    doc.add_paragraph("法定代表人：李慧敏")
    doc.add_paragraph("联系电话：021-87654321")
    doc.add_paragraph("")

    # 合同金额
    doc.add_heading("第一条 合同金额", level=2)
    doc.add_paragraph("本合同总金额为人民币500万元整。")
    doc.add_paragraph("其中技术开发费为人民币320万元，维护费为人民币180万元。")
    doc.add_paragraph("")

    # 付款方式（带表格）
    doc.add_heading("第二条 付款方式", level=2)
    doc.add_paragraph("甲方应在合同签署后，向乙方指定账户支付首期款。")
    doc.add_paragraph("乙方开户行：中国工商银行北京中关村支行")

    table = doc.add_table(rows=3, cols=2)
    table.rows[0].cells[0].text = "项目"
    table.rows[0].cells[1].text = "金额"
    table.rows[1].cells[0].text = "首付款"
    table.rows[1].cells[1].text = "人民币150万元"
    table.rows[2].cells[0].text = "尾款"
    table.rows[2].cells[1].text = "人民币350万元"

    doc.add_paragraph("银行账号：6222020200112345678")
    doc.add_paragraph("")

    # 双方签字人
    doc.add_heading("第三条 双方信息", level=2)
    doc.add_paragraph("甲方经办人：王建国，身份证号：110101198506153214。")
    doc.add_paragraph("乙方联系人：赵小芳，手机号：13900139000。")
    doc.add_paragraph("")

    doc.add_paragraph("本合同一式两份，双方各执一份。")
    doc.add_paragraph("邮政编码：100080")

    doc.save(output_path)
    print(f"测试样本已生成：{output_path}")


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(__file__), "样本_模拟合同.docx")
    make_sample(out)
