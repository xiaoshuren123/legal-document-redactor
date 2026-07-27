# -*- coding: utf-8 -*-
"""
脱敏工具 - 启动入口

运行方式：
    python run_gui.py

要求：已安装 PySide6、python-docx、cryptography（见 requirements.txt）
"""

import sys
import os

# 把 src 目录加入模块搜索路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.gui import main

if __name__ == "__main__":
    main()
