# -*- coding: utf-8 -*-
"""
识别引擎回归测试套件
====================

覆盖三个诊断问题的全部复现用例 + ground_truth.jsonl 等价片段。
本套件在修正版代码上全绿；在修正前代码上，标注 [BUG-n] 的用例会失败，
可用来确认补丁已正确合入。

用法：
    1. 把下面的 import 改成你们的真实包路径；
    2. pytest test_recognizers_regression.py -v

建议同时保留一份对 recognize_text_strict 的同用例测试
（注入 fake ner_provider），保证测试覆盖的是生产路径而非
已废弃的 recognize_multi。
"""
import pytest

# TODO: 按项目实际包路径调整
from src.recognizers import recognize


def cats(text):
    """(category, text) 元组列表，便于断言"""
    return [(e.category, e.text) for e in recognize(text)]


def spans_disjoint(text):
    ents = recognize(text)
    for a, b in zip(ents, ents[1:]):
        assert a.end <= b.start, f"输出跨度重叠: {a} vs {b}"


# ──────────────────────────────────────────────
# 问题 1：人名边界 /「姓名」标签
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("姓名：张三", ("PERSON", "张三")),                       # [BUG-1] 原：整条漏
    ("联系人：姓名：张三", ("PERSON", "张三")),               # [BUG-1] 原：识别出“姓名”
    ("委托代理人：姓名：张三", ("PERSON", "张三")),           # [BUG-1]
    ("联系人姓名：李四", ("PERSON", "李四")),                 # [BUG-1] 原：整条漏
    ("法定代表人姓名：王五", ("PERSON", "王五")),             # [BUG-1]
    ("法定代表人：张三丰", ("PERSON", "张三丰")),             # 回归保护
    ("负责人：李四光", ("PERSON", "李四光")),                 # ground truth
    ("委托代理人：王小明", ("PERSON", "王小明")),             # ground truth
])
def test_person_positive(text, expected):
    assert expected in cats(text)


@pytest.mark.parametrize("text,bad", [
    ("联系人：姓名：张三", ("PERSON", "姓名")),
    ("负责人：姓名不详", ("PERSON", "不详")),
    ("联系人：待定", ("PERSON", "待定")),
    ("甲方：______", ("PERSON", "甲方")),                     # ground truth 负样本
    ("正如诸葛亮所言，谋事在人。", ("PERSON", "诸葛亮")),     # 规则层不应报
])
def test_person_negative(text, bad):
    assert bad not in cats(text)


def test_person_glued_id_still_truncated():
    """粘连截断循环的回归保护：角色冒号后姓名与下一字段无分隔"""
    got = cats("法定代表人：张三丰公民身份号码：110101199003074258")
    assert ("PERSON", "张三丰") in got
    assert ("ID_CARD", "110101199003074258") in got


@pytest.mark.parametrize("label", ["联 系 人", "联\t系\t人", "联　系　人"])
def test_person_role_label_allows_layout_whitespace(label):
    assert ("PERSON", "张三") in cats(f"{label}：张三")


# ──────────────────────────────────────────────
# 问题 2：地址边界
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected_addr", [
    ("中国上海市纽约大道", "中国上海市纽约大道"),
    ("双方同意在中国上海市纽约大道交货。", "中国上海市纽约大道"),        # [BUG-2] 原：“方同意在…”
    ("卖方仓库地址为中国上海市纽约大道88号。", "中国上海市纽约大道88号"),  # [BUG-2] 原：“库地址为…”
    ("中国（上海）自由贸易试验区纽约大道", "中国（上海）自由贸易试验区纽约大道"),  # [BUG-2] 原掐头
    ("北京市朝阳区建国路88号中银大厦1503室", "北京市朝阳区建国路88号中银大厦1503室"),  # [BUG-2] 原死尾巴
    ("位于苏州市工业园区星湖街328号", "苏州市工业园区星湖街328号"),      # [BUG-2] 原吸“位于”
    ("坐落于上海市浦东新区世纪大道100号", "上海市浦东新区世纪大道100号"),
])
def test_address_boundaries(text, expected_addr):
    assert ("ADDRESS", expected_addr) in cats(text)


@pytest.mark.parametrize("text,bad_addr", [
    ("通讯地址：根据工商登记信息", "根据工商登记信息"),       # ground truth 负样本
    ("送达地址：以书面通知为准", "以书面通知为准"),
    ("经营地址：中国境内", "中国境内"),
])
def test_address_placeholders_not_reported(text, bad_addr):
    assert ("ADDRESS", bad_addr) not in cats(text)


# ──────────────────────────────────────────────
# 问题 3a：触发词地址不再吞后续字段
# ──────────────────────────────────────────────
def test_address_stops_before_role_label():
    got = cats("住所：北京市朝阳区幸福路1号 法定代表人：张三")   # [BUG-3a]
    assert ("ADDRESS", "北京市朝阳区幸福路1号") in got
    assert ("PERSON", "张三") in got


def test_address_stops_before_name_label():
    got = cats("住址：上海市徐汇区漕溪北路8号姓名：李四")        # [BUG-3a]
    assert ("ADDRESS", "上海市徐汇区漕溪北路8号") in got
    assert ("PERSON", "李四") in got


def test_address_stops_before_bank_label():
    got = cats("注册地址：深圳市南山区科技园开户行：招商银行深圳分行")  # [BUG-3a]
    assert ("ADDRESS", "深圳市南山区科技园") in got
    assert ("BANK_NAME", "招商银行深圳分行") in got


# ──────────────────────────────────────────────
# 问题 3b：去重按优先级裁决（需要能构造实体对象时启用）
# ──────────────────────────────────────────────
def test_dedup_priority_beats_length():
    from src.entity import RecognizedEntity as E
    from src.recognizers import _dedup_and_sort
    kept = _dedup_and_sort([
        E(text="110101199003074258", start=10, end=28, category="ID_CARD"),
        E(text="X" * 30, start=10, end=40, category="ADDRESS"),
    ])
    assert [e.category for e in kept] == ["ID_CARD"]          # [BUG-3b] 原：ADDRESS 胜

    kept = _dedup_and_sort([
        E(text="招商银行深圳分行", start=5, end=13, category="BANK_NAME"),
        E(text="Y" * 12, start=3, end=15, category="COMPANY"),
    ])
    assert [e.category for e in kept] == ["BANK_NAME"]        # [BUG-3b] 原：COMPANY 胜


def test_output_spans_never_overlap():
    spans_disjoint("住所：北京市朝阳区幸福路1号 法定代表人：张三，"
                   "开户行：中国工商银行北京中关村支行，账号：6222020200112345678")


# ──────────────────────────────────────────────
# 问题 3c：金额边界
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("被告张三于2023年5月向原告借款人民币5万元。", ("MONEY", "5万元")),  # [BUG-3c] 原漏
    ("预付款人民币5元", ("MONEY", "5元")),                              # [BUG-3c]
    ("大写：拾元整", ("MONEY", "拾元整")),                              # [BUG-3c] 原 {2,} 漏
    ("合同金额：人民币3.5万元", ("MONEY", "3.5万元")),                  # 回归保护
    ("大写：叁万伍仟元整。", ("MONEY", "叁万伍仟元整")),                # 回归保护
])
def test_money_positive(text, expected):
    assert expected in cats(text)


@pytest.mark.parametrize("text", [
    "以万元为单位计价",       # 裸“万元”不是金额
    "结算货币为人民币",       # 只有币种词、无数字
])
def test_money_negative(text):
    assert not any(c == "MONEY" for c, _ in cats(text))


# ──────────────────────────────────────────────
# ground_truth.jsonl 等价片段：A 类格式化字段全量回归
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("身份证号：320106198512234519", ("ID_CARD", "320106198512234519")),
    ("联系方式：13912345678", ("PHONE", "13912345678")),
    ("开户行：中国工商银行北京中关村支行", ("BANK_NAME", "中国工商银行北京中关村支行")),
    ("账号：6222020200112345678", ("BANK_CARD", "6222020200112345678")),
    ("邮箱：zhangsan+tag@example.com", ("EMAIL", "zhangsan+tag@example.com")),
    ("统一社会信用代码：91310115MA1HABL2XK", ("USCC", "91310115MA1HABL2XK")),
    ("合同编号：HT-2024-XXX-001", ("CONTRACT_NO", "HT-2024-XXX-001")),
])
def test_ground_truth_formatted_fields(text, expected):
    assert expected in cats(text)


# ──────────────────────────────────────────────
# v3 新增：英文公司名标题误报
# ──────────────────────────────────────────────
def test_en_company_title_not_reported():
    got = cats("This is the Potentially Misidentified Company mentioned above.")
    assert not any(c == "COMPANY" for c, _ in got)          # [BUG] 原：误报


def test_en_company_real_still_reported():
    assert ("COMPANY", "Acme Technology Co., Ltd") in cats(
        "Supplier: Acme Technology Co., Ltd.")


# ──────────────────────────────────────────────
# v3 新增：strict 生产路径（注入 fake provider，不依赖 spaCy 模型）
# ──────────────────────────────────────────────
def test_strict_zh_ner_excluded_by_default():
    """生产路径与 recognize_multi 行为统一：zh 不进 NER 扇出。

    注意：healthcheck 仍检查完整语言集合（含 zh），守护 fail-closed
    红线——spaCy/presidio 依赖缺失时纯中文文档也必须阻断。
    zh 只是不参与 NER 扇出（产出掐头/碎片化 span）。
    """
    from src.strict_recognition import recognize_text_strict
    calls = []
    result = recognize_text_strict(
        "住所：北京市朝阳区幸福路1号 法定代表人：张三", ("zh",),
        model_healthcheck=lambda langs: calls.append(("health", tuple(langs))),
        ner_provider=lambda text, lang: calls.append(lang) or [],
    )
    # healthcheck 被调用，检查完整语言集合（含 zh）
    assert ("health", ("zh",)) in calls
    # NER 不扇出 zh
    ner_calls = [c for c in calls if isinstance(c, str)]
    assert "zh" not in ner_calls
    assert ("ADDRESS", "北京市朝阳区幸福路1号") in [(e.category, e.text) for e in result]
    assert ("PERSON", "张三") in [(e.category, e.text) for e in result]


def test_strict_pure_chinese_still_requires_model_healthcheck():
    """纯中文文档仍要求模型依赖在位（fail-closed 红线）。

    zh NER 关闭只意味着不扇出 zh NER，不代表可以脱离 spaCy/presidio
    依赖静默走规则引擎——那会破坏"模型不可用即阻断"的安全语义。
    """
    from src.strict_recognition import RecognitionBlockedError, recognize_text_strict

    def broken(langs):
        raise RuntimeError("model load failed")
    with pytest.raises(RecognitionBlockedError):
        recognize_text_strict("住所：北京市朝阳区幸福路1号", ("zh",),
                              model_healthcheck=broken,
                              ner_provider=lambda t, l: [])


def test_strict_en_ner_uses_only_en():
    """英文文档只运行英文 NER，并保持 fail-closed 语义。"""
    from src.strict_recognition import recognize_text_strict
    calls = []
    recognize_text_strict(
        "Party A: Acme Technology Co., Ltd.", ("en",),
        model_healthcheck=lambda langs: calls.append(("health", tuple(langs))),
        ner_provider=lambda text, lang: calls.append(lang) or [],
    )
    assert ("health", ("en",)) in calls
    ner_calls = [c for c in calls if isinstance(c, str)]
    assert ner_calls == ["en"]


def test_strict_en_failure_still_blocks():
    """en 模型不可用时仍然 fail-closed。"""
    from src.strict_recognition import RecognitionBlockedError, recognize_text_strict
    def broken(langs):
        raise RuntimeError("model missing")
    with pytest.raises(RecognitionBlockedError):
        recognize_text_strict("Hello John Smith of Acme Corp", ("en",),
                              model_healthcheck=broken,
                              ner_provider=lambda t, l: [])


# ──────────────────────────────────────────────
# v3 新增：语言检测阈值
# ──────────────────────────────────────────────
@pytest.mark.parametrize("text,expected", [
    ("本合同以人民币结算，币种代码 USD。", ("zh",)),           # [BUG] 原：USD 触发 en
    ("本产品名称含の字样。", ("zh",)),                          # [BUG] 原：单假名触发 ja
    ("本产品使用iPhone设备进行操作演示。", ("zh",)),
    ("Payment shall be made in accordance with Section 3.2 of this Agreement.", ("en",)),
    ("契約書：この契約は両当事者間で締結される。", ("zh", "ja")),
])
def test_detect_candidate_languages(text, expected):
    from src.strict_recognition import detect_candidate_languages
    assert detect_candidate_languages(text) == expected


# ──────────────────────────────────────────────
# v3 新增：recognize_multi 与 strict 共享同一 zh 开关
# ──────────────────────────────────────────────
def test_zh_ner_flag_default_off():
    from src.recognizers import ENABLE_ZH_NER
    assert ENABLE_ZH_NER is False
