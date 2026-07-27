# -*- coding: utf-8 -*-
"""
脱敏工具 - 敏感信息识别器（v3）

v3 修复要点（针对边界错误与多识别/少识别诊断）：
  1. 人名：新增"姓名"触发词；"角色词：姓名：张三"不再把标签"姓名"
     当人名；新增值槽黑名单（字段标签/占位值不作为人名）。
  2. 地址结构正则：省级改为 34 个省级名闭集（散文动宾不再被吸进
     省名槽）；支持"中国（上海）"括号形态；引导动词（位于/坐落于…）
     消费在捕获组之外；尾部楼宇/室号改为可重复段（原懒惰+全可选
     写法永不扩张，属死代码）。
  3. 触发词地址 stop 表并入全部角色词与"姓名/开户行/传真"等，
     地址不再吞掉同行的下一个字段。
  4. 去重裁决：类别优先级真正参与裁决（格式化字段 > 地址 > 公司 >
     人名 > 金额），高优先级短实体不再被低优先级长跨度驱逐。
     原实现 priority 只排序不裁决，与注释不符。
  5. 金额：数字体允许单个数字（"人民币5万元"）；中文大写要求至少
     一个有效数字（"拾元整"能命中，裸"万元"不误报）。
  6. 英文公司名：首词为副词（-ly）或指示/量化词时不识别，
     修复 "Potentially Misidentified Company" 类标题误报。
  7. 卫生：移除未使用的 jieba 导入；汉字范围统一为 \u4e00-\u9fff
     （与 presidio_engine.py 一致）；新增 ENABLE_ZH_NER 配置常量，
     供 strict 生产路径与 recognize_multi 共享同一开关。

v2 修复要点（保留）：
  1. 人名识别：删除"甲方/乙方/丙方/丁方"等占位词触发。
  2. 公司名识别：删除"部/局/中心"等过短后缀。
  3. 地址识别：触发词 + 中文地址结构化正则。
  4. 银行账号支持带空格形态。
  5. 金额支持中文大写。

设计原则不变：
  - 格式化字段用正则，准确率接近 100%。
  - 非结构化实体用"上下文触发词 + 规则"。
  - 漏识别交给"人工确认"环节兜底。
  - 纯本地、离线、可控。
"""

import re
import logging
from .entity import RecognizedEntity

_logger = logging.getLogger(__name__)

# 中文 NER（zh_core_web_sm）总开关。实测该模型在合同文体上系统性
# 产出掐头/碎片化/类别错置的 span（如"北京星河科技有限公司"→
# "科技有限公司"），默认关闭。strict_recognition 与 recognize_multi
# 均读取此常量，保证测试路径与生产路径行为一致。
# 若日后替换为法律域微调模型，改此处即可全局启用。
ENABLE_ZH_NER = False


# ============================================================
# 第一部分：A 类格式化字段 —— 正则识别
# ============================================================

# 身份证号：18 位，最后一位可能是 X。
_ID_CARD = re.compile(
    r"(?<![0-9a-zA-Z])"
    r"(\d{6}"                          # 地区码 6 位
    r"[\s]?"                           # v6：可选空格分段
    r"(?:19|20)\d{2}"                  # 出生年
    r"(?:0[1-9]|1[0-2])"              # 月
    r"(?:0[1-9]|[12]\d|3[01])"        # 日
    r"[\s]?"                           # v6：日期段后可选空格分段
    r"\d{3}[\dXx])"                    # 序号+校验位
    r"(?![0-9a-zA-Z])"
)
_ID_CARD_STRONG_LABEL = re.compile(
    r"(?:公民身份号码|身份证号码|身份证号|证件号码|证件号)\s*(?:为|是|[:：])?\s*$"
)
_ORDINARY_NUMBER_CONTEXT = re.compile(
    r"(?:作为|仅作|用作)?普通数字|非身份证(?:号|号码)?|不是身份证"
)

# 手机号 v6：支持 4 种非常规形态（律师反馈合同/名片里常见）
#   13800138000 / 138-0013-8000 / 138 0013 8000 / +86 13800138000
# 关键：+86 国际区号必须整体可选 (?:...)? ，不能写成 \+?86（会强制要求字面"86"开头）
# 字符类里的 - 必须转义或放末尾，否则被当范围操作符
_MOBILE = re.compile(
    r"(?<!\d)"
    r"((?:\+?86[\s—\-]?)?"            # 可选国际区号 +86（整体可选）
    r"1[3-9]\d[\s—\-]?"               # 前 4 位（1+第2位+2位）
    r"\d{4}[\s—\-]?"                  # 中 4 位
    r"\d{4})"                         # 后 4 位
    r"(?!\d)"
)

# 固定电话 v6：支持括号区号 + 连字符/空格分段（区号和号码内部都可有分隔符）
#   010-12345678 / 010 12345678 / (010)12345678 / （010）1234-5678
# 关键：区号必须以 0 开头（中国固话区号都是 0 开头），避免吞掉 1 开头的手机号
_TEL = re.compile(
    r"(?<!\d)"
    r"([（(]?0\d{2,3}[)）]?[\s—\-]?\d{3,4}[\s—\-]?\d{4})"   # 区号 + 分隔符 + 号码(可内部分段)
    r"(?!\d)"
)

# 银行账号：16-19 位连续数字，或 4 位一组用空格/连字符分隔
_BANK_CARD = re.compile(
    r"(?<!\d)(\d{16,19}|\d{4}(?:[\s-]\d{4}){3,4}(?:[\s-]\d{1,4})?)(?!\d)"
)
_BANK_CARD_STRONG_LABEL = re.compile(
    r"(?:银行账号|银行账户|银行卡号|收款账号|付款账号)\s*(?:为|是|[:：])?\s*$"
)

# 统一社会信用代码：18 位
_USCC = re.compile(
    r"(?<![0-9A-Za-z])"
    r"([0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10})"
    r"(?![0-9A-Za-z])"
)
_USCC_STRONG_LABEL = re.compile(
    r"(?:统一社会信用代码|社会信用代码|纳税人识别号)\s*(?:为|是|[:：])?\s*$"
)

# 邮箱
_EMAIL = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
)

# 邮政编码：仅在明确字段标签后识别，避免把普通六位编号直接视为敏感信息。
_ZIP_CODE = re.compile(
    r"(?:邮政编码|邮编)\s*(?:为|是|[:：])?\s*(?<!\d)(\d{6})(?!\d)"
)

# 合同编号：触发词（合同编号/Contract No.等）+ 编号值（字母数字连字符组合）
# 注意：只识别有触发词前缀的，避免误伤产品编号、订单号等其他编号
_CONTRACT_NO_TRIGGER = r"合同编号|协议编号|Contract No\.?|Contract Number|Agreement No\.?"
_CONTRACT_NO = re.compile(
    r"(?:" + _CONTRACT_NO_TRIGGER + r")\s*[:：]?\s*"
    r"([A-Za-z]{0,6}[-_]?\d{0,4}[-_]?[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+){0,6})",
    re.IGNORECASE
)


# ============================================================
# 知识产权号识别（v4 新增）
# ============================================================
# 三类知识产权号都属高确定性格式化字段，与 ID_CARD/USCC 同级。
# 误伤控制策略：
#   - 专利号：CN/ZL 前缀或 13 位特定结构，可裸跑；接入普通数字上下文抑制。
#   - 商标号：纯 6-9 位数字，绝不裸跑（会和金额/条款号/年份撞），仅强标签触发。
#   - 软著号：年份+SR+流水，SR 中缀天然守卫，可裸跑。

# 专利申请号：CN/ZL 可选 + 4位年份 + 类型位[1-9] + 7位流水 + 可选点校验位
# 结构：前缀(0或2) + 4位年份 + 1位类型 + 7位流水 + 点(可选) + 1位校验 = 13位数字
# 样例：CN202310012345.6、ZL2023100123456、202310012345.6（无前缀，少见但存在）
_PATENT_APPLICATION = re.compile(
    r"(?<![0-9A-Za-z])"
    r"((?:CN|ZL)?\d{4}[1-9]\d{7}\.?[0-9Xx])"
    r"(?![0-9A-Za-z])"
)
# 专利公开号/授权号：两种形态
#   形态一：CN + 8~9位流水 + 1位阶段字母（A/B/C/U/S/Y，可带数字后缀如 A8）——公开号
#   形态二：CN + 12位申请号数字 + 1位字母（B发明/U实用/S外观）——授权号（用申请号+字母表示）
# 样例：CN115678901A、CN202310012345B、CN201020123456U
_PATENT_PUBLICATION = re.compile(
    r"(?<![0-9A-Za-z])"
    r"(CN\d{8,9}[ABCUYS][0-9]?|CN\d{12}[BUS])"
    r"(?![0-9A-Za-z])"
)
_PATENT_STRONG_LABEL = re.compile(
    r"(?:专利号|专利申请号|申请号|公开号|授权号|Patent No\.?|Patent Application No\.?)"
    r"\s*(?:为|是|[:：])?\s*$"
)

# 商标注册号：纯 6-9 位数字（历史 6-7 位，当前 8 位为主，未来可能 9 位）
# 关键：绝不裸跑。6-9 位数字在合同里随处可见（金额、条款号、章节号、年份），
# 必须有强标签前缀（商标注册号/商标号/注册号）才识别。
_TRADEMARK_STRONG_LABEL = re.compile(
    r"(?:商标注册号|商标号|商标申请号|注册号|Trademark No\.?|Trademark Reg\.? No\.?)"
    r"\s*(?:为|是|[:：])?\s*$"
)
_TRADEMARK = re.compile(r"(?<!\d)(\d{6,9})(?!\d)")

# 软件著作权登记号：4位年份 + SR + 5~7位流水（兼容早期短流水）
# 样例：2023SR123456、2006SR12345、2022SR0012345
_SOFT_COPYRIGHT = re.compile(
    r"(?<![0-9A-Za-z])"
    r"(\d{4}SR\d{5,7})"
    r"(?![0-9A-Za-z])"
)
# 带版本号变体：标准格式 + V + 版本号
# 样例：2023SR123456V1.0、2023SR123456V2
_SOFT_COPYRIGHT_VERSIONED = re.compile(
    r"(?<![0-9A-Za-z])"
    r"(\d{4}SR\d{5,7}V\d+(?:\.\d+)*)"
    r"(?![0-9A-Za-z])"
)


# ============================================================
# 知识产权名称识别（v5 新增，强标签触发）
# ============================================================
# 与号码识别不同：名称是无固定格式的语义文本，规则引擎结构性识别不了
# 散文里的名称。但合同信息栏里几乎都有"专利名称：/商标名称：..."这类
# 明确标签前缀，可用触发词机制精确截取（与商标号/邮编同款思路）。
#
# 设计：触发词 + 冒号 + 取值（到下一字段标签/换行/句末），值槽要求 ≥2 字符
# 避免空值。stop 表覆盖常见后续字段，防名称吞掉下一字段。

_IP_NAME_STOP_LABELS = sorted(
    {
        # 通用后续字段
        "申请人", "发明人", "设计人", "作者", "著作人", "代表人",
        "申请号", "公开号", "授权号", "专利号",
        "商标注册号", "商标号", "注册号", "国际分类",
        "软件著作权登记号", "软著登记号", "软著号", "登记号", "版本号",
        "作品著作权登记号", "作品登记号", "证书编号",
        "权利人", "所有权人", "持有人", "权属人",
        # 通用联系信息
        "联系电话", "电话", "手机", "邮箱", "地址", "邮编",
        # 通用角色词（地址 stop 表同款）
        "法定代表人", "负责人", "委托代理人", "联系人", "代表",
        "甲方", "乙方", "丙方", "丁方",
    },
    key=len, reverse=True,  # 长标签在前，防"申请号"被"号"截半
)

# 只有后接 ASCII 编号时才允许省略冒号。联系人/地址/负责人等普通字段词
# 必须带冒号，否则“智能联系人管理系统”会被错误截成“智能”。
_IP_NAME_COMPACT_ID_STOP_LABELS = sorted(
    {
        "申请号", "公开号", "授权号", "专利号",
        "商标注册号", "商标号", "注册号",
        "软件著作权登记号", "软著登记号", "软著号", "登记号",
        "作品著作权登记号", "作品登记号", "证书编号",
    },
    key=len, reverse=True,
)

# 各类名称的触发词（全覆盖，含简写"专利:"等）
_PATENT_NAME_TRIGGERS = "专利名称|专利题名|发明名称|专利名|专利"
_TRADEMARK_NAME_TRIGGERS = "商标名称|商标名|商标"
_SOFTWARE_COPYRIGHT_NAME_TRIGGERS = "软件著作权名称|软件著作权名|软件著著名称|软著名称|软著名|软件著作权|软著"
_WORK_COPYRIGHT_NAME_TRIGGERS = "作品著作权名称|作品著作权名|作品著著名称|作品名称|作品名|作品著作权|作品"

# 名称值槽：非换行/非分隔符的 2-80 字符，到 stop 标签或换行/句号止
# 与 _ADDR_BY_TRIGGER 同款模式，但 stop 表不同。
_IP_NAME_VALUE = r"([^\n\r；;]{2,80}?)"
_IP_NAME_STOP = (
    r"(?=(?:\s*(?:"
    + "|".join(_IP_NAME_STOP_LABELS)
    + r")\s*[:：]|(?:[ \t]+|[,，、]\s*)(?:"
    + "|".join(_IP_NAME_COMPACT_ID_STOP_LABELS)
    + r")\s*(?=[A-Za-z0-9])|\s*(?:[。；;]|\r?\n|$)))"
)

_PATENT_NAME_RE = re.compile(
    r"(?:" + _PATENT_NAME_TRIGGERS + r")\s*[:：]\s*" + _IP_NAME_VALUE + _IP_NAME_STOP
)
_TRADEMARK_NAME_RE = re.compile(
    r"(?:" + _TRADEMARK_NAME_TRIGGERS + r")\s*[:：]\s*" + _IP_NAME_VALUE + _IP_NAME_STOP
)
_SOFTWARE_COPYRIGHT_NAME_RE = re.compile(
    r"(?:" + _SOFTWARE_COPYRIGHT_NAME_TRIGGERS + r")\s*[:：]\s*" + _IP_NAME_VALUE + _IP_NAME_STOP
)
_WORK_COPYRIGHT_NAME_RE = re.compile(
    r"(?:" + _WORK_COPYRIGHT_NAME_TRIGGERS + r")\s*[:：]\s*" + _IP_NAME_VALUE + _IP_NAME_STOP
)


def _find_all(pattern, text: str, category: str):
    """用正则在 text 中找出所有匹配，返回 RecognizedEntity 列表"""
    results = []
    for m in pattern.finditer(text):
        results.append(RecognizedEntity(
            text=m.group(1) if m.groups() else m.group(0),
            start=m.start(1) if m.groups() else m.start(0),
            end=m.end(1) if m.groups() else m.end(0),
            category=category,
        ))
    return results


# ============================================================
# 第二部分：B 类实体 —— 上下文触发词 + 规则
# ============================================================

# --- 人名识别（v2 修复）---
# 关键修复：删除"甲方/乙方/丙方/丁方"等合同方占位词，它们不是人名触发词。
# 只保留真正的角色头衔：法定代表人、委托代理人、经办人等。
_ROLE_TITLES = [
    # 合同角色
    "法定代表人", "负责人", "委托代理人", "委托诉讼代理人", "代理人",
    "经办人", "签字人", "签署人", "联系人", "代表",
    "出借人", "借款人", "出租人", "承租人",
    "发包人", "承包人", "委托人", "受托人", "保证人", "担保人",
    # 诉讼角色（v6 新增，法务核心场景）
    "原告", "被告", "反诉原告", "反诉被告",
    "上诉人", "被上诉人", "再审申请人",
    "申请人", "被申请人",
    "原审原告", "原审被告", "原审上诉人", "原审被上诉人",
    "被执行人", "被执行申请人", "执行申请人", "执行被申请人",
    "第三人",
    "证人", "鉴定人", "翻译人", "勘验人",
    "被害人", "嫌疑人", "犯罪嫌疑人", "自诉人",
    "公诉人",
    # 商事案件角色（v6 新增）——只收"以人结尾"的真实角色词（能跟具体人名），
    # "以方结尾"的（转让方/受让方/采购方/供货方等）是占位称呼，不收，
    # 由 _PLACEHOLDER_NAMES 兜底过滤。
    "债权人", "债务人", "连带债务人", "共同债务人",
    "抵押人", "质押人", "出质人", "质权人", "抵押权人",
    "投保人", "被保险人", "受益人", "保险人",
    "发起人", "创立人", "清算人", "破产管理人", "管理人", "重整人",
    "许可人", "被许可人",
    "出让人", "受让人",
    "普通合伙人", "有限合伙人", "执行事务合伙人",
    # 商事"方"字结尾角色——既能作触发词（识别后面人名），本身也是占位称呼
    # （"转让方：转让方"这种占位写法不会误识别为人名）
    "转让方", "受让方", "回购方", "合作方", "联合方",
    "采购方", "供货方", "供货商", "供应商",
    "发货方", "收货方", "订货方", "需求方", "服务方",
]
# v6：角色词后允许可选序号（被告一/被告二/原告一/第三人一）
def _allow_layout_whitespace(label: str) -> str:
    """允许Word/PDF抽取后字段标签的汉字间出现空白。"""
    return r"\s*".join(map(re.escape, label))


_PERSON_AFTER_ROLE = re.compile(
    r"(" + "|".join(_allow_layout_whitespace(item) for item in _ROLE_TITLES) + r"|姓名)"
    r"(?:[一二三四五六七八九十1-9])?"              # v6：可选序号（被告二/原告一）
    r"(?:\s*/\s*[A-Za-z][A-Za-z .'-]{0,40})?"
    r"\s*[:：]\s*"
    r"(?:姓名\s*[:：]?\s*)?"                       # v3：角色词与真名间可夹“姓名”标签
    r"([\u4e00-\u9fff·]{2,4})"
)
_PERSON_NEXT_FIELD_LABELS = (
    "公民身份号码", "统一社会信用代码", "纳税人识别号", "身份证号码", "身份证号",
    "护照号码", "护照号",
    "联系电话", "固定电话", "联系方式", "联系传真", "传真号码", "手机号", "电话", "手机",
    "联系邮箱", "电子邮箱", "邮箱",
    "银行账号", "银行账户", "账号",
    "通讯地址", "注册地址", "送达地址", "联系地址", "住址", "住所", "地址",
    "邮政编码", "证件号", "邮编",
    # v6：诉讼动词——人名后跟这些动词时，人名应在此截断
    # （正则贪婪 {2,4} 会把"赵六出庭"整体吃进来，需用动词刹住）
    "出庭", "到庭", "出具", "陈述", "供述", "辩称", "声称", "表示", "称，", "称:",
    "及其", "等人", "等三人", "等二人", "之委托", "之代理",
    "男，", "女，", " born", "住址", "住所地", "户籍地",
)

# 占位称呼词：如果角色词后跟的是这些词，不是真实人名，跳过
_PLACEHOLDER_NAMES = {
    "甲方", "乙方", "丙方", "丁方", "本人", "我方", "他方", "对方",
    "买方", "卖方", "出租方", "承租方", "原方", "被方",
    "股东", "董事", "监事", "经理", "员工",
    "略", "同上", "见上",
    # v6：诉讼/合同里的占位称呼（不是真实人名）
    "自然人", "法人", "单位", "个人", "组织", "机构", "主体",
    "以上", "以下", "前述", "其他", "另", "不详", "未知", "待定",
    # v6：商事"方"字结尾占位称呼（"转让方：转让方"这种写法不该识别为人名）
    "转让方", "受让方", "回购方", "合作方", "联合方",
    "采购方", "供货方", "供货商", "供应商",
    "发货方", "收货方", "订货方", "需求方", "服务方",
}

# v3 新增：值槽黑名单。触发词冒号后捕到的若是字段标签或占位值，
# 不是人名（兜住“负责人：姓名不详”“联系人：待定”等表格残缺行）。
_FIELD_LABEL_VALUES = {
    "姓名", "名称", "性别", "民族", "职务", "职称", "国籍", "年龄",
    "电话", "手机", "邮箱", "账号", "住所", "住址", "地址", "邮编",
    "日期", "签名", "盖章", "备注", "待定", "暂无", "空缺", "保密",
    "不详", "未知", "未定",
}


# --- 开户行识别（优先于公司名）---
# 银行关键词 + 分支机构后缀。如"中国工商银行北京中关村支行"
# 必须在公司名之前识别，否则会被公司名的"支行"后缀规则吞掉。
_BANK_KEYWORDS = (
    "中国工商银行|中国农业银行|中国银行|中国建设银行|中国交通银行|"
    "工商银行|农业银行|建设银行|交通银行|招商银行|浦发银行|浦東發展银行|"
    "中信银行|光大银行|华夏银行|民生银行|兴业银行|广发银行|平安银行|"
    "邮政储蓄银行|邮储银行|北京银行|上海银行|宁波银行|浙商银行|渤海银行|"
    "恒丰银行|汇丰银行|花旗银行|渣打银行|三菱.+銀行|三井.+银行|"
    "中国招商银行|韩亚银行|友利银行|新韩银行|企业银行"
)
_BANK_BRANCH_SUFFIX = "分行营业部|分行|支行|营业部|分理处|储蓄所|分(行)?营业部"
# 多级分支机构："上海市分行浦东支行"= (中间地名+后缀) 可重复多次。
# 旧版单次匹配吃到第一个"分行"就停，漏掉后面的"浦东支行"。
# 现在把"可选中间地名 + 后缀"作为一个可重复单元。
_BANK_NAME_RE = re.compile(
    r"((?:" + _BANK_KEYWORDS + r")"
    r"(?:[\u4e00-\u9fffA-Za-z]{0,15}?(?:" + _BANK_BRANCH_SUFFIX + r"))+)"
)


# --- 公司名识别（v2 修复）---
# 公司/机构后缀表。关键：按长度降序排列，避免正则交替+懒惰量词
# 提前截断到短后缀（如"集团"抢断"集团股份有限公司"）。
# 银行类后缀（分行/支行/营业部）不在此表——由 _recognize_bank_names
# 专门处理，否则会让"中国银行上海市分行浦东支行"吃到"分行"就停。
_COMPANY_SUFFIX = [
    # 复合公司后缀
    "集团股份有限公司", "集团有限责任公司", "集团有限公司",
    "股份有限公司", "有限责任公司", "有限公司",
    "合伙企业", "有限合伙", "普通合伙",
    # 司法/行政机关（v5 新增，法律文书高频）
    "人民法院", "中级法院", "高级法院", "最高法院", "中级人民法院",
    "高级人民法院", "最高人民法院",
    "人民检察院", "检察院",
    "市场监督管理局", "监督管理局", "市场监督管理局",
    "管理局", "管理处", "管理所",
    # 委员会类（仲裁/调解/审查等）
    "仲裁委员会", "调解委员会", "审查委员会", "工作委员会",
    "专门委员会", "委员会",
    # 集团单列（必须在所有"集团XX"之后）
    "集团",
    # 专业服务/教育/医疗/科研
    "律师事务所", "会计师事务所", "事务所",
    "大学", "学院", "研究院", "研究所", "医院",
]
# 银行类后缀单独匹配，要求前面有银行相关字眼
_BANK_ORG_SUFFIX = ["分行", "支行", "营业部", "分行营业部"]
# 字符类含全角/半角括号。下限改为 2（{2,40}?）以覆盖"北京大学"这类
# 短机构名（"北京"2字+"大学"后缀=4字符，旧下限4会漏）。
# 括号截断问题：正则后缀交替一旦匹配成功就停止，"（集团"的"集团"会抢断
# "）股份有限公司"。修复：识别后做后处理——若实体以未闭合"（"结尾，
# 尝试向后扩展到括号闭合 + 后缀。见 _recognize_companies 的 _extend_closed_paren。
# v6：左边界约束 + 排除散文词，双重防散文误伤。
#   - 左边界：公司名前必须是句首或标点/空白/右括号（"）"后接公司名也合法，如"（北京）科技有限公司"）
#   - 排除散文词：公司名主体内部不能出现"与/及/就/的/为/对/将/把/被/使/让..."等
#     散文连词/介词——这些字绝不出现在真实公司名里，但出现在散文"甲方与乙方就某某集团"中。
#     注意：不含"和"——"和"在真实名称里常见（中华人民共和国、协和医院、和平饭店）。
_PROSE_EXCLUDE = r"与及就的为对将把被使让请已曾也还又于是而且但是因为所以虽然如果给向以由"
_COMPANY_NAME = re.compile(
    r"(?:^|(?<=[：:\n。；;，,、\s)）]))"
    r"((?:[\u4e00-\u9fffA-Za-z0-9（）()](?![" + _PROSE_EXCLUDE + r"])){2,40}?"
    + "(?:" + "|".join(_COMPANY_SUFFIX) + r"))"
)

# 英文公司名识别（补充 Presidio 对英文公司名的不稳定识别）
# 匹配 "大写词 + ... + Corporation/Inc./Ltd./LLC 等"
_EN_COMPANY_SUFFIX = [
    "Corporation", "Corp\\.", "Corp",
    "Incorporated", "Inc\\.", "Inc",
    "Company", "Co\\., Ltd\\.", "Co\\., Ltd", "Co\\. Ltd\\.",
    "Limited", "Ltd\\.", "Ltd",
    "LLC", "L\\. L\\. C\\.",
    "LLP", "LP",
    "Holdings", "Group", "Solutions",
    "Industries", "Enterprises", "Partners",
]
# v3：这些词开头的大写词组不是公司名（"This Company""Any Group"…）。
# 注意 "The" 不在表内（The Boeing Company 等真实公司名）。
_EN_COMPANY_FIRST_WORD_STOP = {
    "This", "That", "These", "Those", "Any", "All", "Each", "Every",
    "Some", "No", "Such", "Other", "Another", "Said", "Same",
}
_EN_COMPANY_NAME = re.compile(
    r"\b((?:[A-Z][A-Za-z0-9&'.,\-]*\s+){1,6}"
    + "(?:" + "|".join(_EN_COMPANY_SUFFIX) + r"))\b"
)


# --- 地址识别（v2 新增）---
# 第一层：触发词地址（高准确率）
# 合同信息栏里常见的地址标签
_ADDR_TRIGGERS = [
    "通讯地址", "注册地址", "住所", "经营地址", "联系地址",
    "办公地址", "公司地址", "单位地址", "住址",
    "地址", "送达地址",
]
# 同一行信息栏中，地址必须在下一个字段标签前结束。
_ADDR_STOP_LABELS = sorted(
    {
        "联系电话", "固定电话", "联系邮箱", "电子邮箱", "银行账号", "银行账户",
        "公民身份号码", "统一社会信用代码", "纳税人识别号", "身份证号",
        "手机号", "证件号", "邮政编码", "电话", "手机", "邮箱", "账号", "邮编",
        # v3：并入全部角色词与常见后续字段，地址不再吞掉同行的下一个字段
        "姓名", "开户行", "开户银行", "传真", "网址", "微信", "微信号",
        *_ROLE_TITLES,
    },
    key=len, reverse=True,   # 长标签在前，防“联系电话”被“电话”截半
)
_NON_SPECIFIC_ADDRESS_VALUES = {
    "根据工商登记信息",
    "以书面通知为准",
    "中国境内",
}
_ADDRESS_REFERENCE_PLACEHOLDER = re.compile(
    r"^(?:根据|依据|以).*(?:登记|资料|信息|机关).*(?:记载|为准)?$"
)
_ADDRESS_FUTURE_NOTICE_PLACEHOLDER = re.compile(
    r"^(?:双方)?另行书面(?:约定|通知|告知)(?:为准)?$"
)
_ADDRESS_BROAD_REGION = re.compile(
    r"^(?:中国|国内|华东|华南|华北|华中|东北|西北|西南)?(?:境内|境外|地区|区域)$"
)
_ADDRESS_PENDING_PLACEHOLDER = re.compile(
    r"^(?:待|有待)(?:双方|另行|后续)?(?:确认|确定|补充|核实)$"
)
_ADDRESS_VAGUE_LOCATION = re.compile(
    r"^(?:境内|境外|国内)(?:指定|约定)?(?:地点|区域|范围)$"
)
_ADDRESS_DOCUMENT_REFERENCE = re.compile(
    r"^参见.*(?:营业执照|登记|资料|事项).*$"
)
_ADDRESS_CHANGE_STATUS = re.compile(
    r"^(?:(?:正在|尚在|处于)?(?:变更|调整|迁移|搬迁)(?:中|期间)?)$"
)
_ADDRESS_SIMPLE_DOCUMENT_REFERENCE = re.compile(
    r"^(?:详见|参见|见)(?:本合同)?(?:附件|附表|清单|下文|后文)$"
)
_CONCRETE_ADDRESS_MARKER = re.compile(
    r"(?:省|自治区|特别行政区|市|区|县|旗|路|街|道|巷|弄|镇|乡|村|\d+号|\d+室|\d+楼|\d+栋)"
)
# 触发词 + 冒号 + 后续内容（到下一字段、换行或句末）
_ADDR_BY_TRIGGER = re.compile(
    r"(?:" + "|".join(_ADDR_TRIGGERS) + r")\s*[:：]\s*"
    r"([^\n\r。；;,，]{4,80}?)"
    r"(?=\s*(?:(?:" + "|".join(_ADDR_STOP_LABELS) + r")\s*[:：]|[。；;,，]|\r?\n|$))"
)

# 第二层：地址结构化正则
# 中文地址结构：省/市/区/县 + 路/街/道 + 号 + 楼宇词
# v3 重写。原正则三个病灶：省级槽“任意 2-8 汉字”吸入前导散文
# （“卖方仓库地址为…”→“库地址为中国上海市…”）；字符类不含括号
# （“中国（上海）自贸区…”被掐头）；尾部懒惰量词+全可选后缀永不
# 扩张（“88号”后的“中银大厦1503室”永远丢失）。
_PROVINCE_NAMES = (
    "北京|天津|上海|重庆|黑龙江|内蒙古|河北|山西|辽宁|吉林|江苏|浙江|安徽|"
    "福建|江西|山东|河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|"
    "广西|西藏|宁夏|新疆|台湾|香港|澳门"
)
_ADDR_LEAD = r"(?:位于|坐落于|坐落在|地处|设在|送达至|迁至)"
_ADDR_STRUCTURE = re.compile(
    _ADDR_LEAD + r"?"                                # 引导动词，不进捕获组
    r"("                                             # group(1) 地址本体
    r"(?:"
    #   分支一：省级闭集打头（可带“中国”前缀、可带括号）
    r"(?:中国)?[（(]?(?:" + _PROVINCE_NAMES + r")[）)]?"
    r"(?:省|市|维吾尔自治区|壮族自治区|回族自治区|自治区|特别行政区)?"
    r"(?:[\u4e00-\u9fff]{2,7}(?:市|区|县|旗)){0,2}"
    r"|"
    #   分支二：市/区级打头，要求左边界非汉字或紧跟引导动词
    r"(?:(?<![\u4e00-\u9fff])|(?<=位于)|(?<=设在)|(?<=地处)"
    r"|(?<=坐落于)|(?<=坐落在)|(?<=送达至)|(?<=迁至))"
    r"(?:[\u4e00-\u9fff]{2,7}(?:市|区|县|旗)){1,2}"
    r")"
    r"[\u4e00-\u9fff]{2,20}?(?:路|街|道|巷|弄|镇|乡|村)"
    r"(?:"                                           # 门牌/楼宇尾巴，可重复
    r"[\u4e00-\u9fff]{2,6}?(?:大厦|大楼|商务楼|广场|园区|中心)"
    r"|[A-Za-z]?\d{1,5}(?:号楼|号院|号|栋|幢|座|单元|层|楼|室)"
    r")*"
    r")"
)
_ADDRESS_EXPLANATORY_SENTENCE = re.compile(
    r"(?:是|为).{0,20}(?:的)?(?:常见|通用)(?:道路|路|街道|名称|路名)"
)

# --- 金额识别 ---
_CURRENCY_WORDS = (
    r"人民币|美金|美元|欧元|英镑|日元|港币|港圆|USD|EUR|GBP|JPY|HKD|RMB|CNY|￥|¥|\$"
)
_MONEY_TRIGGER = (
    r"金额|对价|价款|报酬|总额|总价|总价款|价税合计|合同金额|首付款|尾款|分期款"
)

# 形态一：货币词 + 数字 + [可选单位]。group(1) = 要替换的"数字+单位"
# 货币词紧跟的数字：单位可选（"人民币500万元"或"人民币120,000,000"都算）
# 因为"人民币"已明确语义，不会和日期/门牌号混淆
# v3：数字体允许单个数字（原 \d[\d,]*\.?\d+ 要求至少两位，
# “人民币5万元”整条漏掉）。
_NUM = r"\d(?:[\d,]*\d)?(?:\.\d+)?"
_MONEY = re.compile(
    r"(?:" + _CURRENCY_WORDS + r")\s*"
    r"(" + _NUM + r"(?:万|亿)?(?:元|圆|万元|亿元|千元|百元)?)"
)
# 形态二：触发词 + [冒号] + [货币词] + 数字 + 单位
# 关键：触发词（金额/对价等）后面，数字必须带单位（元/万元），
# 否则会把"签署日期：2024""条款2.2"等纯数字误判为金额
# v5：数字与单位间允许可选空格，覆盖"合同金额：12345.67 元"（旧版漏识别）
_MONEY_CTX = re.compile(
    r"(?:" + _MONEY_TRIGGER + r")\s*[:：]?\s*"
    r"(?:" + _CURRENCY_WORDS + r")?\s*"
    r"(" + _NUM + r"(?:万|亿)?\s*(?:元|圆|万元|亿元))"
)
# 形态三（v2 新增）：中文大写金额
# 壹贰叁肆伍陆柒捌玖拾佰仟万亿 + 圆/元/整
_CN_NUM = r"[壹贰叁肆伍陆柒捌玖拾佰仟万亿零整两]"
# v3：要求至少一个有效数字大写（壹~玖/拾/佰/仟）。
# 原 {2,} 漏“拾元整”；若简单放宽为 {1,} 又会把裸“万元/亿元”误报。
_CN_SIG = r"[壹贰叁肆伍陆柒捌玖拾佰仟]"
_MONEY_CN = re.compile(
    r"((?:" + _CN_NUM + r")*" + _CN_SIG + r"(?:" + _CN_NUM + r")*(?:元|圆)(?:整)?)"
)


# ============================================================
# 第三部分：识别逻辑
# ============================================================

def _is_non_specific_address(value: str) -> bool:
    if value in _NON_SPECIFIC_ADDRESS_VALUES:
        return True
    if _ADDRESS_BROAD_REGION.fullmatch(value):
        return True
    if _ADDRESS_PENDING_PLACEHOLDER.fullmatch(value):
        return True
    if _ADDRESS_VAGUE_LOCATION.fullmatch(value):
        return True
    if _ADDRESS_CHANGE_STATUS.fullmatch(value):
        return True
    if _ADDRESS_SIMPLE_DOCUMENT_REFERENCE.fullmatch(value):
        return True
    if _CONCRETE_ADDRESS_MARKER.search(value):
        return False
    return bool(
        _ADDRESS_REFERENCE_PLACEHOLDER.fullmatch(value)
        or _ADDRESS_FUTURE_NOTICE_PLACEHOLDER.fullmatch(value)
        or _ADDRESS_DOCUMENT_REFERENCE.fullmatch(value)
    )


def _recognize_id_cards(text: str):
    """身份证外形候选；明确普通数字语境抑制，强身份证标签优先。"""
    results = []
    for match in _ID_CARD.finditer(text):
        before = text[max(0, match.start(1) - 24):match.start(1)]
        context = text[max(0, match.start(1) - 12):min(len(text), match.end(1) + 36)]
        if (
            _ORDINARY_NUMBER_CONTEXT.search(context)
            and not _ID_CARD_STRONG_LABEL.search(before)
        ):
            continue
        results.append(RecognizedEntity(
            text=match.group(1),
            start=match.start(1),
            end=match.end(1),
            category="ID_CARD",
        ))
    return results


def _recognize_uscc(text: str):
    """信用代码外形候选；明确普通数字语境抑制，信用代码标签优先。"""
    results = []
    for match in _USCC.finditer(text):
        before = text[max(0, match.start(1) - 24):match.start(1)]
        context = text[max(0, match.start(1) - 12):min(len(text), match.end(1) + 36)]
        if (
            _ORDINARY_NUMBER_CONTEXT.search(context)
            and not _USCC_STRONG_LABEL.search(before)
        ):
            continue
        results.append(RecognizedEntity(
            text=match.group(1),
            start=match.start(1),
            end=match.end(1),
            category="USCC",
        ))
    return results


def _recognize_bank_cards(text: str):
    """银行账号外形候选；明确普通数字语境抑制，银行账号标签优先。"""
    results = []
    for match in _BANK_CARD.finditer(text):
        before = text[max(0, match.start(1) - 24):match.start(1)]
        context = text[max(0, match.start(1) - 12):min(len(text), match.end(1) + 36)]
        if (
            _ORDINARY_NUMBER_CONTEXT.search(context)
            and not _BANK_CARD_STRONG_LABEL.search(before)
        ):
            continue
        results.append(RecognizedEntity(
            text=match.group(1),
            start=match.start(1),
            end=match.end(1),
            category="BANK_CARD",
        ))
    return results


def _recognize_patents(text: str):
    """专利号识别（申请号 + 公开号两路并行）。

    申请号 13 位特定结构（含 CN/ZL 前缀和校验位），公开号 CN+流水+字母阶段码，
    外形独特，误伤风险中等。接入普通数字上下文抑制（与 ID_CARD/USCC/BANK_CARD
    同款机制），强标签优先。
    """
    results = []
    seen_spans = set()
    for pattern in (_PATENT_APPLICATION, _PATENT_PUBLICATION):
        for match in pattern.finditer(text):
            span = (match.start(1), match.end(1))
            if span in seen_spans:
                continue
            before = text[max(0, match.start(1) - 24):match.start(1)]
            context = text[max(0, match.start(1) - 12):min(len(text), match.end(1) + 36)]
            if (
                _ORDINARY_NUMBER_CONTEXT.search(context)
                and not _PATENT_STRONG_LABEL.search(before)
            ):
                continue
            seen_spans.add(span)
            results.append(RecognizedEntity(
                text=match.group(1),
                start=match.start(1),
                end=match.end(1),
                category="PATENT",
            ))
    return results


def _recognize_trademarks(text: str):
    """商标号识别（仅强标签触发，绝不裸跑）。

    6-9 位纯数字在合同里随处可见（金额、条款号、章节号、年份），裸跑会海量误伤。
    必须有"商标注册号/商标号/注册号"等强标签前缀才识别。
    参照邮编 _ZIP_CODE 的"零容忍无标签"原则。
    """
    results = []
    for match in _TRADEMARK.finditer(text):
        before = text[max(0, match.start(1) - 30):match.start(1)]
        if not _TRADEMARK_STRONG_LABEL.search(before):
            continue
        results.append(RecognizedEntity(
            text=match.group(1),
            start=match.start(1),
            end=match.end(1),
            category="TRADEMARK",
        ))
    return results


def _recognize_software_copyrights(text: str):
    """软件著作权登记号识别（标准 + 带版本号两路并行）。

    SR 中缀在中文合同里几乎不会自然出现，是天然格式守卫，误伤风险低，可裸跑。
    带版本号形态优先（更长更具体）。
    """
    results = []
    seen_spans = set()
    # 先扫带版本号的（更具体），再扫标准的，去重避免同一登记号被识别两次
    for pattern in (_SOFT_COPYRIGHT_VERSIONED, _SOFT_COPYRIGHT):
        for match in pattern.finditer(text):
            span = (match.start(1), match.end(1))
            # 如果这个区间的子区间已经被带版本号的覆盖，跳过
            if any(not (span[1] <= s[0] or span[0] >= s[1]) for s in seen_spans):
                continue
            seen_spans.add(span)
            results.append(RecognizedEntity(
                text=match.group(1),
                start=match.start(1),
                end=match.end(1),
                category="SOFTWARE_COPYRIGHT",
            ))
    return results


def _recognize_ip_names(text: str):
    """知识产权名称识别（v5 新增，强标签触发）。

    与号码识别不同：名称是无固定格式的语义文本，规则引擎结构性识别不了
    散文里的名称。但合同信息栏里几乎都有"专利名称：/商标名称：..."这类
    明确标签前缀，用触发词 + stop 表精确截取。

    四类共用一套值槽与 stop 表，触发词各异。天然避免与号码触发词冲突——
    号码触发词（如"专利号"）后面跟"号"再跟冒号，名称触发词（如"专利"）
    后面直接跟冒号，二者不会互相误匹配。
    """
    results = []
    for pattern, category in (
        (_PATENT_NAME_RE, "PATENT_NAME"),
        (_TRADEMARK_NAME_RE, "TRADEMARK_NAME"),
        (_SOFTWARE_COPYRIGHT_NAME_RE, "SOFTWARE_COPYRIGHT_NAME"),
        (_WORK_COPYRIGHT_NAME_RE, "WORK_COPYRIGHT_NAME"),
    ):
        for m in pattern.finditer(text):
            value = m.group(1).strip().rstrip("，,。；;")  # 去尾部标点
            if len(value) < 2:
                continue
            # 计算去前导空白后的真实位置（值槽可能有前导空格）
            value_start = m.start(1) + (len(m.group(1)) - len(m.group(1).lstrip()))
            value_end = value_start + len(value)
            results.append(RecognizedEntity(
                text=value, start=value_start, end=value_end, category=category,
            ))
    return results


def _recognize_persons(text: str):
    """人名识别（v2：过滤占位称呼词）"""
    results = []
    for m in _PERSON_AFTER_ROLE.finditer(text):
        name = m.group(2)
        name_start = m.start(2)
        for offset in range(2, len(name)):
            if any(
                text.startswith(label, name_start + offset)
                for label in _PERSON_NEXT_FIELD_LABELS
            ):
                name = name[:offset]
                break
        if name in _PLACEHOLDER_NAMES or name in _FIELD_LABEL_VALUES:
            continue  # 占位称呼 / 字段标签，跳过
        results.append(RecognizedEntity(
            text=name,
            start=name_start,
            end=name_start + len(name),
            category="PERSON",
        ))
    return results


def _recognize_bank_names(text: str):
    """开户行识别（银行关键词 + 分支机构后缀）"""
    results = []
    for m in _BANK_NAME_RE.finditer(text):
        name = m.group(1)
        if len(name) >= 4:
            results.append(RecognizedEntity(
                text=name, start=m.start(1), end=m.end(1), category="BANK_NAME"
            ))
    return results


def _recognize_companies(text: str):
    """公司/机构名识别（v5：补委员会/法院/管理局后缀 + 括号闭合后处理）"""
    results = []
    for m in _COMPANY_NAME.finditer(text):
        name = m.group(1)
        start, end = m.start(1), m.end(1)
        # 括号闭合后处理：若 name 里有未闭合的"（"或"("（如"中国平安保险（集团"，
        # "（"开了但没"）"），尝试向后扩展到对应的"）"+ 后缀。
        # 根因：正则后缀交替一旦匹配"集团"就停，括号没闭合，留下半截"）股份有限公司"。
        open_parens = name.count("（") + name.count("(")
        close_parens = name.count("）") + name.count(")")
        if open_parens > close_parens:
            # 从当前 end 往后找闭合括号 + 可选后缀
            tail_match = re.match(
                r"[)）](?:[\u4e00-\u9fff]{0,8}?(?:" + "|".join(_COMPANY_SUFFIX) + r"))?",
                text[end:end + 30],
            )
            if tail_match:
                end = end + tail_match.end()
                name = text[start:end]
        # 长度过滤：{2,40} 下限放宽后，2-3 字符的可能是误伤（如"我们公司"），
        # 要求总长 ≥4，或机构后缀本身就是 2 字（如"大学""集团"）且前缀 ≥2。
        if len(name) < 4:
            continue
        results.append(RecognizedEntity(
            text=name, start=start, end=end, category="COMPANY"
        ))
    # 英文公司名
    # v3：首词为副词（-ly 结尾）或指示/量化词时跳过，
    # 修复 "Potentially Misidentified Company" 类标题误报。
    for m in _EN_COMPANY_NAME.finditer(text):
        name = m.group(1).strip()
        first_word = name.split()[0].rstrip(".,")
        if first_word.lower().endswith("ly") or first_word in _EN_COMPANY_FIRST_WORD_STOP:
            continue
        if len(name) >= 4:
            results.append(RecognizedEntity(
                text=name, start=m.start(1), end=m.end(1), category="COMPANY"
            ))
    # v5：合并相邻的公司匹配。
    # 根因：懒惰量词 {2,40}? 会取最早的后缀匹配点，"某某集团（北京）科技有限公司"
    # 会被切成"某某集团"+"（北京）科技有限公司"两段（位置相邻但不重叠，
    # _dedup_and_sort 不会合并）。合并条件严格——只合并位置完全相邻
    # （prev.end == cur.start）且合并后仍以公司后缀结尾的匹配，
    # 避免误合并散文里孤立的"某某集团"（后面无相邻公司匹配）。
    results = _merge_adjacent_companies(text, results)
    return results


# v5：合并相邻公司匹配用的后缀校验正则（模块级，避免每次调用重新编译）
_COMPANY_SUFFIX_TAIL = re.compile(
    "(?:" + "|".join(_COMPANY_SUFFIX) + r")$"
)


def _merge_adjacent_companies(text: str, entities: list) -> list:
    """合并位置相邻的公司匹配（仅当合并后仍以公司后缀结尾）。

    合并条件（严格）：
      1. 两个 COMPANY 匹配位置完全相邻（prev.end == cur.start）
      2. 合并后文本以 _COMPANY_SUFFIX 结尾（确保仍是合法公司名）

    示例：
      '某某集团' + '（北京）科技有限公司' -> '某某集团（北京）科技有限公司'
      （两段在原文位置相邻，合并后以"有限公司"结尾，合法）

    不合并的情况：
      散文里孤立的'某某集团'后跟非公司文本，没有相邻的公司匹配，不会触发合并。
    """
    companies = [e for e in entities if e.category == "COMPANY"]
    if len(companies) < 2:
        return entities
    companies.sort(key=lambda e: e.start)
    # v6：合并条件扩展——允许中间是"括号包裹的短地名"（如"（北京）"）
    # 因为左边界约束后，"（北京）科技有限公司"的"（"不在边界字符里，会从"北京"
    # 开始匹配，导致"某某集团"和"科技有限公司"中间隔着"（北京）"。
    _paren_bridge = re.compile(r"^[（(][\u4e00-\u9fff]{2,8}[)）]$")
    merged = [companies[0]]
    for cur in companies[1:]:
        prev = merged[-1]
        # 计算两段之间的间隙
        gap = text[prev.end:cur.start]
        # 合法间隙：空（完全相邻）或括号包裹的短地名
        gap_ok = (gap == "") or bool(_paren_bridge.match(gap))
        if gap_ok:
            combined_text = text[prev.start:cur.end]
            if _COMPANY_SUFFIX_TAIL.search(combined_text):
                merged[-1] = RecognizedEntity(
                    text=combined_text, start=prev.start, end=cur.end, category="COMPANY"
                )
                continue
        merged.append(cur)
    # 把非 COMPANY 的实体（英文公司名若被合并进来则已被覆盖）放回
    others = [e for e in entities if e.category != "COMPANY"]
    return merged + others


def _recognize_addresses(text: str):
    """地址识别（v2 新增：触发词 + 结构化正则）"""
    results = []
    seen_spans = set()

    # 第一层：触发词地址（最准）
    for m in _ADDR_BY_TRIGGER.finditer(text):
        raw_addr = m.group(1)
        leading_whitespace = len(raw_addr) - len(raw_addr.lstrip())
        trailing_boundary = len(raw_addr.rstrip())
        start = m.start(1) + leading_whitespace
        end = m.start(1) + trailing_boundary
        addr = text[start:end]
        if _is_non_specific_address(addr):
            continue
        if len(addr) >= 4:
            span = (start, end)
            seen_spans.add(span)
            results.append(RecognizedEntity(
                text=addr, start=start, end=end, category="ADDRESS"
            ))

    # 第二层：结构化地址（补充无标签的）
    # v3：引导动词在捕获组之外，实体一律取 group(1)
    for m in _ADDR_STRUCTURE.finditer(text):
        context = text[m.start(1):min(len(text), m.end(1) + 4)]
        if _ADDRESS_EXPLANATORY_SENTENCE.search(context):
            continue
        span = (m.start(1), m.end(1))
        # 避免与第一层重叠
        if any(not (span[1] <= s[0] or span[0] >= s[1]) for s in seen_spans):
            continue
        addr = m.group(1).strip()
        if len(addr) >= 6:  # 结构化地址要求更长，避免误伤
            results.append(RecognizedEntity(
                text=addr, start=m.start(1), end=m.end(1), category="ADDRESS"
            ))

    return results


_PRIORITY = {
    "ID_CARD": 0, "PHONE": 0, "TEL": 0, "BANK_CARD": 0,
    "USCC": 0, "EMAIL": 0, "BANK_NAME": 0, "CONTRACT_NO": 0,
    "PATENT": 0, "TRADEMARK": 0, "SOFTWARE_COPYRIGHT": 0,  # 知识产权号，格式化字段同级
    "PATENT_NAME": 1, "TRADEMARK_NAME": 1, "SOFTWARE_COPYRIGHT_NAME": 1, "WORK_COPYRIGHT_NAME": 1,  # 知识产权名称，强标签触发但无固定格式，优先级略低于号码
    "ADDRESS": 1,
    "COMPANY": 2,
    "PERSON": 3,
    "MONEY": 4,
    "ZIP_CODE": 5,
}


def _dedup_and_sort(entities):
    """去重 + 按位置排序 + 重叠区间的取舍（v3 重写）。

    裁决规则（v3 起注释与代码一致）：
    - 类别优先级高者胜：格式化字段 > 地址 > 公司名 > 人名 > 金额 > 邮编。
      被误吞的长跨度（或 NER 的脏跨度）不再驱逐其中精确的高优先级实体。
    - 同优先级取更长跨度。
    - 输出保证互不重叠、按 start 升序（GUI 不支持嵌套替换，
      跨类真实重叠时只能二选一，按上述顺序取舍）。
    """
    if not entities:
        return []

    def _pri(e):
        return _PRIORITY.get(e.category, 9)

    def _span(e):
        return e.end - e.start

    entities.sort(key=lambda e: (e.start, _pri(e), -_span(e)))

    result = []
    for e in entities:
        if result and e.start < result[-1].end:
            # 已保留项互不重叠且按 start 有序 ⇒ e 只可能与最后一项重叠
            last = result[-1]
            if _pri(e) < _pri(last) or (
                _pri(e) == _pri(last) and _span(e) > _span(last)
            ):
                result[-1] = e
            continue
        result.append(e)
    return result


def recognize(text: str, enabled_categories: set | None = None):
    """识别文本中的全部敏感信息，返回去重排序后的 RecognizedEntity 列表。

    参数:
        text                原文
        enabled_categories  只识别指定类别。None=全量识别（向后兼容）。
                            可选值见 entity.CATEGORY_META 的 key。
    """
    if not text:
        return []

    def _enabled(cat):
        """检查类别是否启用（None 表示全量）"""
        return enabled_categories is None or cat in enabled_categories

    all_entities = []

    # --- A 类：格式化字段 ---
    if _enabled("ID_CARD"):
        all_entities += _recognize_id_cards(text)
    if _enabled("PHONE"):
        all_entities += _find_all(_MOBILE, text, "PHONE")
    if _enabled("TEL"):
        all_entities += _find_all(_TEL, text, "TEL")
    if _enabled("EMAIL"):
        all_entities += _find_all(_EMAIL, text, "EMAIL")
    if _enabled("USCC"):
        all_entities += _recognize_uscc(text)
    if _enabled("BANK_CARD"):
        all_entities += _recognize_bank_cards(text)
    if _enabled("CONTRACT_NO"):
        all_entities += _find_all(_CONTRACT_NO, text, "CONTRACT_NO")
    if _enabled("ZIP_CODE"):
        all_entities += _find_all(_ZIP_CODE, text, "ZIP_CODE")
    # 知识产权号（v4 新增）
    if _enabled("PATENT"):
        all_entities += _recognize_patents(text)
    if _enabled("TRADEMARK"):
        all_entities += _recognize_trademarks(text)
    if _enabled("SOFTWARE_COPYRIGHT"):
        all_entities += _recognize_software_copyrights(text)
    # 知识产权名称（v5 新增，强标签触发）
    if (_enabled("PATENT_NAME") or _enabled("TRADEMARK_NAME")
            or _enabled("SOFTWARE_COPYRIGHT_NAME") or _enabled("WORK_COPYRIGHT_NAME")):
        all_entities += _recognize_ip_names(text)

    # --- B 类：地址（先于公司名和开户行，避免地址里的"XX路"被吃掉）---
    if _enabled("ADDRESS"):
        all_entities += _recognize_addresses(text)

    # --- B 类：开户行（先于公司名，因为银行"支行"后缀会被公司名捕获）---
    if _enabled("BANK_NAME"):
        all_entities += _recognize_bank_names(text)

    # --- B 类：公司名 ---
    if _enabled("COMPANY"):
        all_entities += _recognize_companies(text)

    # --- B 类：人名 ---
    if _enabled("PERSON"):
        all_entities += _recognize_persons(text)

    # --- C 类：金额 ---
    if _enabled("MONEY"):
        for m in _MONEY.finditer(text):
            all_entities.append(RecognizedEntity(
                text=m.group(1), start=m.start(1), end=m.end(1), category="MONEY"
            ))
        for m in _MONEY_CTX.finditer(text):
            all_entities.append(RecognizedEntity(
                text=m.group(1), start=m.start(1), end=m.end(1), category="MONEY"
            ))
        for m in _MONEY_CN.finditer(text):
            all_entities.append(RecognizedEntity(
                text=m.group(1), start=m.start(1), end=m.end(1), category="MONEY"
            ))

    return _dedup_and_sort(all_entities)


def recognize_multi(text: str, language: str = "auto", enabled_categories: set | None = None):
    """多语种识别：合并规则引擎 + Presidio NER 结果。

    .. deprecated::
        此函数仅供测试与回归使用。生产脱敏链路（GUI、严格工作流）
        必须改走 :func:`src.strict_recognition.recognize_text_strict`，
        那里有完整的 fail-closed 语义（模型不可用即阻断，不静默降级）。
        本函数保留是为了兼容 test_multilang_full.py /
        test_desensitization_dataset.py 中的多语合并断言。

    参数:
        text                原文
        language            'auto'（自动检测）/ 'zh' / 'en' / 'ja' / 'ko'
        enabled_categories  只识别指定类别。None=全量。

    设计：
        - 规则引擎负责格式化字段（身份证、银行账号、信用代码等），
          这些有固定格式的字段 Presidio 认不出来。
        - Presidio NER 仅在非中文（en/ja/ko）时启用。
          中文场景实测 Presidio（zh_core_web_sm）误伤严重（城市名、
          合同术语被误判为实体），故中文仅用规则引擎。
        - 两者合并后统一去重，重叠区间保留优先级更高的。
    """
    if not text:
        return []

    # 自动检测语言
    if language == "auto":
        from .presidio_engine import detect_language
        language = detect_language(text)

    # 1. 规则引擎（对所有语言都跑，格式化字段语言无关）
    rule_entities = recognize(text, enabled_categories)

    # 2. Presidio NER（中文默认禁用，由 ENABLE_ZH_NER 统一控制，
    #    与 strict_recognition 生产路径共享同一开关）
    if language != "zh" or ENABLE_ZH_NER:
        try:
            from . import presidio_engine
            if presidio_engine.is_available():
                presidio_entities = presidio_engine.recognize(text, language)
                combined = rule_entities + presidio_entities
                return _dedup_and_sort(combined)
        except Exception as ex:  # noqa: BLE001  遗留 API，显式降级到纯规则
            # 注意：这是有意降级，不是 bug。生产路径走 recognize_text_strict
            # （fail-closed），不会经过这里。详见函数 docstring 的 deprecated 说明。
            _logger.warning(
                "recognize_multi 已降级到纯规则引擎（Presidio 失败: %s）。"
                "生产链路应改用 recognize_text_strict 以获得 fail-closed 保护。", ex,
            )

    return rule_entities
