# -*- coding: utf-8 -*-
"""TXT 文件处理器"""


def read_text(path: str) -> str:
    """读取 txt 文件全部内容"""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_text(text: str, path: str):
    """把文本写入 txt 文件"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
