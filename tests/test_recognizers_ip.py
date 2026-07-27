# -*- coding: utf-8 -*-
"""知识产权号识别测试（专利号 / 商标号 / 软件著作权登记号）。

覆盖 v4 新增的三类知识产权号识别器：
  - PATENT：申请号（CN/ZL + 13位）+ 公开号/授权号（CN + 流水 + 字母）
  - TRADEMARK：纯 6-9 位数字，仅强标签触发（绝不裸跑）
  - SOFTWARE_COPYRIGHT：年份 + SR + 流水，可带版本号

重点验证：
  1. 各类号的常见形态能正确识别
  2. 商标号无标签时不识别（避免金额/条款号误伤）
  3. 知识产权号与身份证号/银行账号等同为格式化字段（优先级 0），
     互相不误伤（位数/结构不同）
  4. 普通数字上下文抑制对专利号生效
"""
import pytest

from src.recognizers import recognize


def cats(text):
    """(category, text) 元组列表，便于断言"""
    return [(e.category, e.text) for e in recognize(text)]


# ──────────────────────────────────────────────
# 专利号 PATENT
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("专利申请号：CN202310012345.6", ("PATENT", "CN202310012345.6")),
    ("申请号 CN202310012345.6", ("PATENT", "CN202310012345.6")),
    ("专利号 ZL2023100123456", ("PATENT", "ZL2023100123456")),
    ("无前缀申请号 202310012345.6", ("PATENT", "202310012345.6")),
    ("公开号 CN115678901A", ("PATENT", "CN115678901A")),
    ("授权号 CN202310012345B", ("PATENT", "CN202310012345B")),
    ("实用新型 CN201020123456U", ("PATENT", "CN201020123456U")),
])
def test_patent_positive(text, expected):
    assert expected in cats(text)


def test_patent_ordinary_number_suppressed():
    """普通数字上下文抑制：明确说"普通数字"时不识别为专利号。"""
    got = cats("这是普通数字 2023100123456，非专利号。")
    assert not any(c == "PATENT" for c, _ in got)


def test_patent_no_collision_with_id_card():
    """专利号与身份证号位数/结构不同，互不误伤。"""
    text = "身份证 110101199003071234，专利 CN202310012345.6"
    got = cats(text)
    assert ("ID_CARD", "110101199003071234") in got
    assert ("PATENT", "CN202310012345.6") in got


# ──────────────────────────────────────────────
# 商标号 TRADEMARK（仅强标签触发）
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("商标注册号：12345678", ("TRADEMARK", "12345678")),
    ("商标号: 87654321", ("TRADEMARK", "87654321")),
    ("注册号：123456789", ("TRADEMARK", "123456789")),
    ("商标申请号 1234567", ("TRADEMARK", "1234567")),  # 7位历史商标
])
def test_trademark_with_strong_label(text, expected):
    assert expected in cats(text)


@pytest.mark.parametrize("text", [
    "金额为 12345678 元",       # 8位数字但是金额
    "条款 1234567 规定",         # 7位数字但是条款号
    "2023年签署",               # 年份
    "订单号 12345678",          # 8位数字但是订单号
    "合同 12345678-001",        # 含连字符的编号
])
def test_trademark_without_label_not_reported(text):
    """无强标签时，6-9位裸数字绝不识别为商标号。"""
    assert not any(c == "TRADEMARK" for c, _ in cats(text))


def test_trademark_no_false_positive_on_amount():
    """专项验证：金额上下文的数字不被误识别为商标号。"""
    got = cats("合同金额为人民币 12345678 元整。")
    assert not any(c == "TRADEMARK" for c, _ in got)
    # 金额本身应该被识别（回归保护）
    assert any(c == "MONEY" for c, _ in got)


# ──────────────────────────────────────────────
# 软件著作权 SOFTWARE_COPYRIGHT
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("软件著作权登记号：2023SR123456", ("SOFTWARE_COPYRIGHT", "2023SR123456")),
    ("软著 2023SR123456", ("SOFTWARE_COPYRIGHT", "2023SR123456")),
    ("著作权登记号 2006SR12345", ("SOFTWARE_COPYRIGHT", "2006SR12345")),  # 早期5位流水
    ("软著 2023SR123456V1.0", ("SOFTWARE_COPYRIGHT", "2023SR123456V1.0")),  # 带版本号
    ("软著 2023SR123456V2", ("SOFTWARE_COPYRIGHT", "2023SR123456V2")),
])
def test_software_copyright_positive(text, expected):
    assert expected in cats(text)


def test_software_copyright_no_false_positive():
    """SR 中缀不会在中文合同里自然出现，裸跑误伤风险低。"""
    # 这两个都不含 SR，不应识别
    assert not any(c == "SOFTWARE_COPYRIGHT" for c, _ in cats("普通文本没有任何特殊编号"))
    assert not any(c == "SOFTWARE_COPYRIGHT" for c, _ in cats("2023年签署合同"))


def test_software_copyright_name_and_seven_digit_registration_without_colons():
    text = (
        "软件著作权：云帆数据引擎V4.0，"
        "登记号2022SR0012345，著作权人深圳前海云帆数据科技有限公司"
    )

    assert (
        "SOFTWARE_COPYRIGHT_NAME",
        "云帆数据引擎V4.0",
    ) in cats(text)
    assert ("SOFTWARE_COPYRIGHT", "2022SR0012345") in cats(text)


@pytest.mark.parametrize("name", [
    "智能联系人管理系统",
    "企业地址管理平台",
    "项目负责人协同系统",
    "智能登记号2024管理系统",
    "智能专利号CN检索系统",
])
def test_ip_name_does_not_stop_on_field_word_inside_name(name):
    assert ("SOFTWARE_COPYRIGHT_NAME", name) in cats(
        f"软件著作权名称：{name}"
    )


def test_software_copyright_versioned_takes_precedence():
    """带版本号的形态应优先（更长更具体），标准形态不重复识别。"""
    got = [t for c, t in cats("软著 2023SR123456V1.0") if c == "SOFTWARE_COPYRIGHT"]
    assert got == ["2023SR123456V1.0"]  # 不应同时出现带版本和不带版本两条


# ──────────────────────────────────────────────
# 三类共存与去重
# ──────────────────────────────────────────────
def test_three_ip_types_coexist():
    """同一文本里三类知识产权号共存，各自正确识别。"""
    text = (
        "专利号：CN202310012345.6；"
        "商标注册号：12345678；"
        "软著：2023SR123456"
    )
    got = cats(text)
    assert ("PATENT", "CN202310012345.6") in got
    assert ("TRADEMARK", "12345678") in got
    assert ("SOFTWARE_COPYRIGHT", "2023SR123456") in got


# ──────────────────────────────────────────────
# 知识产权名称识别（v5 新增，强标签触发）
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    # 专利名称 - 全触发词覆盖
    ("专利名称：一种基于深度学习的图像识别方法及系统", ("PATENT_NAME", "一种基于深度学习的图像识别方法及系统")),
    ("专利题名：高效数据处理装置", ("PATENT_NAME", "高效数据处理装置")),
    ("发明名称：智能客服对话系统", ("PATENT_NAME", "智能客服对话系统")),
    ("专利名：基于区块链的存证方法", ("PATENT_NAME", "基于区块链的存证方法")),
    ("专利：一种新型散热结构", ("PATENT_NAME", "一种新型散热结构")),  # 简写
    # 商标名称
    ("商标名称：星河之星", ("TRADEMARK_NAME", "星河之星")),
    ("商标名：长城", ("TRADEMARK_NAME", "长城")),
    ("商标：华为", ("TRADEMARK_NAME", "华为")),  # 简写
    # 软件著作权名称
    ("软件著作权名称：星河智能客服系统 V2.0", ("SOFTWARE_COPYRIGHT_NAME", "星河智能客服系统 V2.0")),
    ("软著名称：人力资源平台", ("SOFTWARE_COPYRIGHT_NAME", "人力资源平台")),
    ("软著：法务合同审查系统", ("SOFTWARE_COPYRIGHT_NAME", "法务合同审查系统")),  # 简写
    # 作品著作权名称
    ("作品著作权名称：星河之歌", ("WORK_COPYRIGHT_NAME", "星河之歌")),
    ("作品名称：蓝色多瑙河", ("WORK_COPYRIGHT_NAME", "蓝色多瑙河")),
    ("作品：摄影作品集", ("WORK_COPYRIGHT_NAME", "摄影作品集")),  # 简写
])
def test_ip_name_positive(text, expected):
    assert expected in cats(text)


def test_ip_name_stops_before_next_field():
    """名称值槽不吞同行的下一字段（申请人/登记号/注册号等）。"""
    got = cats("专利名称：一种图像识别方法 申请人：张三")
    assert ("PATENT_NAME", "一种图像识别方法") in got
    assert ("PERSON", "张三") in got

    got = cats("软件著作权名称：客服系统 登记号：2023SR123456")
    assert ("SOFTWARE_COPYRIGHT_NAME", "客服系统") in got
    assert ("SOFTWARE_COPYRIGHT", "2023SR123456") in got

    got = cats("商标名称：星河 注册号：12345678")
    assert ("TRADEMARK_NAME", "星河") in got
    assert ("TRADEMARK", "12345678") in got


def test_ip_name_no_collision_with_number_triggers():
    """名称触发词（'专利'）不与号码触发词（'专利号'）冲突。

    '专利号：CN...' 应识别为 PATENT（号码），不是 PATENT_NAME（名称）。
    天然保护：名称正则要求触发词后紧跟冒号，'专利号'后跟'号'不匹配。
    """
    got = cats("专利号：CN202310012345.6")
    assert ("PATENT", "CN202310012345.6") in got
    assert not any(c == "PATENT_NAME" for c, _ in got)


def test_ip_name_and_number_coexist():
    """同一文本里名称和号码共存，各自正确识别。"""
    text = "专利名称：一种图像识别方法 专利号：CN202310012345.6"
    got = cats(text)
    assert ("PATENT_NAME", "一种图像识别方法") in got
    assert ("PATENT", "CN202310012345.6") in got


# ──────────────────────────────────────────────
# v5 截断修复回归保护
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected_company", [
    ("甲方：北京星河科技集团股份有限公司", "北京星河科技集团股份有限公司"),
    ("乙方：中国平安保险（集团）股份有限公司", "中国平安保险（集团）股份有限公司"),
    ("丙方：中国国际经济贸易仲裁委员会", "中国国际经济贸易仲裁委员会"),
    ("丁方：北京大学", "北京大学"),
    ("戊方：某省工商行政管理局", "某省工商行政管理局"),
    ("己方：中华人民共和国最高人民法院", "中华人民共和国最高人民法院"),
])
def test_company_no_truncation(text, expected_company):
    """v5：公司名不截断，含括号闭合、委员会/法院/管理局后缀。"""
    assert ("COMPANY", expected_company) in cats(text)


@pytest.mark.parametrize("text,expected_bank", [
    ("开户行：中国工商银行北京中关村支行", "中国工商银行北京中关村支行"),
    ("开户行：中国银行上海市分行浦东支行", "中国银行上海市分行浦东支行"),  # 多级支行
    ("开户行：招商银行股份有限公司北京分行", "招商银行股份有限公司北京分行"),
])
def test_bank_name_multi_level_branch(text, expected_bank):
    """v5：开户行多级支行不截断。"""
    assert ("BANK_NAME", expected_bank) in cats(text)


def test_money_with_space_before_unit():
    """v5：数字与单位间有空格时仍识别（'12345.67 元'）。"""
    assert ("MONEY", "12345.67 元") in cats("合同金额：12345.67 元")
    # 无空格仍工作（回归保护）
    assert ("MONEY", "10000元") in cats("合同金额：10000元")
    # 误伤保护：纯数字（日期/条款号）不识别
    assert not any(c == "MONEY" for c, _ in cats("签署日期：2024年5月1日"))


# ──────────────────────────────────────────────
# v5：公司名相邻匹配合并（边角 case）
# ──────────────────────────────────────────────
def test_company_merge_adjacent_paren_branch():
    """v5：'某某集团（北京）科技有限公司' 不再切成两半。

    根因：懒惰量词取最早后缀匹配点，先匹配'某某集团'，再匹配'（北京）科技有限公司'。
    修复：_merge_adjacent_companies 合并位置相邻且合并后仍以公司后缀结尾的匹配。
    """
    got = cats("甲：某某集团（北京）科技有限公司")
    assert ("COMPANY", "某某集团（北京）科技有限公司") in got


def test_company_merge_not_triggered_on_prose():
    """散文里孤立的'某某集团'不误合并（没有相邻的公司匹配）。"""
    # 这些都不应产生合并（要么单匹配，要么不识别）
    assert ("COMPANY", "某某集团") in cats("某某集团是一家知名企业")
    # 不应出现'某某集团是一家知名企业'这种过度合并
    assert not any(t == "某某集团是一家知名企业" for c, t in cats("某某集团是一家知名企业") if c == "COMPANY")


# ──────────────────────────────────────────────
# v6：诉讼/商事角色人名识别
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    # 诉讼角色
    ("原告：张三", ("PERSON", "张三")),
    ("被告：李四光", ("PERSON", "李四光")),
    ("被告二：王建国", ("PERSON", "王建国")),          # 带序号
    ("上诉人：王小明", ("PERSON", "王小明")),
    ("证人：赵六", ("PERSON", "赵六")),
    ("被害人：钱七", ("PERSON", "钱七")),
    ("被执行人：孙八", ("PERSON", "孙八")),
    ("反诉原告：周九", ("PERSON", "周九")),
    # 商事角色
    ("债权人：张三", ("PERSON", "张三")),
    ("债务人：李四", ("PERSON", "李四")),
    ("抵押人：王五", ("PERSON", "王五")),
    ("被保险人：钱七", ("PERSON", "钱七")),
    ("出让人：孙八", ("PERSON", "孙八")),
    ("普通合伙人：周九", ("PERSON", "周九")),
    # 商事"方"字结尾触发词
    ("转让方：张三", ("PERSON", "张三")),
    ("供应商：李四", ("PERSON", "李四")),
])
def test_litigation_commercial_person(text, expected):
    """v6：诉讼 + 商事角色人名识别（原告/被告/债权人/债务人等）。"""
    assert expected in cats(text)


def test_placeholder_role_not_reported_as_person():
    """v6：占位称呼（转让方：转让方）不误识别为人名。"""
    assert not any(c == "PERSON" for c, _ in cats("转让方：转让方"))
    assert not any(c == "PERSON" for c, _ in cats("供应商：供应商"))


def test_person_truncated_at_verb():
    """v6：人名后跟诉讼动词（出庭/出具/辩称）时正确截断。"""
    assert ("PERSON", "赵六") in cats("证人：赵六出庭作证")
    assert ("PERSON", "吴十") in cats("鉴定人：吴十出具意见")
    assert ("PERSON", "李四") in cats("被告：李四辩称")


# ──────────────────────────────────────────────
# v6：手机号/固话/身份证多形态
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    # 手机号 4 种形态
    ("电话：13800138000", ("PHONE", "13800138000")),
    ("电话：138-0013-8000", ("PHONE", "138-0013-8000")),
    ("电话：138 0013 8000", ("PHONE", "138 0013 8000")),
    ("电话：+86 13800138000", ("PHONE", "+86 13800138000")),
    # 固话多形态
    ("固话：010-12345678", ("TEL", "010-12345678")),
    ("固话：(010)12345678", ("TEL", "(010)12345678")),
    ("固话：（010）1234-5678", ("TEL", "（010）1234-5678")),
    # 身份证空格分段
    ("身份证：110101 19900307 1234", ("ID_CARD", "110101 19900307 1234")),
    ("身份证：110101199003071234", ("ID_CARD", "110101199003071234")),  # 回归保护
])
def test_phone_tel_idcard_multiform(text, expected):
    assert expected in cats(text)


def test_phone_no_false_positive_on_date_and_clause():
    """v6：手机号多形态不误伤日期/条款号。"""
    assert not any(c in ("PHONE", "TEL") for c, _ in cats("签署日期：2024年5月1日"))
    assert not any(c in ("PHONE", "TEL") for c, _ in cats("条款 1.3.2 规定"))


def test_tel_does_not_swallow_mobile():
    """v6：固话正则不吞 1 开头的手机号（区号要求 0 开头）。"""
    got = cats("电话：13800138000")
    assert ("PHONE", "13800138000") in got
    assert not any(c == "TEL" for c, _ in got)


# ──────────────────────────────────────────────
# v6：公司名散文误伤排除（左边界 + 排除散文词）
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "甲方与乙方就某某集团的合作达成一致",
    "原告与被告就某某集团的股权纠纷",
    "该集团在行业内享有盛誉",
])
def test_company_prose_not_reported(text):
    """v6：散文里的'某某集团'不误识别为公司名。"""
    # 允许识别出不含散文词的子串（如孤立的'某某集团'），但不能吞掉"甲方与乙方就"
    companies = [t for c, t in cats(text) if c == "COMPANY"]
    for c in companies:
        # 识别结果不能包含散文词
        assert not any(w in c for w in ["与", "就", "的"]), f"误伤: {c}"


def test_company_prose_exclude_keeps_he_in_name():
    """v6：排除散文词不含'和'——'中华人民共和国'里的'和'要保留。"""
    assert ("COMPANY", "中华人民共和国最高人民法院") in cats("己方：中华人民共和国最高人民法院")


# ──────────────────────────────────────────────
# v6：色卡按敏感等级分色系（21 类颜色全部独立）
# ──────────────────────────────────────────────
def test_category_colors_all_unique():
    """v6：21 个类别的颜色全部独立（律师反馈旧版 7 类共用橙色无法区分）。"""
    from src.entity import CATEGORY_META
    colors = [meta["color"] for meta in CATEGORY_META.values()]
    assert len(colors) == len(set(colors)), f"颜色有复用: {[c for c in colors if colors.count(c) > 1]}"
