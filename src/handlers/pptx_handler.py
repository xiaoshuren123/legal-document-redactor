# -*- coding: utf-8 -*-
"""
PowerPoint (.pptx) 文件处理器

读取：遍历所有幻灯片的所有形状（shape），提取文本框内容。
      递归处理组合形状（group）里的子形状。
写入：把纯文本写入新 pptx，每行一张幻灯片的标题。

限制（python-pptx 的固有限制）：
  - SmartArt、图表、嵌入对象里的文字读不到
  - 组合形状需递归遍历，已处理
  - 写入时样式从零构建，不保留原 PPT 排版
"""

from pptx import Presentation
from pptx.util import Inches, Pt


def _extract_shapes_text(shapes, lines):
    """递归提取形状里的文本（处理组合形状）"""
    for shape in shapes:
        # 组合形状：递归处理子形状
        if shape.shape_type == 6:  # MSO_SHAPE_TYPE.GROUP
            _extract_shapes_text(shape.shapes, lines)
            continue

        # 有文本框的形状
        if shape.has_text_frame:
            for paragraph in shape.text_frame.paragraphs:
                text = paragraph.text.strip()
                if text:
                    lines.append(text)


def read_text(path: str) -> str:
    """读取 pptx 全部文本（所有幻灯片的所有文本框）"""
    prs = Presentation(path)
    lines = []

    for i, slide in enumerate(prs.slides, 1):
        lines.append(f"=== 幻灯片 {i} ===")
        _extract_shapes_text(slide.shapes, lines)

    return "\n".join(lines)


def write_text(text: str, path: str):
    """把纯文本写入新 pptx（每段一张幻灯片）"""
    prs = Presentation()

    # 用空白版式
    blank_layout = prs.slide_layouts[6]

    lines = text.split("\n")
    for line in lines:
        slide = prs.slides.add_slide(blank_layout)
        left = top = width = height = Inches(1)
        txBox = slide.shapes.add_textbox(left, top, width, height)
        tf = txBox.text_frame
        tf.text = line

    prs.save(path)
