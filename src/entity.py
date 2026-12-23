# -*- coding: utf-8 -*-
"""
脱敏工具 - 数据结构定义

一个 RecognizedEntity 代表识别到的一条敏感信息：
  text     原文片段，例如 "张三" 或 "13800138000"
  start    在全文中的起始字符位置
  end      在全文中的结束字符位置（不含）
  category 类别标签，例如 "人名" / "公司名" / "手机号"
  label    展示用的类别名（中文），用于 GUI 着色
  color    GUI 高亮颜色（与 category 对应）

同一个实体在全文多次出现时，识别阶段会把已识别敏感值扩展到全文全部
不重叠的精确位置；脱敏阶段仍按每个 SourceLocation 逐处替换。
"""

from dataclasses import dataclass, field


# 类别 -> 展示名 + GUI 颜色 的映射表
# v6：按敏感等级分 3 色系，同色系内用亮度区分（律师反馈旧版 7 类共用橙色无法区分）。
#   🔴 高敏感（身份/资金）→ 红橙系（深→浅）
#   🟡 中敏感（标识/联系）→ 蓝青系（深→浅）
#   🟢 低敏感（实体/金额）→ 绿紫系
#   🟣 知识产权            → 靛蓝/紫系（号码深、名称浅）
# 全部色号来自 Material Design 700/600/500 号色，饱和度统一。
CATEGORY_META = {
    # 🟢 低敏感：实体与金额（绿紫系）
    "PERSON":     {"label": "人名",   "color": "#C2185B"},  # 玫红（人物强调）
    "COMPANY":    {"label": "公司名", "color": "#6A1B9A"},  # 深紫
    "ORG":        {"label": "机构名", "color": "#9C27B0"},  # 中紫（与公司同色系区分）
    "ADDRESS":    {"label": "地址",   "color": "#00695C"},  # 深青绿
    "MONEY":      {"label": "金额",   "color": "#388E3C"},  # 深绿
    # 🔴 高敏感：身份与资金（红橙系，深→浅）
    "ID_CARD":    {"label": "身份证号", "color": "#D32F2F"},  # 深红（最高敏感）
    "BANK_CARD":  {"label": "银行账号", "color": "#E64A19"},  # 深橙红
    "PHONE":      {"label": "手机号", "color": "#F57C00"},   # 中橙
    "BANK_NAME":  {"label": "开户行", "color": "#FB8C00"},   # 浅橙
    # 🟡 中敏感：标识与联系（蓝青系，深→浅）
    "USCC":       {"label": "统一社会信用代码", "color": "#1565C0"},  # 深蓝
    "CONTRACT_NO":{"label": "合同编号", "color": "#1976D2"},  # 中蓝
    "EMAIL":      {"label": "邮箱",   "color": "#00838F"},   # 深青
    "TEL":        {"label": "固定电话", "color": "#00ACC1"}, # 中青（与手机区分）
    "ZIP_CODE":   {"label": "邮政编码", "color": "#455A64"}, # 蓝灰深
    # 🟣 知识产权号（v4）：靛蓝/橙/紫系，每类独立
    "PATENT":             {"label": "专利号",     "color": "#3949AB"},  # 靛蓝
    "TRADEMARK":          {"label": "商标号",     "color": "#F4511E"},  # 深橙红（与 BANK_CARD 同色但不同语义域）
    "SOFTWARE_COPYRIGHT": {"label": "软件著作权", "color": "#7B1FA2"},  # 深紫
    # 🟣 知识产权名称（v5）：号码同色系的浅色变体
    "PATENT_NAME":              {"label": "专利名称",       "color": "#5C6BC0"},  # 浅靛蓝
    "TRADEMARK_NAME":           {"label": "商标名称",       "color": "#FF7043"},  # 浅橙红
    "SOFTWARE_COPYRIGHT_NAME":  {"label": "软件著作权名称", "color": "#AB47BC"},  # 浅深紫
    "WORK_COPYRIGHT_NAME":      {"label": "作品著作权名称", "color": "#EC407A"},  # 玫红（区别于其他三类）
    # Track B 扩展类别：日期、案号、护照。颜色保持全局唯一。
    "DATE":                     {"label": "日期",         "color": "#5D4037"},
    "CASE_NO":                  {"label": "案号",         "color": "#283593"},
    "PASSPORT":                 {"label": "护照号",       "color": "#AD1457"},
    "CUSTOM":                   {"label": "自定义",       "color": "#6D4C41"},
}


def label_of(category: str) -> str:
    """类别 -> 中文展示名"""
    return CATEGORY_META.get(category, {}).get("label", category)


def color_of(category: str) -> str:
    """类别 -> GUI 高亮颜色（hex 字符串）"""
    return CATEGORY_META.get(category, {}).get("color", "#9E9E9E")


# 自定义类别（人工标注用）的运行时注册 API。
# 注意：自定义类别不持久化，每次启动 GUI 时 CATEGORY_META 只有内置类别；
# 用户会话内新建的类别关程序即消失。详见 gui._create_custom_category。
_CUSTOM_PALETTE = ["#00838F", "#C2185B", "#5E35B1", "#558B2F", "#8D6E63", "#546E7A"]
_custom_color_idx = 0


def register_category(key: str, label: str, color: str | None = None) -> None:
    """运行时注册一个类别（用于自定义类别）。

    参数:
        key    类别英文代码，必须能通过 generate_internal_token 的规范化
               （即只含 A-Z0-9_，否则中文会被替换为空导致 Token 生成失败）。
               GUI 约定用 CUSTOM_<时间戳> 形态。
        label  中文显示名。
        color  hex 颜色；None 时从 _CUSTOM_PALETTE 循环分配，避免全部退化成灰色。
    """
    global _custom_color_idx
    if color is None:
        color = _CUSTOM_PALETTE[_custom_color_idx % len(_CUSTOM_PALETTE)]
        _custom_color_idx += 1
    CATEGORY_META[key] = {"label": label, "color": color}


@dataclass
class RecognizedEntity:
    """识别到的一条敏感信息"""
    text: str
    start: int
    end: int
    category: str  # 见 CATEGORY_META 的 key

    # 以下字段在识别时不填，由脱敏阶段或 GUI 填写
    replacement: str = ""       # 替换词，例如 "当事人A"
    confirmed: bool = True      # 人工确认是否脱敏这条（GUI 可取消勾选）
    seq: int = 0                # 同类实体的序号（用于生成替换词）

    @property
    def label(self) -> str:
        return label_of(self.category)

    @property
    def color(self) -> str:
        return color_of(self.category)

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "category": self.category,
            "replacement": self.replacement,
        }
