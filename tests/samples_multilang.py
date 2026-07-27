# -*- coding: utf-8 -*-
"""
多语种测试样本库

按难度分级：简单句 / 标准合同段落 / 复杂混合场景 / 边界情况。
每条样本标注期望识别的字段，用于自动化断言。
"""

# ============================================================
# 测试样本格式：(id, 语言, 文本, 期望识别到的字段列表, 不应识别的内容列表)
# 期望字段用 (类别keyword, 原文片段) 表示，keyword 用于模糊匹配
# ============================================================

SIMPLE_SAMPLES = [
    # --- 中文简单句 ---
    ("zh-simple-1", "zh",
     "法定代表人：张明远",
     [("PERSON", "张明远")], []),

    ("zh-simple-2", "zh",
     "身份证号：110101199001011234",
     [("ID_CARD", "110101199001011234")], []),

    ("zh-simple-3", "zh",
     "银行账号：6222020200112345678",
     [("BANK_CARD", "6222020200112345678")], []),

    ("zh-simple-4", "zh",
     "统一社会信用代码：91110108MA01AB9X0K",
     [("USCC", "91110108MA01AB9X0K")], []),

    ("zh-simple-5", "zh",
     "通讯地址：上海市徐汇区桂平路391号",
     [("ADDRESS", "上海市徐汇区桂平路391号")], []),

    ("zh-simple-6", "zh",
     "总金额为人民币500万元整",
     [("MONEY", "500万元")], []),

    ("zh-simple-7", "zh",
     "邮箱：zhangmingyuan@xinghe-tech.com",
     [("EMAIL", "zhangmingyuan@xinghe-tech.com")], []),

    # --- 英文简单句 ---
    ("en-simple-1", "en",
     "CEO: John Smith",
     [("PERSON", "John Smith")], []),

    ("en-simple-2", "en",
     "Email: john.smith@acme.com",
     [("EMAIL", "john.smith@acme.com")], []),

    ("en-simple-3", "en",
     "The Seller: Acme Corporation",
     [("COMPANY", "Acme Corporation")], []),

    # --- 日语简单句 ---
    ("ja-simple-1", "ja",
     "代表取締役：田中太郎",
     [("PERSON", "田中太郎")], []),

    ("ja-simple-2", "ja",
     "メール：tanaka@tokyo-tech.co.jp",
     [("EMAIL", "tanaka@tokyo-tech.co.jp")], []),

    ("ja-simple-3", "ja",
     "住所：東京都千代田区大手町1-1-1",
     [("ADDRESS", "東京都千代田区大手町1-1-1")], []),

    # --- 韩语简单句 ---
    ("ko-simple-1", "ko",
     "이메일：kim@seoul-tech.co.kr",
     [("EMAIL", "kim@seoul-tech.co.kr")], []),

    ("ko-simple-2", "ko",
     "전화번호：02-1234-5678",
     [("PHONE", "02-1234-5678")], []),
]


STANDARD_SAMPLES = [
    # --- 中文标准合同段落 ---
    ("zh-std-1", "zh",
     "甲方：北京星河科技股份有限公司，统一社会信用代码：91110108MA01AB9X0K，"
     "法定代表人：张明远，联系电话：13812345678，邮箱：zhangmy@xinghe-tech.com。"
     "乙方：上海云栖数据科技有限公司，法定代表人：李慧敏，联系电话：021-87654321。"
     "本合同总金额为人民币500万元整，其中技术开发费为人民币320万元。",
     [
         ("COMPANY", "北京星河科技股份有限公司"), ("USCC", "91110108MA01AB9X0K"),
         ("PERSON", "张明远"), ("PHONE", "13812345678"),
         ("EMAIL", "zhangmy@xinghe-tech.com"),
         ("COMPANY", "上海云栖数据科技有限公司"), ("PERSON", "李慧敏"),
         ("TEL", "021-87654321"),
         ("MONEY", "500万元"), ("MONEY", "320万元"),
     ],
     []),

    ("zh-std-2", "zh",
     "乙方开户行：中国工商银行北京中关村支行，银行账号：6222020200112345678。"
     "甲方经办人：王建国，身份证号：110101198506153214。"
     "乙方联系人：赵小芳，手机号：13900139000。"
     "通讯地址：上海市徐汇区桂平路391号新漕河泾大厦，邮政编码：200233。",
     [
         ("BANK_NAME", "中国工商银行北京中关村支行"), ("BANK_CARD", "6222020200112345678"),
         ("PERSON", "王建国"), ("ID_CARD", "110101198506153214"),
         ("PERSON", "赵小芳"), ("PHONE", "13900139000"),
         ("ADDRESS", "上海市徐汇区桂平路391号新漕河泾大厦"),
     ],
     []),

    # --- 英文标准合同 ---
    ("en-std-1", "en",
     "This Agreement is entered into between Acme Corporation (\"Buyer\") and "
     "Beta Industries Ltd. (\"Seller\"). The CEO of Buyer is John Smith, "
     "contactable at john.smith@acme.com or +1-555-9876543. "
     "The total contract value is USD 1,500,000.",
     [
         ("COMPANY", "Acme Corporation"), ("COMPANY", "Beta Industries Ltd."),
         ("PERSON", "John Smith"), ("EMAIL", "john.smith@acme.com"),
         ("MONEY", "1,500,000"),
     ],
     []),

    # --- 日语标准合同 ---
    ("ja-std-1", "ja",
     "本契約は、東京テクノロジー株式会社（以下「甲」）と、"
     "大阪ソリューション有限会社（以下「乙」）の間で締結される。"
     "甲の代表取締役は田中太郎、メールアドレスはtanaka@tokyo-tech.co.jp、"
     "電話番号は03-1234-5678である。乙の代表は佐藤花子である。"
     "本契約金額は1億5000万円とする。",
     [
         ("COMPANY", "東京テクノロジー株式会社"), ("COMPANY", "大阪ソリューション有限会社"),
         ("PERSON", "田中太郎"), ("EMAIL", "tanaka@tokyo-tech.co.jp"),
         ("PHONE", "03-1234-5678"), ("PERSON", "佐藤花子"),
     ],
     []),

    # --- 韩语标准合同 ---
    ("ko-std-1", "ko",
     "계약당사자：서울테크 주식회사。대표이사：김민수。"
     "이메일：kim@seoul-tech.co.kr。전화번호：02-1234-5678。"
     "주소：서울특별시 강남구 테헤란로 123。",
     [
         ("EMAIL", "kim@seoul-tech.co.kr"), ("PHONE", "02-1234-5678"),
     ],
     []),
]


COMPLEX_SAMPLES = [
    # 复杂场景1：中英混合合同（涉外合同常见）
    ("zh-en-mixed", "auto",
     "甲方/Government Authority：北京市星河科技股份有限公司（Beijing Xinghe Technology Co., Ltd.），"
     "法定代表人/Representative：张明远（Zhang Mingyuan）。"
     "联系邮箱：zhang.my@xinghe-tech.com。"
     "合同金额：人民币500万元（approx. USD 700,000）。",
     [
         ("EMAIL", "zhang.my@xinghe-tech.com"),
         ("MONEY", "500万元"), ("MONEY", "700,000"),
         ("PERSON", "张明远"),
     ],
     []),

    # 复杂场景2：多个人名同名区分
    ("zh-dup-names", "zh",
     "甲方法定代表人：张三，甲方经办人：张三（重名但不同人）。"
     "乙方联系人：李四，乙方授权代表：李四。",
     [
         ("PERSON", "张三"), ("PERSON", "李四"),
     ],
     []),

    # 复杂场景3：金额多种写法
    ("zh-money-formats", "zh",
     "首付款为人民币150万元整。"
     "尾款为人民币叁佰伍拾万元整。"
     "违约金为合同总额的5%。",
     [
         ("MONEY", "150万元"), ("MONEY", "叁佰伍拾万元整"),
     ],
     []),

    # 复杂场景4：银行账号带空格
    ("zh-bank-spaces", "zh",
     "请汇至以下账户：6222 0202 0011 2345 678",
     [("BANK_CARD", "6222 0202 0011 2345 678")],
     []),

    # 复杂场景5：地址含楼宇名（长地址）
    ("zh-long-address", "zh",
     "注册地址：广东省深圳市南山区科技园路8号腾讯滨海大厦25楼2501室",
     [("ADDRESS", "广东省深圳市南山区科技园路8号腾讯滨海大厦25楼2501室")],
     []),
]


# 误伤测试：这些内容不应被识别为敏感信息
NEGATIVE_SAMPLES = [
    ("zh-neg-1", "zh",
     "甲方乙方经友好协商，达成如下协议",
     [], ["甲方", "乙方"]),  # "甲方""乙方"不应被当人名

    ("zh-neg-2", "zh",
     "直至甲方支付全部款项为止，乙方不得中止服务",
     [], ["支付全部", "全部"]),  # "支付全部"不应被当公司名

    ("zh-neg-3", "zh",
     "本合同自双方签字盖章之日起生效",
     [], []),

    ("zh-neg-4", "zh",
     "合同编号：HT-2024-001，签订日期：2024年1月15日",
     [], []),
]


# 语言自动检测样本
DETECT_SAMPLES = [
    ("中文：合同当事人应在三十日内完成交付", "zh"),
    ("This contract shall be governed by the laws of Singapore", "en"),
    ("本契約は日本法に準拠し、東京地方裁判所を専属的合意管轄裁判所とする", "ja"),
    ("본 계약은 대한민국 법률에 따라 규율된다", "ko"),
    ("甲方：Acme Corp，乙方：北京星河科技", "zh"),  # 混合以中文为主
]


ALL_SAMPLES = SIMPLE_SAMPLES + STANDARD_SAMPLES + COMPLEX_SAMPLES + NEGATIVE_SAMPLES
