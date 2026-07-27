# -*- coding: utf-8 -*-
"""
生成全套测试样本文件（可直接拖进 GUI 测试）

生成内容：
  1. 中文合同（docx）       - 标准、复杂场景
  2. 英文合同（docx）       - 标准涉外合同
  3. 日语合同（docx）       - 日资企业合同
  4. 韩语合同（docx）       - 韩资企业合同
  5. 中英混合合同（txt）     - 涉外场景
  6. 当事人信息表（xlsx）    - Excel 格式
  7. 合同演示稿（pptx）      - PPT 格式
  8. 中文法律意见书（pdf）   - PDF 格式

运行：python tests/make_all_samples.py
输出：tests/samples_output/
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "samples_output")
os.makedirs(OUTPUT_DIR, exist_ok=True)


# ============================================================
# 文本样本
# ============================================================

ZH_CONTRACT = """技术服务合同

甲方：北京星河科技股份有限公司
统一社会信用代码：91110108MA01AB9X0K
法定代表人：张明远
联系电话：13812345678
邮箱：zhangmy@xinghe-tech.com
通讯地址：北京市海淀区中关村大街1号创新大厦18层

乙方：上海云栖数据科技有限公司
法定代表人：李慧敏
联系电话：021-87654321
通讯地址：上海市徐汇区桂平路391号新漕河泾大厦

第一条 合同金额
本合同总金额为人民币500万元整（¥5,000,000）。
其中技术开发费为人民币320万元，维护费为人民币180万元。
另约定违约金为人民币壹佰万元整。

第二条 付款方式
甲方应在合同签署后，向乙方指定账户支付首期款。
乙方开户行：中国工商银行北京中关村支行
银行账号：6222 0202 0011 2345 678
纳税人识别号：91110108MA01AB9X0K

第三条 双方信息
甲方经办人：王建国，身份证号：110101198506153214。
乙方联系人：赵小芳，手机号：13900139000。

本合同一式两份，双方各执一份。邮政编码：100080。
"""

EN_CONTRACT = """Technology Service Agreement

This Agreement is entered into by and between:

Party A (Buyer): Acme Corporation
Representative: John Smith
Email: john.smith@acme.com
Phone: +1-555-9876543
Address: 123 Innovation Drive, Suite 200, San Francisco, CA 94105

Party B (Seller): Beta Industries Ltd.
Representative: Sarah Johnson
Email: sarah.johnson@betaindustries.com
Phone: +44-20-7946-0958

Article 1: Contract Value
The total contract value is USD 1,500,000 (one million five hundred thousand US Dollars).
The development fee is USD 1,000,000 and the maintenance fee is USD 500,000.

Article 2: Payment Terms
Party A shall pay the first installment to Party B's designated account:
Bank: HSBC, London Branch
Account No: 4021-5678-9012-3456
IBAN: GB29 NWBK 6016 1331 9268 19

Article 3: Personnel
Project Manager: Michael Brown (michael.brown@acme.com)
Technical Lead: Emily Davis

This Agreement is executed in duplicate.
"""

JA_CONTRACT = """技術サービス契約書

甲：東京テクノロジー株式会社
代表取締役：田中太郎
メールアドレス：tanaka@tokyo-tech.co.jp
電話番号：03-1234-5678
住所：東京都千代田区大手町1-1-1東京ビルディング15階

乙：大阪ソリューション有限会社
代表取締役：佐藤花子
メールアドレス：sato@osaka-solution.co.jp
電話番号：06-9876-5432
住所：大阪府大阪市中央区本町2-3-4

第一条 契約金額
本契約の総額は1億5000万円とする。
内訳：開発費8000万円、保守費7000万円。

第二条 支払方法
甲は乙の指定口座に初回支払を行うものとする。
銀行：三菱UFJ銀行 東京支店
口座番号：1234567
"""

KO_CONTRACT = """기술 서비스 계약서

갑：서울테크 주식회사
대표이사：김민수
이메일：kim@seoul-tech.co.kr
전화번호：02-1234-5678
주소：서울특별시 강남구 테헤란로 123

을：부산솔루션 주식회사
대표이사：이정현
이메일：lee@busan-solution.co.kr
전화번호：051-9876-5432
주소：부산광역시 해운대구 센텀중앙로 55

제1조 계약금액
본 계약의 총액은 50억원으로 한다.

제2조 지불방법
갑은 을의 지정계좌로 첫 지불을 행한다.
은행：신한은행 강남지점
계좌번호：110-123-456789
"""

ZH_EN_MIXED = """国际技术服务合同
International Technology Service Agreement

甲方/Party A：北京星河科技股份有限公司（Beijing Xinghe Technology Co., Ltd.）
法定代表人/Representative：张明远（Zhang Mingyuan）
邮箱：zhang.my@xinghe-tech.com

乙方/Party B：Global Solutions Inc.
Representative：David Wilson
Email：david.wilson@globalsolutions.com

合同金额/Contract Value：人民币500万元（approx. USD 700,000）

甲方银行账号：6222020200112345678
乙方Account：4021-5678-9012-3456
"""

# Excel 当事人信息表数据
XLSX_DATA = [
    ["序号", "当事人类型", "名称", "法定代表人", "身份证号", "联系电话", "地址"],
    [1, "甲方", "北京星河科技股份有限公司", "张明远", "110101197503151234", "13812345678", "北京市海淀区中关村大街1号"],
    [2, "乙方", "上海云栖数据科技有限公司", "李慧敏", "310101198208234567", "021-87654321", "上海市徐汇区桂平路391号"],
    [3, "丙方", "深圳前海投资基金合伙企业", "王建国", "440301199011056789", "13900139000", "深圳市南山区科技园路8号"],
    [4, "担保方", "广州信达资产管理有限责任公司", "赵小芳", "440106198512127890", "020-87651234", "广州市天河区体育西路191号"],
]

# PPT 演示稿数据
PPTX_SLIDES = [
    ("合同脱敏演示", "法律文书脱敏工具功能展示"),
    ("敏感信息类型", "人名：张明远、李慧敏\n公司名：北京星河科技股份有限公司\n身份证：110101198506153214\n银行账号：6222020200112345678\n金额：人民币500万元"),
    ("联系方式", "邮箱：zhangmy@xinghe-tech.com\n电话：13812345678\n地址：北京市海淀区中关村大街1号"),
]


def make_docx(text, path):
    """生成 docx"""
    from docx import Document
    doc = Document()
    lines = text.strip().split("\n")
    for line in lines:
        line = line.strip()
        if line:
            doc.add_paragraph(line)
    doc.save(path)


def make_txt(text, path):
    """生成 txt"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def make_xlsx(data, path):
    """生成 xlsx"""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "当事人信息"
    for row in data:
        ws.append(row)
    wb.save(path)


def make_pptx(slides, path):
    """生成 pptx"""
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    for title, content in slides:
        slide_layout = prs.slide_layouts[1]  # 标题+内容
        slide = prs.slides.add_slide(slide_layout)
        slide.shapes.title.text = title
        slide.placeholders[1].text = content
    prs.save(path)


def make_pdf(text, path):
    """生成中文 PDF"""
    from src.handlers.pdf_handler import write_text
    write_text(text, path)


def main():
    print("生成全套测试样本文件...")
    print(f"输出目录：{OUTPUT_DIR}\n")

    files = [
        ("中文合同.docx", lambda p: make_docx(ZH_CONTRACT, p)),
        ("英文合同.docx", lambda p: make_docx(EN_CONTRACT, p)),
        ("日语合同.docx", lambda p: make_docx(JA_CONTRACT, p)),
        ("韩语合同.docx", lambda p: make_docx(KO_CONTRACT, p)),
        ("中英混合合同.txt", lambda p: make_txt(ZH_EN_MIXED, p)),
        ("当事人信息表.xlsx", lambda p: make_xlsx(XLSX_DATA, p)),
        ("合同演示稿.pptx", lambda p: make_pptx(PPTX_SLIDES, p)),
        ("中文法律意见书.pdf", lambda p: make_pdf(ZH_CONTRACT, p)),
    ]

    for name, maker in files:
        path = os.path.join(OUTPUT_DIR, name)
        try:
            maker(path)
            print(f"  ✅ {name}")
        except Exception as ex:
            print(f"  ❌ {name}: {ex}")

    print(f"\n全部样本已生成到：{OUTPUT_DIR}")
    print("可直接拖进 GUI 测试")


if __name__ == "__main__":
    main()
