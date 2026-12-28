# -*- coding: utf-8 -*-
"""
多格式 handler 测试

对每种格式跑通：生成测试文件 -> 读取 -> 写入 -> 验证。
"""

import sys
import os
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.handlers.dispatcher import read_any, write_any, check_pdf_scanned


SAMPLE_TEXT = """技术服务合同

甲方：北京星河科技股份有限公司
法定代表人：张明远
通讯地址：上海市徐汇区桂平路391号
银行账号：6222020200112345678
总金额：人民币500万元整
"""

def test_txt(tmp_path):
    print("--- TXT ---")
    txt_path = tmp_path / "test.txt"
    write_any(SAMPLE_TEXT, txt_path)
    read_back = read_any(txt_path)
    assert read_back == SAMPLE_TEXT, f"TXT 往返不一致:\n{read_back}"
    print("  ✅ 写入→读取往返一致")


def test_docx(tmp_path):
    print("--- DOCX ---")
    docx_path = tmp_path / "test.docx"
    write_any(SAMPLE_TEXT, docx_path)
    assert os.path.exists(docx_path), "docx 未生成"
    read_back = read_any(docx_path)
    # docx 读取会去掉空行，所以比较非空行
    orig_lines = [l for l in SAMPLE_TEXT.split("\n") if l.strip()]
    read_lines = [l for l in read_back.split("\n") if l.strip()]
    assert orig_lines == read_lines, f"DOCX 内容不一致:\n原文:{orig_lines}\n读回:{read_lines}"
    print("  ✅ 写入→读取内容一致")


def test_xlsx(tmp_path):
    print("--- XLSX ---")
    from openpyxl import Workbook
    # 先手动建一个 xlsx 测试读取
    xlsx_path = tmp_path / "test_read.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "当事人信息"
    ws["A1"] = "姓名"
    ws["B1"] = "身份证号"
    ws["A2"] = "张三"
    ws["B2"] = "110101199001011234"
    ws["A3"] = "李四"
    ws["B3"] = "110101199002022345"
    wb.save(xlsx_path)

    read_back = read_any(xlsx_path)
    assert "张三" in read_back, f"xlsx 读取缺内容:\n{read_back}"
    assert "110101199001011234" in read_back
    print("  ✅ 读取多单元格成功")
    print(f"  读取内容预览:\n{read_back}")

    # 测试写入
    xlsx_out = tmp_path / "test_write.xlsx"
    write_any(SAMPLE_TEXT, xlsx_out)
    assert os.path.exists(xlsx_out)
    print("  ✅ 写入成功")


def test_pptx(tmp_path):
    print("--- PPTX ---")
    from pptx import Presentation
    # 手动建 pptx 测试读取
    pptx_path = tmp_path / "test_read.pptx"
    prs = Presentation()
    slide_layout = prs.slide_layouts[5]  # 标题+内容
    slide = prs.slides.add_slide(slide_layout)
    title = slide.shapes.title
    title.text = "合同标题"
    # 加一个文本框
    from pptx.util import Inches
    txBox = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(5), Inches(2))
    txBox.text_frame.text = "甲方：北京星河科技股份有限公司"
    prs.save(pptx_path)

    read_back = read_any(pptx_path)
    assert "合同标题" in read_back, f"pptx 读取缺标题:\n{read_back}"
    assert "北京星河科技" in read_back
    print("  ✅ 读取文本框成功")
    print(f"  读取内容预览:\n{read_back}")

    # 测试写入
    pptx_out = tmp_path / "test_write.pptx"
    write_any(SAMPLE_TEXT, pptx_out)
    assert os.path.exists(pptx_out)
    print("  ✅ 写入成功")


def test_pdf(tmp_path):
    print("--- PDF ---")
    # 测试写入（生成中文 PDF）
    pdf_path = tmp_path / "test_write.pdf"
    write_any(SAMPLE_TEXT, pdf_path)
    assert os.path.exists(pdf_path), "PDF 未生成"
    print("  ✅ 中文 PDF 写入成功")

    # 读取回来
    read_back = read_any(pdf_path)
    print(f"  读取内容预览:\n{read_back}")

    assert "技术服务合同" in read_back and "张明远" in read_back

    # 检测是否扫描件（应该不是，因为我们刚生成的有文本）
    is_scan = check_pdf_scanned(str(pdf_path))
    assert not is_scan, "刚生成的 PDF 不应被判为扫描件"
    print("  ✅ 扫描件检测正常（数字版判为非扫描件）")


def test_scanned_detection(tmp_path):
    print("--- PDF 扫描件检测 ---")
    # 用 pdfplumber 生成一个空文本 PDF（模拟扫描件）
    # 实际扫描件测试需要真实文件，这里只验证逻辑不崩溃
    pdf_path = tmp_path / "test_empty.pdf"
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.output(pdf_path)  # 空白页

    is_scan = check_pdf_scanned(str(pdf_path))
    print(f"  空白 PDF 扫描件判定: {is_scan} (应为 True)")
    assert is_scan, "空白 PDF 应被判为扫描件"
    print("  ✅ 扫描件检测逻辑正确")


def test_unsupported():
    print("--- 不支持的格式 ---")
    with pytest.raises(ValueError, match="不支持的文件格式"):
        read_any("test.doc")
