"""Bounded legal identity fields, before overlapping NER fragments compete for offsets."""
from __future__ import annotations

import re
from collections.abc import Iterable

from .checksums import luhn_ok, valid_chinese_id_card, valid_uscc
from .english_triggers import ENGLISH_ROLE_TRIGGERS
from .types import RecognitionCandidate

# Match a business suffix only at a token boundary. A suffix can own its
# abbreviation dot, but never a second dot or a following clause.
_CAP = r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ0-9'’&-]{0,39}"
_SUFFIX = (
    r"(?:Inc(?:orporated|\.?)|Corp(?:oration|\.?)|L\.L\.C\.?|LLC|LLP|PLC|"
    r"(?:Pte\.?[ \t]+)?Ltd\.?|Limited|GmbH|S\.A\.?|AG|L\.P\.?)"
)
_EN_COMPANY = re.compile(
    rf"(?<![\w@])(?P<value>{_CAP}(?:[ \t]+(?:{_CAP}|&|and|of|Co\.)){{0,7}}?,?[ \t]+{_SUFFIX})(?!\w)"
)
_ROLES = "|".join(re.escape(s) for s in sorted({*ENGLISH_ROLE_TRIGGERS,
    "Inventor", "Auditor", "Inspector", "Owner", "Manufacturer", "Registrant", "Examiner",
    "Contact", "Recipient", "Prepared by", "Reviewed by", "Cardholder", "Card holder", "Name on card", "Payee", "Payer",
    "Cardholder name", "Beneficiary name", "Claimant name", "Full name", "Signer", "Officer",
    "Submitter", "Responding party", "Authorized agent", "Legal representative", "Requester", "Requestor", "Agent for service", "Authorised signatory",
    "Custodian", "Handler", "Filer", "Contact person", "Employee name", "Representative name",
    "Signed by", "Author", "Reviewer", "Operator", "Name", "Engineer", "Complainant",
    "Compliance officer", "Declarant", "Coordinator", "Contact name", "Examined by",
    "Case manager", "Contact officer", "Authorised representative", "Legal counsel",
    "Inventors", "Agent name", "Filed by", "Approved by", "Account holder", "Attendee",
    "Privacy lead", "Team lead", "Attorney of record", "Lead attorney", "Attorney", "Interviewee",
    "Interviewer", "Point of contact", "Lead", "Reviewer name", "Representative", "Applicant contact", "Primary contact", "Representative", "Witness", "Counsel", "Named inventor",
    "Responsible person", "Agent", "Applicant", "Assignee", "Assessor", "Liaison", "Manager",
    "Applicant name", "On behalf of", "Signatory name", "Card owner", "Compliance lead",
}, key=lambda word: (-len(word), word)))
_PREFIX = re.compile(rf"(?i:(?:The |A )?(?:{_ROLES}|Company|Entity|Corporation|From|To|By|For|At))\s+")
_NAME = r"(?:[A-ZÀ-ÖØ-Þ][a-zA-ZÀ-ÖØ-öø-ÿ'’\-]{1,29}|[A-Z]\.)"
_EN_PERSON = re.compile(
    rf"\b(?i:{_ROLES}|to|by|from|for|attn\.|signed|with)\b(?:[ \t]*[:：,—–][ \t]*|[ \t]+)"
    rf"(?:(?:Ms|Miss|Mr|Mrs|Dr)\.?[ \t]+)?(?P<value>{_NAME}(?:[ \t]+{_NAME}){{1,3}})(?![a-zA-Z@])"
)
_NON_NAMES = re.compile(
    r"\b(?:Office|Division|District|Court|Board|Trade|Trademark|Patent|Act|Rule|Code|"
    r"Compliance|United|States|Article|Agreement|Section|Exhibit|Schedule|Authority|"
    r"Commission|Classification|Notice|Regulation|International|Class|Report|Department|"
    r"Annex|Test|Form|Appeal|Order|Effective|Date|Claim|Counsel|Terms|Confidential|Conditions|Protection|Employees|Rights)\b"
)
_ZH_COMPANY = re.compile(
    r"(?:】|被告人?|原告|申请人|注册人|申请单位|制造商|生产商|专利权人|商标权人|权利人|代理机构|"
    r"被申请人|委托人|被许可人|当事人|供应商|受让方|甲方|乙方|企业名称|公司名称|寄往|送达给)"
    r"[ \t]*(?:[为是:：][ \t]*)?(?P<value>[\u4e00-\u9fffA-Za-z0-9（）()·]{2,35}?(?:公司(?:[\u4e00-\u9fff]{0,10}分公司)?|合伙企业（有限合伙）))"
)
_ZH_PERSON = re.compile(
    r"(?:姓名|发明人|设计人|签字人|负责人|经办人|登记人|代理人|联系人|审核人|复核人|收件人|"
    r"申请人|委托人|权利人|受让人|法定代表人|原告|被告|证人|审查员|检测员|检测人员|工程师|"
    r"注册人|填报人|填表人|承办人|收款人|签收人|代理师|审核员|检验员|律师|专员|授权代表|持卡人|开户名|付款人|签署人|申请者|咨询人|联络人|代理律师|承办律师|专利代理师|项目经理|签名|报告人|技术联系人|被申请人|确认人|核准人|受托人|审核人员|检验人员)"
    r"[ \t]*(?:[为是:：][ \t]*)?(?P<value>[\u4e00-\u9fff]{2,4}?)"
    r"(?=$|[\s，,、。;；：:（）()【】/|｜]|于|在|已|将|提交|签署|确认|的|诉被告|负责|收到|签发)"
)
_ZH_ADDRESS = re.compile(
    r"(?:地址|送达地点|收件地点|住所地?|住址|户籍地|送至|邮寄至|寄往|寄至|送达至|居住于|所在地|位于|发至|迁至|交付至)"
    r"[ \t]*(?:[为是:：][ \t]*)?(?P<value>[\u4e00-\u9fffA-Za-z0-9()（）\-]{2,48}?"
    r"(?:路|街|道|巷|弄|里|村|园|区|镇|座|楼)[A-Za-z0-9\u4e00-\u9fff-]{1,30}?"
    r"(?:号|室|层|幢|单元|楼|座|栋|房)"
    r"(?:(?:[，,][ \t]*|[ \t]+)(?:邮(?:政编|编)码?[:：]?[ \t]*)?"
    r"(?:\d{5,6}(?:-\d{4})?|[A-Z]\d[A-Z][ \t]?\d[A-Z]\d|[A-Z]{1,2}\d[A-Z0-9]?[ \t]+\d[A-Z]{2}))?)(?=$|[\s。;；，,、)）|｜/])"
)
_UNIT = r"(?:Suite|Room|Unit|Apt\.?|Floor|Building)[ \t]+[A-Za-z0-9-]{1,10}"
_EN_ADDRESS = re.compile(
    rf"(?<!\w)(?P<value>(?:{_UNIT},[ \t]+)?\d{{1,6}}[A-Z]?(?:[ \t]+{_CAP}){{1,6}}[ \t]+"
    r"(?:Street|Road|Avenue|Lane|Way|Plaza|Park|Parkway|Drive|Boulevard|Court|Circle|"
    r"Route|Square|Place|Row|Terrace|Trail|Loop|Alley|Quay|Crescent|Circuit|Walk|Mews|Vale|Close|Grove|Gardens|Hill|Pass|Crossing|Blvd|Ave|Ln|Dr|St|Rd)\b(?:\.(?=,))?"
    rf"(?:,?[ \t]+{_UNIT})?"
    rf"(?:,[ \t]+{_CAP}(?:[ \t]+{_CAP}){{0,3}}?"
    r"(?:,?[ \t]+(?:[A-Z]{2}[ \t]+(?:\d{5}(?:-\d{4})?|[A-Z]\d[A-Z][ \t]?\d[A-Z]\d)"
    r"|[A-Z]{1,2}\d[A-Z0-9]?[ \t]+\d[A-Z]{2})(?!\w)"
    r"|,[ \t]+[A-Z]{2}(?=[ \t]*(?:$|[\r\n.;,|｜/]))"
    r"|(?=[ \t]*(?:$|[\r\n.;|｜/])))"
    r"(?:,[ \t]+(?:United States(?: of America)?|United Kingdom|Canada|USA|UK|US)\b)?)?)"
)


# International prefixes must survive together with the national number.
# Do not consume another form field, a newline or an extension.
_INTL_PHONE = re.compile(
    r"(?<![+\d])\+[1-9](?:[ .\-]?(?:\(\d{1,5}\)|\d)){6,14}\d(?![\d]|[ .\-]\d)"
)


def field_candidates(text: str, language: str) -> Iterable[RecognitionCandidate]:
    for match in _INTL_PHONE.finditer(text):
        value = match.group()
        if 8 <= sum(c.isdigit() for c in value) <= 15:
            yield RecognitionCandidate(value, *match.span(), "PHONE", "rule", ("rule:international-phone",),
                                       0.98, language=language)
    for pattern, category in (
        (_EN_COMPANY, "COMPANY"), (_ZH_COMPANY, "COMPANY"),
        (_EN_ADDRESS, "ADDRESS"), (_ZH_ADDRESS, "ADDRESS"),
        (_EN_PERSON, "PERSON"), (_ZH_PERSON, "PERSON"),
    ):
        for match in pattern.finditer(text):
            start, end = match.span("value")
            value = text[start:end]
            if pattern is _EN_ADDRESS and re.search(r"\bCourt(?:,|$)", value):
                # A section number is not a house number in a court citation.
                left = text[max(0, start-24):start]
                if re.search(r"(?i)\b(?:Article|Section|Rule|File|Exhibit|No\.)\s*$", left) or re.search(
                    r"\b(?:Supreme|District|Circuit|Federal|Appeals|County|High|Family) Court(?:,|$)", value
                ):
                    continue
            if pattern is _ZH_COMPANY:
                # A pleading may name both parties without intervening punctuation.
                split = re.search(r"(?:起诉|诉|与)(?:原告|被告|第三人)", value)
                if split:
                    start += split.end()
                    value = text[start:end]
            if pattern is _EN_COMPANY:
                prefix = _PREFIX.match(value)
                if prefix and " " in value[prefix.end():]:
                    start += prefix.end()
                    value = text[start:end]
            if pattern is _EN_PERSON and (_NON_NAMES.search(value) or re.search(rf"\b{_SUFFIX}$", value)):
                continue
            if pattern is _ZH_PERSON and value.startswith((
                "认为", "表示", "应当", "需要", "不得", "确认", "应于", "必须", "可以",
                "提出", "要求", "已经", "不服", "提交", "同意", "不同意", "负责", "收到", "请求",
            )):
                continue
            if pattern is _ZH_PERSON and re.search(r"(?:电话|手机|邮箱|地址|单位|名称|联系|公司|证件|号码|签字|签章|人员|申请人|代理人|代表人|律师|原告|被告)", value):
                continue
            yield RecognitionCandidate(value, start, end, category, "rule", ("rule:legal-field",), 0.97, language=language)


_EMPTY_FIELD = re.compile(
    rf"(?i:(?:\b(?:{_ROLES}|phone|email|address|company|telephone)(?:[ \t]+name)?"
    r"|姓名|联系人|电话|手机|邮箱|地址|公司|企业名称|公司名称|发明人|申请人|代理人)"
    r"[ \t]*[:：][ \t]*(?:暂缺|待补|未填写|未提供|待确认|暂无|pending|unconfirmed|unavailable|not provided))"
    r"(?=[ \t]*(?:$|[\u3000\r\n。;；，,|｜]))"
)


def add_fields(text: str, language: str, candidates: list[RecognitionCandidate]) -> None:
    """Retain evidence from a recognizer that already found the entire field."""
    # Both a label and the absence marker can be guessed as entities by NER.
    # Never suppress a populated value or a user-specified dictionary entry.
    empty = [m.span() for m in _EMPTY_FIELD.finditer(text)]
    if empty:
        candidates[:] = [c for c in candidates if c.origin == "dictionary"
                         or not any(a <= c.start and c.end <= b for a, b in empty)]
    exact = {(c.start, c.end, c.category): c for c in candidates}
    for item in field_candidates(text, language):
        if any(a <= item.start and item.end <= b for a, b in empty):
            continue
        previous = exact.get((item.start, item.end, item.category))
        if previous:
            item = RecognitionCandidate(
                item.text, item.start, item.end, item.category, previous.origin,
                previous.sources + item.sources, previous.confidence, previous.alias_group, language,
            )
        candidates.append(item)


# The external-sharing preset keeps public references. Only a narrow field
# context can override an ambiguous recognizer guess, never a custom entry.
_PUBLIC_NUMBER = re.compile(
    r"(?:公开(?:号|编号)|专利申请号|申请号)[ \t]*(?:[:：][ \t]*)?(?:CN[ ]?)?\d{8,13}(?:\.\d|[ ]?[A-Z]\d?)?(?!\d)"
)
_PRODUCT_NUMBER = re.compile(
    r"(?i:序列号|批次号?|产品编号|\blot|\bserial(?: number)?|\bbatch)"
    r"[ \t]*(?:[为:：][ \t]*)?([A-Z0-9][A-Z0-9-]{4,23})(?![A-Za-z0-9-])"
)
_PUBLIC_MARK = re.compile(
    r"(?:商标名称|专利名称|发明名称|商品名称|产品名称|名称)[:：]\s*([\u4e00-\u9fff]{2,35})"
    r"|(?i:\bmark|\btrademark|\brenewal request for)[ \t]*(?::[ \t]*)?([A-Z]{2,20}(?: [A-Z]{2,18}){0,3})(?![a-z])",
)


def sharing_fields(text: str, candidates: tuple[RecognitionCandidate, ...]) -> tuple[RecognitionCandidate, ...]:
    """Skip known non-party fields only for explicitly requested court sharing."""
    public = [m.span() for m in _PUBLIC_NUMBER.finditer(text)]
    numbers = [m for m in _PRODUCT_NUMBER.finditer(text)
               if not valid_chinese_id_card(m[1]) and not luhn_ok(m[1]) and not valid_uscc(m[1])]
    marks = [m.span(m.lastindex) for m in _PUBLIC_MARK.finditer(text)
             if not m[0].startswith("名称") or re.search(
                 r"商标|专利|发明|申请号", text[max(0, m.start()-60):m.start()]
             ) and m.start() and text[m.start()-1] in "；。\n;"]

    def retain(c):
        if c.origin == "dictionary":
            return True
        if c.category in {"ID_CARD", "USCC", "ZIP_CODE", "ADDRESS"}:
            if any(a <= c.start and c.end <= b for a, b in public):
                return False
            if any(m.start() <= c.start and c.end <= m.end() for m in numbers):
                return False
        if c.category == "PERSON" and any(a <= c.start and c.end <= b for a, b in marks):
            return False
        return True

    return tuple(c for c in candidates if retain(c))
